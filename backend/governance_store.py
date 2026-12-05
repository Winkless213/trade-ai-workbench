# -*- coding: utf-8 -*-
"""TradeFlow 6.0 PostgreSQL 关系化企业治理、通知、备忘、资金钱包、银行水单、审计日志与渠道配置。"""
from __future__ import annotations

import copy
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select

from backend.db import get_session
from backend.finance_ledger import DEFAULT_WALLETS, SEED_BANK_SLIPS
from backend.models import AuditLogRecord, BankSlipRecord, GovernanceKV, MemoRecord, NotificationRecord, WalletRecord

DEFAULT_COMPANY_SETTINGS: dict[str, Any] = {
    "company_name_en": "TradeFlow International Supply Chain Co., Ltd.",
    "company_name_zh": "智单云国际供应链有限公司",
    "address_en": "Room 1806, Port Trade Tower, Haishu District, Ningbo, China",
    "tax_id": "CN-91330200MA28X9012K",
    "contact_email": "export@tradeflow-global.com",
    "contact_phone": "+86-574-8799-6088",
    "bank_name": "BANK OF CHINA, NINGBO BRANCH",
    "swift_code": "BKCHCNBJ92A",
    "beneficiary_name": "TRADEFLOW INTERNATIONAL SUPPLY CHAIN CO., LTD.",
    "usd_account": "3752-8091-4420-8801 (USD)",
    "eur_account": "3752-8091-4420-9902 (EUR)",
    "default_deposit_pct": 30,
    "default_tax_rebate_pct": 13.0,
    "min_margin_pct": 18.0,
    "shipping_marks": "N/M\nC/NO. 1-UP\nMADE IN CHINA",
    "seal_text": "TRADEFLOW INT'L SUPPLY CHAIN",
    "signer_name": "Lin, Authorized Director",
    "seal_enabled": True,
}

DEFAULT_CHANNEL_INTEGRATIONS: dict[str, Any] = {
    "email_imap_host": "imap.exmail.qq.com",
    "email_smtp_host": "smtp.exmail.qq.com",
    "email_smtp_port": 465,
    "email_account": "export@tradeflow-global.com",
    "email_smtp_pass": "",
    "email_sync_enabled": False,
    "whatsapp_provider": "evolution_api",
    "whatsapp_base_url": "http://localhost:8080",
    "whatsapp_instance": "tradeflow-sales",
    "whatsapp_api_key": "",
    "whatsapp_webhook_secret": "whsec_tradeflow_demo_2026",
    "whatsapp_enabled": True,
    "last_webhook_at": "",
}

DEFAULT_AI_SETTINGS: dict[str, Any] = {
    "provider_preset": "deepseek",
    "base_url": "https://api.deepseek.com/v1",
    "api_key": "",
    "model": "deepseek-chat",
    "temperature": 0.25,
    "timeout_sec": 28,
    "enabled": True,
}

