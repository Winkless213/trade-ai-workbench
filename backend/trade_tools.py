# -*- coding: utf-8 -*-
"""TradeFlow 6.0 外贸智能工具引擎：询盘解析、Excel(.xlsx/.csv)批量导入导出、单证交叉一致性核验、银行水单CSV解析。"""
from __future__ import annotations

import base64
import csv
import io
import math
import re
import uuid
import zipfile
from datetime import datetime, timezone
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

PORT_COUNTRY_MAP: list[tuple[str, str, str, str]] = [
    ("gothenburg", "Sweden", "Gothenburg", "EUR"),
    ("göteborg", "Sweden", "Gothenburg", "EUR"),
    ("sweden", "Sweden", "Gothenburg", "EUR"),
    ("rotterdam", "Netherlands / EU", "Rotterdam", "EUR"),
    ("netherlands", "Netherlands / EU", "Rotterdam", "EUR"),
    ("hamburg", "Germany / EU", "Hamburg", "EUR"),
    ("germany", "Germany / EU", "Hamburg", "EUR"),
    ("valencia", "Spain / EU", "Valencia", "EUR"),
    ("barcelona", "Spain / EU", "Barcelona", "EUR"),
    ("spain", "Spain / EU", "Valencia", "EUR"),
    ("gdansk", "Poland / EU", "Gdansk", "EUR"),
    ("poland", "Poland / EU", "Gdansk", "EUR"),
    ("antwerp", "Belgium / EU", "Antwerp", "EUR"),
    ("belgium", "Belgium / EU", "Antwerp", "EUR"),
    ("marseille", "France / EU", "Marseille", "EUR"),
    ("le havre", "France / EU", "Le Havre", "EUR"),
    ("france", "France / EU", "Le Havre", "EUR"),
    ("genoa", "Italy / EU", "Genoa", "EUR"),
    ("italy", "Italy / EU", "Genoa", "EUR"),
    ("felixstowe", "United Kingdom", "Felixstowe", "USD"),
    ("london gateway", "United Kingdom", "London Gateway", "USD"),
    ("london", "United Kingdom", "London Gateway", "USD"),
    ("united kingdom", "United Kingdom", "Felixstowe", "USD"),
    ("los angeles", "United States", "Los Angeles", "USD"),
    ("long beach", "United States", "Long Beach", "USD"),
    ("new york", "United States", "New York", "USD"),
    ("savannah", "United States", "Savannah", "USD"),
    ("houston", "United States", "Houston", "USD"),
    ("seattle", "United States", "Seattle", "USD"),
    ("united states", "United States", "Los Angeles", "USD"),
    ("usa", "United States", "Los Angeles", "USD"),
    ("vancouver", "Canada", "Vancouver", "USD"),
    ("montreal", "Canada", "Montreal", "USD"),
    ("canada", "Canada", "Vancouver", "USD"),
    ("jebel ali", "UAE", "Jebel Ali", "USD"),
    ("dubai", "UAE", "Jebel Ali", "USD"),
    ("uae", "UAE", "Jebel Ali", "USD"),
    ("singapore", "Singapore", "Singapore", "USD"),
    ("yokohama", "Japan", "Yokohama", "USD"),
    ("tokyo", "Japan", "Tokyo", "USD"),
    ("osaka", "Japan", "Osaka", "USD"),
    ("japan", "Japan", "Tokyo", "USD"),
    ("busan", "South Korea", "Busan", "USD"),
    ("south korea", "South Korea", "Busan", "USD"),
    ("korea", "South Korea", "Busan", "USD"),
    ("sydney", "Australia", "Sydney", "USD"),
    ("melbourne", "Australia", "Melbourne", "USD"),
    ("australia", "Australia", "Sydney", "USD"),
    ("santos", "Brazil", "Santos", "USD"),
    ("brazil", "Brazil", "Santos", "USD"),
    ("manzanillo", "Mexico", "Manzanillo", "USD"),
    ("mexico", "Mexico", "Manzanillo", "USD"),
    ("nhava sheva", "India", "Nhava Sheva", "USD"),
    ("mumbai", "India", "Nhava Sheva", "USD"),
    ("jeddah", "Saudi Arabia", "Jeddah", "USD"),
    ("dammam", "Saudi Arabia", "Dammam", "USD"),
]

