# -*- coding: utf-8 -*-
"""复刻 sinoba-erp 3+1 角色利润隔离、双业务线履约状态机、弹性回退与装船放单硬门禁。"""
from __future__ import annotations

import copy
from typing import Any

PRODUCTION_NODES: tuple[str, ...] = ("placed", "scheduled", "sampling", "batch", "qc", "packed")
SHIPMENT_NODES: tuple[str, ...] = ("Pending", "Booked", "Loaded", "InTransit", "Released")

ROLES: dict[str, dict[str, str]] = {
    "ceo": {"zh": "总经理 · 林总", "en": "CEO · Lin", "dept_zh": "总经办", "dept_en": "Executive Office"},
    "sales_manager": {"zh": "业务经理", "en": "Sales Manager", "dept_zh": "国际业务部", "dept_en": "Export Sales"},
    "sales": {"zh": "业务员", "en": "Sales Rep", "dept_zh": "国际业务部", "dept_en": "Export Sales"},
    "procurement_manager": {"zh": "采购经理", "en": "Procurement Manager", "dept_zh": "供应链采购部", "dept_en": "Procurement"},
    "procurement": {"zh": "采购跟单", "en": "Procurement", "dept_zh": "供应链采购部", "dept_en": "Procurement"},
    "finance": {"zh": "财务单证", "en": "Finance & Docs", "dept_zh": "财务与单证部", "dept_en": "Finance & Docs"},
    "portal": {"zh": "买家门户视角", "en": "Buyer Portal", "dept_zh": "外部客户", "dept_en": "External Buyer"},
}


def is_proc_role(role: str) -> bool:
    return role in ("procurement", "procurement_manager")


def is_sales_role(role: str) -> bool:
    return role in ("sales", "sales_manager")


def is_sales_approver(role: str) -> bool:
    return role in ("ceo", "sales_manager")


def is_proc_approver(role: str) -> bool:
    return role in ("ceo", "procurement_manager")


ROLE_ACTION_PERMS: dict[str, tuple[str, ...]] = {
    "claim_order": ("procurement", "procurement_manager", "ceo"),
    "dispatch_sourcing": ("sales", "sales_manager", "ceo"),
    "submit_offer": ("procurement", "procurement_manager", "ceo"),
    "approve_offer": ("procurement_manager", "ceo"),
    "reject_offer_internal": ("procurement_manager", "ceo"),
    "select_offer": ("procurement_manager", "sales_manager", "sales", "ceo"),
    "reject_offer": ("sales", "sales_manager", "ceo"),
    "save_pricing": ("sales", "sales_manager", "ceo"),
    "request_quote_approval": ("sales", "sales_manager", "ceo"),
    "approve_quote": ("sales_manager", "ceo"),
    "reject_quote": ("sales_manager", "ceo"),
    "revise_order": ("sales", "sales_manager", "ceo"),
    "rollback_order": ("sales", "sales_manager", "ceo"),
    "verify_deposit": ("sales", "sales_manager", "finance", "ceo"),
    "request_prepay": ("sales", "sales_manager", "procurement", "procurement_manager", "finance", "ceo"),
    "disburse_prepay": ("ceo", "finance"),
    "disburse_supplier_balance": ("ceo", "finance"),
    "receive_tax_rebate": ("ceo", "finance"),
    "add_inquiry_media": ("sales", "sales_manager", "procurement", "procurement_manager", "ceo"),
    "toggle_media_visibility": ("sales", "sales_manager", "ceo"),
    "remove_inquiry_media": ("sales", "sales_manager", "procurement", "procurement_manager", "ceo"),
    "convert_to_order": ("sales", "sales_manager", "ceo"),
    "mark_lost": ("sales", "sales_manager", "ceo"),
    "confirm_lost": ("sales_manager", "ceo"),
    "reopen_inquiry": ("sales", "sales_manager", "ceo"),
    "assign_order": ("ceo", "sales_manager", "procurement_manager"),
    "advance_production": ("procurement", "procurement_manager", "ceo"),
    "advance_shipment": ("procurement", "procurement_manager", "sales", "sales_manager", "finance", "ceo"),
    "toggle_not_procured": ("sales", "sales_manager", "ceo"),
    "post_chat": ("ceo", "sales_manager", "sales", "procurement_manager", "procurement", "finance"),
}