SEED_GOVERNANCE: dict[str, Any] = {
    "company_settings": DEFAULT_COMPANY_SETTINGS,
    "channel_integrations": DEFAULT_CHANNEL_INTEGRATIONS,
    "ai_settings": DEFAULT_AI_SETTINGS,
    "departments": [
        {"dept_id": "d-exec", "name_zh": "总经办与资金审批", "name_en": "Executive & Treasury", "lead": "林总", "status": "active"},
        {"dept_id": "d-sales1", "name_zh": "国际业务一部", "name_en": "Export Sales I", "lead": "Amy Lin", "status": "active"},
        {"dept_id": "d-sales2", "name_zh": "国际业务二部", "name_en": "Export Sales II", "lead": "Jack Wu", "status": "active"},
        {"dept_id": "d-proc", "name_zh": "供应链采购跟单部", "name_en": "Procurement & Follow-up", "lead": "老陈", "status": "active"},
        {"dept_id": "d-fin", "name_zh": "财务与单证部", "name_en": "Finance & Docs", "lead": "陈财务", "status": "active"},
    ],
    "product_categories": [
        {"code": "CAT-VALVE", "name_zh": "工业流体阀门", "name_en": "Industrial Valves", "default_hs": "8481.80", "rebate_pct": 13.0},
        {"code": "CAT-HOME", "name_zh": "不锈钢日用器皿", "name_en": "Insulated Drinkware", "default_hs": "9617.00", "rebate_pct": 13.0},
        {"code": "CAT-PWR", "name_zh": "锂电储能设备", "name_en": "Portable Power Stations", "default_hs": "8507.60", "rebate_pct": 13.0},
        {"code": "CAT-FRT", "name_zh": "国际海运订舱代理", "name_en": "Ocean Freight Agency", "default_hs": "N/A", "rebate_pct": 0.0},
    ],
    "notices": [
        {"id": "nt-1", "title": "欧盟 CBAM 碳关税与 EN 10204 3.1 材质单年度核查提醒", "level": "important", "date": "2026-12-01"},
        {"id": "nt-2", "title": "年末美西航线舱位收紧，UN38.3 锂电危包证请提前 10 天锁定", "level": "normal", "date": "2026-11-28"},
    ],
    "inspection_rules": [
        {"rule_id": "scan_overdue_memo", "name_zh": "备忘录到期自动提醒扫描", "name_en": "Overdue Memo Reminder Scan", "cron": "0 */30 * * *", "enabled": True, "last_hits": 1},
        {"rule_id": "scan_unpaid_prepay", "name_zh": "超 3 天未批付工厂预付款预警", "name_en": ">3d Pending Prepay Alert", "cron": "0 9 * * *", "enabled": True, "last_hits": 1},
    ],
    "wallets": DEFAULT_WALLETS,
    "bank_slips": SEED_BANK_SLIPS,
    "notifications": [
        {"id": "nf-1", "category": "task", "target_role": "ceo", "target_user_id": "", "urgency": "urgent", "title": "待批付工厂预付款：valve-de-2026", "body": "温州精锻阀门 30% 备料款已超 3 天待总经理审批放款", "order_id": "valve-de-2026", "tab": "4", "unread": True, "time": "10:15"},
        {"id": "nf-2", "category": "task", "target_role": "sales", "target_user_id": "u-amy", "urgency": "normal", "title": "完箱催收尾款：bottle-es-2026", "body": "采购已完成 SGS 验货打托 (Packed)，请向 CasaVerde 催收 70% 尾款", "order_id": "bottle-es-2026", "tab": "4", "unread": True, "time": "09:40"},
        {"id": "nf-3", "category": "system", "target_role": "procurement", "target_user_id": "", "urgency": "normal", "title": "新询盘待认领：power-us-2026", "body": "北美储能电源 450 箱待采购认领，请认领后核实危包交期", "order_id": "power-us-2026", "tab": "1", "unread": True, "time": "昨天"},
    ],
    "memos": [
        {"id": "mm-1", "owner_role": "sales", "owner_user_id": "u-amy", "title": "跟进 Marcus Weber 确认阀门 70% 尾款水单", "due_date": "2026-12-01", "repeat": "daily", "done": False, "order_id": "valve-de-2026"},
        {"id": "mm-2", "owner_role": "procurement", "owner_user_id": "u-chen", "title": "核对宁波港截单时间与商检通关单", "due_date": "2026-12-08", "repeat": "once", "done": False, "order_id": "bottle-es-2026"},
    ],
    "product_suppliers": [
        {"model": "BV-DN80-316", "supplier": "温州华锻阀业", "price_cny": 475.0, "lead_days": 18, "case_id": "hist-valve-2026Q3", "stage_tag": "完结出运"},
        {"model": "FLK-500-316", "supplier": "永康清泉杯业", "price_cny": 28.2, "lead_days": 18, "case_id": "hist-bottle-2026Q3", "stage_tag": "完结出运"},
        {"model": "PS-1000-US", "supplier": "深圳启能储能", "price_cny": 1780.0, "lead_days": 20, "case_id": "hist-power-2026Q2", "stage_tag": "完结出运"},
    ],
    "standard_catalog": [
        {
            "sku_id": "std-valve-dn80",
            "model": "BV-SS316-DN80",
            "demand": "DN80 不锈钢316法兰球阀",
            "name_en": "DN80 SS316 Flanged Ball Valve (PN16)",
            "spec": "CF8M / PTFE Seat / EN 10204 3.1 / CE PED",
            "hs_code": "8481.80",
            "unit": "台",
            "unit_en": "PCS",
            "guide_price_cny": 215.0,
            "supplier_alias": "温州精锻阀门制造厂",
            "moq": 50,
            "lead_time_days": 18,
            "carton_l_cm": 54.0,
            "carton_w_cm": 40.0,
            "carton_h_cm": 36.0,
            "carton_kg": 26.0,
            "pcs_per_carton": 4,
            "valid_until": "2027-06-30",
            "approved_by": "李经理 (采购总监)",
            "active": True,
        },
        {
            "sku_id": "std-flask-500",
            "model": "TF-FLK-316-500",
            "demand": "500ml 316不锈钢真空保温杯",
            "name_en": "500ml SS316 Vacuum Insulated Flask (Gift Box)",
            "spec": "316 Inner / Powder Coating / LFGB & BPA-Free",
            "hs_code": "9617.00",
            "unit": "只",
            "unit_en": "PCS",
            "guide_price_cny": 24.5,
            "supplier_alias": "永康精工杯业直供厂",
            "moq": 500,
            "lead_time_days": 15,
            "carton_l_cm": 48.0,
            "carton_w_cm": 36.0,
            "carton_h_cm": 28.0,
            "carton_kg": 14.5,
            "pcs_per_carton": 24,
            "valid_until": "2027-06-30",
            "approved_by": "李经理 (采购总监)",
            "active": True,
        },
        {
            "sku_id": "std-pwr-2000",
            "model": "PS-LFP-2000W",
            "demand": "2000W 磷酸铁锂商用便携储能电源",
            "name_en": "2000W LiFePO4 Portable Power Station (2048Wh)",
            "spec": "UN38.3 / UL2743 / MSDS / DG Carton",
            "hs_code": "8507.60",
            "unit": "台",
            "unit_en": "SETS",
            "guide_price_cny": 1680.0,
            "supplier_alias": "深圳锂能储能科技厂",
            "moq": 20,
            "lead_time_days": 22,
            "carton_l_cm": 56.0,
            "carton_w_cm": 38.0,
            "carton_h_cm": 40.0,
            "carton_kg": 24.0,
            "pcs_per_carton": 1,
            "valid_until": "2027-06-30",
            "approved_by": "李经理 (采购总监)",
            "active": True,
        },
    ],
    "portal_inquiries": [],
    "audit_logs": [
        {"id": "al-1", "actor": "Amy Lin (sales)", "action": "verify_deposit", "target": "valve-de-2026", "detail": "核销 30% 定金 TT-DE-20261125", "time": "2026-11-25 16:20"},
    ],
}