_ORIGIN_PORTS: frozenset[str] = frozenset({
    "ningbo", "shanghai", "shenzhen", "guangzhou", "qingdao", "xiamen",
    "tianjin", "yantian", "nansha", "shekou", "fuzhou", "china", "factory",
})
_PORT_STOPWORDS: frozenset[str] = _ORIGIN_PORTS | frozenset({
    "usd", "eur", "cny", "rmb", "fob", "cif", "cfr", "cnf", "exw", "ddp", "dap",
    "our", "your", "the", "my", "me", "us", "door", "warehouse", "address", "port",
    "pcs", "sets", "units", "boxes", "cartons", "china", "in", "by", "for", "to", "via",
})
_TRAILING_PORT_NOISE = re.compile(r"\s+(?:Port|In|By|Via|USD|EUR|CNY|RMB|FOB|CIF|CFR|DAP|DDP|For|To)$", re.I)
_LEAD_IN_PREFIX = re.compile(
    r"^(?:hi\b[^,:\n]{0,24}[,:\s]+|hello\b[^,:\n]{0,24}[,:\s]+|dear\b[^,:\n]{0,24}[,:\s]+)?"
    r"(?:please\s+|kindly\s+|could\s+you\s+|can\s+you\s+|we\s+(?:need|want|require|are\s+looking\s+for)\s+|i\s+need\s+)?"
    r"(?:quote|send\s+(?:us\s+)?(?:a\s+)?quote|offer|price|rfq|inquiry|need|want|order|buy|looking\s+for)\b",
    re.I,
)
_LEAD_IN_END = re.compile(r"\b(?:for|of|need|quote|order|want|require|buy|request|usd|eur|cny|rmb|fob|cif|cfr|ddp|dap|exw)$", re.I)
_QTY_UNIT_RE = re.compile(r"\b(\d{1,6})\s*(pcs|pc|sets?|units?|boxes?|ctns?|cartons?|kits?|台|套|件|只|箱)\b", re.I)


def _lookup_port_map(candidate: str) -> tuple[str, str, str] | None:
    low = str(candidate or "").strip().lower()
    if not low:
        return None
    for kw, country, port, cur in PORT_COUNTRY_MAP:
        if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", low):
            return country, port, cur
    return None


def _extract_destination_port(txt: str) -> tuple[str, str, str, bool]:
    """Extract (buyer_country, destination_port, currency_hint, matched) without falsely defaulting to Hamburg."""
    # 1. Explicit destination patterns (delivery to <Port>, ship to <Port>, CIF/DAP/DDP <Port>, to/for <Port> port)
    explicit_patterns = (
        r"\b(?:deliver(?:y|ed)?\s+to|ship(?:ping|ment)?\s+to|destination(?:\s+port)?\s*[:：]|discharge\s+port\s*[:：]|bound\s+for)\s+([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+)?)\b",
        r"\b(?:CIF|CFR|CNF|DAP|DDP)\s+([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+)?)\b",
        r"\b(?:to|for)\s+([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+)?)\s+port\b",
    )
    for pat in explicit_patterns:
        for m in re.finditer(pat, txt):
            cand = _TRAILING_PORT_NOISE.sub("", m.group(1).strip()).strip(" ,.;:")
            if not cand or cand.lower() in _PORT_STOPWORDS:
                continue
            hit = _lookup_port_map(cand)
            if hit:
                return hit[0], hit[1], hit[2], True
            # Unknown real destination port explicitly mentioned by buyer
            return "", cand, "USD", True

    # 2. Fallback: scan text against ~35 known world ports & countries (skipping origin port phrases like FOB Ningbo)
    cleaned_for_scan = re.sub(r"\b(?:FOB|EXW)\s+[A-Za-z]+", " ", txt, flags=re.I)
    hit = _lookup_port_map(cleaned_for_scan)
    if hit:
        return hit[0], hit[1], hit[2], True
    return "", "", "USD", False


def _clean_product_desc(raw: str) -> str:
    s = str(raw or "").strip()
    s = re.sub(r"^(?:of|for)\s+", "", s, flags=re.I)
    s = re.sub(r"[,;(\s]*\bHS(?:\s*code)?\s*[:：]?\s*\d{4}(?:\.\d{2}){0,2}\b.*$", "", s, flags=re.I)
    s = re.sub(r"[,;\s]*\b(?:deliver(?:y|ed)?\s+to|ship(?:ping|ment)?\s+to|destination(?:\s+port)?|bound\s+for)\b.*$", "", s, flags=re.I)
    s = re.sub(r"[,;\s]*\b(?:to|for)\s+[A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+)?\s+port\b.*$", "", s)
    s = re.sub(r"[,;\s]*\b(?:FOB|CIF|CFR|CNF|EXW|DDP|DAP)\b.*$", "", s, flags=re.I)
    s = re.sub(r"[,;\s]*\bin\s+(?:USD|EUR|CNY|RMB)\b.*$", "", s, flags=re.I)
    s = re.sub(r"\b\d{2,3}\s*[x×*]\s*\d{2,3}\s*[x×*]\s*\d{2,3}\s*(?:cm)?\b.*$", "", s, flags=re.I)
    s = re.sub(r"[,;]\s*(?:need|require|requiring|target\s+(?:price|under)|lead\s+time).*$", "", s, flags=re.I)
    return s.strip(" -–—:;,()[]{}.·")


def _is_prose_lead_in(before: str) -> bool:
    b = str(before or "").strip(" -–—:;,.")
    if not b:
        return True
    if _LEAD_IN_PREFIX.search(b) or _LEAD_IN_END.search(b):
        return True
    return False

