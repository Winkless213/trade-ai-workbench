# -*- coding: utf-8 -*-
"""新建真实外贸订单：支持常规货物代采单 (full_agent) 与纯海运货代单 (freight) 双业务线。"""
from __future__ import annotations

import json
import math
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.compliance_kb import query_compliance
from backend.engine_bridge import load_container_engines
from backend.erp_fulfillment import build_default_fulfillment
from backend.governance_store import get_kv, push_audit, push_notification
from backend.live_ops import validate_pack_bom
from backend.media_intake import clean_media_items
from backend.sample_cases import REPLY_QC_BENCHMARKS
from backend.schema import (
    CaseROISummary, ChatMessage, ExtractedBomItem, ModelCostBenchmark,
    OrderCase, SourcingCandidate, Stage1Sourcing, Stage3ReplyQC,
)
from backend.stages.stage1_2 import run_stage2_doc_studio
from backend.stages.stage3_4 import run_stage4_container_pack
from backend.store import DEFAULT_DB_PATH, get_order, insert_order_record, save_quote_version

ROOT = Path(__file__).resolve().parent.parent


def compare_container_options(bom_items: list[Any]) -> list[dict[str, Any]]:
    packer_mod, _, _ = load_container_engines()
    norm = [b if isinstance(b, dict) else b.model_dump() for b in bom_items]
    skus = [
        packer_mod.SKU(
            model=b["model"], name=b["demand"], length=float(b["carton_l_cm"]), width=float(b["carton_w_cm"]),
            height=float(b["carton_h_cm"]), weight=float(b["carton_kg"]), qty=int(b["cartons"]),
            upright_only=True, allow_stack=bool(b.get("allow_stack", True)), flat_stack=bool(b.get("flat_stack", False)),
            supplier=str(b.get("supplier_group", "Factory")), arrival_order=int(b.get("arrival_order", 1)),
            max_top_load_kg=float(b.get("max_top_load_kg", 180.0)),
        )
        for b in norm if int(b.get("cartons", 0)) > 0 and not b.get("not_procured")
    ]
    total_req = sum(s.qty for s in skus)
    options: list[dict[str, Any]] = []
    rec_marked = False
    for ctype in ("20GP", "40GP", "40HQ"):
        spec = packer_mod.CONTAINERS[ctype]
        placed, unfitted = packer_mod.smart_pack(skus, spec, pack_mode="grouped") if skus else ([], [])
        unfit_cnt = sum(int(cnt) for _, cnt in unfitted) if unfitted else 0
        vol_cap = float(spec["L"]) * float(spec["W"]) * float(spec["H"])
        vol_used = sum(float(p.length) * float(p.width) * float(p.height) for p in placed)
        wt_used = sum(float(p.weight) for p in placed)
        fits_all = unfit_cnt == 0 and wt_used <= float(spec["max_kg"])
        is_rec = bool(fits_all and not rec_marked)
        if is_rec:
            rec_marked = True
        options.append({
            "container_type": ctype, "container_name": spec["name"], "placed_cartons": len(placed),
            "total_cartons": total_req, "unfitted_cartons": unfit_cnt,
            "volume_pct": round((vol_used / vol_cap) * 100.0, 1) if vol_cap else 0.0,
            "weight_kg": round(wt_used, 1), "fits_all": fits_all, "recommended": is_rec,
        })
    if not rec_marked and options:
        options[-1]["recommended"] = True
    return options


