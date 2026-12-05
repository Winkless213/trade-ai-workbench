# -*- coding: utf-8 -*-
"""TradeFlow 5.0 订单动作引擎：含员工行级归属门禁、采购公海认领池与靶向到人通知。"""
from __future__ import annotations

import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.auth_saas import list_tenant_users
from backend.erp_fulfillment import (
    PRODUCTION_NODES, check_role_permission, is_proc_approver, is_proc_role,
    is_sales_approver, is_sales_role, validate_rollback, validate_shipment_advance,
)
from backend.governance_store import get_kv, push_audit, push_notification, set_kv, update_wallet_balance
from backend.live_ops import validate_pack_bom
from backend.media_intake import clean_media_items
from backend.schema import ExtractedBomItem
from backend.stages.stage3_4 import run_stage4_container_pack
from backend.store import DEFAULT_DB_PATH, can_user_access_order, get_order, update_order


def _num(val: Any, default: float, lo: float, hi: float) -> float:
    """Coerce client input to a finite float clamped to [lo, hi]; falsy/invalid -> default (keeps the
    previous `payload.get(k) or default` semantics)."""
    x = float(default)
    if val:
        try:
            x = float(val)
        except (TypeError, ValueError):
            x = float(default)
        if not math.isfinite(x):
            x = float(default)
    return max(lo, min(hi, x))


def _txt(val: Any, max_len: int) -> str:
    return str(val if val is not None else "").strip()[:max_len]


def _precipitate_supplier_benchmark(
    db_path: Path,
    tid: str,
    case_id: str,
    bom: list[dict[str, Any]],
    supplier_alias: str,
    price_cny: float,
    lead_days: int,
    stage_tag: str = "审定成交",
) -> None:
    """将经主管审定或出运完结的真实工厂含税单价与交期自动沉淀入企业商品供方基准库（按 订单+型号+供方 幂等去重）。"""
    active_bom = [b for b in bom if not b.get("not_procured")]
    if not active_bom or not supplier_alias or price_cny <= 0:
        return
    ps = get_kv("product_suppliers", db_path, tid)
    if not isinstance(ps, list):
        ps = []
    now_ymd = datetime.now(timezone.utc).strftime("%Y-%m-%d")

    items_to_record: list[tuple[str, float, str]] = []
    if stage_tag == "完结出运":
        for b in active_bom:
            bp = float(b.get("unit_price_cny") or 0)
            if bp > 0:
                items_to_record.append((str(b.get("model") or "SKU"), round(bp, 2), str(b.get("supplier_group") or supplier_alias)))
    if not items_to_record:
        # 优先匹配单价最接近的 BOM 行（支持多 SKU 订单精准落库）
        matched = min(active_bom, key=lambda b: abs(float(b.get("unit_price_cny") or 0) - price_cny))
        items_to_record.append((str(matched.get("model") or active_bom[0]["model"]), round(float(price_cny), 2), supplier_alias))

    for model_code, p_cny, sup_name in reversed(items_to_record):
        ps = [
            x for x in ps
            if not (
                isinstance(x, dict)
                and x.get("case_id") == case_id
                and str(x.get("model") or "").upper() == model_code.upper()
                and str(x.get("supplier") or "") == sup_name
            )
        ]
        ps.insert(0, {
            "model": model_code,
            "supplier": sup_name,
            "price_cny": p_cny,
            "lead_days": int(max(1, lead_days)),
            "case_id": case_id,
            "stage_tag": stage_tag,
            "updated_at": now_ymd,
        })
    set_kv("product_suppliers", ps[:60], db_path, tid)


