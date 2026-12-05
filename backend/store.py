# -*- coding: utf-8 -*-
"""TradeFlow 6.0 PostgreSQL 订单主表/明细行/报价版本快照存储与行级权限隔离。"""
from __future__ import annotations

import copy
import json
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select

from backend.auth_saas import ensure_saas_seeded, make_tracking_token
from backend.db import get_session, resolve_database_url
from backend.erp_fulfillment import build_default_fulfillment, compute_next_action, resolve_record_stage
from backend.models import OrderItemRecord, OrderRecord, QuoteVersionRecord
from backend.compliance_kb import COMPLIANCE_RULES

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = ROOT / "data" / "workbench.db"
BUNDLE_PATH = FRONTEND_DIR = ROOT / "frontend" / "data" / "showcase_bundle.json"

DEFAULT_STATUS_MAP = {"valve-de-2026": "生产质检中", "bottle-es-2026": "待收尾款装船", "power-us-2026": "公海待认领核价"}
SEED_OWNERS = {
    "valve-de-2026": ("u-amy", "Amy Lin", "u-chen", "老陈 (Chen)"),
    "bottle-es-2026": ("u-amy", "Amy Lin", "u-chen", "老陈 (Chen)"),
    "power-us-2026": ("u-jack", "Jack Wu", "", ""),
}


def _calc_goods_cny(data: dict[str, Any]) -> float:
    bom = data.get("stage2_doc", {}).get("extracted_bom", [])
    return round(sum(float(b.get("qty", 0)) * float(b.get("unit_price_cny", 0)) for b in bom if not b.get("not_procured")), 2)


def _sync_order_items(sess, tenant_id: str, case_id: str, bom: list[dict[str, Any]]) -> None:
    sess.execute(delete(OrderItemRecord).where(OrderItemRecord.case_id == case_id))
    for idx, b in enumerate(bom or [], start=1):
        sess.add(OrderItemRecord(
            tenant_id=tenant_id[:64], case_id=case_id[:64], line_no=idx,
            model=str(b.get("model") or f"SKU-{idx}")[:80],
            demand=str(b.get("demand") or "")[:200],
            name_en=str(b.get("name_en") or b.get("demand") or "")[:200],
            hs_code=str(b.get("hs_code") or "")[:32],
            spec=str(b.get("spec") or "")[:240],
            qty=int(b.get("qty") or 1),
            unit=str(b.get("unit") or "件")[:24],
            unit_en=str(b.get("unit_en") or "PCS")[:24],
            unit_price_cny=float(b.get("unit_price_cny") or 0.0),
            carton_l_cm=float(b.get("carton_l_cm") or 50.0),
            carton_w_cm=float(b.get("carton_w_cm") or 40.0),
            carton_h_cm=float(b.get("carton_h_cm") or 35.0),
            carton_kg=float(b.get("carton_kg") or 15.0),
            pcs_per_carton=int(b.get("pcs_per_carton") or 1),
            cartons=int(b.get("cartons") or 1),
            not_procured=bool(b.get("not_procured", False)),
            supplier_group=str(b.get("supplier_group") or "")[:160],
        ))


def _extract_order_columns(case_id: str, tenant_id: str, data: dict[str, Any], wf: dict[str, Any], ow: dict[str, Any], now: str) -> dict[str, Any]:
    f = data.get("fulfillment") or {}
    s1 = data.get("stage1_sourcing") or {}
    s3 = data.get("stage3_qc") or {}
    return {
        "case_id": case_id[:64],
        "tenant_id": tenant_id[:64],
        "title": str(data.get("title") or "")[:240],
        "service_type": str(f.get("service_type") or "full_agent")[:24],
        "order_status": str(wf.get("order_status") or "待核价")[:64],
        "currency": str(f.get("currency") or "USD")[:12],
        "incoterm": str(f.get("incoterm") or s1.get("incoterm") or "FOB")[:48],
        "buyer_country": str(s1.get("buyer_country") or "")[:80],
        "destination_port": str(s1.get("destination_port") or "")[:80],
        "customer_name": str(s3.get("customer_name") or "")[:160],
        "order_value_usd": float(data.get("order_value_usd") or 0.0),
        "margin_pct": float(wf.get("margin_pct") or 22.0),
        "fx_rate": float(wf.get("fx_rate") or 7.2),
        "port_fee_cny": float(wf.get("port_fee_cny") or 3200.0),
        "selected_supplier_idx": int(wf.get("selected_supplier_idx") or 0),
        "is_user_created": bool(wf.get("is_user_created", False)),
        "owner_sales_id": str(ow.get("owner_sales_id") or "")[:64],
        "owner_sales_name": str(ow.get("owner_sales_name") or "")[:120],
        "claimed_by_id": str(ow.get("claimed_by_id") or "")[:64],
        "claimed_by_name": str(ow.get("claimed_by_name") or "")[:120],
        "production_stage": str(f.get("production_stage") or "not_started")[:32],
        "shipment_status": str(f.get("shipment_status") or "Pending")[:32],
        "deposit_status": str(f.get("deposit_status") or "pending")[:24],
        "balance_status": str(f.get("balance_status") or "pending")[:24],
        "supplier_prepay_status": str(f.get("supplier_prepay_status") or "pending")[:32],
        "case_json": data,
        "updated_at": now[:40],
    }