def _fresh_tenant_default(key: str, tenant_id: str) -> Any:
    if tenant_id == "ten-default":
        return copy.deepcopy(SEED_GOVERNANCE.get(key, []))
    if key == "company_settings":
        return {**DEFAULT_COMPANY_SETTINGS, "company_name_zh": "新入驻外贸企业", "company_name_en": "New Export Enterprise Ltd.", "beneficiary_name": "NEW EXPORT ENTERPRISE LTD."}
    if key == "channel_integrations":
        return {**DEFAULT_CHANNEL_INTEGRATIONS, "whatsapp_webhook_secret": f"whsec_{uuid.uuid4().hex[:12]}"}
    if key == "ai_settings":
        return copy.deepcopy(DEFAULT_AI_SETTINGS)
    if key == "wallets":
        return [{**w, "balance": 0.0} for w in DEFAULT_WALLETS]
    if key in ("product_categories", "inspection_rules"):
        return copy.deepcopy(SEED_GOVERNANCE[key])
    return []


def _ensure_rel_seeded(sess, key: str, tenant_id: str) -> None:
    flag_key = f"{tenant_id}:__seeded_{key}"
    if sess.get(GovernanceKV, flag_key):
        return
    defaults = _fresh_tenant_default(key, tenant_id)
    if key == "wallets":
        for w in defaults:
            sess.add(WalletRecord(tenant_id=tenant_id, currency=w["currency"], name_zh=w["name_zh"], name_en=w["name_en"], balance=float(w["balance"])))
    elif key == "bank_slips":
        for s in defaults:
            sess.add(BankSlipRecord(
                slip_id=s["slip_id"], tenant_id=tenant_id, txn_date=s["txn_date"], payer_name=s["payer_name"],
                currency=s["currency"], amount=float(s["amount"]), reference=s.get("reference", ""),
                status=s.get("status", "unmatched"), matched_order_id=s.get("matched_order_id", ""), matched_phase=s.get("matched_phase", ""),
            ))
    elif key == "notifications":
        base_ts = time.time()
        for idx, n in enumerate(defaults):
            nid = n["id"] if tenant_id == "ten-default" else f"nf-{uuid.uuid4().hex[:6]}"
            sess.add(NotificationRecord(
                id=nid, tenant_id=tenant_id, category=n["category"], target_role=n["target_role"],
                target_user_id=n.get("target_user_id", ""), urgency=n.get("urgency", "normal"),
                title=n["title"], body=n.get("body", ""), order_id=n.get("order_id", ""),
                tab=str(n.get("tab", "1")), unread=bool(n.get("unread", True)),
                time_label=n.get("time", ""), seq_ts=base_ts - idx,
            ))
    elif key == "memos":
        for m in defaults:
            mid = m["id"] if tenant_id == "ten-default" else f"mm-{uuid.uuid4().hex[:6]}"
            sess.add(MemoRecord(
                id=mid, tenant_id=tenant_id, owner_role=m["owner_role"], owner_user_id=m.get("owner_user_id", ""),
                title=m["title"], due_date=m.get("due_date", ""), repeat=m.get("repeat", "once"),
                done=bool(m.get("done", False)), order_id=m.get("order_id", ""),
            ))
    elif key == "audit_logs":
        base_ts = time.time()
        for idx, a in enumerate(defaults):
            aid = a["id"] if tenant_id == "ten-default" else f"al-{uuid.uuid4().hex[:6]}"
            sess.add(AuditLogRecord(
                id=aid, tenant_id=tenant_id, actor=a["actor"], action=a["action"],
                target=a["target"], detail=a.get("detail", ""), time_label=a.get("time", ""), seq_ts=base_ts - idx,
            ))
    sess.add(GovernanceKV(k=flag_key, v={"ok": True}))
    sess.flush()