def check_role_permission(role: str, action: str) -> str | None:
    allowed = ROLE_ACTION_PERMS.get(action)
    if not allowed:
        # Deny by default: every action/permission key must be listed explicitly above.
        return "当前操作不可用，请刷新页面后重试"
    if role in allowed:
        return None
    allowed_names = " / ".join(ROLES[r]["zh"].split("·")[0].strip() for r in allowed)
    cur_name = ROLES.get(role, {}).get("zh", role)
    return f"当前身份「{cur_name}」无此操作权限，需由「{allowed_names}」处理"


def build_default_fulfillment(case_id: str, total_usd: float, goods_cny: float, service_type: str = "full_agent") -> dict[str, Any]:
    dep_usd = round(total_usd * 0.30, 2)
    bal_usd = round(total_usd - dep_usd, 2)
    sup_prepay_cny = round(goods_cny * 0.30, 2)
    sup_balance_cny = round(goods_cny - sup_prepay_cny, 2)
    rebate_pct = 13.0 if service_type == "full_agent" else 0.0
    tax_rebate_cny = round((goods_cny / 1.13) * (rebate_pct / 100.0), 2) if service_type == "full_agent" else 0.0
    base: dict[str, Any] = {
        "service_type": service_type,
        "incoterm": "FOB",
        "currency": "USD",
        "tax_rebate_pct": rebate_pct,
        "tax_rebate_status": "pending",
        "tax_rebate_cny": tax_rebate_cny,
        "dispatch_urgency": "normal",
        "claimed_by": "",
        "deposit_status": "pending",
        "deposit_usd": dep_usd,
        "deposit_ref": "",
        "supplier_prepay_status": "pending",
        "supplier_prepay_cny": sup_prepay_cny,
        "supplier_prepay_requested_at": "",
        "supplier_balance_status": "pending",
        "supplier_balance_cny": sup_balance_cny,
        "balance_status": "pending",
        "balance_usd": bal_usd,
        "balance_ref": "",
        "production_stage": "packed" if service_type == "freight" else "not_started",
        "qc_note": "",
        "shipment_status": "Pending",
        "vessel_voyage": "",
        "etd": "2026-12-26",
        "bl_no": "",
        "container_no": "",
        "freight_lines": [],
        "order_chat": [],
        "inquiry_requirements": "",
        "client_target_note": "",
        "inquiry_media": [],
        "record_stage": "inquiry",
        "converted_at": "",
        "conversion_trigger": "",
        "lost_reason": "",
        "lost_note": "",
        "lost_at": "",
        "offer_review_status": "approved" if goods_cny > 0 else "none",
        "offer_reviewed_by": "",
        "offer_review_note": "",
        "quote_approval_status": "none",
        "quote_approval_reason": "",
        "quote_approved_by": "",
        "quote_approval_note": "",
        "lost_review_status": "none",
        "inquiry_check": {},
    }
    if case_id == "bottle-es-2026":
        base.update({
            "claimed_by": "老陈 (Chen)",
            "currency": "EUR", "deposit_status": "paid", "deposit_ref": "TT-ES-20261118",
            "record_stage": "order", "conversion_trigger": "deposit_paid", "converted_at": "2026-11-18",
            "supplier_prepay_status": "disbursed", "production_stage": "packed",
            "qc_note": "SGS 抽检 200 只保温性能与西语彩盒印刷合格，已打托缠膜入仓",
            "shipment_status": "Booked", "vessel_voyage": "MSC VALENCIA / V.648W", "etd": "2026-12-12",
        })
    elif case_id == "valve-de-2026":
        base.update({
            "claimed_by": "老陈 (Chen)",
            "deposit_status": "paid", "deposit_ref": "TT-DE-20261125",
            "record_stage": "order", "conversion_trigger": "deposit_paid", "converted_at": "2026-11-25",
            "supplier_prepay_status": "awaiting_ceo_approval", "supplier_prepay_requested_at": "2026-11-27",
            "production_stage": "qc", "dispatch_urgency": "urgent",
            "qc_note": "光谱仪复测 SS316 钼含量达标，EN 10204 3.1 炉批号证书已核对",
            "vessel_voyage": "COSCO HAMBURG / V.109W", "etd": "2026-12-18",
        })
    return base


def resolve_record_stage(order: dict[str, Any]) -> str:
    """兼容存量数据，将每条记录明确归类为 inquiry（询盘）/ order（正式订单）/ lost（已丢单）。"""
    f = order.get("fulfillment") or {}
    explicit = str(f.get("record_stage") or "").strip().lower()
    if explicit in ("inquiry", "order", "lost"):
        if explicit == "inquiry" and (f.get("deposit_status") == "paid" or f.get("balance_status") == "paid"):
            return "order"
        return explicit
    if f.get("deposit_status") == "paid" or f.get("balance_status") == "paid" or f.get("shipment_status") in ("Booked", "Loaded", "InTransit", "Released"):
        return "order"
    return "inquiry"