HS_HINT_RULES: list[tuple[str, str]] = [
    (r"valve|球阀|蝶阀|阀门|actuator", "8481.80"),
    (r"pump|热泵|水泵|heat\s*pump", "8418.61"),
    (r"battery|power\s*station|lifepo4|储能|锂电", "8507.60"),
    (r"flask|tumbler|bottle|保温杯|水杯", "9617.00"),
    (r"solar|panel|光伏|太阳能", "8541.43"),
    (r"led|lamp|light|灯具", "9405.42"),
    (r"cable|wire|电缆|线束", "8544.49"),
    (r"bolt|screw|fastener|法兰|紧固件", "7318.15"),
    (r"inverter|逆变器", "8504.40"),
]


def _infer_hs(text: str) -> str:
    low = text.lower()
    m = re.search(r"\b(\d{4}\.\d{2}(?:\.\d{2})?)\b", text)
    if m:
        return m.group(1)
    for pat, hs in HS_HINT_RULES:
        if re.search(pat, low):
            return hs
    return "8481.80"


def parse_inquiry_text(raw_text: str) -> dict[str, Any]:
    """解析英文/中英混合询盘邮件或 WhatsApp 消息，返回可直接灌入建单表单的结构化草稿与识别追踪。"""
    txt = str(raw_text or "").strip()
    low = txt.lower()
    warnings: list[str] = []

    buyer_country, dest_port, currency, matched_port = _extract_destination_port(txt)
    if not matched_port:
        warnings.append("未识别到明确目的港，请在表单中手动补充目的国与目的港")

    if re.search(r"\beur\b|€|euro", low):
        currency = "EUR"
    elif re.search(r"\busd\b|\$|dollar", low):
        currency = "USD"

    incoterm = "FOB Ningbo"
    m_inc = re.search(r"\b(FOB|CIF|CFR|CNF|EXW|DDP|DAP)\s+([A-Z][A-Za-z]{2,18}(?:\s+[A-Z][A-Za-z]{2,14})?)?", txt, re.I)
    if m_inc:
        term = m_inc.group(1).upper()
        raw_place = _TRAILING_PORT_NOISE.sub("", (m_inc.group(2) or "").strip()).strip(" ,.;:")
        if raw_place.lower() in ("in", "for", "to", "usd", "eur", "cny", "rmb"):
            raw_place = ""
        place = raw_place or ("Ningbo" if term == "FOB" else dest_port)
        incoterm = f"{term} {place}".strip()

    customer_name = ""
    from_inline_pat = re.compile(
        r"^(?:From|Buyer|Company|Customer|Client)\s*[:：]\s*"
        r"([^\n\r<]{2,64}?)(?=\s+(?:Please|Kindly|We\s+(?:need|want|are)|Need|Can\s+you|Could\s+you|Hi\b|Hello\b|Dear\b|Quote\b|RFQ\b|Subject\s*:)|\s*<|\n|\r|$)",
        re.I,
    )
    m_from_inline = from_inline_pat.search(txt)
    if m_from_inline:
        customer_name = m_from_inline.group(1).strip().strip(",.")
    if not customer_name:
        for pat in [
            r"(?:From|Buyer|Company|Customer|Client)\s*[:：]\s*([^\n\r<]{2,64})",
            r"(?:Regards|Thanks|Sincerely)[,\s]*\n+\s*([A-Z][A-Za-z .\-()]{2,56})",
            r"(?:I am|This is|My name is)\s+([A-Z][A-Za-z .\-]{2,40})",
        ]:
            mc = re.search(pat, txt, re.I)
            if mc:
                customer_name = mc.group(1).strip().strip(",.")
                break
    if not customer_name:
        m_email = re.search(r"([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+)\.[A-Za-z]{2,}", txt)
        if m_email:
            customer_name = f"{m_email.group(1).replace('.', ' ').title()} ({m_email.group(2).split('.')[0].title()})"
        else:
            customer_name = "Overseas Buyer"
            warnings.append("未提取到发件人姓名，已填入默认客户名")

    # Prepare body lines: strip inline "From: Alice (Nordic Home AB) " prefix while preserving the rest of the line!
    raw_lines = [ln.strip() for ln in txt.splitlines() if ln.strip()]
    body_lines: list[str] = []
    for ln in raw_lines:
        m_inl = from_inline_pat.match(ln)
        if m_inl:
            rest = ln[m_inl.end():].strip()
            if rest and not rest.startswith("<"):
                body_lines.append(rest)
            continue
        if any(ln.lower().startswith(p) for p in ("to:", "subject:", "best regards", "regards,", "sincerely", "port:", "incoterm:")):
            continue
        if any(ln.lower().startswith(p) for p in ("hi ", "hello", "dear ", "thanks")) and not _QTY_UNIT_RE.search(ln):
            continue
        body_lines.append(ln)

    skus: list[dict[str, Any]] = []
    struct_prefix_pat = re.compile(r"^(?:[-*•]|\d+[.)、])\s*(?:([A-Z0-9][A-Z0-9\-/]{2,18})(?:\s*[:：|]\s*|\s+[-–]\s+))?")
    for ln in body_lines:
        qm = _QTY_UNIT_RE.search(ln)
        if not qm:
            continue
        qty = int(qm.group(1))
        if qty <= 0:
            continue
        before_raw = ln[: qm.start()].strip()
        after_raw = ln[qm.end() :].strip()

        model = ""
        m_pref = struct_prefix_pat.match(before_raw)
        if m_pref:
            model = (m_pref.group(1) or "").strip()
            before_core = before_raw[m_pref.end() :].strip(" -–—:;,")
        else:
            before_core = before_raw.strip(" -–—:;,")

        after_clean = _clean_product_desc(after_raw)
        before_clean = _clean_product_desc(before_core)

        desc = ""
        if _is_prose_lead_in(before_core) and len(after_clean) >= 3:
            desc = after_clean
            model = ""
        elif len(before_clean) >= 3 and not _is_prose_lead_in(before_core):
            desc = before_clean
        elif len(after_clean) >= 3:
            desc = after_clean
        elif len(before_clean) >= 2:
            desc = before_clean

        if not desc:
            continue

        if not model:
            # Explicit leading SKU token like "BV-DN65 SS316 Ball Valve" or standalone "BV-DN80"
            m_lead_sku = re.match(r"^([A-Z]{2,5}[-_][A-Z0-9][A-Z0-9\-/]{1,14})(?:\s+(.+))?$", desc)
            if m_lead_sku:
                model = m_lead_sku.group(1)
                if m_lead_sku.group(2) and len(m_lead_sku.group(2).strip()) >= 3:
                    desc = m_lead_sku.group(2).strip()
            else:
                mk = re.search(r"\b([A-Z]{2,5}[-_][A-Z0-9]{2,8})\b", desc)
                model = mk.group(1) if mk else f"SKU-{len(skus) + 1:02d}"

        dim_m = re.search(r"(\d{2,3})\s*[x×*]\s*(\d{2,3})\s*[x×*]\s*(\d{2,3})\s*(?:cm)?", ln, re.I)
        l_cm, w_cm, h_cm = (int(dim_m.group(1)), int(dim_m.group(2)), int(dim_m.group(3))) if dim_m else (56, 40, 38)
        price_m = re.search(r"(?:¥|cny|rmb)\s*(\d+(?:\.\d+)?)", ln, re.I)
        cny = float(price_m.group(1)) if price_m else 0.0
        skus.append({
            "model": model[:24],
            "name_en": desc[:80] or model,
            "demand": desc[:80] or model,
            "hs_code": _infer_hs(ln),
            "qty": qty,
            "unit_price_cny": cny,
            "carton_l_cm": l_cm,
            "carton_w_cm": w_cm,
            "carton_h_cm": h_cm,
            "carton_kg": 18,
            "pcs_per_carton": 2 if qty >= 100 else 1,
        })

    if not skus:
        m_qty = _QTY_UNIT_RE.search(txt)
        fallback_desc = ""
        if m_qty:
            fallback_desc = _clean_product_desc(txt[m_qty.end():])
        if not fallback_desc:
            fallback_desc = _clean_product_desc(body_lines[0] if body_lines else (raw_lines[0] if raw_lines else "")) or "Export Product"
        skus.append({
            "model": "INQ-01",
            "name_en": fallback_desc[:60],
            "demand": fallback_desc[:60],
            "hs_code": _infer_hs(txt),
            "qty": int(m_qty.group(1)) if m_qty else 100,
            "unit_price_cny": 0.0,
            "carton_l_cm": 56, "carton_w_cm": 40, "carton_h_cm": 38, "carton_kg": 18, "pcs_per_carton": 2,
        })
        warnings.append("正文未包含标准明细行，已生成 1 条默认草稿 SKU 供核对")

    subj_m = re.search(r"Subject\s*[:：]\s*([^\n\r]{3,80})", txt, re.I)
    title = subj_m.group(1).strip() if subj_m else (f"{dest_port} {skus[0]['name_en'][:28]} Export".strip() if dest_port else f"{skus[0]['name_en'][:36]} Export")
    return {
        "service_type": "freight" if ("freight only" in low or "纯海运" in txt) else "full_agent",
        "title": title,
        "customer_name": customer_name,
        "buyer_country": buyer_country,
        "destination_port": dest_port,
        "incoterm": incoterm,
        "currency": currency,
        "skus": skus,
        "parsed_sku_count": len(skus),
        "warnings": warnings,
    }


