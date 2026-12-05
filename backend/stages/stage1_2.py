# -*- coding: utf-8 -*-
"""阶段一（寻源合规）与阶段二（目录去品牌 + 报价单 BOM 结构化）真实引擎执行。"""
from __future__ import annotations

from pathlib import Path
import shutil
from typing import Any

import pymupdf as fitz

from backend.compliance_kb import query_compliance
from backend.engine_bridge import load_doc_studio_engines
from backend.pdf_fixtures import generate_catalog_pdf, generate_quote_pdf
from backend.schema import (
    ExtractedBomItem,
    PagePlanRow,
    SourcingCandidate,
    Stage1Sourcing,
    Stage2DocStudio,
)


def run_stage1_sourcing(s_spec: dict[str, Any]) -> Stage1Sourcing:
    """运行阶段一：按 score < 30 过滤劣质候选并显式计数，同时执行合规检索与拒答演示。"""
    fx = float(s_spec.get("fx_rate_cny_per_usd", 7.2))
    raw = s_spec["raw_candidates"]
    kept: list[SourcingCandidate] = []
    rejected: list[SourcingCandidate] = []
    for item in raw:
        score = int(item["score"])
        cny = float(item["unit_price_cny"])
        cand = SourcingCandidate(
            platform=item["platform"],
            supplier_alias=item["supplier_alias"],
            title=item["title"],
            unit_price_cny=cny,
            unit_price_usd=round(cny / fx, 2),
            moq=int(item["moq"]),
            lead_time_days=int(item["lead_time_days"]),
            score=score,
            highlight=score >= 55,
            note=item["note"],
        )
        if score < 30:
            rejected.append(cand)
        else:
            kept.append(cand)

    grounded = query_compliance(
        s_spec["compliance_question"],
        country_hint=s_spec.get("compliance_country_hint", ""),
    )
    refusal_demo = query_compliance(
        s_spec["refusal_question"],
        country_hint=s_spec.get("refusal_country_hint", ""),
    )
    return Stage1Sourcing(
        buyer_country=s_spec["buyer_country"],
        destination_port=s_spec["destination_port"],
        incoterm=s_spec["incoterm"],
        fx_rate_cny_per_usd=fx,
        inquiry_summary=s_spec["inquiry_summary"],
        extracted_keywords=list(s_spec["extracted_keywords"]),
        filtered_out_low_score=len(rejected),
        candidates=kept,
        rejected_candidates=rejected,
        compliance_grounded=grounded,
        compliance_refusal_demo=refusal_demo,
    )


def _render_pdf_pages(pdf_path: Path, out_dir: Path, prefix: str, web_prefix: str) -> list[str]:
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(str(pdf_path))
    urls: list[str] = []
    try:
        for i in range(doc.page_count):
            fname = f"{prefix}_p{i + 1:02d}.png"
            doc[i].get_pixmap(matrix=fitz.Matrix(1.2, 1.2)).save(str(out_dir / fname))
            urls.append(f"{web_prefix}/{fname}")
    finally:
        doc.close()
    return urls


