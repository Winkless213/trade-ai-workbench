# -*- coding: utf-8 -*-
"""TradeFlow 6.7 成品询盘多媒体资料包存储与全格式提取引擎。

支持：
- 图片（PNG/JPG/WebP/BMP，含 Ctrl+V 截图）：永久落盘供采购看图找厂 + RapidOCR 本地离线中英识别；
- 视频（MP4/MOV/WebM）：永久落盘供采购在线播放与下载发厂；
- 文档与图纸（PDF 含扫描件 OCR / Word .docx / Excel .xlsx / CSV / EML 邮件 / TXT / CAD 图纸）：永久落盘 + 全格式文本提取送 AI 结构化拆单。
"""
from __future__ import annotations

import email
import html
import io
import mimetypes
import os
import re
import uuid
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from email import policy
from pathlib import Path
from typing import Any

import fitz
from openpyxl import load_workbook

ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT / "frontend"
UPLOAD_ROOT = Path(os.environ.get("TRADEFLOW_UPLOAD_ROOT") or (FRONTEND_DIR / "assets"))
MEDIA_ROOT = UPLOAD_ROOT / "inquiry_media"

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".m4v"}
DOC_EXTS = {".pdf", ".docx", ".xlsx", ".csv", ".eml", ".txt", ".md", ".step", ".stp", ".dwg", ".dxf", ".zip"}
ALLOWED_EXTS = IMAGE_EXTS | VIDEO_EXTS | DOC_EXTS
MAX_MEDIA_BYTES = 15 * 1024 * 1024  # 单个文件上限 15MB（服务器内存 1.7GB，防上传撑爆内存）
MAX_OCR_PIXELS = 25_000_000  # 25 MP: decoded RGB ~75 MB; larger images are refused before OCR
MAX_ZIP_MEMBER_BYTES = 20 * 1024 * 1024  # uncompressed size cap for docx/xlsx members (zip bombs)

_OCR_ENGINE = None
_OCR_INIT_ERR = ""


def _get_ocr():
    global _OCR_ENGINE, _OCR_INIT_ERR
    if _OCR_ENGINE is not None:
        return _OCR_ENGINE
    if _OCR_INIT_ERR:
        return None
    try:
        from rapidocr_onnxruntime import RapidOCR
        _OCR_ENGINE = RapidOCR()
        return _OCR_ENGINE
    except Exception as exc:
        _OCR_INIT_ERR = str(exc)[:160]
        return None


def classify_media_kind(filename: str, content_type: str = "") -> str:
    ext = Path(filename or "").suffix.lower()
    if ext in IMAGE_EXTS or (content_type or "").startswith("image/"):
        return "image"
    if ext in VIDEO_EXTS or (content_type or "").startswith("video/"):
        return "video"
    return "doc"


def save_uploaded_media(
    tenant_id: str,
    filename: str,
    raw_bytes: bytes,
    content_type: str = "",
    uploaded_by: str = "",
    uploaded_role: str = "sales",
    category: str = "inquiry",
) -> dict[str, Any]:
    """将图片/视频/文档安全落盘至静态媒体目录，返回持久化元数据。"""
    if not raw_bytes:
        raise ValueError("上传文件内容为空")
    if len(raw_bytes) > MAX_MEDIA_BYTES:
        raise ValueError(f"单个文件不能超过 {MAX_MEDIA_BYTES // (1024 * 1024)}MB")

    orig_name = Path(filename or "upload.bin").name
    ext = Path(orig_name).suffix.lower()
    if not ext and content_type:
        guessed = mimetypes.guess_extension(content_type.split(";")[0].strip()) or ""
        ext = ".jpg" if guessed == ".jpe" else guessed
        orig_name = f"{orig_name}{ext}"
    if ext and ext not in ALLOWED_EXTS:
        raise ValueError(f"暂不支持的文件格式：{ext}")

    kind = classify_media_kind(orig_name, content_type)
    day_dir = datetime.now(timezone.utc).strftime("%Y%m%d")
    safe_tid = re.sub(r"[^A-Za-z0-9_-]", "_", tenant_id or "ten-default")[:32]
    media_id = f"med-{uuid.uuid4().hex[:10]}"
    safe_stem = re.sub(r"[^A-Za-z0-9\u4e00-\u9fa5._-]", "_", Path(orig_name).stem)[:48] or "file"
    stored_name = f"{media_id}_{safe_stem}{ext}"

    target_dir = MEDIA_ROOT / safe_tid / day_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / stored_name).write_bytes(raw_bytes)

    rel_url = f"assets/inquiry_media/{safe_tid}/{day_dir}/{stored_name}"
    # 原始 .eml 邮件默认对采购隐藏防泄露客户邮箱，图片/视频/图纸默认对采购可见
    default_proc_vis = False if ext == ".eml" else True
    return {
        "id": media_id,
        "kind": kind,
        "category": category,  # inquiry (业务需求资料) | factory_sample (采购工厂实拍)
        "filename": orig_name,
        "ext": ext,
        "mime": content_type or mimetypes.guess_type(orig_name)[0] or "application/octet-stream",
        "size_bytes": len(raw_bytes),
        "url": rel_url,
        "visible_to_procurement": default_proc_vis,
        "uploaded_by": uploaded_by,
        "uploaded_role": uploaded_role,
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
    }