def _strip_b64(raw: str) -> bytes:
    s = raw.strip()
    if "," in s and s[:40].lower().startswith("data:"):
        s = s.split(",", 1)[1]
    return base64.b64decode(s)


def _match_col(headers: list[str], aliases: tuple[str, ...]) -> int:
    for idx, h in enumerate(headers):
        hl = h.lower().strip()
        if any(a in hl for a in aliases):
            return idx
    return -1


MAX_BOM_FILE_BYTES = 5 * 1024 * 1024
MAX_BOM_ROWS = 2000
MAX_XLSX_UNCOMPRESSED_BYTES = 60 * 1024 * 1024


def parse_bom_spreadsheet(filename: str, content_base64: str) -> dict[str, Any]:
    """支持真 .xlsx 与 .csv 批量导入商品 BOM（返回有效行数与跳过行数，避免静默丢行）。"""
    if len(content_base64 or "") > (MAX_BOM_FILE_BYTES * 4) // 3 + 64:
        raise ValueError("表格文件超过 5MB 上限")
    raw = _strip_b64(content_base64)
    if len(raw) > MAX_BOM_FILE_BYTES:
        raise ValueError("表格文件超过 5MB 上限")
    rows: list[list[str]] = []
    too_many = False
    if filename.lower().endswith(".xlsx"):
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            if sum(i.file_size for i in zf.infolist()) > MAX_XLSX_UNCOMPRESSED_BYTES:
                raise ValueError("表格文件异常或体积过大，请重新另存为标准 .xlsx 文件后再试")
        wb = load_workbook(io.BytesIO(raw), data_only=True, read_only=True)
        try:
            ws = wb.active
            for r in ws.iter_rows(values_only=True):
                vals = ["" if v is None else str(v).strip()[:200] for v in r[:30]]
                if any(vals):
                    rows.append(vals)
                    if len(rows) > MAX_BOM_ROWS + 1:
                        too_many = True
                        break
        finally:
            wb.close()
    else:
        text = raw.decode("utf-8-sig", errors="replace")
        for r in csv.reader(io.StringIO(text)):
            vals = [c.strip()[:200] for c in r[:30]]
            if any(vals):
                rows.append(vals)
                if len(rows) > MAX_BOM_ROWS + 1:
                    too_many = True
                    break
    if too_many:
        raise ValueError(f"商品行数超过 {MAX_BOM_ROWS} 行上限，请拆分后分批导入")

    if len(rows) < 2:
        return {"skus": [], "imported_count": 0, "skipped_rows": len(rows), "warning": "表格至少需要包含表头与 1 行商品数据"}

    hdr = rows[0]
    i_model = _match_col(hdr, ("model", "sku", "型号", "编码", "货号"))
    i_name = _match_col(hdr, ("name_en", "english", "description", "product", "品名", "名称", "商品"))
    i_hs = _match_col(hdr, ("hs", "海关", "税号"))
    i_qty = _match_col(hdr, ("qty", "quantity", "数量"))
    i_cny = _match_col(hdr, ("cny", "rmb", "price", "单价", "成本"))
    i_l = _match_col(hdr, ("carton_l", "length", "长"))
    i_w = _match_col(hdr, ("carton_w", "width", "宽"))
    i_h = _match_col(hdr, ("carton_h", "height", "高"))
    i_kg = _match_col(hdr, ("kg", "weight", "重"))
    i_ppc = _match_col(hdr, ("ppc", "pcs_per", "pcs/ctn", "只/箱", "装箱"))

    def _cell(row: list[str], idx: int, fallback: int) -> str:
        k = idx if idx >= 0 else fallback
        return row[k].strip() if 0 <= k < len(row) else ""

    def _num(val: str, default: float) -> float:
        m = re.search(r"-?\d+(?:\.\d+)?", val.replace(",", ""))
        return float(m.group(0)) if m else default

    skus: list[dict[str, Any]] = []
    skipped = 0
    for r in rows[1:]:
        model = _cell(r, i_model, 0)
        name_en = _cell(r, i_name, 1)
        if not model and not name_en:
            skipped += 1
            continue
        qty = max(1, int(round(_num(_cell(r, i_qty, 3), 0))))
        if qty <= 0:
            skipped += 1
            continue
        skus.append({
            "model": (model or f"SKU-{len(skus)+1:02d}")[:32],
            "name_en": (name_en or model)[:90],
            "demand": (name_en or model)[:90],
            "hs_code": _cell(r, i_hs, 2) or _infer_hs(name_en or model),
            "qty": qty,
            "unit_price_cny": max(1.0, _num(_cell(r, i_cny, 4), 120.0)),
            "carton_l_cm": max(10.0, _num(_cell(r, i_l, 5), 55.0)),
            "carton_w_cm": max(10.0, _num(_cell(r, i_w, 6), 40.0)),
            "carton_h_cm": max(10.0, _num(_cell(r, i_h, 7), 38.0)),
            "carton_kg": max(1.0, _num(_cell(r, i_kg, 8), 18.0)),
            "pcs_per_carton": max(1, int(round(_num(_cell(r, i_ppc, 9), 1)))),
        })
    return {"skus": skus, "imported_count": len(skus), "skipped_rows": skipped}