def insert_order_record(
    case_id: str,
    tenant_id: str,
    data: dict[str, Any],
    wf: dict[str, Any],
    ow: dict[str, Any],
    db_path: Path | str | None = DEFAULT_DB_PATH,
) -> None:
    ensure_saas_seeded(db_path)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    cols = _extract_order_columns(case_id, tenant_id, data, wf, ow, now)
    with get_session(db_path) as sess:
        sess.add(OrderRecord(**cols))
        sess.flush()
        _sync_order_items(sess, tenant_id, case_id, data.get("stage2_doc", {}).get("extracted_bom", []))


from backend.schema import ShowcaseBundle

_COMPLIANCE_RULE_MAP = {r.rule_id: r for r in COMPLIANCE_RULES}


def _refresh_compliance_citations(data: dict[str, Any]) -> bool:
    s1 = data.get("stage1_sourcing") or {}
    changed = False
    for key in ("compliance_grounded", "compliance"):
        comp = s1.get(key)
        if not isinstance(comp, dict):
            continue
        cites = comp.get("citations")
        if not isinstance(cites, list):
            continue
        local_changed = False
        for c in cites:
            if not isinstance(c, dict):
                continue
            rule = _COMPLIANCE_RULE_MAP.get(str(c.get("rule_id") or ""))
            if not rule:
                continue
            if c.get("title") != rule.title or c.get("excerpt") != rule.excerpt:
                c["title"] = rule.title
                c["excerpt"] = rule.excerpt
                local_changed = True
        if local_changed:
            comp["answer"] = (
                f"已命中 {len(cites)} 条合规引文：\n"
                + "\n".join(f"- [{c.get('rule_id', '')}] {c.get('title', '')}：{c.get('excerpt', '')}" for c in cites if isinstance(c, dict))
            )
            changed = True
    return changed
_ORDERS_SEEDED: set[str] = set()
_SEED_LOCK = threading.Lock()
_LEGACY_SEED_TOTALS: dict[str, float] = {"valve-de-2026": 42600.0, "bottle-es-2026": 58400.0, "power-us-2026": 94800.0}


def _calc_live_quote_total(goods_cny: float, margin_pct: float = 22.0, fx_rate: float = 7.2, port_fee_cny: float = 3200.0) -> float:
    return round(((goods_cny + port_fee_cny) / max(0.2, 1.0 - margin_pct / 100.0)) / max(1.0, fx_rate), 2)


def _reconcile_existing_demo_seeds(sess) -> None:
    """Non-destructively repair untouched legacy seed rows in existing DBs (stale totals & inquiry stage)."""
    for cid, legacy_tot in _LEGACY_SEED_TOTALS.items():
        row = sess.get(OrderRecord, cid)
        if not row or row.tenant_id != "ten-default" or row.is_user_created:
            continue
        data = copy.deepcopy(row.case_json or {})
        f = data.setdefault("fulfillment", {})
        changed = False
        if cid == "power-us-2026" and not row.claimed_by_id and row.deposit_status == "pending":
            if row.production_stage == "placed" or f.get("production_stage") == "placed":
                row.production_stage = "not_started"
                f["production_stage"] = "not_started"
                changed = True
            if f.get("claimed_by"):
                f["claimed_by"] = ""
                changed = True
        if abs(float(row.order_value_usd or 0.0) - legacy_tot) < 0.01 and abs(float(row.margin_pct or 0.0) - 22.0) < 0.01 and abs(float(row.fx_rate or 0.0) - 7.2) < 0.01:
            goods = _calc_goods_cny(data)
            if goods > 0:
                live_tot = _calc_live_quote_total(goods, float(row.margin_pct), float(row.fx_rate), float(row.port_fee_cny or 3200.0))
                dep = round(live_tot * 0.30, 2)
                bal = round(live_tot - dep, 2)
                row.order_value_usd = live_tot
                data["order_value_usd"] = live_tot
                f["deposit_usd"] = dep
                f["balance_usd"] = bal
                changed = True
        if _refresh_compliance_citations(data):
            changed = True
        if changed:
            row.case_json = data