def media_url_belongs_to_tenant(url: str, tenant_id: str) -> bool:
    """True when url points inside this tenant's own upload folder (assets/inquiry_media/<tid>/...)."""
    safe_tid = re.sub(r"[^A-Za-z0-9_-]", "_", tenant_id or "ten-default")[:32]
    rel = str(url or "").lstrip("/")
    if not rel.startswith(f"assets/inquiry_media/{safe_tid}/") or ".." in rel.split("/"):
        return False
    sub = rel[len("assets/inquiry_media/"):]
    full = (MEDIA_ROOT / sub).resolve()
    try:
        full.relative_to((MEDIA_ROOT / safe_tid).resolve())
    except ValueError:
        return False
    return True


def clean_media_items(items: Any, tenant_id: str, user: dict[str, Any] | None = None, limit: int = 30) -> list[dict[str, Any]]:
    """Whitelist + bound client-echoed media metadata; drop entries not under this tenant's folder."""
    out: list[dict[str, Any]] = []
    for m in (items if isinstance(items, list) else [])[:limit]:
        if not isinstance(m, dict) or not media_url_belongs_to_tenant(str(m.get("url") or ""), tenant_id):
            continue
        fname = str(m.get("filename") or "file")[:120]
        kind = str(m.get("kind") or classify_media_kind(fname))
        try:
            size = max(0, int(m.get("size_bytes") or 0))
        except (TypeError, ValueError):
            size = 0
        out.append({
            "id": str(m.get("id") or f"med-{uuid.uuid4().hex[:10]}")[:40],
            "kind": kind if kind in ("image", "video", "doc") else "doc",
            "category": str(m.get("category") or "inquiry")[:32],
            "filename": fname,
            "ext": str(m.get("ext") or Path(fname).suffix.lower())[:12],
            "mime": str(m.get("mime") or "application/octet-stream")[:100],
            "size_bytes": size,
            "url": str(m["url"]).lstrip("/")[:300],
            "visible_to_procurement": bool(m.get("visible_to_procurement", True)),
            "uploaded_by": str((user or {}).get("name") or m.get("uploaded_by") or "")[:60],
            "uploaded_role": str((user or {}).get("role") or m.get("uploaded_role") or "sales")[:32],
            "ts": str(m.get("ts") or datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"))[:20],
        })
    return out


def _resolve_media_disk_path(url: str) -> Path | None:
    rel = str(url or "").lstrip("/")
    prefix = "assets/inquiry_media/"
    if not rel.startswith(prefix):
        return None
    full = (MEDIA_ROOT / rel[len(prefix):]).resolve()
    try:
        full.relative_to(MEDIA_ROOT.resolve())
    except ValueError:
        return None
    return full if full.is_file() else None


def _ocr_image_bytes(img_bytes: bytes) -> tuple[str, str]:
    # Read only the image header to refuse decompression bombs before any full decode.
    try:
        from PIL import Image
        with Image.open(io.BytesIO(img_bytes)) as im:
            w, h = im.size
    except Exception:
        return "", "image_unreadable"
    if w * h > MAX_OCR_PIXELS:
        return "", f"image_too_large: {w}x{h} > {MAX_OCR_PIXELS // 1_000_000}MP"
    ocr = _get_ocr()
    if ocr is None:
        return "", f"ocr_unavailable: {_OCR_INIT_ERR or 'rapidocr not installed'}"
    try:
        res, _ = ocr(img_bytes)
        if not res:
            return "", "empty"
        lines = [str(item[1]).strip() for item in res if len(item) >= 2 and str(item[1]).strip()]
        return "\n".join(lines), "ok" if lines else "empty"
    except Exception as exc:
        return "", f"ocr_error: {str(exc)[:120]}"


def _extract_docx_text(path: Path) -> str:
    parts: list[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        if "word/document.xml" not in zf.namelist():
            return ""
        if zf.getinfo("word/document.xml").file_size > MAX_ZIP_MEMBER_BYTES:
            raise ValueError("document.xml too large")
        root = ET.fromstring(zf.read("word/document.xml"))
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    for p in root.findall(".//w:p", ns):
        txt = "".join(t.text or "" for t in p.findall(".//w:t", ns)).strip()
        if txt:
            parts.append(txt)
    return "\n".join(parts)


def _extract_xlsx_text(path: Path) -> str:
    with zipfile.ZipFile(path, "r") as zf:
        if sum(i.file_size for i in zf.infolist()) > 5 * MAX_ZIP_MEMBER_BYTES:
            raise ValueError("xlsx uncompressed size too large")
    wb = load_workbook(path, data_only=True, read_only=True)
    lines: list[str] = []
    try:
        for ws in wb.worksheets[:3]:
            lines.append(f"[Sheet: {ws.title}]")
            for idx, row in enumerate(ws.iter_rows(values_only=True)):
                if idx >= 60:
                    break
                vals = [str(v).strip() for v in row if v is not None and str(v).strip()]
                if vals:
                    lines.append(" | ".join(vals))
    finally:
        wb.close()
    return "\n".join(lines)


def _extract_eml_text(path: Path) -> tuple[str, list[str]]:
    msg = email.message_from_bytes(path.read_bytes(), policy=policy.default)
    headers = []
    if msg.get("From"):
        headers.append(f"From: {msg.get('From')}")
    if msg.get("Subject"):
        headers.append(f"Subject: {msg.get('Subject')}")
    body_parts: list[str] = []
    decode_errors: list[str] = []
    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            if ctype == "text/plain" and not part.get_filename():
                try:
                    body_parts.append(str(part.get_content()))
                except Exception as exc:
                    decode_errors.append(f"text/plain:{type(exc).__name__}")
            elif ctype == "text/html" and not body_parts and not part.get_filename():
                try:
                    raw_html = str(part.get_content())
                    body_parts.append(html.unescape(re.sub(r"<[^>]+>", " ", raw_html)))
                except Exception as exc:
                    decode_errors.append(f"text/html:{type(exc).__name__}")
    else:
        try:
            body_parts.append(str(msg.get_content()))
        except Exception as exc:
            decode_errors.append(f"body:{type(exc).__name__}")
    return "\n".join(headers + body_parts).strip(), decode_errors


def extract_text_from_media_item(item: dict[str, Any]) -> dict[str, Any]:
    """从单个已上传附件提取可解析文本，返回显式提取轨迹（绝不静默丢弃）。"""
    fname = str(item.get("filename") or "file")
    kind = str(item.get("kind") or classify_media_kind(fname))
    if kind == "video":
        return {"filename": fname, "kind": "video", "method": "video_attached", "status": "attached", "chars": 0, "text": ""}

    path = _resolve_media_disk_path(str(item.get("url") or ""))
    if not path:
        return {"filename": fname, "kind": kind, "method": "missing", "status": "not_found", "chars": 0, "text": ""}

    ext = path.suffix.lower()
    if kind == "image":
        txt, st = _ocr_image_bytes(path.read_bytes())
        return {"filename": fname, "kind": "image", "method": "rapidocr", "status": st, "chars": len(txt), "text": txt}

    if ext == ".pdf":
        doc = fitz.open(str(path))
        try:
            text_chunks = [(doc[i].get_text("text") or "").strip() for i in range(min(8, len(doc)))]
            joined = "\n".join(c for c in text_chunks if c)
            if len(joined) >= 30:
                return {"filename": fname, "kind": "doc", "method": "pymupdf", "status": "ok", "chars": len(joined), "text": joined}
            # 扫描件 PDF：渲染前 3 页走离线 OCR（按页面尺寸降低 DPI，单页像素不超过 MAX_OCR_PIXELS）
            ocr_chunks = []
            last_st = "empty"
            for i in range(min(3, len(doc))):
                rect = doc[i].rect
                area_pt = max(1.0, float(rect.width) * float(rect.height))
                dpi = min(150, int(((MAX_OCR_PIXELS / area_pt) ** 0.5) * 72))
                if dpi < 20:
                    last_st = "page_too_large"
                    continue
                pix = doc[i].get_pixmap(dpi=dpi)
                t, last_st = _ocr_image_bytes(pix.tobytes("png"))
                if t:
                    ocr_chunks.append(t)
            ocr_joined = "\n".join(ocr_chunks)
            return {"filename": fname, "kind": "doc", "method": "pdf_ocr", "status": "ok" if ocr_joined else last_st, "chars": len(ocr_joined), "text": ocr_joined}
        finally:
            doc.close()

    if ext == ".docx":
        try:
            txt = _extract_docx_text(path)
            return {"filename": fname, "kind": "doc", "method": "docx_xml", "status": "ok" if txt else "empty", "chars": len(txt), "text": txt}
        except Exception as exc:
            return {"filename": fname, "kind": "doc", "method": "docx_xml", "status": f"error: {str(exc)[:80]}", "chars": 0, "text": ""}

    if ext == ".xlsx":
        try:
            txt = _extract_xlsx_text(path)
            return {"filename": fname, "kind": "doc", "method": "openpyxl", "status": "ok" if txt else "empty", "chars": len(txt), "text": txt}
        except Exception as exc:
            return {"filename": fname, "kind": "doc", "method": "openpyxl", "status": f"error: {str(exc)[:80]}", "chars": 0, "text": ""}

    if ext == ".eml":
        try:
            txt, errs = _extract_eml_text(path)
            if errs and not txt:
                st = f"decode_error: {errs[0]}"
            elif errs:
                st = f"partial_decode_error ({len(errs)}: {errs[0]})"
            else:
                st = "ok" if txt else "empty"
            return {"filename": fname, "kind": "doc", "method": "eml", "status": st, "chars": len(txt), "text": txt}
        except Exception as exc:
            return {"filename": fname, "kind": "doc", "method": "eml", "status": f"error: {str(exc)[:80]}", "chars": 0, "text": ""}

    if ext in (".csv", ".txt", ".md"):
        raw = path.read_bytes()
        for enc in ("utf-8-sig", "utf-8", "gb18030"):
            try:
                txt = raw.decode(enc)
                return {"filename": fname, "kind": "doc", "method": "text", "status": "ok" if txt.strip() else "empty", "chars": len(txt), "text": txt[:8000]}
            except UnicodeDecodeError:
                continue
        txt = raw.decode("utf-8", errors="ignore")
        return {"filename": fname, "kind": "doc", "method": "text", "status": "ok" if txt.strip() else "empty", "chars": len(txt), "text": txt[:8000]}

    return {"filename": fname, "kind": "doc", "method": "binary_attached", "status": "attached", "chars": 0, "text": ""}


def extract_combined_inquiry_text(raw_text: str, media_items: list[dict[str, Any]], tenant_id: str | None = None) -> tuple[str, list[dict[str, Any]]]:
    """合并用户粘贴文字与所有附件的 OCR/文档提取内容，输出给 AI 拆单并保留完整追踪记录。

    When tenant_id is given, attachments outside that tenant's upload folder are refused (traced as
    method=forbidden) so one tenant cannot OCR another tenant's files by URL."""
    chunks: list[str] = []
    if str(raw_text or "").strip():
        chunks.append(str(raw_text).strip())
    traces: list[dict[str, Any]] = []
    for item in (media_items or [])[:12]:
        if not isinstance(item, dict):
            continue
        if tenant_id is not None and str(item.get("kind") or "") != "video" and not media_url_belongs_to_tenant(str(item.get("url") or ""), tenant_id):
            traces.append({"filename": str(item.get("filename") or "file")[:120], "kind": str(item.get("kind") or "doc"), "method": "forbidden", "status": "not_own_tenant", "chars": 0})
            continue
        tr = extract_text_from_media_item(item)
        traces.append({k: tr[k] for k in ("filename", "kind", "method", "status", "chars")})
        if tr["text"]:
            chunks.append(f"\n--- Extracted from {tr['filename']} ({tr['method']}) ---\n{tr['text'][:4000]}")
    return "\n\n".join(chunks).strip(), traces
