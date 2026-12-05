# -*- coding: utf-8 -*-
"""合成全脱敏供应商目录 PDF 与中文报价单 PDF，供 doc-studio 真实引擎处理。"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pymupdf as fitz

FONT_CANDIDATES = (
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\Deng.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/arphic/uming.ttc",
    "/System/Library/Fonts/PingFang.ttc",
)


def _find_cjk_font() -> str | None:
    for p in FONT_CANDIDATES:
        if os.path.isfile(p):
            return p
    return None


def _fit_textbox(page: fitz.Page, rect: fitz.Rect, text: str, fontname: str, max_fs: float = 9.2, min_fs: float = 5.5) -> None:
    """Insert text into a table cell, shrinking font size (and truncating if needed) so PyMuPDF never drops it."""
    val = str(text or "").strip()
    if not val:
        return
    fs = max_fs
    while fs >= min_fs:
        if page.insert_textbox(rect, val, fontsize=fs, fontname=fontname, align=fitz.TEXT_ALIGN_CENTER) >= 0:
            return
        fs -= 0.7
    # Still too long for the cell: truncate gracefully at min_fs so the cell is never blank.
    trimmed = val
    while len(trimmed) > 4:
        trimmed = trimmed[:-4].rstrip() + "..."
        if page.insert_textbox(rect, trimmed, fontsize=min_fs, fontname=fontname, align=fitz.TEXT_ALIGN_CENTER) >= 0:
            return


def _make_logo_png(brand_short: str, accent_rgb: tuple[float, float, float]) -> bytes:
    """用 PyMuPDF 渲染一张小型品牌 Logo PNG 字节，便于跨页复用同一 xref。"""
    tmp = fitz.open()
    page = tmp.new_page(width=180, height=54)
    rect = fitz.Rect(2, 2, 178, 52)
    page.draw_rect(rect, color=accent_rgb, fill=accent_rgb, width=1)
    page.draw_rect(fitz.Rect(8, 10, 26, 44), color=(1, 1, 1), fill=(1, 1, 1))
    page.insert_text(
        (36, 33),
        brand_short.upper()[:10],
        fontsize=17,
        fontname="hebo",
        color=(1, 1, 1),
    )
    png_bytes = page.get_pixmap(matrix=fitz.Matrix(2, 2)).tobytes("png")
    tmp.close()
    return png_bytes


def generate_catalog_pdf(spec: dict[str, Any], out_pdf: Path) -> Path:
    """生成 4 页全脱敏供应商英文产品目录（含跨页 Logo、宣传页、联系页与句中品牌词）。"""
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open()
    brand_short = spec["brand_short"]
    company_en = spec["company_en"]
    accent = spec.get("accent_rgb", (0.12, 0.28, 0.52))
    logo_bytes = _make_logo_png(brand_short, accent)
    logo_rect = fitz.Rect(445, 22, 565, 56)  # ~1.0% 页面面积，满足 max_area < 0.06

    def add_header(page: fitz.Page, logo_xref: int, subtitle: str) -> int:
        if logo_xref == 0:
            xref = page.insert_image(logo_rect, stream=logo_bytes)
        else:
            xref = page.insert_image(logo_rect, xref=logo_xref)
        page.insert_text((42, 40), company_en, fontsize=11, fontname="hebo", color=accent)
        page.insert_text((42, 56), subtitle, fontsize=9, fontname="helv", color=(0.45, 0.45, 0.45))
        page.draw_line((42, 66), (565, 66), color=(0.82, 0.85, 0.90), width=1)
        return xref

    # Page 1: 公司宣传页（触发 classify_pages -> promo -> auto_drop）
    p1 = doc.new_page(width=595, height=842)
    logo_xref = add_header(p1, 0, "Corporate Profile & Factory Overview")
    p1.insert_text((42, 130), "ABOUT US · COMPANY PROFILE", fontsize=22, fontname="hebo", color=accent)
    p1.insert_text((42, 165), f"Factory Tour & Global Partnership — {company_en}", fontsize=12, fontname="helv", color=(0.2, 0.2, 0.2))
    p1.insert_textbox(
        fitz.Rect(42, 200, 550, 380),
        (
            f"Founded in 2014, {brand_short} operates a 18,000 sqm manufacturing base with ISO 9001 quality "
            f"management. Our factory exports OEM/ODM solutions to 40+ countries. "
            f"Welcome to visit {company_en} showroom and production line for long-term partnership."
        ),
        fontsize=11,
        fontname="helv",
        color=(0.15, 0.15, 0.15),
    )
    p1.insert_text((42, 760), f"Tel: {spec['phone']} | Email: {spec['email']}", fontsize=9, fontname="helv", color=(0.35, 0.35, 0.35))
    p1.insert_text((42, 776), f"Web: {spec['website']} | WeChat: {spec['wechat']}", fontsize=9, fontname="helv", color=(0.35, 0.35, 0.35))

    # Page 2 & 3: 核心产品参数页（保留，去 Logo、公司名、句中品牌词和底部联系块）
    for idx, prod_page in enumerate(spec["product_pages"], start=1):
        p = doc.new_page(width=595, height=842)
        add_header(p, logo_xref, f"Technical Datasheet · Page {idx}")
        p.insert_text((42, 108), prod_page["heading"], fontsize=17, fontname="hebo", color=(0.10, 0.14, 0.22))
        p.insert_textbox(
            fitz.Rect(42, 126, 550, 178),
            prod_page["blurb"],
            fontsize=10.5,
            fontname="helv",
            color=(0.22, 0.22, 0.22),
        )
        # 规格参数表
        y = 198
        p.draw_rect(fitz.Rect(42, y, 553, y + 26), color=accent, fill=accent)
        cols = [(50, "Model"), (155, "Specification"), (365, "Pack / Carton"), (475, "Gross Wt")]
        for cx, label in cols:
            p.insert_text((cx, y + 17), label, fontsize=9.5, fontname="hebo", color=(1, 1, 1))
        y += 26
        for r_i, row in enumerate(prod_page["rows"]):
            bg = (0.96, 0.97, 0.99) if r_i % 2 == 0 else (1, 1, 1)
            p.draw_rect(fitz.Rect(42, y, 553, y + 32), color=(0.86, 0.88, 0.91), fill=bg, width=0.6)
            p.insert_text((50, y + 20), row["model"], fontsize=9.5, fontname="hebo", color=(0.1, 0.1, 0.1))
            p.insert_text((155, y + 20), row["spec"], fontsize=9, fontname="helv", color=(0.18, 0.18, 0.18))
            p.insert_text((365, y + 20), row["carton"], fontsize=9, fontname="helv", color=(0.18, 0.18, 0.18))
            p.insert_text((475, y + 20), row["weight"], fontsize=9, fontname="helv", color=(0.18, 0.18, 0.18))
            y += 32

        p.insert_textbox(
            fitz.Rect(42, y + 24, 550, y + 90),
            f"Note: All {brand_short} units pass 100% outgoing inspection prior to export packaging. "
            f"Technical dimensions and carton specs follow ISO/EN export standards.",
            fontsize=9.5,
            fontname="helv",
            color=(0.28, 0.28, 0.28),
        )
        # 底部联系块（触发 remove_contact）
        p.draw_line((42, 745), (553, 745), color=(0.85, 0.85, 0.85), width=0.8)
        p.insert_text((42, 764), f"Contact: {spec['email']} | WhatsApp: {spec['phone']}", fontsize=8.8, fontname="helv", color=(0.4, 0.4, 0.4))
        p.insert_text((42, 779), f"Website: {spec['website']}", fontsize=8.8, fontname="helv", color=(0.4, 0.4, 0.4))

    # Page 4: 联系我们页（触发 classify_pages -> contact -> auto_drop）
    p4 = doc.new_page(width=595, height=842)
    add_header(p4, logo_xref, "Contact Us")
    p4.insert_text((42, 160), "CONTACT US", fontsize=22, fontname="hebo", color=accent)
    p4.insert_text((42, 210), company_en, fontsize=13, fontname="hebo", color=(0.15, 0.15, 0.15))
    p4.insert_text((42, 240), f"Tel: {spec['phone']}", fontsize=11, fontname="helv")
    p4.insert_text((42, 262), f"Email: {spec['email']}", fontsize=11, fontname="helv")
    p4.insert_text((42, 284), f"Website: {spec['website']}", fontsize=11, fontname="helv")
    p4.insert_text((42, 306), f"WeChat: {spec['wechat']}", fontsize=11, fontname="helv")

    doc.save(str(out_pdf), garbage=4, deflate=True)
    doc.close()
    return out_pdf


def generate_quote_pdf(spec: dict[str, Any], out_pdf: Path) -> Path:
    """生成带标准网格线与中文表头的供应商报价单 PDF，供 engine_structify.quote_to_offer 真实解析。"""
    out_pdf.parent.mkdir(parents=True, exist_ok=True)
    font_path = _find_cjk_font()

    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    if font_path:
        page.insert_font(fontname="cjk", fontfile=font_path)
        cjk_font = "cjk"
    else:
        # Built-in PyMuPDF CJK CID font: works on bare Linux/Docker images without OS font packages.
        cjk_font = "china-s"

    page.insert_text((42, 54), f"{spec['supplier_cn']} 报价单", fontsize=16, fontname=cjk_font, color=(0.1, 0.16, 0.28))
    page.insert_text((42, 78), f"联系电话：{spec['phone']}", fontsize=10, fontname=cjk_font)
    page.insert_text((260, 78), f"地址：{spec['address_cn']}", fontsize=10, fontname=cjk_font)

    # 表格网格（满足 engine_structify._grid 横竖线检测 + _header_xmap 精确表头匹配）
    xs = [40, 88, 222, 378, 466, 554]
    row_h = 32
    top_y = 108
    all_rows = spec["bom_items"]
    rows = all_rows[:20]  # keep single-page table within 842pt height
    n_rows = 1 + len(rows)
    ys = [top_y + i * row_h for i in range(n_rows + 1)]

    for y in ys:
        page.draw_line((xs[0], y), (xs[-1], y), color=(0.25, 0.25, 0.25), width=0.8)
    for x in xs:
        page.draw_line((x, ys[0]), (x, ys[-1]), color=(0.25, 0.25, 0.25), width=0.8)

    headers = ["序号", "产品名称", "型号规格", "数量单位", "单价"]
    for idx, text in enumerate(headers):
        cell_rect = fitz.Rect(xs[idx] + 2, ys[0] + 6, xs[idx + 1] - 2, ys[1] - 2)
        _fit_textbox(page, cell_rect, text, cjk_font, max_fs=10.0)

    total_cny = sum(float(it["qty"]) * float(it["unit_price_cny"]) for it in all_rows)
    for r_idx, item in enumerate(rows, start=1):
        vals = [
            str(item["order_no"]),
            str(item["demand"]),
            str(item["spec"]),
            f"{item['qty']}{item['unit']}",
            f"{float(item['unit_price_cny']):.2f}",
        ]
        for c_idx, val in enumerate(vals):
            cell_rect = fitz.Rect(xs[c_idx] + 2, ys[r_idx] + 3, xs[c_idx + 1] - 2, ys[r_idx + 1] - 2)
            _fit_textbox(page, cell_rect, val, cjk_font, max_fs=9.2)

    footer_y = ys[-1] + 34
    page.insert_text((42, footer_y), "出厂总价（人民币元）", fontsize=11, fontname=cjk_font)
    page.insert_text((458, footer_y), f"{total_cny:.2f}", fontsize=11, fontname=cjk_font)

    doc.save(str(out_pdf), garbage=4, deflate=True)
    doc.close()
    return out_pdf