def get_kv(key: str, db_path: Path | str | None = None, tenant_id: str = "ten-default") -> Any:
    with get_session(db_path) as sess:
        if key == "wallets":
            _ensure_rel_seeded(sess, "wallets", tenant_id)
            rows = sess.scalars(select(WalletRecord).where(WalletRecord.tenant_id == tenant_id).order_by(WalletRecord.id.asc())).all()
            return [{"currency": w.currency, "name_zh": w.name_zh, "name_en": w.name_en, "balance": round(float(w.balance), 2)} for w in rows]
        if key == "bank_slips":
            _ensure_rel_seeded(sess, "bank_slips", tenant_id)
            rows = sess.scalars(select(BankSlipRecord).where(BankSlipRecord.tenant_id == tenant_id).order_by(BankSlipRecord.txn_date.desc(), BankSlipRecord.slip_id.desc())).all()
            return [{
                "slip_id": s.slip_id, "txn_date": s.txn_date, "payer_name": s.payer_name, "currency": s.currency,
                "amount": round(float(s.amount), 2), "reference": s.reference, "status": s.status,
                "matched_order_id": s.matched_order_id, "matched_phase": s.matched_phase,
            } for s in rows]
        if key == "notifications":
            _ensure_rel_seeded(sess, "notifications", tenant_id)
            rows = sess.scalars(select(NotificationRecord).where(NotificationRecord.tenant_id == tenant_id).order_by(NotificationRecord.seq_ts.desc()).limit(50)).all()
            return [{
                "id": n.id, "category": n.category, "target_role": n.target_role, "target_user_id": n.target_user_id,
                "urgency": n.urgency, "title": n.title, "body": n.body, "order_id": n.order_id,
                "tab": n.tab, "unread": bool(n.unread), "time": n.time_label,
            } for n in rows]
        if key == "memos":
            _ensure_rel_seeded(sess, "memos", tenant_id)
            rows = sess.scalars(select(MemoRecord).where(MemoRecord.tenant_id == tenant_id)).all()
            return [{
                "id": m.id, "owner_role": m.owner_role, "owner_user_id": m.owner_user_id, "title": m.title,
                "due_date": m.due_date, "repeat": m.repeat, "done": bool(m.done), "order_id": m.order_id,
            } for m in rows]
        if key == "audit_logs":
            _ensure_rel_seeded(sess, "audit_logs", tenant_id)
            rows = sess.scalars(select(AuditLogRecord).where(AuditLogRecord.tenant_id == tenant_id).order_by(AuditLogRecord.seq_ts.desc()).limit(80)).all()
            return [{"id": a.id, "actor": a.actor, "action": a.action, "target": a.target, "detail": a.detail, "time": a.time_label} for a in rows]

        tk = f"{tenant_id}:{key}"
        row = sess.get(GovernanceKV, tk)
        if row:
            return copy.deepcopy(row.v)
        default = _fresh_tenant_default(key, tenant_id)
        sess.add(GovernanceKV(k=tk, v=default))
        return copy.deepcopy(default)