def ensure_seeded(db_path: Path | str | None = DEFAULT_DB_PATH, force: bool = False) -> None:
    # Called on nearly every request; after the first successful check per process (per DB URL) it
    # becomes a no-op. reset_default_demo_workspace passes force=True after deleting the seed orders.
    db_key = resolve_database_url(db_path)
    if db_key in _ORDERS_SEEDED and not force:
        return
    with _SEED_LOCK:
        if db_key in _ORDERS_SEEDED and not force:
            return
        ensure_saas_seeded(db_path)
        if not BUNDLE_PATH.is_file():
            return
        with get_session(db_path) as sess:
            cnt = int(sess.scalar(select(func.count(OrderRecord.case_id)).where(OrderRecord.tenant_id == "ten-default")) or 0)
            if cnt > 0:
                _reconcile_existing_demo_seeds(sess)
                _ORDERS_SEEDED.add(db_key)
                return
            bundle = ShowcaseBundle.model_validate(json.loads(BUNDLE_PATH.read_text(encoding="utf-8")))
            now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            for c in bundle.cases:
                st = DEFAULT_STATUS_MAP.get(c.case_id, "待核价")
                sid, sname, pid, pname = SEED_OWNERS.get(c.case_id, ("u-amy", "Amy Lin", "", ""))
                d = c.model_dump()
                _refresh_compliance_citations(d)
                goods = _calc_goods_cny(d)
                fx = float(c.stage1_sourcing.fx_rate_cny_per_usd or 7.2)
                tot = _calc_live_quote_total(goods, 22.0, fx, 3200.0) if goods > 0 else float(c.order_value_usd)
                d["order_value_usd"] = tot
                d["fulfillment"] = build_default_fulfillment(c.case_id, tot, goods)
                wf = {"order_status": st, "margin_pct": 22.0, "fx_rate": fx, "port_fee_cny": 3200.0, "selected_supplier_idx": 0, "is_user_created": False}
                ow = {"owner_sales_id": sid, "owner_sales_name": sname, "claimed_by_id": pid, "claimed_by_name": pname}
                cols = _extract_order_columns(c.case_id, "ten-default", d, wf, ow, now)
                sess.add(OrderRecord(**cols))
                sess.flush()
                _sync_order_items(sess, "ten-default", c.case_id, d.get("stage2_doc", {}).get("extracted_bom", []))
                # 种子首版报价快照 V1
                reb = round(goods * 0.13 / 1.13, 2)
                prof = round(tot - (goods - reb + 3200.0) / fx, 2)
                sess.add(QuoteVersionRecord(
                    tenant_id="ten-default", case_id=c.case_id, version_no=1, note="初始对外报价 V1",
                    created_by=sname, currency=d["fulfillment"]["currency"], margin_pct=22.0, fx_rate=fx,
                    port_fee_cny=3200.0, tax_rebate_pct=13.0, total_usd=tot, profit_usd=prof,
                    snapshot_json={"bom_count": len(d["stage2_doc"]["extracted_bom"]), "goods_cny": goods, "supplier": d["stage1_sourcing"]["candidates"][0]["supplier_alias"] if d["stage1_sourcing"]["candidates"] else ""},
                    created_at=now,
                ))
        _ORDERS_SEEDED.add(db_key)


def _row_to_record(row: OrderRecord) -> dict[str, Any]:
    data = copy.deepcopy(row.case_json)
    if "fulfillment" not in data:
        data["fulfillment"] = build_default_fulfillment(row.case_id, float(data.get("order_value_usd", 0)), _calc_goods_cny(data))
    data["tenant_id"] = row.tenant_id
    data["ownership"] = {
        "owner_sales_id": row.owner_sales_id,
        "owner_sales_name": row.owner_sales_name,
        "claimed_by_id": row.claimed_by_id,
        "claimed_by_name": row.claimed_by_name,
        "in_public_pool": not bool(row.claimed_by_id),
    }
    data["tracking_token"] = make_tracking_token(row.tenant_id, row.case_id)
    data["workflow"] = {
        "order_status": row.order_status, "margin_pct": row.margin_pct, "fx_rate": row.fx_rate,
        "port_fee_cny": row.port_fee_cny, "selected_supplier_idx": row.selected_supplier_idx,
        "is_user_created": bool(row.is_user_created), "updated_at": row.updated_at,
    }
    data["record_stage"] = resolve_record_stage(data)
    data["fulfillment"]["record_stage"] = data["record_stage"]
    data["next_action"] = compute_next_action(data)
    return data


