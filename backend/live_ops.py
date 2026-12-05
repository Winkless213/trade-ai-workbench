# -*- coding: utf-8 -*-
"""实时交互增强：上传真实 PDF 在线去品牌/抽 BOM 与自定义 BOM 实时排柜。"""
from __future__ import annotations

import base64
import copy
import gc
import tempfile
from pathlib import Path
from typing import Any

import pymupdf as fitz
from fastapi import HTTPException

from backend.engine_bridge import load_container_engines, load_doc_studio_engines
from backend.schema import ExtractedBomItem, PackIssue
from backend.stages.stage3_4 import run_stage4_container_pack

MAX_PDF_BYTES = 15 * 1024 * 1024
MAX_PREVIEW_PAGES = 6
MAX_PDF_PAGES = 30
MAX_PDF_PAGE_PT = 3000.0  # ~105 cm; larger pages would explode pixmap memory when rendered

# Packing simulation bounds (the 3D packer is O(n^2)-ish in cartons; the box is 1.7 GB RAM).
MAX_PACK_TOTAL_CARTONS = 5000
MAX_PACK_BOM_LINES = 200
MIN_CARTON_DIM_CM = 5.0
MAX_CARTON_DIM_CM = 500.0
MAX_CARTON_KG = 5000.0


def validate_pack_bom(items: list[Any]) -> str | None:
    """Return an error message when a BOM would make the packer unsafe or meaningless, else None.

    Accepts ExtractedBomItem models or plain dicts. Lines with cartons <= 0 are ignored (not packed)."""
    rows = [b.model_dump() if hasattr(b, "model_dump") else dict(b) for b in (items or [])]
    if len(rows) > MAX_PACK_BOM_LINES:
        return f"商品行数超过上限（{len(rows)} > {MAX_PACK_BOM_LINES}）"
    total = 0
    for r in rows:
        try:
            cartons = int(r.get("cartons") or 0)
        except (TypeError, ValueError):
            return f"{r.get('model', '?')} 箱数无效"
        if cartons <= 0 or r.get("not_procured"):
            continue
        total += cartons
        for key in ("carton_l_cm", "carton_w_cm", "carton_h_cm"):
            try:
                v = float(r.get(key) or 0)
            except (TypeError, ValueError):
                return f"{r.get('model', '?')} 外箱尺寸无效"
            if not (MIN_CARTON_DIM_CM <= v <= MAX_CARTON_DIM_CM):
                return f"{r.get('model', '?')} 外箱尺寸需在 {MIN_CARTON_DIM_CM:g}–{MAX_CARTON_DIM_CM:g} cm 之间"
        try:
            kg = float(r.get("carton_kg") or 0)
        except (TypeError, ValueError):
            return f"{r.get('model', '?')} 单箱重量无效"
        if not (0 < kg <= MAX_CARTON_KG):
            return f"{r.get('model', '?')} 单箱重量需大于 0 且不超过 {MAX_CARTON_KG:g} kg"
    if total > MAX_PACK_TOTAL_CARTONS:
        return f"待装柜总箱数超过上限（{total} > {MAX_PACK_TOTAL_CARTONS}）"
    return None


def _check_pdf_geometry(pdf_path: Path) -> None:
    """Reject PDFs whose page count or page size would make rendering a memory DoS."""
    try:
        doc = fitz.open(str(pdf_path))
    except Exception as exc:
        raise HTTPException(status_code=400, detail="PDF 无法解析") from exc
    try:
        if doc.page_count > MAX_PDF_PAGES:
            raise HTTPException(status_code=400, detail=f"PDF 页数超过 {MAX_PDF_PAGES} 页上限")
        for page in doc:
            r = page.rect
            if r.width > MAX_PDF_PAGE_PT or r.height > MAX_PDF_PAGE_PT or r.width <= 0 or r.height <= 0:
                raise HTTPException(status_code=400, detail=f"PDF 第 {page.number + 1} 页尺寸异常（单边需 ≤ {MAX_PDF_PAGE_PT:g}pt）")
    finally:
        doc.close()


def _render_b64_previews(pdf_path: Path, max_pages: int = MAX_PREVIEW_PAGES) -> tuple[int, list[str]]:
    doc = fitz.open(str(pdf_path))
    try:
        total = doc.page_count
        imgs: list[str] = []
        for i in range(min(total, max_pages)):
            png = doc[i].get_pixmap(matrix=fitz.Matrix(1.15, 1.15)).tobytes("png")
            imgs.append("data:image/png;base64," + base64.b64encode(png).decode("ascii"))
        return total, imgs
    finally:
        doc.close()