def execute_order_action(case_id: str, user: dict[str, Any], action: str, payload: dict[str, Any], db_path: Path = DEFAULT_DB_PATH) -> tuple[int, dict[str, Any]]:
    role = user["role"]
    tid = user["tenant_id"]
    perm_err = check_role_permission(role, action)
    if perm_err:
        return 403, {"detail": perm_err}
    order = get_order(case_id, db_path)
    if not order or order.get("tenant_id") != tid:
        return 404, {"detail": f"未找到订单：{case_id}"}
    if not can_user_access_order(order, user):
        return 403, {"detail": "您无权查看或操作非本人负责的订单"}

    f = dict(order.get("fulfillment") or {})
    ow = dict(order.get("ownership") or {})
    wf = order["workflow"]
    bom = list(order["stage2_doc"]["extracted_bom"])
    patch: dict[str, Any] = {}

    if action == "claim_order":
        if ow.get("claimed_by_id") and ow["claimed_by_id"] != user["user_id"] and not is_proc_approver(role):
            return 409, {"detail": f"该询盘已被 {ow.get('claimed_by_name')} 认领"}
        f["claimed_by"] = user["name"]
        patch.update({"claimed_by_id": user["user_id"], "claimed_by_name": user["name"], "fulfillment": f, "order_status": "待采购核价"})
        push_notification(db_path, "task", "sales", f"采购已认领：{case_id}", f"{user['name']} 已认领该单并开始寻源", case_id, "1", "normal", tid, ow.get("owner_sales_id", ""))
    elif action == "dispatch_sourcing":
        urg = payload.get("urgency", "normal")
        f["dispatch_urgency"] = urg
        patch.update({"fulfillment": f, "order_status": "待采购核价"})
        push_notification(db_path, "task", "procurement", f"[{urg.upper()}] 询盘派单：{order['title']}", payload.get("note", "请尽快核实工厂底价与交期"), case_id, "1", urg, tid, ow.get("claimed_by_id", ""))
    elif action == "submit_offer":
        if not ow.get("claimed_by_id") and is_proc_role(role):
            patch.update({"claimed_by_id": user["user_id"], "claimed_by_name": user["name"]})
            f["claimed_by"] = user["name"]
        prev_cands = list(order["stage1_sourcing"]["candidates"])
        offer_cny = _num(payload.get("unit_price_cny"), 100.0, 0.01, 10_000_000.0)
        sup_alias = _txt(payload.get("supplier_alias") or "合作工厂", 80)
        auto_approved = is_proc_approver(role)
        offer_status = "approved" if auto_approved else "pending_manager"
        target_model = _txt(payload.get("sku_model") or "", 80)
        # Candidates are rendered in other roles' browsers: coerce numbers, bound strings server-side.
        offer_item = {
            "platform": _txt(payload.get("platform", "线下验厂"), 40), "supplier_alias": sup_alias,
            "sku_model": target_model,
            "title": _txt(payload.get("title", bom[0]["demand"] if bom else "出口成品"), 120), "unit_price_cny": offer_cny,
            "unit_price_usd": round(offer_cny / float(wf["fx_rate"]), 2),
            "moq": int(_num(payload.get("moq"), 50, 1, 10_000_000)), "lead_time_days": int(_num(payload.get("lead_time_days"), 15, 1, 3650)),
            "score": 91, "highlight": True, "note": _txt(payload.get("note") or f"{user['name']} 实盘提交", 300),
            "submitted_by": user["name"], "review_status": offer_status,
        }
        cands = [offer_item] + prev_cands
        # 支持采购回盘时按指定 SKU 精准回填成本与外箱尺重，避免多 SKU 拼单被单一报价一刀切覆盖
        cl = _num(payload.get("carton_l_cm"), 0.0, 0.0, 500.0)
        cw = _num(payload.get("carton_w_cm"), 0.0, 0.0, 500.0)
        ch = _num(payload.get("carton_h_cm"), 0.0, 0.0, 500.0)
        ckg = _num(payload.get("carton_kg"), 0.0, 0.0, 5000.0)
        ppc = int(_num(payload.get("pcs_per_carton"), 0, 0, 1_000_000))
        active_bom_rows = [b for b in bom if not b.get("not_procured")]
        if target_model:
            target_rows = [b for b in active_bom_rows if str(b.get("model") or "").upper() == target_model.upper()]
        elif len(active_bom_rows) <= 1:
            target_rows = active_bom_rows
        else:
            unpriced = [b for b in active_bom_rows if float(b.get("unit_price_cny") or 0) <= 0]
            target_rows = [unpriced[0]] if unpriced else [active_bom_rows[0]]
        had_zero_cost = any(float(b.get("unit_price_cny") or 0) <= 0 for b in target_rows)
        bom_changed = False
        if target_rows and (target_model or had_zero_cost or not prev_cands or cl > 0 or cw > 0 or ch > 0 or ckg > 0 or ppc > 0):
            for b in target_rows:
                if target_model or had_zero_cost or not prev_cands:
                    b["unit_price_cny"] = offer_cny
                    b["supplier_group"] = sup_alias
                    bom_changed = True
                if cl > 0:
                    b["carton_l_cm"] = cl; bom_changed = True
                if cw > 0:
                    b["carton_w_cm"] = cw; bom_changed = True
                if ch > 0:
                    b["carton_h_cm"] = ch; bom_changed = True
                if ckg > 0:
                    b["carton_kg"] = ckg; bom_changed = True
                if ppc > 0:
                    b["pcs_per_carton"] = ppc
                    b["cartons"] = max(1, math.ceil(int(b.get("qty") or 1) / ppc))
                    bom_changed = True
        fac_media = clean_media_items(payload.get("factory_media"), tid, user)
        if fac_media:
            cur_media = list(f.get("inquiry_media") or [])
            for fm in fac_media:
                cur_media.append({**fm, "category": "factory_sample", "visible_to_procurement": True})
            f["inquiry_media"] = cur_media[-60:]
        f["offer_review_status"] = offer_status
        f["offer_reviewed_by"] = user["name"] if auto_approved else ""
        f["offer_review_note"] = ""
        patch["fulfillment"] = f
        if bom_changed:
            pack_err = validate_pack_bom(bom)
            if pack_err:
                return 400, {"detail": pack_err}
            goods_cny = sum(float(b["qty"]) * float(b["unit_price_cny"]) for b in bom if not b.get("not_procured"))
            f["supplier_prepay_cny"] = round(goods_cny * 0.30, 2)
            f["supplier_balance_cny"] = round(goods_cny - f["supplier_prepay_cny"], 2)
            f["tax_rebate_cny"] = round((goods_cny / 1.13) * (float(f.get("tax_rebate_pct", 13.0)) / 100.0), 2)
            usd = round(((goods_cny + float(wf["port_fee_cny"])) / max(0.2, 1.0 - float(wf["margin_pct"]) / 100.0)) / float(wf["fx_rate"]), 2)
            f["deposit_usd"] = round(usd * 0.30, 2)
            f["balance_usd"] = round(usd - f["deposit_usd"], 2)
            patch.update({"bom_items": bom, "order_value_usd": usd, "fulfillment": f, "selected_supplier_idx": 0})
            active_models = [ExtractedBomItem(**b) for b in bom if not b.get("not_procured") and int(b.get("cartons") or 0) > 0]
            if active_models:
                ctype = (order.get("stage4_pack") or {}).get("container_type") or "40GP"
                patch["stage4_pack"] = run_stage4_container_pack(active_models, {"container_type": ctype, "pack_mode": "grouped", "door_reserve_cm": 15.0, "max_segment_weight_kg": 4500.0}).model_dump()
        if auto_approved:
            patch.update({"candidates": cands, "order_status": "采购已回盘"})
            _precipitate_supplier_benchmark(db_path, tid, case_id, bom, sup_alias, offer_cny, offer_item["lead_time_days"], "核定回盘")
            push_notification(db_path, "task", "sales", f"采购已回盘：{case_id}", f"{sup_alias} 报价 ¥{offer_cny:g}（已审定）", case_id, "1", "normal", tid, ow.get("owner_sales_id", ""))
        else:
            patch.update({"candidates": cands, "order_status": "待采购经理审定"})
            push_notification(db_path, "task", "procurement_manager", f"待审定采购回盘：{case_id}", f"{user['name']} 提交了 {sup_alias} 报价 ¥{offer_cny:g}，请复核比价并审定", case_id, "1", "urgent", tid)
    elif action == "approve_offer":
        cands = list(order["stage1_sourcing"]["candidates"])
        if not cands:
            return 400, {"detail": "尚无候选工厂报价可供审定"}
        idx = int(payload.get("supplier_idx", wf.get("selected_supplier_idx", 0)))
        idx = max(0, min(len(cands) - 1, idx))
        chosen = cands[idx]
        chosen_cny = float(chosen["unit_price_cny"])
        base_cny = float(cands[0]["unit_price_cny"]) if cands else chosen_cny
        ratio = chosen_cny / max(1.0, base_cny)
        for i, item in enumerate(cands):
            item["review_status"] = "approved" if i == idx else item.get("review_status", "reviewed")
            item["highlight"] = i == idx
        chosen_sku = str(chosen.get("sku_model") or "").strip().upper()
        for b in bom:
            if not b.get("not_procured"):
                if chosen_sku and str(b.get("model") or "").upper() != chosen_sku:
                    continue
                cur_b = float(b.get("unit_price_cny") or 0)
                b["unit_price_cny"] = round(chosen_cny if (chosen_sku or cur_b <= 0) else cur_b * ratio, 2)
                b["supplier_group"] = chosen["supplier_alias"]
        goods_cny = sum(float(b["qty"]) * float(b["unit_price_cny"]) for b in bom if not b.get("not_procured"))
        f["supplier_prepay_cny"] = round(goods_cny * 0.30, 2)
        f["supplier_balance_cny"] = round(goods_cny - f["supplier_prepay_cny"], 2)
        f["tax_rebate_cny"] = round((goods_cny / 1.13) * (float(f.get("tax_rebate_pct", 13.0)) / 100.0), 2)
        usd = round(((goods_cny + float(wf["port_fee_cny"])) / max(0.2, 1.0 - float(wf["margin_pct"]) / 100.0)) / float(wf["fx_rate"]), 2)
        f["deposit_usd"] = round(usd * 0.30, 2)
        f["balance_usd"] = round(usd - f["deposit_usd"], 2)
        f["offer_review_status"] = "approved"
        f["offer_reviewed_by"] = user["name"]
        f["offer_review_note"] = str(payload.get("note") or "").strip()
        patch.update({"candidates": cands, "selected_supplier_idx": idx, "bom_items": bom, "order_value_usd": usd, "fulfillment": f, "order_status": "采购已回盘（经理已审定）"})
        _precipitate_supplier_benchmark(db_path, tid, case_id, bom, chosen["supplier_alias"], chosen_cny, int(chosen.get("lead_time_days") or 18), "经理审定")
        push_notification(db_path, "task", "sales", f"采购经理已审定回盘：{case_id}", f"{user['name']} 审定供方 {chosen['supplier_alias']}（¥{chosen_cny:g}），可开始对外报价", case_id, "1", "normal", tid, ow.get("owner_sales_id", ""))
    elif action == "reject_offer_internal":
        reason = str(payload.get("reason") or "缺少比价依据或价格偏高，请补充候选工厂重谈").strip()
        f["offer_review_status"] = "rejected"
        f["offer_reviewed_by"] = user["name"]
        f["offer_review_note"] = reason
        patch.update({"fulfillment": f, "order_status": "采购经理退回重谈"})
        push_notification(db_path, "task", "procurement", f"采购经理退回重谈：{case_id}", f"{user['name']}：{reason}", case_id, "1", "urgent", tid, ow.get("claimed_by_id", ""))
    elif action == "request_quote_approval":
        if f.get("offer_review_status") == "pending_manager":
            return 400, {"detail": "采购报价尚待采购经理审定，审定通过后方可申请签发正式 PI"}
        reason = str(payload.get("reason") or "申请签发盖章正式 PI").strip()
        if is_sales_approver(role):
            f["quote_approval_status"] = "approved"
            f["quote_approved_by"] = user["name"]
            f["quote_approval_reason"] = reason
            f["quote_approval_note"] = "主管已核准"
            patch["fulfillment"] = f
        else:
            f["quote_approval_status"] = "pending_manager"
            f["quote_approval_reason"] = reason
            f["quote_approval_note"] = ""
            patch.update({"fulfillment": f, "order_status": "待业务经理复核报价/PI"})
            push_notification(db_path, "task", "sales_manager", f"待复核报价/PI：{case_id}", f"{user['name']} 提交审批：{reason}", case_id, "1", "urgent", tid)
    elif action == "approve_quote":
        f["quote_approval_status"] = "approved"
        f["quote_approved_by"] = user["name"]
        f["quote_approval_note"] = str(payload.get("note") or "复核通过，准予签发").strip()
        patch.update({"fulfillment": f, "order_status": "报价已批准 · 可签发 PI"})
        push_notification(db_path, "task", "sales", f"报价/PI 已批准：{case_id}", f"{user['name']} 已批准该单报价与正式 PI 签发", case_id, "1", "normal", tid, ow.get("owner_sales_id", ""))
    elif action == "reject_quote":
        reason = str(payload.get("reason") or "毛利率或付款条款未达标，请调整后重新提交").strip()
        f["quote_approval_status"] = "rejected"
        f["quote_approved_by"] = user["name"]
        f["quote_approval_note"] = reason
        patch.update({"fulfillment": f, "order_status": "经理退回调价"})
        push_notification(db_path, "task", "sales", f"报价审批退回：{case_id}", f"{user['name']}：{reason}", case_id, "1", "urgent", tid, ow.get("owner_sales_id", ""))
    elif action == "assign_order":
        users_by_id = {u["user_id"]: u for u in list_tenant_users(tid, db_path) if u.get("active")}
        changed_notes: list[str] = []
        if "owner_sales_id" in payload and payload["owner_sales_id"] is not None:
            if not is_sales_approver(role):
                return 403, {"detail": "仅总经理或业务经理可改派负责业务员"}
            target_sid = str(payload["owner_sales_id"]).strip()
            su = users_by_id.get(target_sid)
            if not su or su["role"] not in ("ceo", "sales_manager", "sales"):
                return 400, {"detail": "目标业务负责人不存在或无业务角色权限"}
            patch["owner_sales_id"] = su["user_id"]
            patch["owner_sales_name"] = su["name"]
            changed_notes.append(f"业务负责人→{su['name']}")
            push_notification(db_path, "task", su["role"], f"新指派跟进：{case_id}", f"{user['name']} 将「{order['title']}」指派由您负责跟进", case_id, "1", "normal", tid, su["user_id"])
        if "claimed_by_id" in payload and payload["claimed_by_id"] is not None:
            if not is_proc_approver(role):
                return 403, {"detail": "仅总经理或采购经理可指派采购跟单员"}
            target_pid = str(payload["claimed_by_id"]).strip()
            if target_pid == "":
                f["claimed_by"] = ""
                patch["claimed_by_id"] = ""
                patch["claimed_by_name"] = ""
                patch["fulfillment"] = f
                changed_notes.append("采购→设为待认领")
            else:
                pu = users_by_id.get(target_pid)
                if not pu or pu["role"] not in ("ceo", "procurement_manager", "procurement"):
                    return 400, {"detail": "目标采购负责人不存在或无采购角色权限"}
                f["claimed_by"] = pu["name"]
                patch["claimed_by_id"] = pu["user_id"]
                patch["claimed_by_name"] = pu["name"]
                patch["fulfillment"] = f
                changed_notes.append(f"采购负责人→{pu['name']}")
                push_notification(db_path, "task", pu["role"], f"新指派寻源：{case_id}", f"{user['name']} 将「{order['title']}」指派由您负责寻源核价", case_id, "1", "urgent", tid, pu["user_id"])
        if not changed_notes:
            return 400, {"detail": "请指定要改派的业务或采购负责人"}
    elif action == "select_offer":
        idx = int(payload.get("supplier_idx", 0))
        cands = order["stage1_sourcing"]["candidates"]
        if 0 <= idx < len(cands):
            chosen = cands[idx]
            chosen_cny = float(chosen["unit_price_cny"])
            base_cny = float(cands[0]["unit_price_cny"]) if cands else chosen_cny
            ratio = chosen_cny / max(1.0, base_cny)
            for b in bom:
                if not b.get("not_procured"):
                    cur_b = float(b.get("unit_price_cny") or 0)
                    b["unit_price_cny"] = round(chosen_cny if cur_b <= 0 else cur_b * ratio, 2)
                    b["supplier_group"] = chosen["supplier_alias"]
            goods_cny = sum(float(b["qty"]) * float(b["unit_price_cny"]) for b in bom if not b.get("not_procured"))
            f["supplier_prepay_cny"] = round(goods_cny * 0.30, 2)
            f["supplier_balance_cny"] = round(goods_cny - f["supplier_prepay_cny"], 2)
            f["tax_rebate_cny"] = round((goods_cny / 1.13) * (float(f.get("tax_rebate_pct", 13.0)) / 100.0), 2)
            usd = round(((goods_cny + float(wf["port_fee_cny"])) / max(0.2, 1.0 - float(wf["margin_pct"]) / 100.0)) / float(wf["fx_rate"]), 2)
            f["deposit_usd"] = round(usd * 0.30, 2)
            f["balance_usd"] = round(usd - f["deposit_usd"], 2)
            patch.update({"selected_supplier_idx": idx, "bom_items": bom, "order_value_usd": usd, "fulfillment": f})
            _precipitate_supplier_benchmark(db_path, tid, case_id, bom, chosen["supplier_alias"], chosen_cny, int(chosen.get("lead_time_days") or 18), "优选定标")
    elif action == "add_inquiry_media":
        raw_items = [m for m in (payload.get("items") or []) if isinstance(m, dict) and m.get("url")]
        if not raw_items:
            return 400, {"detail": "请至少上传 1 份图片、视频或文档资料"}
        # Only files uploaded into this tenant's own media folder may be attached (no cross-tenant or
        # arbitrary URLs); metadata is whitelisted and bounded.
        items = clean_media_items(raw_items, tid, user)
        if len(items) != len(raw_items[:30]):
            return 400, {"detail": "附件地址无效：仅可关联本企业上传的资料文件"}
        cur_media = list(f.get("inquiry_media") or [])
        default_cat = "factory_sample" if is_proc_role(role) else _txt(payload.get("category") or "inquiry", 32)
        for raw, m in zip(raw_items, items):
            entry = {**m, "category": _txt(raw.get("category") or default_cat, 32)}
            if is_proc_role(role):
                entry["visible_to_procurement"] = True
            cur_media.append(entry)
        if len(cur_media) > 60:
            return 400, {"detail": "单笔订单附件数量已达上限（60 份）"}
        f["inquiry_media"] = cur_media
        if payload.get("inquiry_requirements") is not None and not is_proc_role(role):
            f["inquiry_requirements"] = _txt(payload["inquiry_requirements"], 4000)
        patch["fulfillment"] = f
    elif action == "toggle_media_visibility":
        mid = str(payload.get("media_id") or "")
        cur_media = list(f.get("inquiry_media") or [])
        for m in cur_media:
            if m.get("id") == mid:
                m["visible_to_procurement"] = not bool(m.get("visible_to_procurement", True))
        f["inquiry_media"] = cur_media
        patch["fulfillment"] = f
    elif action == "remove_inquiry_media":
        mid = str(payload.get("media_id") or "")
        cur_media = list(f.get("inquiry_media") or [])
        kept = []
        for m in cur_media:
            if m.get("id") == mid:
                if is_proc_role(role) and not is_proc_role(str(m.get("uploaded_role") or "")):
                    return 403, {"detail": "采购不可删除业务上传的客户需求资料"}
                continue
            kept.append(m)
        f["inquiry_media"] = kept
        patch["fulfillment"] = f
    elif action == "reject_offer":
        reason = str(payload.get("reason") or "价格偏高，请重新寻源议价").strip()
        f["unlock_reason"] = reason
        patch.update({"fulfillment": f, "order_status": "驳回重报中"})
        push_notification(db_path, "task", "procurement", f"报价被驳回重报：{case_id}", reason, case_id, "1", "urgent", tid, ow.get("claimed_by_id", ""))
    elif action == "toggle_not_procured":
        m = payload.get("model")
        for b in bom:
            if b["model"] == m:
                b["not_procured"] = not bool(b.get("not_procured"))
                b["not_procured_reason"] = payload.get("reason", "客户暂缓采购该项") if b["not_procured"] else ""
        goods_cny = sum(float(b["qty"]) * float(b["unit_price_cny"]) for b in bom if not b.get("not_procured"))
        usd = round(((goods_cny + float(wf["port_fee_cny"])) / max(0.2, 1.0 - float(wf["margin_pct"]) / 100.0)) / float(wf["fx_rate"]), 2)
        sup_pre = round(goods_cny * 0.30, 2)
        f.update({
            "deposit_usd": round(usd * 0.30, 2), "balance_usd": round(usd * 0.70, 2),
            "supplier_prepay_cny": sup_pre, "supplier_balance_cny": round(goods_cny - sup_pre, 2),
            "tax_rebate_cny": round((goods_cny / 1.13) * (float(f.get("tax_rebate_pct", 13.0)) / 100.0), 2),
        })
        patch.update({"bom_items": bom, "order_value_usd": usd, "fulfillment": f})
    elif action == "verify_deposit":
        phase = "balance" if payload.get("phase") == "balance" else "deposit"
        if f.get(f"{phase}_status") == "paid":
            return 400, {"detail": "该笔收款已核销入账，不可重复入账"}
        ref = str(payload.get("ref") or f"TT-{case_id[:6].upper()}").strip()
        amt = float(f["deposit_usd"] if phase == "deposit" else f["balance_usd"])
        cur = f.get("currency", "USD")
        f[f"{phase}_status"] = "paid"
        f[f"{phase}_ref"] = ref
        auto_converted = False
        if f.get("record_stage", "inquiry") != "order":
            f["record_stage"] = "order"
            f["converted_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            f["conversion_trigger"] = "deposit_paid"
            if f.get("service_type") != "freight" and f.get("production_stage") in ("", "not_started"):
                f["production_stage"] = "placed"
            auto_converted = True
        update_wallet_balance(cur, amt, db_path, tid)
        # 双向同步：若从订单页直接点确认到账，自动核销收付款台对应的未认领水单，防重复入账
        if not payload.get("from_slip_sync"):
            slips = get_kv("bank_slips", db_path, tid)
            matched_slip = None
            for s in slips:
                if s.get("status") == "matched":
                    continue
                if s.get("slip_id") == ref:
                    matched_slip = s
                    break
                if s.get("currency") == cur and case_id.lower() in str(s.get("reference") or "").lower():
                    s_amt = float(s.get("amount") or 0)
                    if amt > 0 and abs(s_amt - amt) / amt <= 0.08:
                        matched_slip = s
                        break
            if matched_slip:
                matched_slip.update({"status": "matched", "matched_order_id": case_id, "matched_phase": phase})
                f[f"{phase}_ref"] = matched_slip["slip_id"]
                set_kv("bank_slips", slips, db_path, tid)
        patch.update({"fulfillment": f, "order_status": "定金已到账 · 已转正式单" if (phase == "deposit" and auto_converted) else ("定金已到账" if phase == "deposit" else "尾款已结清")})
        push_notification(db_path, "system", "ceo" if phase == "deposit" else "procurement", f"收汇入账：{case_id} ({phase})", f"水单 {f[f'{phase}_ref']} 已入账 {cur} {amt:,.2f}{'，询盘已自动转为正式订单' if auto_converted else ''}", case_id, "4", "normal", tid, "" if phase == "deposit" else ow.get("claimed_by_id", ""))
    elif action == "convert_to_order":
        if f.get("record_stage") == "order":
            return 400, {"detail": "该记录已是正式订单"}
        trigger = str(payload.get("trigger") or "客户回签 PI / L/C 特批").strip()
        f["record_stage"] = "order"
        f["converted_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        f["conversion_trigger"] = trigger
        f["lost_reason"] = ""
        f["lost_note"] = ""
        if f.get("service_type") != "freight" and f.get("production_stage") in ("", "not_started"):
            f["production_stage"] = "placed"
        patch.update({"fulfillment": f, "order_status": "已转正式订单"})
        push_notification(db_path, "task", "procurement", f"询盘已转正式订单：{case_id}", f"{user['name']} 确认转为正式订单（{trigger}），请按排期跟进", case_id, "4", "normal", tid, ow.get("claimed_by_id", ""))
    elif action == "mark_lost":
        if f.get("deposit_status") == "paid" or f.get("balance_status") == "paid" or f.get("supplier_prepay_status") == "disbursed":
            return 400, {"detail": "已产生实际收款或工厂放款的订单不可标记为丢单"}
        reason = str(payload.get("lost_reason") or "价格偏高").strip()
        note = str(payload.get("lost_note") or "").strip()
        f["record_stage"] = "lost"
        f["lost_reason"] = reason
        f["lost_note"] = note
        f["lost_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        f["lost_review_status"] = "confirmed" if is_sales_approver(role) else "pending_manager"
        patch.update({"fulfillment": f, "order_status": f"已丢单({reason})"})
        if not is_sales_approver(role):
            push_notification(db_path, "task", "sales_manager", f"业务员标记丢单待复核：{case_id}", f"{user['name']} 标记丢单（{reason}），请核查是否可挽回或确认归档", case_id, "1", "urgent", tid)
    elif action == "confirm_lost":
        if f.get("record_stage") != "lost":
            return 400, {"detail": "仅已标记丢单的询盘可执行丢单确认"}
        f["lost_review_status"] = "confirmed"
        f["lost_reviewed_by"] = user["name"]
        patch["fulfillment"] = f
    elif action == "reopen_inquiry":
        if f.get("record_stage") != "lost":
            return 400, {"detail": "仅已丢单归档的询盘可重新激活"}
        f["record_stage"] = "inquiry"
        f["lost_reason"] = ""
        f["lost_note"] = ""
        f["lost_at"] = ""
        f["lost_review_status"] = "none"
        patch.update({"fulfillment": f, "order_status": "重新跟进询盘"})
    elif action == "request_prepay":
        f["supplier_prepay_status"] = "awaiting_ceo_approval"
        f["supplier_prepay_requested_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        patch["fulfillment"] = f
        push_notification(db_path, "task", "ceo", f"请批付工厂预付款：{case_id}", f"金额 ¥{f.get('supplier_prepay_cny', 0):,.2f}", case_id, "4", "urgent", tid)
    elif action == "disburse_prepay":
        if f.get("supplier_prepay_status") == "disbursed":
            return 400, {"detail": "工厂 30% 预付款已放款，不可重复划转"}
        f["supplier_prepay_status"] = "disbursed"
        update_wallet_balance("CNY", -float(f.get("supplier_prepay_cny", 0)), db_path, tid)
        patch.update({"fulfillment": f, "order_status": "工厂排产中"})
        push_notification(db_path, "task", "procurement", f"已批付工厂预付款：{case_id}", f"{user['name']} 已划转工厂 30% 备料款，请跟进排产", case_id, "4", "normal", tid, ow.get("claimed_by_id", ""))
    elif action == "disburse_supplier_balance":
        if f.get("supplier_balance_status") == "disbursed":
            return 400, {"detail": "工厂 70% 货款尾款已结清，不可重复划转"}
        goods_cny = sum(float(b["qty"]) * float(b["unit_price_cny"]) for b in bom if not b.get("not_procured"))
        sup_bal = float(f.get("supplier_balance_cny") or round(goods_cny - float(f.get("supplier_prepay_cny") or round(goods_cny * 0.30, 2)), 2))
        f["supplier_balance_cny"] = round(sup_bal, 2)
        f["supplier_balance_status"] = "disbursed"
        update_wallet_balance("CNY", -sup_bal, db_path, tid)
        patch["fulfillment"] = f
        push_notification(db_path, "task", "procurement", f"工厂尾款已结清：{case_id}", f"{user['name']} 已支付 70% 工厂尾款 ¥{sup_bal:,.2f}，可安排提货装柜", case_id, "4", "normal", tid, ow.get("claimed_by_id", ""))
    elif action == "receive_tax_rebate":
        if f.get("tax_rebate_status") == "received":
            return 400, {"detail": "该单出口退税已入账，不可重复登记"}
        goods_cny = sum(float(b["qty"]) * float(b["unit_price_cny"]) for b in bom if not b.get("not_procured"))
        reb_pct = float(f.get("tax_rebate_pct", 13.0))
        reb_amt = float(f.get("tax_rebate_cny") or round((goods_cny / 1.13) * (reb_pct / 100.0), 2))
        f["tax_rebate_cny"] = round(reb_amt, 2)
        f["tax_rebate_status"] = "received"
        update_wallet_balance("CNY", reb_amt, db_path, tid)
        patch["fulfillment"] = f
        push_notification(db_path, "system", "ceo", f"出口退税到账：{case_id}", f"退税款 ¥{reb_amt:,.2f} 已入人民币账户", case_id, "4", "normal", tid)
    elif action == "advance_production":
        target = payload.get("stage", "scheduled")
        if target in ("qc", "packed") and not str(payload.get("qc_note") or f.get("qc_note") or "").strip():
            return 400, {"detail": "推进至验货(QC)或完箱(Packed)前，必须填写验货结论或打托记录"}
        if payload.get("qc_note"):
            f["qc_note"] = str(payload["qc_note"]).strip()
        if target in PRODUCTION_NODES:
            f["production_stage"] = target
        patch.update({"fulfillment": f, "order_status": "待收尾款装船" if target == "packed" else f"生产中({target})"})
        if target == "packed":
            push_notification(db_path, "task", "sales", f"已完箱请催收尾款：{case_id}", "采购已完成打托入仓，请向客户催收 70% 尾款", case_id, "4", "urgent", tid, ow.get("owner_sales_id", ""))
    elif action == "advance_shipment":
        for k in ("vessel_voyage", "etd", "bl_no", "container_no"):
            if k in payload and payload[k] is not None:
                f[k] = str(payload[k]).strip()
        target = payload.get("shipment_status", f.get("shipment_status", "Booked"))
        blockers = validate_shipment_advance(target, f, bom)
        if blockers:
            return 400, {"detail": "；".join(blockers), "blockers": blockers}
        f["shipment_status"] = target
        patch.update({"fulfillment": f, "order_status": "已电放完结" if target == "Released" else f"海运({target})"})
        if target == "Released":
            cands_rel = order.get("stage1_sourcing", {}).get("candidates") or []
            s_idx = max(0, min(len(cands_rel) - 1, int(wf.get("selected_supplier_idx") or 0))) if cands_rel else 0
            rel_cand = cands_rel[s_idx] if cands_rel else {}
            _precipitate_supplier_benchmark(
                db_path,
                tid,
                case_id,
                bom,
                str(rel_cand.get("supplier_alias") or (bom[0].get("supplier_group") if bom else "合作工厂")),
                float(rel_cand.get("unit_price_cny") or (bom[0].get("unit_price_cny") if bom else 0)),
                int(rel_cand.get("lead_time_days") or 18),
                "完结出运",
            )
    elif action == "rollback_order":
        err = validate_rollback(f)
        if err:
            return 400, {"detail": err}
        f.update({"production_stage": "not_started" if f.get("record_stage") == "inquiry" else "placed", "shipment_status": "Pending", "supplier_prepay_status": "pending"})
        patch.update({"fulfillment": f, "order_status": "已回退待核价"})
    elif action == "post_chat":
        f.setdefault("order_chat", []).append({"role": f"{user['name']} ({role})", "text": _txt(payload.get("text", ""), 2000), "ts": datetime.now(timezone.utc).strftime("%H:%M")})
        f["order_chat"] = f["order_chat"][-200:]
        patch["fulfillment"] = f
        target_r = "procurement" if is_sales_role(role) else "sales"
        target_u = ow.get("claimed_by_id", "") if is_sales_role(role) else ow.get("owner_sales_id", "")
        push_notification(db_path, "chat", target_r, f"订单协同留言：{case_id}", str(payload.get("text", ""))[:40], case_id, "3", "normal", tid, target_u)
    else:
        return 400, {"detail": "不支持的订单操作"}

    push_audit(db_path, f"{user['name']} ({role})", action, case_id, str(payload)[:80], tid)
    updated = update_order(case_id, patch, db_path)
    return 200, updated or {}