def can_user_access_order(order: dict[str, Any], user: dict[str, Any]) -> bool:
    if order.get("tenant_id", "ten-default") != user["tenant_id"]:
        return False
    role = user["role"]
    if role in ("ceo", "finance", "sales_manager", "procurement_manager"):
        return True
    ow = order.get("ownership") or {}
    if role == "sales":
        return ow.get("owner_sales_id") == user["user_id"]
    if role == "procurement":
        return ow.get("claimed_by_id") in ("", user["user_id"])
    return False


def list_orders(db_path: Path | str | None = DEFAULT_DB_PATH, user: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    ensure_seeded(db_path)
    with get_session(db_path) as sess:
        stmt = select(OrderRecord).order_by(OrderRecord.is_user_created.desc(), OrderRecord.updated_at.desc())
        if user:
            stmt = stmt.where(OrderRecord.tenant_id == user["tenant_id"])
        rows = sess.scalars(stmt).all()
    recs = [_row_to_record(r) for r in rows]
    return [r for r in recs if can_user_access_order(r, user)] if user else recs


def get_order(case_id: str, db_path: Path | str | None = DEFAULT_DB_PATH, user: dict[str, Any] | None = None) -> dict[str, Any] | None:
    ensure_seeded(db_path)
    with get_session(db_path) as sess:
        row = sess.get(OrderRecord, case_id)
    if not row:
        return None
    rec = _row_to_record(row)
    if user and not can_user_access_order(rec, user):
        return None
    return rec


def update_order(case_id: str, patch: dict[str, Any], db_path: Path | str | None = DEFAULT_DB_PATH) -> dict[str, Any] | None:
    ensure_seeded(db_path)
    with get_session(db_path) as sess:
        stmt = select(OrderRecord).where(OrderRecord.case_id == case_id)
        if sess.bind is not None and sess.bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        row = sess.scalars(stmt).first()
        if not row:
            return None
        rec = _row_to_record(row)
        wf = rec.pop("workflow")
        ow = rec.pop("ownership")
        tid = rec.pop("tenant_id", "ten-default")
        rec.pop("next_action", None)
        rec.pop("tracking_token", None)
        for k in ("order_status", "margin_pct", "fx_rate", "port_fee_cny", "selected_supplier_idx"):
            if k in patch and patch[k] is not None:
                wf[k] = patch[k]
        for k in ("owner_sales_id", "owner_sales_name", "claimed_by_id", "claimed_by_name"):
            if k in patch and patch[k] is not None:
                ow[k] = patch[k]
        if "stage2_doc" in patch and isinstance(patch["stage2_doc"], dict):
            prev_bom = rec.get("stage2_doc", {}).get("extracted_bom", [])
            rec.setdefault("stage2_doc", {}).update(patch["stage2_doc"])
            if "extracted_bom" not in patch["stage2_doc"]:
                rec["stage2_doc"]["extracted_bom"] = prev_bom
        if "bom_items" in patch and patch["bom_items"] is not None:
            rec["stage2_doc"]["extracted_bom"] = patch["bom_items"]
        if "stage4_pack" in patch and patch["stage4_pack"]:
            rec["stage4_pack"] = patch["stage4_pack"]
        if "append_message" in patch and patch["append_message"]:
            rec["stage3_qc"]["messages"].append(patch["append_message"])
        if "order_value_usd" in patch and patch["order_value_usd"] is not None:
            rec["order_value_usd"] = float(patch["order_value_usd"])
        if "fulfillment" in patch and isinstance(patch["fulfillment"], dict):
            rec.setdefault("fulfillment", {}).update(patch["fulfillment"])
        if "candidates" in patch and isinstance(patch["candidates"], list):
            rec["stage1_sourcing"]["candidates"] = patch["candidates"]

        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        cols = _extract_order_columns(case_id, tid, rec, wf, ow, now)
        for k, v in cols.items():
            if k != "case_id":
                setattr(row, k, v)
        _sync_order_items(sess, tid, case_id, rec.get("stage2_doc", {}).get("extracted_bom", []))
        sess.flush()
        return _row_to_record(row)


def delete_order(case_id: str, db_path: Path | str | None = DEFAULT_DB_PATH, user: dict[str, Any] | None = None) -> bool:
    rec = get_order(case_id, db_path, user=user)
    if not rec or not rec["workflow"]["is_user_created"]:
        return False
    with get_session(db_path) as sess:
        row = sess.get(OrderRecord, case_id)
        if not row or not row.is_user_created:
            return False
        sess.delete(row)
    if case_id.startswith("ord-"):
        for d in (ROOT / "frontend" / "assets" / "previews" / case_id, ROOT / "frontend" / "assets" / "docs" / case_id, ROOT / ".cache" / "pdfs" / case_id):
            shutil.rmtree(d, ignore_errors=True)
    return True


def list_quote_versions(case_id: str, tenant_id: str, db_path: Path | str | None = DEFAULT_DB_PATH) -> list[dict[str, Any]]:
    with get_session(db_path) as sess:
        rows = sess.scalars(
            select(QuoteVersionRecord)
            .where(QuoteVersionRecord.case_id == case_id, QuoteVersionRecord.tenant_id == tenant_id)
            .order_by(QuoteVersionRecord.version_no.desc())
        ).all()
        return [{
            "id": r.id, "version_no": r.version_no, "note": r.note, "created_by": r.created_by,
            "currency": r.currency, "margin_pct": r.margin_pct, "fx_rate": r.fx_rate,
            "port_fee_cny": r.port_fee_cny, "tax_rebate_pct": r.tax_rebate_pct,
            "total_usd": r.total_usd, "profit_usd": r.profit_usd, "snapshot": r.snapshot_json,
            "created_at": r.created_at,
        } for r in rows]


def save_quote_version(order: dict[str, Any], created_by: str, note: str = "", db_path: Path | str | None = DEFAULT_DB_PATH) -> dict[str, Any]:
    case_id = order["case_id"]
    tid = order.get("tenant_id", "ten-default")
    wf = order["workflow"]
    f = order.get("fulfillment") or {}
    goods = _calc_goods_cny(order)
    fx = max(1.0, float(wf["fx_rate"]))
    reb_pct = float(f.get("tax_rebate_pct", 13.0))
    reb = round(goods * (reb_pct / 100.0) / 1.13, 2)
    port = float(wf["port_fee_cny"])
    tot = float(order.get("order_value_usd") or 0.0)
    prof = round(tot - (goods - reb + port) / fx, 2)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    cands = order.get("stage1_sourcing", {}).get("candidates", [])
    sel_idx = int(wf.get("selected_supplier_idx", 0))
    sup = cands[sel_idx]["supplier_alias"] if 0 <= sel_idx < len(cands) else ""
    with get_session(db_path) as sess:
        max_v = int(sess.scalar(select(func.max(QuoteVersionRecord.version_no)).where(QuoteVersionRecord.case_id == case_id, QuoteVersionRecord.tenant_id == tid)) or 0)
        vno = max_v + 1
        rec = QuoteVersionRecord(
            tenant_id=tid[:64], case_id=case_id[:64], version_no=vno,
            note=(note or f"调价快照 V{vno}").strip()[:240], created_by=str(created_by or "")[:120],
            currency=str(f.get("currency", "USD"))[:12], margin_pct=float(wf["margin_pct"]),
            fx_rate=fx, port_fee_cny=port, tax_rebate_pct=reb_pct,
            total_usd=tot, profit_usd=prof,
            snapshot_json={"bom_count": len([b for b in order["stage2_doc"]["extracted_bom"] if not b.get("not_procured")]), "goods_cny": goods, "supplier": sup},
            created_at=now,
        )
        sess.add(rec)
        sess.flush()
        return {
            "id": rec.id, "version_no": vno, "note": rec.note, "created_by": rec.created_by,
            "currency": rec.currency, "margin_pct": rec.margin_pct, "fx_rate": rec.fx_rate,
            "port_fee_cny": rec.port_fee_cny, "tax_rebate_pct": rec.tax_rebate_pct,
            "total_usd": rec.total_usd, "profit_usd": rec.profit_usd, "snapshot": rec.snapshot_json,
            "created_at": rec.created_at,
        }