def verify_trade_documents(order: dict[str, Any], company_settings: dict[str, Any]) -> dict[str, Any]:
    """IncoDocs 风格出口单证交叉一致性核验（CI / Packing List / 3D 装柜 / 银行抬头）。"""
    bom = [b for b in (order.get("stage2_doc", {}).get("extracted_bom") or []) if not b.get("not_procured")]
    f = order.get("fulfillment") or {}
    p = order.get("stage4_pack") or {}
    cs = company_settings or {}
    checks: list[dict[str, str]] = []

    def add(code: str, status: str, lzh: str, len_: str, dzh: str, den: str) -> None:
        checks.append({"code": code, "status": status, "label_zh": lzh, "label_en": len_, "detail_zh": dzh, "detail_en": den})

    total_qty = sum(int(b.get("qty", 0)) for b in bom)
    total_ctns = sum(int(b.get("cartons", 0)) for b in bom)
    total_gross = round(sum(int(b.get("cartons", 0)) * float(b.get("carton_kg", 0)) for b in bom), 1)
    total_net = round(total_gross * 0.88, 1)
    total_cbm = round(sum(int(b.get("cartons", 0)) * float(b.get("carton_l_cm", 0)) * float(b.get("carton_w_cm", 0)) * float(b.get("carton_h_cm", 0)) / 1_000_000.0 for b in bom), 2)

    missing_hs = [b["model"] for b in bom if not str(b.get("hs_code") or "").strip()]
    if f.get("service_type") == "freight":
        add("hs_codes", "ok", "HS 编码完整度", "HS Codes", "纯海运单免校验商品 HS", "N/A for freight-only")
    elif not missing_hs and bom:
        add("hs_codes", "ok", "HS 编码完整度", "HS Codes", f"全部 {len(bom)} 项商品已填写报关 HS 编码", f"All {len(bom)} active SKUs have HS codes")
    else:
        add("hs_codes", "fail", "HS 编码完整度", "HS Codes", f"缺少 HS 编码：{', '.join(missing_hs) or '空清单'}", f"Missing HS codes: {', '.join(missing_hs) or 'Empty BOM'}")

    non_en = [b["model"] for b in bom if not str(b.get("name_en") or "").strip() or re.search(r"[\u4e00-\u9fff]", str(b.get("name_en") or ""))]
    if not non_en:
        add("en_names", "ok", "纯英文报关品名", "English Descriptions", "所有商品均具备纯英文品名", "All SKU names are clean English")
    else:
        add("en_names", "warn", "纯英文报关品名", "English Descriptions", f"含中文或空英文名：{', '.join(non_en)}", f"Non-English/empty descriptions: {', '.join(non_en)}")

    placed = int(p.get("total_cartons_placed") or 0)
    req_ctns = int(p.get("total_cartons_requested") or 0)
    if total_ctns == placed and placed == req_ctns and total_ctns > 0:
        add("carton_match", "ok", "箱单与排柜箱数一致", "PL vs 3D Carton Match", f"商品明细与装柜方案均为 {total_ctns} 箱", f"Packing list & load plan match at {total_ctns} cartons")
    else:
        add("carton_match", "fail" if placed < total_ctns else "warn", "箱单与排柜箱数一致", "PL vs 3D Carton Match", f"箱单 {total_ctns} 箱 vs 已装柜 {placed} 箱（需重算排柜）", f"PL {total_ctns} ctns vs 3D loaded {placed} ctns")

    pack_wt = round(float(p.get("total_weight_kg") or 0.0), 1)
    if abs(total_gross - pack_wt) <= max(5.0, total_gross * 0.02):
        add("weight_match", "ok", "毛重与柜载交叉一致", "Gross Weight Match", f"箱单毛重 {total_gross} kg 与排柜一致", f"PL gross {total_gross} kg matches 3D pack")
    else:
        add("weight_match", "warn", "毛重与柜载交叉一致", "Gross Weight Match", f"箱单毛重 {total_gross} kg vs 排柜 {pack_wt} kg", f"PL {total_gross} kg vs Pack {pack_wt} kg")

    tot_amt = round(float(order.get("order_value_usd") or 0.0), 2)
    split_amt = round(float(f.get("deposit_usd") or 0.0) + float(f.get("balance_usd") or 0.0), 2)
    if abs(tot_amt - split_amt) <= 1.0:
        add("amount_match", "ok", "发票与收款拆分一致", "CI vs Payment Split", f"总金额 {f.get('currency','USD')} {tot_amt:,.2f} = 定金+尾款", f"Invoice {f.get('currency','USD')} {tot_amt:,.2f} matches 30%+70%")
    else:
        add("amount_match", "warn", "发票与收款拆分一致", "CI vs Payment Split", f"总金额 {tot_amt:,.2f} 与定金+尾款 {split_amt:,.2f} 有差额", f"Invoice {tot_amt:,.2f} differs from split {split_amt:,.2f}")

    bank_ok = all(str(cs.get(k) or "").strip() for k in ("company_name_en", "bank_name", "swift_code", "usd_account"))
    if bank_ok:
        add("exporter_bank", "ok", "出口抬头与收款银行", "Exporter & Bank Details", f"{cs.get('company_name_en')} · SWIFT {cs.get('swift_code')}", f"{cs.get('company_name_en')} · SWIFT {cs.get('swift_code')}")
    else:
        add("exporter_bank", "fail", "出口抬头与收款银行", "Exporter & Bank Details", "企业设置中缺少英文抬头或银行 SWIFT 信息", "Missing exporter name or SWIFT in Settings")

    marks_ok = bool(str(cs.get("shipping_marks") or "").strip()) and bool(cs.get("seal_enabled", True))
    add("marks_seal", "ok" if marks_ok else "warn", "箱唛与电子公章", "Shipping Marks & Seal", "箱唛模板与电子签章已就绪" if marks_ok else "建议在企业设置补全箱唛或启用电子公章", "Marks & e-seal configured" if marks_ok else "Configure marks/seal in Settings")

    fail_cnt = sum(1 for c in checks if c["status"] == "fail")
    warn_cnt = sum(1 for c in checks if c["status"] == "warn")
    score = max(0, 100 - fail_cnt * 20 - warn_cnt * 8)
    return {
        "passed": fail_cnt == 0,
        "score": score,
        "fail_count": fail_cnt,
        "warn_count": warn_cnt,
        "checks": checks,
        "summary": {
            "sku_count": len(bom), "total_qty": total_qty, "total_cartons": total_ctns,
            "total_cbm": total_cbm, "total_net_kg": total_net, "total_gross_kg": total_gross,
        },
    }