def compute_next_action(order: dict[str, Any]) -> dict[str, str]:
    f = order.get("fulfillment") or {}
    ow = order.get("ownership") or {}
    svc = f.get("service_type", "full_agent")
    stage = resolve_record_stage(order)
    if stage == "lost":
        rsn = str(f.get("lost_reason") or "已归档")
        if f.get("lost_review_status") == "pending_manager":
            return {"code": "review_lost", "owner_role": "sales_manager", "zh": f"业务经理复核丢单 ({rsn})", "en": "Mgr Review Lost", "tab": "1"}
        return {"code": "lost", "owner_role": "sales", "zh": f"已丢单 ({rsn})", "en": "Closed Lost", "tab": "1"}
    if ow.get("in_public_pool"):
        return {"code": "claim_order", "owner_role": "procurement", "zh": "待采购认领", "en": "Awaiting Buyer Claim", "tab": "1"}
    if f.get("offer_review_status") == "pending_manager":
        return {"code": "approve_offer", "owner_role": "procurement_manager", "zh": "采购经理审定工厂回盘", "en": "Proc. Mgr Approve Offer", "tab": "1"}
    if f.get("quote_approval_status") == "pending_manager":
        return {"code": "approve_quote", "owner_role": "sales_manager", "zh": "业务经理复核低毛利/正式 PI", "en": "Sales Mgr Approve Quote/PI", "tab": "1"}
    bom = (order.get("stage2_doc") or {}).get("extracted_bom") or []
    goods_cny = sum(float(b.get("qty") or 0) * float(b.get("unit_price_cny") or 0) for b in bom if not b.get("not_procured"))
    if svc == "full_agent" and goods_cny <= 0:
        return {"code": "submit_offer", "owner_role": "procurement", "zh": "采购寻源核实工厂成本并回盘", "en": "Submit Factory Offer", "tab": "1"}
    if stage == "inquiry":
        return {"code": "quote_convert", "owner_role": "sales", "zh": "业务报价跟进 · 待付定金转单", "en": "Quote & Await Deposit", "tab": "1"}
    if f.get("deposit_status") != "paid":
        return {"code": "collect_deposit", "owner_role": "sales", "zh": "业务/财务核销 30% 定金", "en": "Verify 30% Deposit", "tab": "4"}
    if svc == "full_agent" and f.get("supplier_prepay_status") != "disbursed":
        return {"code": "disburse_prepay", "owner_role": "ceo", "zh": "CEO 批付工厂 30% 预付款", "en": "CEO Disburse Prepay", "tab": "4"}
    prod = f.get("production_stage") or "placed"
    if svc == "full_agent" and prod != "packed":
        return {"code": "advance_prod", "owner_role": "procurement", "zh": f"采购推进生产 ({prod.upper()})", "en": f"Advance Prod ({prod.upper()})", "tab": "4"}
    if f.get("balance_status") != "paid":
        return {"code": "collect_balance", "owner_role": "sales", "zh": "业务催收 70% 尾款", "en": "Collect 70% Balance", "tab": "4"}
    ship = f.get("shipment_status") or "Pending"
    if ship != "Released":
        return {"code": "ship_release", "owner_role": "procurement", "zh": "跟单装船与电放提单", "en": "Load & Release B/L", "tab": "5"}
    return {"code": "completed", "owner_role": "sales", "zh": "已放单完结", "en": "Completed", "tab": "5"}


def validate_shipment_advance(target_ship: str, fulfillment: dict[str, Any], bom_items: list[dict[str, Any]]) -> list[str]:
    if target_ship not in SHIPMENT_NODES:
        return [f"未知海运状态：{target_ship}"]
    if fulfillment.get("record_stage") == "lost":
        return ["该询盘已标记丢单归档，不可推进出运"]
    blockers: list[str] = []
    svc = fulfillment.get("service_type", "full_agent")
    idx = SHIPMENT_NODES.index(target_ship)
    active_bom = [b for b in bom_items if not b.get("not_procured")]
    if svc == "full_agent" and idx >= SHIPMENT_NODES.index("Booked") and fulfillment.get("production_stage") != "packed":
        blockers.append("生产尚未推进至「装箱完备 (Packed)」，不可订舱装柜")
    if idx >= SHIPMENT_NODES.index("Loaded"):
        if fulfillment.get("balance_status") != "paid":
            blockers.append("客户 70% 尾款尚未收齐核销，暂不可确认装船")
        if svc == "full_agent":
            missing_hs = [b.get("model", "?") for b in active_bom if not str(b.get("hs_code") or "").strip()]
            if missing_hs:
                blockers.append(f"报关单证未就绪：型号 {', '.join(missing_hs)} 缺少海关 HS 编码")
        if not str(fulfillment.get("vessel_voyage") or "").strip():
            blockers.append("装船前必须录入船名与航次（Vessel / Voyage）")
    if idx >= SHIPMENT_NODES.index("Released") and not str(fulfillment.get("bl_no") or "").strip():
        blockers.append("签发/电放提单前必须录入提单号（B/L No.）")
    return blockers


