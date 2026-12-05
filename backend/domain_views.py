# -*- coding: utf-8 -*-
"""多租户水单智能对账、行级防撬单客商库自动沉淀与逾期巡检。"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from backend.erp_fulfillment import check_role_permission, is_proc_role, is_sales_approver, resolve_record_stage
from backend.finance_ledger import match_all_slips
from backend.governance_store import get_kv, push_audit, set_kv
from backend.order_actions import execute_order_action
from backend.store import DEFAULT_DB_PATH, list_orders
from backend.trade_tools import parse_bank_slips_csv


EUR_TO_USD_APPROX = 1.09


def _to_usd_equiv(amount: float, currency: str) -> float:
    return amount * EUR_TO_USD_APPROX if str(currency or "USD").upper() == "EUR" else amount


def compute_funnel_metrics(orders: list[dict[str, Any]], role: str) -> dict[str, Any]:
    """统计询盘→正式订单/丢单漏斗、真实成交额（分币种 + 折算美元）与总经理/业务经理转化率排行。"""
    isolated = is_proc_role(role)
    can_see_board = is_sales_approver(role)
    total = len(orders)
    inq_cnt = ord_cnt = lost_cnt = 0
    confirmed_usd = pipeline_usd = 0.0
    confirmed_by_cur: dict[str, float] = {}
    pipeline_by_cur: dict[str, float] = {}
    lost_map: dict[str, int] = {}
    rep_map: dict[str, dict[str, Any]] = {}

    for o in orders:
        st = o.get("record_stage") or resolve_record_stage(o)
        f = o.get("fulfillment") or {}
        ow = o.get("ownership") or {}
        cur = str(f.get("currency") or "USD").upper()
        val = 0.0 if isolated else float(o.get("order_value_usd") or 0.0)
        val_usd = _to_usd_equiv(val, cur)
        if st == "order":
            ord_cnt += 1
            confirmed_usd += val_usd
            if not isolated:
                confirmed_by_cur[cur] = round(confirmed_by_cur.get(cur, 0.0) + val, 2)
        elif st == "lost":
            lost_cnt += 1
            rsn = str(f.get("lost_reason") or "其他原因")
            lost_map[rsn] = lost_map.get(rsn, 0) + 1
        else:
            inq_cnt += 1
            pipeline_usd += val_usd
            if not isolated:
                pipeline_by_cur[cur] = round(pipeline_by_cur.get(cur, 0.0) + val, 2)

        if can_see_board:
            sid = str(ow.get("owner_sales_id") or "unassigned")
            sname = str(ow.get("owner_sales_name") or "未分配")
            r = rep_map.setdefault(sid, {"sales_id": sid, "sales_name": sname, "total": 0, "inquiries": 0, "orders": 0, "lost": 0, "confirmed_usd": 0.0, "confirmed_by_currency": {}})
            r["total"] += 1
            if st == "order":
                r["orders"] += 1
                r["confirmed_usd"] = round(r["confirmed_usd"] + val_usd, 2)
                r["confirmed_by_currency"][cur] = round(r["confirmed_by_currency"].get(cur, 0.0) + val, 2)
            elif st == "lost":
                r["lost"] += 1
            else:
                r["inquiries"] += 1

    conv_rate = round((ord_cnt / total) * 100.0, 1) if total > 0 else 0.0
    by_sales = []
    if can_see_board:
        for r in rep_map.values():
            r["conversion_rate_pct"] = round((r["orders"] / r["total"]) * 100.0, 1) if r["total"] > 0 else 0.0
            by_sales.append(r)
        by_sales.sort(key=lambda x: (-x["conversion_rate_pct"], -x["orders"], -x["confirmed_usd"]))

    lost_reasons = [{"reason": k, "count": v} for k, v in sorted(lost_map.items(), key=lambda kv: -kv[1])]
    return {
        "total_count": total,
        "inquiry_count": inq_cnt,
        "order_count": ord_cnt,
        "lost_count": lost_cnt,
        "conversion_rate_pct": conv_rate,
        "confirmed_order_usd": None if isolated else round(confirmed_usd, 2),
        "pipeline_inquiry_usd": None if isolated else round(pipeline_usd, 2),
        "confirmed_by_currency": None if isolated else confirmed_by_cur,
        "pipeline_by_currency": None if isolated else pipeline_by_cur,
        "lost_reasons": lost_reasons,
        "by_sales": by_sales,
        "profit_isolated": isolated,
    }


def get_finance_overview(user: dict[str, Any], db_path: Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    role = user["role"]
    tid = user["tenant_id"]
    orders = list_orders(db_path, user=user)
    wallets = get_kv("wallets", db_path, tid)
    slips = get_kv("bank_slips", db_path, tid)
    matched = match_all_slips(slips, orders)
    if role == "sales":
        # 业务员仅可见已匹配到本人名下订单的水单候选（防看到其他业务员客户汇款抬头）
        my_ids = {o["case_id"] for o in orders}
        matched = [s for s in matched if s.get("matched_order_id") in my_ids or any(r["order_id"] in my_ids for r in s.get("recommendations", []))]
    net_summary = []
    for o in orders:
        f = o.get("fulfillment") or {}
        fx = float(o["workflow"]["fx_rate"])
        in_usd = (float(f.get("deposit_usd") or 0) if f.get("deposit_status") == "paid" else 0.0) + (float(f.get("balance_usd") or 0) if f.get("balance_status") == "paid" else 0.0)
        out_cny = (float(f.get("supplier_prepay_cny") or 0) if f.get("supplier_prepay_status") == "disbursed" else 0.0) + (float(f.get("supplier_balance_cny") or 0) if f.get("supplier_balance_status") == "disbursed" else 0.0)
        reb_cny = float(f.get("tax_rebate_cny") or 0) if f.get("tax_rebate_status") == "received" else 0.0
        net_cny = round(in_usd * fx + reb_cny - out_cny, 2)
        net_summary.append({"case_id": o["case_id"], "title": o["title"], "currency": f.get("currency", "USD"), "confirmed_in": round(in_usd, 2), "disbursed_cny": round(out_cny, 2), "rebate_cny": round(reb_cny, 2), "net_cash_cny": net_cny})
    if is_proc_role(role):
        return {"wallets": [w for w in wallets if w["currency"] == "CNY"], "slips": [], "net_summary": [], "profit_isolated": True}
    return {"wallets": wallets, "slips": matched, "net_summary": net_summary, "profit_isolated": False}


def verify_bank_slip(user: dict[str, Any], slip_id: str, order_id: str, phase: str, db_path: Path = DEFAULT_DB_PATH) -> tuple[int, dict[str, Any]]:
    err = check_role_permission(user["role"], "verify_deposit")
    if err:
        return 403, {"detail": err}
    tid = user["tenant_id"]
    slips = get_kv("bank_slips", db_path, tid)
    target = next((s for s in slips if s["slip_id"] == slip_id), None)
    if not target:
        return 404, {"detail": f"未找到水单：{slip_id}"}
    if target.get("status") == "matched":
        return 400, {"detail": "该水单已核销入账，不可重复认领"}
    code, res = execute_order_action(order_id, user, "verify_deposit", {"phase": phase, "ref": slip_id, "from_slip_sync": True}, db_path)
    if code != 200:
        return code, res
    target.update({"status": "matched", "matched_order_id": order_id, "matched_phase": phase})
    set_kv("bank_slips", slips, db_path, tid)
    return 200, get_finance_overview(user, db_path)


def import_bank_slips_csv(user: dict[str, Any], csv_text: str, db_path: Path = DEFAULT_DB_PATH) -> tuple[int, dict[str, Any]]:
    if user["role"] not in ("ceo", "finance", "sales_manager", "sales"):
        return 403, {"detail": "仅财务、业务或管理员可导入银行对账单"}
    new_slips, skipped = parse_bank_slips_csv(csv_text)
    if not new_slips:
        return 400, {"detail": f"未解析到有效银行流水行（跳过 {skipped} 行），请检查 CSV 表头"}
    tid = user["tenant_id"]
    existing = get_kv("bank_slips", db_path, tid)
    seen_ids = {s["slip_id"] for s in existing}
    added = 0
    for s in new_slips:
        if s["slip_id"] in seen_ids:
            skipped += 1
            continue
        existing.insert(0, s)
        seen_ids.add(s["slip_id"])
        added += 1
    set_kv("bank_slips", existing, db_path, tid)
    push_audit(db_path, f"{user['name']} ({user['role']})", "import_bank_slips", f"{added} slips", f"CSV 批量导入水单 {added} 条（跳过 {skipped} 条）", tid)
    ov = get_finance_overview(user, db_path)
    ov["import_result"] = {"imported_count": added, "skipped_rows": skipped}
    return 200, ov


def get_master_data(user: dict[str, Any], db_path: Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    role = user["role"]
    tid = user["tenant_id"]
    visible_orders = list_orders(db_path, user=user)
    customers, suppliers, products = {}, {}, {}
    for o in visible_orders:
        cid = o["case_id"]
        if not is_proc_role(role):
            cname = o["stage3_qc"]["customer_name"]
            customers.setdefault(cname, {"name": cname, "owner": o["ownership"]["owner_sales_name"], "country": o["stage1_sourcing"]["buyer_country"], "port": o["stage1_sourcing"]["destination_port"], "orders": 0, "total_usd": 0.0})
            customers[cname]["orders"] += 1
            customers[cname]["total_usd"] = round(customers[cname]["total_usd"] + float(o["order_value_usd"]), 2)
        for c in o["stage1_sourcing"]["candidates"]:
            s = c["supplier_alias"]
            suppliers.setdefault(s, {"name": s, "platform": c["platform"], "lead_days": c["lead_time_days"], "score": c["score"], "quoted_orders": 0})
            suppliers[s]["quoted_orders"] += 1
        for b in o["stage2_doc"]["extracted_bom"]:
            m = b["model"]
            products.setdefault(m, {"model": m, "demand": b["demand"], "name_en": b.get("name_en", ""), "hs_code": b.get("hs_code", ""), "spec": b["spec"], "supplier": b["supplier_group"], "unit_price_cny": b["unit_price_cny"], "last_order": cid})
    return {
        "customers": list(customers.values()),
        "suppliers": list(suppliers.values()),
        "products": list(products.values()),
        "precipitated_history": get_kv("product_suppliers", db_path, tid),
    }


def run_inspection_scan(user: dict[str, Any], db_path: Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    tid = user["tenant_id"]
    rules = get_kv("inspection_rules", db_path, tid)
    memos = get_kv("memos", db_path, tid)
    orders = list_orders(db_path, user=user)
    hits = 0
    for r in rules:
        if not r.get("enabled"):
            continue
        if r["rule_id"] == "scan_overdue_memo":
            cnt = sum(1 for m in memos if not m.get("done") and m.get("due_date", "9999") <= "2026-12-02")
            r["last_hits"] = cnt
            hits += cnt
        elif r["rule_id"] == "scan_unpaid_prepay":
            cnt = sum(1 for o in orders if o.get("fulfillment", {}).get("supplier_prepay_status") == "awaiting_ceo_approval")
            r["last_hits"] = cnt
            hits += cnt
    set_kv("inspection_rules", rules, db_path, tid)
    push_audit(db_path, f"{user['name']} ({user['role']})", "run_inspection", "all", f"巡检命中 {hits} 项提醒", tid)
    return {"rules": rules, "total_hits": hits}