def process_uploaded_pdf(
    filename: str,
    pdf_base64: str,
    brand_tokens: list[str],
    auto_drop: bool = True,
) -> dict[str, Any]:
    raw_b64 = pdf_base64.split(",", 1)[-1].strip()
    if len(raw_b64) > (MAX_PDF_BYTES * 4) // 3 + 16:
        raise HTTPException(status_code=413, detail="PDF 超过 15MB 限制")
    try:
        pdf_bytes = base64.b64decode(raw_b64, validate=False)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="PDF 文件读取失败，请重新选择文件上传") from exc

    if len(pdf_bytes) < 16 or not pdf_bytes.lstrip().startswith(b"%PDF"):
        raise HTTPException(status_code=400, detail="上传文件不是合法的 PDF 文档")
    if len(pdf_bytes) > MAX_PDF_BYTES:
        raise HTTPException(status_code=400, detail="PDF 超过 15MB 限制")

    clean_tokens = [t.strip() for t in brand_tokens if t and t.strip()]
    debrand_mod, structify_mod, provenance = load_doc_studio_engines()

    with tempfile.TemporaryDirectory(prefix="wb_debrand_", ignore_cleanup_errors=True) as tmpdir:
        tmp = Path(tmpdir)
        safe_name = Path(filename or "uploaded.pdf").name
        if not safe_name.lower().endswith(".pdf"):
            safe_name += ".pdf"
        in_pdf = tmp / safe_name
        out_pdf = tmp / f"clean_{safe_name}"
        in_pdf.write_bytes(pdf_bytes)
        _check_pdf_geometry(in_pdf)

        orig_pages, before_imgs = _render_b64_previews(in_pdf)
        report = debrand_mod.debrand(
            str(in_pdf),
            str(out_pdf),
            clean_tokens,
            remove_contact=True,
            auto_drop=auto_drop,
        )
        out_pages, after_imgs = _render_b64_previews(out_pdf)
        clean_pdf_b64 = base64.b64encode(out_pdf.read_bytes()).decode("ascii")

        q_doc = fitz.open(str(in_pdf))
        try:
            offer = structify_mod.quote_to_offer(q_doc)
        except Exception:
            offer = {"bom": []}
        finally:
            q_doc.close()
        # 上游 debrand() 内部未显式 close 局部变量 doc/chk，Windows 下需触发 GC 释放文件句柄后再清理临时目录
        gc.collect()

    bom_rows = offer.get("bom") or []
    residual_count = len(report["residual"])
    return {
        "source_pdf_name": safe_name,
        "brand_tokens": clean_tokens,
        "original_pages": orig_pages,
        "output_pages": out_pages,
        "dropped_pages": list(report["dropped_pages"]),
        "logo_xrefs_deleted": len(report["logo_xrefs"]),
        "company_text_removed": len(report["removed_text"]),
        "sentence_replaced": len(report["replaced_text"]),
        "contact_lines_removed": len(report["contact_removed"]),
        "residual_brand_count": residual_count,
        "residual_details": report["residual"],
        "gate_passed": residual_count == 0,
        "page_plan": report["page_plan"],
        "before_preview_images": before_imgs,
        "after_preview_images": after_imgs,
        "preview_truncated_pages": max(0, orig_pages - MAX_PREVIEW_PAGES),
        "clean_pdf_base64": clean_pdf_b64,
        "bom_status": "extracted" if bom_rows else "no_quote_table",
        "extracted_quote_bom": bom_rows,
        "engine_provenance": provenance,
    }


def simulate_custom_pack(
    bom_items: list[ExtractedBomItem],
    container_type: str,
    pack_mode: str,
    door_reserve_cm: float = 15.0,
    inject_fault: bool = False,
) -> dict[str, Any]:
    if not bom_items or sum(max(0, b.cartons) for b in bom_items) == 0:
        raise HTTPException(status_code=400, detail="待装柜箱数不能全部为 0")

    active_bom = [b for b in bom_items if b.cartons > 0]
    result = run_stage4_container_pack(
        active_bom,
        {
            "container_type": container_type,
            "pack_mode": pack_mode,
            "door_reserve_cm": door_reserve_cm,
            "max_segment_weight_kg": 4500.0,
        },
    )
    if inject_fault and result.placed_items:
        packer_mod, validator_mod, _ = load_container_engines()
        c_spec = packer_mod.CONTAINERS[container_type]
        skus = [
            packer_mod.SKU(
                model=b.model,
                name=b.demand,
                length=b.carton_l_cm,
                width=b.carton_w_cm,
                height=b.carton_h_cm,
                weight=b.carton_kg,
                qty=b.cartons,
                upright_only=True,
                allow_stack=b.allow_stack,
                flat_stack=b.flat_stack,
                supplier=b.supplier_group,
                arrival_order=b.arrival_order,
                max_top_load_kg=b.max_top_load_kg,
            )
            for b in active_bom
        ]
        bad_placed = [packer_mod.PlacedItem(**item.model_dump()) for item in result.placed_items]
        bad_placed[0].z = float(c_spec["H"]) - bad_placed[0].height + 25.0
        bad_issues = validator_mod.validate_plan(
            bad_placed, skus, c_spec, door_reserve_cm=door_reserve_cm, max_segment_weight_kg=4500.0
        )
        dict_issues = validator_mod.issues_to_dicts(bad_issues)
        result = copy.deepcopy(result)
        result.placed_items[0].z = bad_placed[0].z
        result.issues = [PackIssue(**d) for d in dict_issues]
        result.gate_passed = not any(i["severity"] == "error" for i in dict_issues)
    return result.model_dump()