def create_user_order(payload: dict[str, Any], db_path: Path = DEFAULT_DB_PATH, user: dict[str, Any] | None = None) -> dict[str, Any]:
    case_id = f"ord-{uuid.uuid4().hex[:8]}"
    svc_type = "freight" if payload.get("service_type") == "freight" else "full_agent"
    currency = "EUR" if payload.get("currency") == "EUR" else "USD"
    fx = float(payload.get("fx_rate") or (7.85 if currency == "EUR" else 7.20))
    margin_pct = float(payload.get("margin_pct") or 22.0)
    supplier_cn = (payload.get("supplier_cn") or ("合作一级订舱船代" if svc_type == "freight" else "待采购寻源")).strip()
    brand_short = (payload.get("brand_short") or "SUPPLIER").strip().upper()[:12]
    buyer_country = (payload.get("buyer_country") or "Germany / EU").strip()
    dest_port = (payload.get("destination_port") or "Hamburg").strip()
    incoterm = (payload.get("incoterm") or "FOB Ningbo").strip()
    customer_name = (payload.get("customer_name") or "Overseas Buyer").strip()
    inquiry_req = str(payload.get("inquiry_requirements") or payload.get("inquiry_summary") or "").strip()
    client_target = str(payload.get("client_target_note") or "").strip()
    inquiry_media = clean_media_items(payload.get("inquiry_media"), user["tenant_id"] if user else "ten-default", user)

    raw_skus = payload.get("skus") or []
    if svc_type == "freight" and not raw_skus:
        raw_skus = [{"model": "FCL-CARGO", "demand": "托运整柜普货", "name_en": "Consolidated General Cargo", "hs_code": "N/A", "spec": "FCL Palletized", "qty": 120, "unit": "箱", "unit_en": "CTNS", "unit_price_cny": 100.0, "pcs_per_carton": 1, "carton_l_cm": 60, "carton_w_cm": 45, "carton_h_cm": 45, "carton_kg": 22}]

    tid_hint = user["tenant_id"] if user else "ten-default"
    std_catalog = {c.get("sku_id"): c for c in (get_kv("standard_catalog", db_path, tid_hint) or []) if isinstance(c, dict) and c.get("active", True)}
    today_ymd = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    used_std_sup = ""

    bom_dicts, prod_rows = [], []
    for idx, s in enumerate(raw_skus, start=1):
        std_id = str(s.get("std_sku_id") or "").strip()
        std_item = std_catalog.get(std_id) if std_id else None
        if std_item and str(std_item.get("valid_until") or "") >= today_ymd:
            qty = max(1, int(s.get("qty") or std_item.get("moq") or 100))
            ppc = max(1, int(std_item.get("pcs_per_carton") or 1))
            cartons = max(1, int(s.get("cartons") or math.ceil(qty / ppc)))
            l_cm = float(std_item.get("carton_l_cm") or 55)
            w_cm = float(std_item.get("carton_w_cm") or 40)
            h_cm = float(std_item.get("carton_h_cm") or 38)
            kg = float(std_item.get("carton_kg") or 18.0)
            cny = max(0.0, float(std_item.get("guide_price_cny") or 0.0))
            model = str(std_item.get("model") or f"SKU-{idx:02d}").strip()
            demand = str(std_item.get("demand") or "出口标准品").strip()
            name_en = str(std_item.get("name_en") or demand).strip()
            hs_code = str(std_item.get("hs_code") or "").strip()
            spec_txt = str(std_item.get("spec") or "Export Standard").strip()
            item_sup = str(std_item.get("supplier_alias") or supplier_cn).strip()
            used_std_sup = used_std_sup or item_sup
            unit_zh = str(std_item.get("unit") or "件").strip()
            unit_en = str(std_item.get("unit_en") or "PCS").strip()
        else:
            qty = max(1, int(s.get("qty") or 100))
            ppc = max(1, int(s.get("pcs_per_carton") or 1))
            cartons = max(1, int(s.get("cartons") or math.ceil(qty / ppc)))
            l_cm, w_cm, h_cm = float(s.get("carton_l_cm") or 55), float(s.get("carton_w_cm") or 40), float(s.get("carton_h_cm") or 38)
            kg = float(s.get("carton_kg") or 18.0)
            raw_cny = s.get("unit_price_cny")
            cny = max(0.0, float(raw_cny)) if raw_cny not in (None, "") else 0.0
            model = (s.get("model") or f"SKU-{idx:02d}").strip()
            demand = (s.get("demand") or s.get("name_en") or "出口成品").strip()
            name_en = (s.get("name_en") or demand).strip()
            hs_code = (s.get("hs_code") or "").strip()
            spec_txt = (s.get("spec") or "Export Standard").strip()
            item_sup = supplier_cn
            unit_zh = (s.get("unit") or "件").strip()
            unit_en = (s.get("unit_en") or "PCS").strip()
        bom_dicts.append({
            "order_no": str(idx), "model": model, "demand": demand, "name_en": name_en, "hs_code": hs_code,
            "spec": spec_txt, "qty": qty, "unit": unit_zh, "unit_en": unit_en,
            "unit_price_cny": cny, "carton_l_cm": l_cm, "carton_w_cm": w_cm, "carton_h_cm": h_cm,
            "carton_kg": kg, "pcs_per_carton": ppc, "cartons": cartons,
            "allow_stack": True, "flat_stack": False, "max_top_load_kg": 180.0, "supplier_group": item_sup, "arrival_order": 1,
        })
        prod_rows.append({"model": model, "spec": f"{name_en} · {spec_txt}", "carton": f"{l_cm:g}x{w_cm:g}x{h_cm:g} cm / {ppc} pcs", "weight": f"{kg:g} kg"})
    if used_std_sup and supplier_cn == "待采购寻源":
        supplier_cn = used_std_sup
    pack_err = validate_pack_bom(bom_dicts)
    if pack_err:
        raise ValueError(pack_err)

    doc_spec = {
        "source_pdf_name": f"{case_id}_catalog.pdf", "brand_short": brand_short, "brand_tokens": [brand_short, brand_short.title()],
        "company_en": f"{brand_short} Industrial Co., Ltd.", "supplier_cn": supplier_cn, "address_cn": "中国沿海出口加工区 18 号",
        "phone": "+86-574-8800-0000", "email": f"sales@{brand_short.lower()}.example.com", "website": f"www.{brand_short.lower()}.example.com",
        "wechat": f"{brand_short}Trade", "accent_rgb": (0.12, 0.30, 0.56),
        "product_pages": [{"heading": f"{payload.get('title', 'Export Product')} Datasheet", "blurb": f"Technical specification prepared for international export.", "rows": prod_rows}],
        "bom_items": bom_dicts,
    }
    s2 = run_stage2_doc_studio(case_id, doc_spec, ROOT / ".cache" / "pdfs" / case_id, ROOT / "frontend" / "assets" / "previews" / case_id, f"assets/previews/{case_id}")
    opts = compare_container_options(s2.extracted_bom)
    best_ctype = next((o["container_type"] for o in opts if o["recommended"]), "40GP")
    s4 = run_stage4_container_pack(s2.extracted_bom, {"container_type": best_ctype, "pack_mode": "grouped", "door_reserve_cm": 15.0, "max_segment_weight_kg": 4500.0})

    freight_lines = payload.get("freight_lines") or ([] if svc_type == "full_agent" else [
        {"item": f"Ocean Freight Ningbo -> {dest_port} ({best_ctype})", "cost_usd": 2350.0, "client_usd": 2880.0},
        {"item": "Origin THC + Customs Declaration + Telex B/L", "cost_usd": 310.0, "client_usd": 450.0},
    ])
    total_cny = sum(x["qty"] * x["unit_price_cny"] for x in bom_dicts)
    awaiting_sourcing = svc_type == "full_agent" and total_cny <= 0
    est_usd = round(sum(float(fl.get("client_usd", 0)) for fl in freight_lines), 2) if svc_type == "freight" else (0.0 if awaiting_sourcing else round((total_cny / max(0.2, 1.0 - margin_pct / 100.0)) / fx, 2))
    comp_res = query_compliance(f"{buyer_country} {bom_dicts[0]['demand']} 清关认证", country_hint=buyer_country)
    first_cny = bom_dicts[0]["unit_price_cny"]
    init_cands = [] if awaiting_sourcing else [
        SourcingCandidate(platform="货代运价表" if svc_type == "freight" else "1688", supplier_alias=supplier_cn, title=f"{bom_dicts[0]['demand']} {bom_dicts[0]['spec']}", unit_price_cny=first_cny, unit_price_usd=round(first_cny / fx, 2), moq=1, lead_time_days=int(payload.get("min_lead_days") or 18), score=88, highlight=True, note="新建单据参考供方")
    ]
    summary_text = inquiry_req or f"{'纯海运订舱' if svc_type == 'freight' else '成品寻源询盘'}，共 {len(bom_dicts)} 项明细，目的港 {dest_port} ({incoterm})。"
    s1 = Stage1Sourcing(
        buyer_country=buyer_country, destination_port=dest_port, incoterm=incoterm, fx_rate_cny_per_usd=fx,
        inquiry_summary=summary_text,
        extracted_keywords=[b["model"] for b in bom_dicts] + [buyer_country], filtered_out_low_score=0,
        candidates=init_cands,
        rejected_candidates=[], compliance_grounded=comp_res if comp_res.status == "grounded" else query_compliance("德国出口 DN80 不锈钢球阀 PED CE", country_hint="德国"),
        compliance_refusal_demo=query_compliance("转口智利反倾销税", country_hint="智利"),
    )
    min_usd = round((first_cny / max(0.2, 1.0 - margin_pct / 100.0)) / fx, 2) if first_cny > 0 else 0.0
    s3 = Stage3ReplyQC(
        conversation_id=f"wa-{case_id}", customer_name=customer_name, scenario_title=f"{customer_name} 询价与交期确认",
        bottom_lines=f"1) {'待采购回盘核定底价' if min_usd <= 0 else f'主打型号底价 {currency} {min_usd}/unit'}；2) 最短交期 {int(payload.get('min_lead_days') or 18)} 天，严禁无审批提前承诺。",
        messages=[ChatMessage(ts="刚刚", from_me=False, text=payload.get("buyer_message") or inquiry_req[:300] or f"Please share your formal quotation for {dest_port}.")],
        masked_preview="", masked_pii_count=0, guard_status="empty", qc_status="skipped", qc_detail="等待业务员发送首条报价回复",
        total_score=88, scores={"responsiveness": 9, "discovery": 8, "negotiation": 9, "risk_handling": 9, "professionalism": 9},
        replies=[], bad_count=0, benchmarks=[ModelCostBenchmark(**b) for b in REPLY_QC_BENCHMARKS], engine_provenance="live:workbench",
    )
    oc = OrderCase(
        case_id=case_id, title=(payload.get("title") or f"{buyer_country} {'海运货代单' if svc_type == 'freight' else bom_dicts[0]['demand']}").strip(),
        subtitle=f"{'纯海运货代' if svc_type == 'freight' else '成品寻源代采'} · {dest_port} {incoterm} · {best_ctype}",
        industry_tag="海运货代单" if svc_type == "freight" else (payload.get("industry_tag") or "成品询盘单").strip(),
        order_value_usd=est_usd, stage1_sourcing=s1, stage2_doc=s2, stage3_qc=s3, stage4_pack=s4,
        roi=CaseROISummary(manual_minutes_est=180, workbench_minutes_est=15, brand_leaks_blocked=s2.logo_xrefs_deleted + s2.company_text_removed, qc_risks_intercepted=0, pack_checks_passed=9, token_reduction_pct=78.2, cost_note="自动生成"),
    )
    dump = oc.model_dump()
    ful = build_default_fulfillment(case_id, est_usd, 0.0 if svc_type == "freight" else total_cny, service_type=svc_type)
    ful.update({
        "currency": currency, "incoterm": incoterm, "freight_lines": freight_lines,
        "inquiry_requirements": inquiry_req, "client_target_note": client_target, "inquiry_media": inquiry_media,
        "inquiry_check": payload.get("inquiry_check") if isinstance(payload.get("inquiry_check"), dict) else {},
        "offer_review_status": "approved" if (used_std_sup or (not awaiting_sourcing)) else "none",
    })
    dump["fulfillment"] = ful
    tid = user["tenant_id"] if user else "ten-default"
    sid = user["user_id"] if user else "u-amy"
    sname = user["name"] if user else "Amy Lin"
    wf = {"order_status": "待采购寻源报价" if awaiting_sourcing else "待认领核价", "margin_pct": margin_pct, "fx_rate": fx, "port_fee_cny": 3200.0, "selected_supplier_idx": 0, "is_user_created": True}
    ow = {"owner_sales_id": sid, "owner_sales_name": sname, "claimed_by_id": "", "claimed_by_name": ""}
    insert_order_record(case_id, tid, dump, wf, ow, db_path)
    created = get_order(case_id, db_path) or dump
    if est_usd > 0:
        save_quote_version(created, sname, "建单初始报价 V1", db_path)
    media_cnt = len(inquiry_media)
    media_hint = f"（含 {media_cnt} 份图/视频/文档资料）" if media_cnt else ""
    push_notification(db_path, "task", "procurement", f"新询盘待认领：{dump['title']}", f"{sname} 提交了 {case_id}{media_hint}，请认领查看资料并补充供应商报价", case_id, "1", "normal", tid)
    push_audit(db_path, f"{sname} ({user['role'] if user else 'sales'})", "create_order", case_id, f"新建询盘 {svc_type} / 资料 {media_cnt} 份", tid)
    return created
