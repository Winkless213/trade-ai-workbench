# -*- coding: utf-8 -*-
"""复刻 sinoba-erp 的轻量多币种钱袋（FinanceAccount）与银行水单 100 分制智能匹配算法。"""
from __future__ import annotations

from datetime import datetime
from typing import Any

DEFAULT_WALLETS: list[dict[str, Any]] = [
    {"account_id": "wal-usd", "name_zh": "中国银行美金收汇户", "name_en": "BOC USD Export Account", "currency": "USD", "balance": 128450.00},
    {"account_id": "wal-eur", "name_zh": "中国银行欧元收汇户", "name_en": "BOC EUR Export Account", "currency": "EUR", "balance": 64200.00},
    {"account_id": "wal-cny", "name_zh": "基本户人民币结算池", "name_en": "Basic CNY Operating Pool", "currency": "CNY", "balance": 485000.00},
]

SEED_BANK_SLIPS: list[dict[str, Any]] = [
    {
        "slip_id": "BNK-20261201-01",
        "txn_date": "2026-12-01",
        "payer_name": "DE Pipeline GmbH / Marcus Weber",
        "currency": "USD",
        "amount": 29989.40,
        "reference": "BAL 70PCT PI-VALVE-DE-2026 HAMBURG",
        "status": "unmatched",
        "matched_order_id": "",
        "matched_phase": "",
    },
    {
        "slip_id": "BNK-20261201-02",
        "txn_date": "2026-12-01",
        "payer_name": "CasaVerde SL Valencia",
        "currency": "EUR",
        "amount": 39213.30,
        "reference": "INV BOTTLE-ES-2026 FINAL BALANCE",
        "status": "unmatched",
        "matched_order_id": "",
        "matched_phase": "",
    },
    {
        "slip_id": "BNK-20261202-03",
        "txn_date": "2026-12-02",
        "payer_name": "WestCoast Field Rental LLC",
        "currency": "USD",
        "amount": 34953.00,
        "reference": "30% DEPOSIT POWER-US-2026",
        "status": "unmatched",
        "matched_order_id": "",
        "matched_phase": "",
    },
]


def score_slip_against_order(slip: dict[str, Any], order: dict[str, Any]) -> list[dict[str, Any]]:
    """复刻 BizBankTransactionServiceImpl：基础 10 分 + 客户名 50/30 + 单号引用 30 + 日期 15，封顶 100。"""
    if slip.get("status") != "unmatched":
        return []

    f = order.get("fulfillment") or {}
    cid = str(order.get("case_id") or "")
    cust = str(order.get("stage3_qc", {}).get("customer_name") or "")
    payer = str(slip.get("payer_name") or "").lower()
    ref = str(slip.get("reference") or "").lower()

    # 提取客户个人名与括号内公司名
    cust_parts = [p.strip().lower() for p in cust.replace(")", "").split("(") if p.strip()]
    base = 10
    reasons: list[str] = ["待核销候选 +10"]

    if cust_parts and any( len(p) >= 4 and p in payer for p in cust_parts ):
        if len(cust_parts) >= 2 and all(p in payer for p in cust_parts[:2]):
            base += 50
            reasons.append("付款人精确命中客户与公司 +50")
        else:
            base += 35
            reasons.append("付款人命中客户主体名称 +35")

    if cid.lower() in ref or cid.split("-")[0].lower() in ref:
        base += 30
        reasons.append("附言命中订单/发票编号 +30")

    try:
        days_diff = abs((datetime(2026, 12, 2) - datetime.strptime(slip["txn_date"], "%Y-%m-%d")).days)
        if days_diff <= 7:
            base += 15
            reasons.append("7日内近期到账 +15")
        elif days_diff <= 30:
            base += 5
            reasons.append("30日内到账 +5")
    except Exception:
        pass

    score = min(100, base)
    if score < 35:
        return []

    candidates: list[dict[str, Any]] = []
    if f.get("deposit_status") != "paid":
        candidates.append({
            "order_id": cid,
            "order_title": order.get("title", cid),
            "customer_name": cust,
            "phase": "deposit",
            "phase_zh": "30% 定金",
            "phase_en": "30% Deposit",
            "expected_amount": float(f.get("deposit_usd") or 0),
            "currency": f.get("currency", "USD"),
            "score": score + (5 if "dep" in ref or "30%" in ref else 0),
            "reasons": reasons,
        })
    if f.get("balance_status") != "paid":
        candidates.append({
            "order_id": cid,
            "order_title": order.get("title", cid),
            "customer_name": cust,
            "phase": "balance",
            "phase_zh": "70% 尾款",
            "phase_en": "70% Balance",
            "expected_amount": float(f.get("balance_usd") or 0),
            "currency": f.get("currency", "USD"),
            "score": min(100, score + (5 if "bal" in ref or "70" in ref or "final" in ref else 0)),
            "reasons": reasons,
        })
    return candidates


def match_all_slips(slips: list[dict[str, Any]], orders: list[dict[str, Any]]) -> list[dict[str, Any]]:
    enriched: list[dict[str, Any]] = []
    for s in slips:
        matches: list[dict[str, Any]] = []
        for o in orders:
            matches.extend(score_slip_against_order(s, o))
        matches.sort(key=lambda x: x["score"], reverse=True)
        enriched.append({**s, "recommendations": matches[:3]})
    return enriched