def validate_rollback(fulfillment: dict[str, Any]) -> str | None:
    ship = fulfillment.get("shipment_status") or "Pending"
    if ship in SHIPMENT_NODES and SHIPMENT_NODES.index(ship) >= SHIPMENT_NODES.index("Loaded"):
        return "货物已装船 (Loaded+)，禁止整单回退"
    if fulfillment.get("deposit_status") == "paid" or fulfillment.get("balance_status") == "paid":
        return "客户款项已核销入账，禁止回退订单（请先走红字冲销）"
    if fulfillment.get("supplier_prepay_status") == "disbursed" or fulfillment.get("supplier_balance_status") == "disbursed":
        return "工厂货款已实际放款，禁止整单回退"
    if fulfillment.get("tax_rebate_status") == "received":
        return "出口退税已入账，禁止整单回退"
    return None


def apply_role_view(order: dict[str, Any], role: str) -> dict[str, Any]:
    """复刻 sinoba profit_isolation：采购跟单不可见客户售价/毛利/买家隐私；门户仅见公开 3 段进度。"""
    out = copy.deepcopy(order)
    f = out.get("fulfillment") or {}
    if role == "portal":
        ship = f.get("shipment_status", "Pending")
        stage = "Arrived" if ship == "Released" else ("Shipped" if ship in ("Loaded", "InTransit") else "Processing")
        return {
            "case_id": out["case_id"], "title": out["title"], "destination": out.get("stage1_sourcing", {}).get("destination_port", ""),
            "public_stage": stage, "etd": f.get("etd", ""), "vessel_voyage": f.get("vessel_voyage", ""),
            "bl_no": f.get("bl_no", ""), "clean_pdf_url": out.get("stage2_doc", {}).get("clean_pdf_url", ""),
            "currency": f.get("currency", "USD"), "order_value_usd": out.get("order_value_usd", 0.0),
            "bom_summary": [{"model": b["model"], "name_zh": b.get("demand", ""), "name_en": b.get("name_en") or b.get("demand", ""), "qty": b["qty"], "unit_zh": b.get("unit", "件"), "unit_en": b.get("unit_en", "PCS")} for b in out.get("stage2_doc", {}).get("extracted_bom", []) if not b.get("not_procured")],
        }
    if is_proc_role(role):
        out["profit_isolated"] = True
        out["order_value_usd"] = None
        out["tracking_token"] = None
        if "workflow" in out:
            out["workflow"]["margin_pct"] = None
        f["deposit_usd"] = None
        f["balance_usd"] = None
        for fl in f.get("freight_lines", []):
            fl["client_usd"] = None
        f["client_target_note"] = ""
        if isinstance(f.get("inquiry_media"), list):
            f["inquiry_media"] = [
                m for m in f["inquiry_media"]
                if m.get("visible_to_procurement", True) or is_proc_role(str(m.get("uploaded_role") or ""))
            ]
        s3 = out.get("stage3_qc") or {}
        # Status-only view: buyer chat, negotiation bottom lines (prices/margins), AI reply drafts and
        # masked previews all carry customer identity or selling prices. Keys are kept (empty) so the
        # frontend renders without special-casing.
        out["stage3_qc"] = {
            "conversation_id": s3.get("conversation_id", ""),
            "customer_name": "海外客户（已隐藏）",
            "scenario_title": "",
            "bottom_lines": "",
            "messages": [],
            "masked_preview": "",
            "masked_pii_count": int(s3.get("masked_pii_count") or 0),
            "guard_status": s3.get("guard_status", "ok"),
            "qc_status": s3.get("qc_status", "skipped"),
            "qc_detail": "",
            "total_score": None,
            "scores": {},
            "replies": [],
            "bad_count": 0,
            "clamped_count": 0,
            "dropped_replies": 0,
            "benchmarks": [],
            "engine_provenance": s3.get("engine_provenance", ""),
        }
    return out