def export_order_xlsx(order: dict[str, Any], company_settings: dict[str, Any]) -> bytes:
    """导出标准双页签外贸 Excel（Sheet 1: Quotation/CI 带公式金额汇总；Sheet 2: Packing List 带公式 CBM 与毛净重汇总）。"""
    wb = Workbook()
    cs = company_settings or {}
    f = order.get("fulfillment") or {}
    wf = order.get("workflow") or {}
    bom = [b for b in (order.get("stage2_doc", {}).get("extracted_bom") or []) if not b.get("not_procured")]
    currency = f.get("currency", "USD")
    goods_cny = sum(float(b.get("qty", 0)) * float(b.get("unit_price_cny", 0)) for b in bom) or 1.0
    total_val = float(order.get("order_value_usd") or 0.0)

    hdr_fill = PatternFill("solid", fgColor="0F172A")
    sub_fill = PatternFill("solid", fgColor="EFF6FF")
    hdr_font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
    title_font = Font(name="Calibri", size=14, bold=True, color="0F172A")
    bold_font = Font(name="Calibri", size=10, bold=True)
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    # Sheet 1: Commercial Quotation / Invoice
    ws1 = wb.active
    ws1.title = "Commercial_Quote_CI"
    ws1["A1"] = cs.get("company_name_en", "TradeFlow International Supply Chain Co., Ltd.")
    ws1["A1"].font = title_font
    ws1["A2"] = f"Address: {cs.get('address_en', '')}  |  Tax ID: {cs.get('tax_id', '')}"
    ws1["A4"] = f"Order Ref: {order['case_id'].upper()}"
    ws1["D4"] = f"Buyer: {order.get('stage3_qc', {}).get('customer_name', '')}"
    ws1["A5"] = f"Incoterm: {f.get('incoterm', 'FOB')}  |  Port: {order.get('stage1_sourcing', {}).get('destination_port', '')}"
    ws1["D5"] = f"Currency: {currency}  |  Date: {datetime.now(timezone.utc).strftime('%Y-%m-%d')}"

    cols1 = ["No.", "Model / SKU", "Description (English)", "HS Code", "Qty", "Unit", f"Unit Price ({currency})", f"Amount ({currency})"]
    for idx, name in enumerate(cols1, start=1):
        c = ws1.cell(row=7, column=idx, value=name)
        c.fill, c.font, c.border, c.alignment = hdr_fill, hdr_font, border, Alignment(horizontal="center")

    r_idx = 8
    for i, b in enumerate(bom, start=1):
        line_cny = float(b["qty"]) * float(b["unit_price_cny"])
        unit_fx = round((total_val * (line_cny / goods_cny)) / max(1, int(b["qty"])), 2)
        vals = [i, b["model"], b.get("name_en") or b.get("demand"), b.get("hs_code", ""), int(b["qty"]), b.get("unit_en", "PCS"), unit_fx, f"=E{r_idx}*G{r_idx}"]
        for ci, v in enumerate(vals, start=1):
            cell = ws1.cell(row=r_idx, column=ci, value=v)
            cell.border = border
            if ci in (7, 8):
                cell.number_format = "#,##0.00"
        r_idx += 1

    ws1.cell(row=r_idx, column=1, value="TOTAL").font = bold_font
    ws1.cell(row=r_idx, column=5, value=f"=SUM(E8:E{r_idx-1})").font = bold_font
    tot_cell = ws1.cell(row=r_idx, column=8, value=f"=SUM(H8:H{r_idx-1})")
    tot_cell.font, tot_cell.number_format = bold_font, "#,##0.00"
    for ci in range(1, 9):
        ws1.cell(row=r_idx, column=ci).fill = sub_fill
        ws1.cell(row=r_idx, column=ci).border = border

    ws1.cell(row=r_idx + 2, column=1, value=f"Beneficiary Bank: {cs.get('bank_name', '')}  |  SWIFT: {cs.get('swift_code', '')}").font = bold_font
    ws1.cell(row=r_idx + 3, column=1, value=f"Account ({currency}): {cs.get('eur_account') if currency == 'EUR' else cs.get('usd_account')}")
    ws1.cell(row=r_idx + 4, column=1, value=f"Shipping Marks: {(cs.get('shipping_marks') or 'N/M').replace(chr(10), ' / ')}")
    for col, w in zip("ABCDEFGH", (6, 18, 36, 13, 10, 8, 16, 18)):
        ws1.column_dimensions[col].width = w

    # Sheet 2: Packing List
    ws2 = wb.create_sheet("Packing_List")
    ws2["A1"] = f"EXPORT PACKING LIST — {order['case_id'].upper()}"
    ws2["A1"].font = title_font
    ws2["A2"] = f"Exporter: {cs.get('company_name_en', '')}  |  Destination: {order.get('stage1_sourcing', {}).get('destination_port', '')}"
    cols2 = ["No.", "SKU", "Description", "HS Code", "Qty", "Cartons", "L (cm)", "W (cm)", "H (cm)", "CBM (m3)", "Net Wt (kg)", "Gross Wt (kg)"]
    for idx, name in enumerate(cols2, start=1):
        c = ws2.cell(row=4, column=idx, value=name)
        c.fill, c.font, c.border, c.alignment = hdr_fill, hdr_font, border, Alignment(horizontal="center")

    r2 = 5
    for i, b in enumerate(bom, start=1):
        ctns = int(b.get("cartons") or 1)
        gkg = round(ctns * float(b.get("carton_kg") or 15.0), 1)
        nkg = round(gkg * 0.88, 1)
        vals = [i, b["model"], b.get("name_en") or b.get("demand"), b.get("hs_code", ""), int(b["qty"]), ctns, float(b["carton_l_cm"]), float(b["carton_w_cm"]), float(b["carton_h_cm"]), f"=ROUND(F{r2}*G{r2}*H{r2}*I{r2}/1000000,3)", nkg, gkg]
        for ci, v in enumerate(vals, start=1):
            cell = ws2.cell(row=r2, column=ci, value=v)
            cell.border = border
        r2 += 1

    ws2.cell(row=r2, column=1, value="TOTAL").font = bold_font
    for ci, col_let in ((5, "E"), (6, "F"), (10, "J"), (11, "K"), (12, "L")):
        c = ws2.cell(row=r2, column=ci, value=f"=SUM({col_let}5:{col_let}{r2-1})")
        c.font = bold_font
    for ci in range(1, 13):
        ws2.cell(row=r2, column=ci).fill = sub_fill
        ws2.cell(row=r2, column=ci).border = border
    ws2.cell(row=r2 + 2, column=1, value=f"Shipping Marks: {(cs.get('shipping_marks') or 'N/M').replace(chr(10), ' / ')}").font = bold_font
    for col, w in zip("ABCDEFGHIJKL", (6, 16, 32, 12, 9, 10, 9, 9, 9, 12, 13, 13)):
        ws2.column_dimensions[col].width = w

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def parse_bank_slips_csv(csv_text: str) -> tuple[list[dict[str, Any]], int]:
    """批量解析银行对账单 CSV，返回有效水单列表和显式跳过行数。"""
    rows = [r for r in csv.reader(io.StringIO(str(csv_text or "").strip())) if any(c.strip() for c in r)]
    if len(rows) < 2:
        return [], len(rows)
    hdr = rows[0]
    i_id = _match_col(hdr, ("slip", "id", "流水", "单号"))
    i_date = _match_col(hdr, ("date", "日期", "时间"))
    i_payer = _match_col(hdr, ("payer", "sender", "汇款", "客户", "户名"))
    i_cur = _match_col(hdr, ("currency", "curr", "币种"))
    i_amt = _match_col(hdr, ("amount", "金额"))
    i_ref = _match_col(hdr, ("ref", "memo", "附言", "摘要", "备注"))

    def _get(r: list[str], idx: int, fb: int) -> str:
        k = idx if idx >= 0 else fb
        return r[k].strip() if 0 <= k < len(r) else ""

    slips: list[dict[str, Any]] = []
    skipped = 0
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    for r in rows[1:]:
        payer = _get(r, i_payer, 1)
        raw_amt = _get(r, i_amt, 3).replace(",", "")
        m = re.search(r"\d+(?:\.\d+)?", raw_amt)
        amt = float(m.group(0)) if m else 0.0
        if not payer or amt <= 0:
            skipped += 1
            continue
        cur = _get(r, i_cur, 2).upper()
        cur = cur if cur in ("USD", "EUR", "CNY") else "USD"
        slips.append({
            "slip_id": (_get(r, i_id, 0) or f"SLIP-{uuid.uuid4().hex[:6].upper()}")[:40],
            "txn_date": _get(r, i_date, 0) if i_date >= 0 else today,
            "payer_name": payer[:140],
            "currency": cur,
            "amount": round(amt, 2),
            "reference": _get(r, i_ref, 4)[:220],
            "status": "unmatched",
            "matched_order_id": "",
            "matched_phase": "",
        })
    return slips, skipped