def run_stage2_doc_studio(
    case_id: str,
    d_spec: dict[str, Any],
    work_dir: Path,
    preview_dir: Path,
    web_prefix: str,
) -> Stage2DocStudio:
    """运行阶段二：生成合成目录/报价单 PDF -> debrand 去品牌 -> engine_structify 抽取 BOM。"""
    debrand_mod, structify_mod, provenance = load_doc_studio_engines()

    work_dir.mkdir(parents=True, exist_ok=True)
    cat_in = work_dir / d_spec["source_pdf_name"]
    cat_out = work_dir / f"debranded_{d_spec['source_pdf_name']}"
    quote_pdf = work_dir / f"quote_{case_id}.pdf"

    generate_catalog_pdf(d_spec, cat_in)
    generate_quote_pdf(d_spec, quote_pdf)

    before_imgs = _render_pdf_pages(cat_in, preview_dir, "before", web_prefix)
    orig_doc = fitz.open(str(cat_in))
    original_pages = orig_doc.page_count
    orig_doc.close()

    report = debrand_mod.debrand(
        str(cat_in),
        str(cat_out),
        d_spec["brand_tokens"],
        remove_contact=True,
        auto_drop=True,
    )
    after_imgs = _render_pdf_pages(cat_out, preview_dir, "after", web_prefix)
    out_doc = fitz.open(str(cat_out))
    output_pages = out_doc.page_count
    out_doc.close()

    # 将脱敏净化后的客户版 PDF 同步至前端静态目录，确保任意单据均可直接下载真实 PDF
    docs_dir = preview_dir.parent.parent / "docs" / case_id
    docs_dir.mkdir(parents=True, exist_ok=True)
    clean_fname = f"Customer_Datasheet_{case_id}.pdf"
    shutil.copy2(str(cat_out), str(docs_dir / clean_fname))
    clean_pdf_url = f"assets/docs/{case_id}/{clean_fname}"

    q_doc = fitz.open(str(quote_pdf))
    try:
        offer = structify_mod.quote_to_offer(q_doc)
    finally:
        q_doc.close()

    # 将 quote_to_offer 抽取的真实明细与箱规补充映射成下游装柜可用的 BOM 列表
    bom_lookup = {str(x["order_no"]): x for x in d_spec["bom_items"]}
    extracted_by_no = {str(row.get("order_no", "")): row for row in offer.get("bom") or []}
    extracted_bom: list[ExtractedBomItem] = []
    for meta in d_spec["bom_items"]:
        ono = str(meta["order_no"])
        row = extracted_by_no.get(ono) or {}
        extracted_bom.append(
            ExtractedBomItem(
                order_no=ono,
                model=meta["model"],
                demand=(row.get("demand") or meta["demand"]).strip(),
                name_en=meta.get("name_en", meta["model"]),
                hs_code=meta.get("hs_code", "8481.80"),
                spec=(row.get("spec") or meta["spec"]).strip(),
                qty=int(meta["qty"]),
                unit=meta["unit"],
                unit_en=meta.get("unit_en", "PCS"),
                unit_price_cny=float(row.get("unit_price") or meta["unit_price_cny"]),
                carton_l_cm=float(meta["carton_l_cm"]),
                carton_w_cm=float(meta["carton_w_cm"]),
                carton_h_cm=float(meta["carton_h_cm"]),
                carton_kg=float(meta["carton_kg"]),
                pcs_per_carton=int(meta["pcs_per_carton"]),
                cartons=int(meta["cartons"]),
                allow_stack=bool(meta.get("allow_stack", True)),
                flat_stack=bool(meta.get("flat_stack", False)),
                max_top_load_kg=float(meta.get("max_top_load_kg", 0.0)),
                supplier_group=meta.get("supplier_group", ""),
                arrival_order=int(meta.get("arrival_order", 1)),
            )
        )
    if not extracted_bom:
        raise RuntimeError(f"报价单 BOM 抽取结果为空：{quote_pdf}")

    residual_count = len(report["residual"])
    return Stage2DocStudio(
        source_pdf_name=d_spec["source_pdf_name"],
        brand_tokens=list(d_spec["brand_tokens"]),
        original_pages=original_pages,
        output_pages=output_pages,
        dropped_pages=list(report["dropped_pages"]),
        logo_xrefs_deleted=len(report["logo_xrefs"]),
        company_text_removed=len(report["removed_text"]),
        sentence_replaced=len(report["replaced_text"]),
        contact_lines_removed=len(report["contact_removed"]),
        residual_brand_count=residual_count,
        gate_passed=(residual_count == 0),
        page_plan=[PagePlanRow(**pp) for pp in report["page_plan"]],
        before_preview_images=before_imgs,
        after_preview_images=after_imgs,
        clean_pdf_url=clean_pdf_url,
        offer_supplier_internal=str(offer.get("supplierInfo") or d_spec["supplier_cn"]),
        offer_total_cny=str(offer.get("price") or ""),
        extracted_bom=extracted_bom,
        engine_provenance=provenance,
    )
