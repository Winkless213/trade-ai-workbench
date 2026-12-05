# -*- coding: utf-8 -*-
"""TradeFlow 6.0 PostgreSQL 全关系化数据模型（多租户 / 套餐配额 / 邀请链接 / 订单主从 / 报价版本 / 资金流水 / 审计）。"""
from __future__ import annotations

from sqlalchemy import JSON, Boolean, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.db import Base


class SaasTenant(Base):
    __tablename__ = "saas_tenants"

    tenant_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name_zh: Mapped[str] = mapped_column(String(160), nullable=False)
    name_en: Mapped[str] = mapped_column(String(200), nullable=False)
    plan: Mapped[str] = mapped_column(String(32), nullable=False, default="free")
    seat_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    order_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=20)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class SaasUser(Base):
    __tablename__ = "saas_users"
    __table_args__ = (Index("ix_saas_users_tenant", "tenant_id"),)

    user_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("saas_tenants.tenant_id", ondelete="CASCADE"), nullable=False)
    email: Mapped[str] = mapped_column(String(160), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="sales")
    dept: Mapped[str] = mapped_column(String(120), nullable=False, default="国际业务部")
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False, default="")


class SaasInvitation(Base):
    __tablename__ = "saas_invitations"
    __table_args__ = (Index("ix_saas_invites_tenant", "tenant_id"),)

    invite_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("saas_tenants.tenant_id", ondelete="CASCADE"), nullable=False)
    token: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(160), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="sales")
    dept: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    invited_by: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    expires_at: Mapped[str] = mapped_column(String(40), nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class OrderRecord(Base):
    __tablename__ = "orders"
    __table_args__ = (
        Index("ix_orders_tenant_sales", "tenant_id", "owner_sales_id"),
        Index("ix_orders_tenant_buyer", "tenant_id", "claimed_by_id"),
        Index("ix_orders_tenant_status", "tenant_id", "order_status"),
    )

    case_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("saas_tenants.tenant_id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False, default="")
    service_type: Mapped[str] = mapped_column(String(24), nullable=False, default="full_agent")
    order_status: Mapped[str] = mapped_column(String(64), nullable=False, default="待核价")
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    incoterm: Mapped[str] = mapped_column(String(48), nullable=False, default="FOB")
    buyer_country: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    destination_port: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    customer_name: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    order_value_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    margin_pct: Mapped[float] = mapped_column(Float, nullable=False, default=22.0)
    fx_rate: Mapped[float] = mapped_column(Float, nullable=False, default=7.2)
    port_fee_cny: Mapped[float] = mapped_column(Float, nullable=False, default=3200.0)
    selected_supplier_idx: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_user_created: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    owner_sales_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    owner_sales_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    claimed_by_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    claimed_by_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    production_stage: Mapped[str] = mapped_column(String(32), nullable=False, default="not_started")
    shipment_status: Mapped[str] = mapped_column(String(32), nullable=False, default="Pending")
    deposit_status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    balance_status: Mapped[str] = mapped_column(String(24), nullable=False, default="pending")
    supplier_prepay_status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending")
    case_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    updated_at: Mapped[str] = mapped_column(String(40), nullable=False)


class OrderItemRecord(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        Index("ix_order_items_case", "case_id"),
        Index("ix_order_items_tenant_hs", "tenant_id", "hs_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    case_id: Mapped[str] = mapped_column(String(64), ForeignKey("orders.case_id", ondelete="CASCADE"), nullable=False)
    line_no: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    model: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    demand: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    name_en: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    hs_code: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    spec: Mapped[str] = mapped_column(String(240), nullable=False, default="")
    qty: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    unit: Mapped[str] = mapped_column(String(24), nullable=False, default="件")
    unit_en: Mapped[str] = mapped_column(String(24), nullable=False, default="PCS")
    unit_price_cny: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    carton_l_cm: Mapped[float] = mapped_column(Float, nullable=False, default=50.0)
    carton_w_cm: Mapped[float] = mapped_column(Float, nullable=False, default=40.0)
    carton_h_cm: Mapped[float] = mapped_column(Float, nullable=False, default=35.0)
    carton_kg: Mapped[float] = mapped_column(Float, nullable=False, default=15.0)
    pcs_per_carton: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    cartons: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    not_procured: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    supplier_group: Mapped[str] = mapped_column(String(160), nullable=False, default="")


class QuoteVersionRecord(Base):
    __tablename__ = "quote_versions"
    __table_args__ = (Index("ix_quote_versions_case", "tenant_id", "case_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), nullable=False)
    case_id: Mapped[str] = mapped_column(String(64), ForeignKey("orders.case_id", ondelete="CASCADE"), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    note: Mapped[str] = mapped_column(String(240), nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    currency: Mapped[str] = mapped_column(String(12), nullable=False, default="USD")
    margin_pct: Mapped[float] = mapped_column(Float, nullable=False, default=22.0)
    fx_rate: Mapped[float] = mapped_column(Float, nullable=False, default=7.2)
    port_fee_cny: Mapped[float] = mapped_column(Float, nullable=False, default=3200.0)
    tax_rebate_pct: Mapped[float] = mapped_column(Float, nullable=False, default=13.0)
    total_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    profit_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    snapshot_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[str] = mapped_column(String(40), nullable=False)


class WalletRecord(Base):
    __tablename__ = "wallets"
    __table_args__ = (UniqueConstraint("tenant_id", "currency", name="uq_wallet_tenant_currency"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("saas_tenants.tenant_id", ondelete="CASCADE"), nullable=False)
    currency: Mapped[str] = mapped_column(String(12), nullable=False)
    name_zh: Mapped[str] = mapped_column(String(80), nullable=False)
    name_en: Mapped[str] = mapped_column(String(80), nullable=False)
    balance: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)


class BankSlipRecord(Base):
    __tablename__ = "bank_slips"
    __table_args__ = (Index("ix_bank_slips_tenant_status", "tenant_id", "status"),)

    slip_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("saas_tenants.tenant_id", ondelete="CASCADE"), nullable=False)
    txn_date: Mapped[str] = mapped_column(String(32), nullable=False)
    payer_name: Mapped[str] = mapped_column(String(180), nullable=False)
    currency: Mapped[str] = mapped_column(String(12), nullable=False)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    reference: Mapped[str] = mapped_column(String(240), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="unmatched")
    matched_order_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    matched_phase: Mapped[str] = mapped_column(String(32), nullable=False, default="")


class NotificationRecord(Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_tenant_role", "tenant_id", "target_role"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("saas_tenants.tenant_id", ondelete="CASCADE"), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    target_role: Mapped[str] = mapped_column(String(32), nullable=False)
    target_user_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    urgency: Mapped[str] = mapped_column(String(24), nullable=False, default="normal")
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    order_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    tab: Mapped[str] = mapped_column(String(16), nullable=False, default="1")
    unread: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    time_label: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    seq_ts: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)


class MemoRecord(Base):
    __tablename__ = "memos"
    __table_args__ = (Index("ix_memos_tenant_owner", "tenant_id", "owner_user_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("saas_tenants.tenant_id", ondelete="CASCADE"), nullable=False)
    owner_role: Mapped[str] = mapped_column(String(32), nullable=False)
    owner_user_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    due_date: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    repeat: Mapped[str] = mapped_column(String(24), nullable=False, default="once")
    done: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    order_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")


class AuditLogRecord(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_tenant", "tenant_id"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(64), ForeignKey("saas_tenants.tenant_id", ondelete="CASCADE"), nullable=False)
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    target: Mapped[str] = mapped_column(String(120), nullable=False)
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    time_label: Mapped[str] = mapped_column(String(40), nullable=False)
    seq_ts: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)


class GovernanceKV(Base):
    __tablename__ = "governance_kv"

    k: Mapped[str] = mapped_column(String(160), primary_key=True)
    v: Mapped[dict | list] = mapped_column(JSON, nullable=False)