def set_kv(key: str, val: Any, db_path: Path | str | None = None, tenant_id: str = "ten-default") -> Any:
    with get_session(db_path) as sess:
        if key == "wallets":
            sess.execute(delete(WalletRecord).where(WalletRecord.tenant_id == tenant_id))
            for w in val:
                sess.add(WalletRecord(tenant_id=tenant_id, currency=w["currency"], name_zh=w["name_zh"], name_en=w["name_en"], balance=float(w["balance"])))
            sess.merge(GovernanceKV(k=f"{tenant_id}:__seeded_wallets", v={"ok": True}))
            return val
        if key == "bank_slips":
            sess.execute(delete(BankSlipRecord).where(BankSlipRecord.tenant_id == tenant_id))
            for s in val:
                sess.add(BankSlipRecord(
                    slip_id=s["slip_id"], tenant_id=tenant_id, txn_date=s["txn_date"], payer_name=s["payer_name"],
                    currency=s["currency"], amount=float(s["amount"]), reference=s.get("reference", ""),
                    status=s.get("status", "unmatched"), matched_order_id=s.get("matched_order_id", ""), matched_phase=s.get("matched_phase", ""),
                ))
            sess.merge(GovernanceKV(k=f"{tenant_id}:__seeded_bank_slips", v={"ok": True}))
            return val
        if key == "notifications":
            sess.execute(delete(NotificationRecord).where(NotificationRecord.tenant_id == tenant_id))
            base = time.time()
            for idx, n in enumerate(val[:50]):
                sess.add(NotificationRecord(
                    id=n["id"], tenant_id=tenant_id, category=n["category"], target_role=n["target_role"],
                    target_user_id=n.get("target_user_id", ""), urgency=n.get("urgency", "normal"),
                    title=n["title"], body=n.get("body", ""), order_id=n.get("order_id", ""),
                    tab=str(n.get("tab", "1")), unread=bool(n.get("unread", True)),
                    time_label=n.get("time", ""), seq_ts=base - idx,
                ))
            sess.merge(GovernanceKV(k=f"{tenant_id}:__seeded_notifications", v={"ok": True}))
            return val
        if key == "memos":
            sess.execute(delete(MemoRecord).where(MemoRecord.tenant_id == tenant_id))
            for m in val:
                sess.add(MemoRecord(
                    id=m["id"], tenant_id=tenant_id, owner_role=m["owner_role"], owner_user_id=m.get("owner_user_id", ""),
                    title=m["title"], due_date=m.get("due_date", ""), repeat=m.get("repeat", "once"),
                    done=bool(m.get("done", False)), order_id=m.get("order_id", ""),
                ))
            sess.merge(GovernanceKV(k=f"{tenant_id}:__seeded_memos", v={"ok": True}))
            return val
        if key == "audit_logs":
            sess.execute(delete(AuditLogRecord).where(AuditLogRecord.tenant_id == tenant_id))
            base = time.time()
            for idx, a in enumerate(val[:80]):
                sess.add(AuditLogRecord(
                    id=a["id"], tenant_id=tenant_id, actor=a["actor"], action=a["action"],
                    target=a["target"], detail=a.get("detail", ""), time_label=a.get("time", ""), seq_ts=base - idx,
                ))
            sess.merge(GovernanceKV(k=f"{tenant_id}:__seeded_audit_logs", v={"ok": True}))
            return val

        sess.merge(GovernanceKV(k=f"{tenant_id}:{key}", v=val))
        return val


def update_wallet_balance(currency: str, delta: float, db_path: Path | str | None = None, tenant_id: str = "ten-default") -> float:
    """单事务行锁（PostgreSQL FOR UPDATE）原子增减币种账户余额，避免并发水单核销/付款覆盖丢失。"""
    cur = str(currency or "USD").upper()[:12]
    with get_session(db_path) as sess:
        _ensure_rel_seeded(sess, "wallets", tenant_id)
        stmt = select(WalletRecord).where(WalletRecord.tenant_id == tenant_id, WalletRecord.currency == cur)
        if sess.bind is not None and sess.bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        row = sess.scalars(stmt).first()
        if not row:
            return 0.0
        row.balance = round(float(row.balance) + float(delta), 2)
        sess.flush()
        return row.balance


def init_new_tenant_governance(db_path: Path | str | None, tenant_id: str, comp_zh: str, comp_en: str) -> None:
    cs = {**DEFAULT_COMPANY_SETTINGS, "company_name_zh": comp_zh, "company_name_en": comp_en, "beneficiary_name": comp_en.upper(), "seal_text": comp_en.upper()[:34]}
    set_kv("company_settings", cs, db_path, tenant_id)
    set_kv("channel_integrations", _fresh_tenant_default("channel_integrations", tenant_id), db_path, tenant_id)
    set_kv("wallets", [{**w, "balance": 0.0} for w in DEFAULT_WALLETS], db_path, tenant_id)
    push_audit(db_path, "Founder (ceo)", "register_tenant", tenant_id, f"开通企业工作空间：{comp_zh}", tenant_id)


def push_notification(db_path: Path | str | None, category: str, target_role: str, title: str, body: str, order_id: str = "", tab: str = "1", urgency: str = "normal", tenant_id: str = "ten-default", target_user_id: str = "") -> None:
    now_hm = datetime.now(timezone.utc).strftime("%H:%M")
    with get_session(db_path) as sess:
        _ensure_rel_seeded(sess, "notifications", tenant_id)
        sess.add(NotificationRecord(
            id=f"nf-{uuid.uuid4().hex[:8]}", tenant_id=str(tenant_id)[:64], category=str(category)[:32], target_role=str(target_role)[:32],
            target_user_id=str(target_user_id or "")[:64], urgency=str(urgency or "normal")[:24], title=str(title or "")[:200], body=str(body or "")[:2000], order_id=str(order_id or "")[:64],
            tab=str(tab or "1")[:16], unread=True, time_label=now_hm[:32], seq_ts=time.time(),
        ))


def push_audit(db_path: Path | str | None, actor: str, action: str, target: str, detail: str, tenant_id: str = "ten-default") -> None:
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    with get_session(db_path) as sess:
        _ensure_rel_seeded(sess, "audit_logs", tenant_id)
        sess.add(AuditLogRecord(
            id=f"al-{uuid.uuid4().hex[:8]}", tenant_id=str(tenant_id)[:64], actor=str(actor or "")[:120], action=str(action or "")[:64],
            target=str(target or "")[:120], detail=str(detail or "")[:2000], time_label=ts[:40], seq_ts=time.time(),
        ))
