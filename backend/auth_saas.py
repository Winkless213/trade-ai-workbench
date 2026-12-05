# -*- coding: utf-8 -*-
"""TradeFlow 6.0 PostgreSQL 多租户账户、PBKDF2 密码、HMAC 令牌、套餐配额强校验与一次性员工邀请闭环。"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from backend.db import get_session, resolve_database_url
from backend.models import OrderRecord, SaasInvitation, SaasTenant, SaasUser

_LOG = logging.getLogger("tradeflow.auth")
_ROOT = Path(__file__).resolve().parent.parent


def _load_saas_secret() -> bytes:
    """HMAC key for session and buyer-tracking tokens. Never falls back to a static string.

    Order: process env -> project .env -> random per-process key (dev/tests only; tokens then die on
    restart and differ between workers, so production MUST set TRADEFLOW_SAAS_SECRET).
    """
    val = (os.environ.get("TRADEFLOW_SAAS_SECRET") or "").strip()
    if not val:
        env_file = _ROOT / ".env"
        if env_file.is_file():
            for raw in env_file.read_text(encoding="utf-8").splitlines():
                line = raw.strip()
                if line.startswith("TRADEFLOW_SAAS_SECRET=") and not line.startswith("#"):
                    val = line.split("=", 1)[1].strip().strip('"').strip("'")
                    break
    if not val:
        _LOG.warning("TRADEFLOW_SAAS_SECRET is not set; using a random per-process secret (dev/test only). "
                     "Sessions and tracking links will be invalidated on restart.")
        return secrets.token_hex(32).encode("utf-8")
    if len(val) < 32:
        _LOG.warning("TRADEFLOW_SAAS_SECRET is shorter than 32 characters; use a long random value in production.")
    return val.encode("utf-8")


SAAS_SECRET = _load_saas_secret()
DEMO_PASS = "Trade2026!"
MIN_NEW_PASSWORD_LEN = 8
_SAAS_SEEDED: set[str] = set()

PLAN_QUOTAS: dict[str, dict[str, Any]] = {
    "free": {"seat_limit": 3, "order_limit": 20, "label_zh": "免费版", "label_en": "Free"},
    "team": {"seat_limit": 20, "order_limit": 0, "label_zh": "团队版", "label_en": "Team"},
    "enterprise": {"seat_limit": 0, "order_limit": 0, "label_zh": "企业版", "label_en": "Enterprise"},
}

VALID_ROLES: tuple[str, ...] = ("ceo", "sales_manager", "sales", "procurement_manager", "procurement", "finance")

ROLE_DEFAULT_DEPT = {
    "ceo": "总经办与资金审批",
    "sales_manager": "国际业务部",
    "sales": "国际业务部",
    "procurement_manager": "供应链采购跟单部",
    "procurement": "供应链采购跟单部",
    "finance": "财务与单证部",
}


def normalize_plan(plan: str | None) -> str:
    p = str(plan or "free").strip().lower()
    if p in ("enterprise", "pro"):
        return "enterprise"
    if p in ("team", "growth", "growth trial"):
        return "team"
    return "free"


def hash_password(password: str, salt: str | None = None) -> str:
    s = salt or secrets.token_hex(8)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), s.encode("utf-8"), 100_000).hex()
    return f"{s}${dk}"


def verify_password(password: str, stored: str) -> bool:
    if "$" not in stored:
        return False
    s, _ = stored.split("$", 1)
    return hmac.compare_digest(hash_password(password, s), stored)


def _sign_payload(data: dict[str, Any], prefix: str) -> str:
    raw = base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode("utf-8")).decode("ascii").rstrip("=")
    sig = hmac.new(SAAS_SECRET, raw.encode("ascii"), hashlib.sha256).hexdigest()[:24]
    return f"{prefix}_{raw}.{sig}"


def _verify_payload(token: str, prefix: str) -> dict[str, Any] | None:
    if not token.startswith(f"{prefix}_") or "." not in token:
        return None
    raw, sig = token[len(prefix) + 1:].rsplit(".", 1)
    exp_sig = hmac.new(SAAS_SECRET, raw.encode("ascii"), hashlib.sha256).hexdigest()[:24]
    if not hmac.compare_digest(sig, exp_sig):
        return None
    pad = "=" * (-len(raw) % 4)
    try:
        data = json.loads(base64.urlsafe_b64decode(raw + pad).decode("utf-8"))
        if data.get("exp") and time.time() > float(data["exp"]):
            return None
        return data
    except Exception:
        return None


def issue_session_token(user: dict[str, Any]) -> str:
    return _sign_payload({"uid": user["user_id"], "tid": user["tenant_id"], "role": user["role"], "exp": int(time.time()) + 86400 * 7}, "tf5")


def make_tracking_token(tenant_id: str, case_id: str) -> str:
    return _sign_payload({"tid": tenant_id, "cid": case_id}, "trk")


def verify_tracking_token(token: str) -> dict[str, Any] | None:
    return _verify_payload(token, "trk")


def ensure_saas_seeded(db_path: Path | str | None = None) -> None:
    # Runs on most requests; becomes a no-op after the first success in this process (per DB URL).
    db_key = resolve_database_url(db_path)
    if db_key in _SAAS_SEEDED:
        return
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with get_session(db_path) as sess:
        if not sess.get(SaasTenant, "ten-default"):
            sess.add(SaasTenant(
                tenant_id="ten-default",
                name_zh="智单云国际供应链有限公司",
                name_en="TradeFlow International Supply Chain Co., Ltd.",
                plan="enterprise", seat_limit=0, order_limit=0, created_at=now,
            ))
            sess.flush()
        pw: str | None = None  # PBKDF2 is expensive: only hash when a demo user actually needs creating
        seed_users = [
            ("u-lin", "lin@tradeflow.io", "林总 (CEO)", "ceo", "总经办与资金审批"),
            ("u-smgr", "smgr@tradeflow.io", "王经理 (业务总监)", "sales_manager", "国际业务部"),
            ("u-amy", "amy@tradeflow.io", "Amy Lin", "sales", "国际业务一部"),
            ("u-jack", "jack@tradeflow.io", "Jack Wu", "sales", "国际业务二部"),
            ("u-pmgr", "pmgr@tradeflow.io", "李经理 (采购总监)", "procurement_manager", "供应链采购跟单部"),
            ("u-chen", "chen@tradeflow.io", "老陈 (Chen)", "procurement", "供应链采购跟单部"),
            ("u-zhou", "zhou@tradeflow.io", "小周 (Zhou)", "procurement", "供应链采购跟单部"),
            ("u-fin", "fin@tradeflow.io", "陈财务 (Finance)", "finance", "财务与单证部"),
        ]
        for uid, email, name, role, dept in seed_users:
            if not sess.get(SaasUser, uid):
                exists_email = sess.scalar(select(SaasUser).where(func.lower(SaasUser.email) == email.lower()))
                if not exists_email:
                    if pw is None:
                        pw = hash_password(DEMO_PASS)
                    sess.add(SaasUser(user_id=uid, tenant_id="ten-default", email=email, password_hash=pw, name=name, role=role, dept=dept, active=True, created_at=now))
    _SAAS_SEEDED.add(db_key)


def _user_dict(u: SaasUser, t: SaasTenant) -> dict[str, Any]:
    return {
        "user_id": u.user_id, "tenant_id": u.tenant_id, "email": u.email,
        "name": u.name, "role": u.role, "dept": u.dept, "active": bool(u.active),
        "tenant_zh": t.name_zh, "tenant_en": t.name_en, "plan": t.plan,
        "seat_limit": t.seat_limit, "order_limit": t.order_limit,
    }


def authenticate_user(email: str, password: str, db_path: Path | str | None = None) -> dict[str, Any] | None:
    ensure_saas_seeded(db_path)
    with get_session(db_path) as sess:
        u = sess.scalar(select(SaasUser).where(func.lower(SaasUser.email) == email.strip().lower()))
        if not u or not u.active or not verify_password(password, u.password_hash):
            return None
        t = sess.get(SaasTenant, u.tenant_id)
        return _user_dict(u, t) if t else None


def change_user_password(
    user_id: str,
    old_password: str,
    new_password: str,
    db_path: Path | str | None = None,
) -> tuple[int, dict[str, Any]]:
    if not old_password:
        return 400, {"detail": "请输入当前登录密码"}
    if len(new_password) < MIN_NEW_PASSWORD_LEN:
        return 400, {"detail": f"新密码长度不能少于 {MIN_NEW_PASSWORD_LEN} 位"}
    if new_password == old_password:
        return 400, {"detail": "新密码不能与当前密码相同"}
    ensure_saas_seeded(db_path)
    with get_session(db_path) as sess:
        u = sess.get(SaasUser, user_id)
        if not u or not u.active:
            return 404, {"detail": "账号不存在或已停用"}
        if not verify_password(old_password, u.password_hash):
            return 400, {"detail": "当前密码不正确"}
        u.password_hash = hash_password(new_password)
        return 200, {"ok": True}


def resolve_bearer_user(auth_header: str, db_path: Path | str | None = None) -> dict[str, Any] | None:
    if not auth_header or not auth_header.lower().startswith("bearer "):
        return None
    claims = _verify_payload(auth_header.split(" ", 1)[1].strip(), "tf5")
    if not claims:
        return None
    ensure_saas_seeded(db_path)
    with get_session(db_path) as sess:
        u = sess.get(SaasUser, claims["uid"])
        if not u or u.tenant_id != claims["tid"] or not u.active:
            return None
        t = sess.get(SaasTenant, u.tenant_id)
        return _user_dict(u, t) if t else None


def get_tenant_quota_summary(tenant_id: str, db_path: Path | str | None = None) -> dict[str, Any]:
    ensure_saas_seeded(db_path)
    with get_session(db_path) as sess:
        t = sess.get(SaasTenant, tenant_id)
        if not t:
            return {"plan": "free", "seat_limit": 3, "order_limit": 20, "seats_used": 0, "orders_used": 0}
        seats_used = int(sess.scalar(select(func.count(SaasUser.user_id)).where(SaasUser.tenant_id == tenant_id, SaasUser.active.is_(True))) or 0)
        pending_inv = int(sess.scalar(select(func.count(SaasInvitation.invite_id)).where(SaasInvitation.tenant_id == tenant_id, SaasInvitation.status == "pending")) or 0)
        orders_used = int(sess.scalar(select(func.count(OrderRecord.case_id)).where(OrderRecord.tenant_id == tenant_id)) or 0)
        meta = PLAN_QUOTAS.get(normalize_plan(t.plan), PLAN_QUOTAS["free"])
        return {
            "plan": normalize_plan(t.plan),
            "label_zh": meta["label_zh"],
            "label_en": meta["label_en"],
            "seat_limit": int(t.seat_limit),
            "order_limit": int(t.order_limit),
            "seats_used": seats_used,
            "pending_invites": pending_inv,
            "orders_used": orders_used,
            "seat_full": t.seat_limit > 0 and seats_used >= t.seat_limit,
            "order_full": t.order_limit > 0 and orders_used >= t.order_limit,
        }


def check_order_quota(tenant_id: str, db_path: Path | str | None = None) -> str | None:
    q = get_tenant_quota_summary(tenant_id, db_path)
    if q["order_limit"] > 0 and q["orders_used"] >= q["order_limit"]:
        return f"当前「{q['label_zh']}」订单配额已满（{q['orders_used']}/{q['order_limit']}），请前往「设置 -> 套餐与额度」升级至团队版"
    return None


def update_tenant_plan(tenant_id: str, plan: str, db_path: Path | str | None = None) -> dict[str, Any]:
    p = normalize_plan(plan)
    meta = PLAN_QUOTAS[p]
    with get_session(db_path) as sess:
        t = sess.get(SaasTenant, tenant_id)
        if t:
            t.plan = p
            t.seat_limit = meta["seat_limit"]
            t.order_limit = meta["order_limit"]
    return get_tenant_quota_summary(tenant_id, db_path)


_PUBLIC_MAIL_DOMAINS = {
    "gmail.com", "qq.com", "163.com", "126.com", "outlook.com", "hotmail.com",
    "live.com", "icloud.com", "foxmail.com", "sina.com", "yahoo.com", "example.com",
}


def register_tenant_and_ceo(payload: dict[str, Any], db_path: Path | str | None = None) -> tuple[int, dict[str, Any]]:
    ensure_saas_seeded(db_path)
    email = str(payload.get("email") or "").strip().lower()
    password = str(payload.get("password") or "")
    if not email or "@" not in email or len(email) > 254 or len(password) < MIN_NEW_PASSWORD_LEN:
        return 400, {"detail": f"请填写有效邮箱与至少 {MIN_NEW_PASSWORD_LEN} 位登录密码"}
    local_part, _, domain_part = email.partition("@")
    clean_local = (local_part.split("+")[0] or "Admin")[:32]
    domain_stem = (domain_part.split(".")[0] or "").strip()
    default_comp_zh = (
        domain_stem.capitalize()
        if domain_part and domain_part not in _PUBLIC_MAIL_DOMAINS and len(domain_stem) >= 2
        else f"{clean_local} 的工作空间"
    )
    default_comp_en = (
        domain_stem.capitalize()
        if domain_part and domain_part not in _PUBLIC_MAIL_DOMAINS and len(domain_stem) >= 2
        else f"{clean_local} Workspace"
    )
    comp_zh = (str(payload.get("company_name_zh") or "").strip() or default_comp_zh)[:120]
    comp_en = (str(payload.get("company_name_en") or "").strip() or (comp_zh if payload.get("company_name_zh") else default_comp_en))[:120]
    founder = (str(payload.get("founder_name") or "").strip() or clean_local)[:60]
    # Self-service signup always starts on the free plan; the requested plan is ignored (upgrades go
    # through /api/admin/plan by the tenant's own CEO).
    plan = "free"
    qmeta = PLAN_QUOTAS[plan]
    tid = f"ten-{uuid.uuid4().hex[:8]}"
    uid = f"u-{uuid.uuid4().hex[:8]}"
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with get_session(db_path) as sess:
        if sess.scalar(select(SaasUser).where(func.lower(SaasUser.email) == email)):
            return 409, {"detail": "该邮箱已注册账号，请直接登录或更换邮箱"}
        sess.add(SaasTenant(tenant_id=tid, name_zh=comp_zh, name_en=comp_en, plan=plan, seat_limit=qmeta["seat_limit"], order_limit=qmeta["order_limit"], created_at=now))
        sess.flush()
        sess.add(SaasUser(user_id=uid, tenant_id=tid, email=email, password_hash=hash_password(password), name=founder, role="ceo", dept="总经办", active=True, created_at=now))
    user = authenticate_user(email, password, db_path)
    return 200, {"token": issue_session_token(user), "user": user}


def list_tenant_users(tenant_id: str, db_path: Path | str | None = None) -> list[dict[str, Any]]:
    ensure_saas_seeded(db_path)
    with get_session(db_path) as sess:
        rows = sess.scalars(select(SaasUser).where(SaasUser.tenant_id == tenant_id).order_by(SaasUser.created_at.asc(), SaasUser.user_id.asc())).all()
        return [{"user_id": u.user_id, "email": u.email, "name": u.name, "role": u.role, "dept": u.dept, "active": bool(u.active)} for u in rows]


def create_or_toggle_user(tenant_id: str, payload: dict[str, Any], db_path: Path | str | None = None) -> tuple[int, list[dict[str, Any]] | dict[str, Any]]:
    with get_session(db_path) as sess:
        t = sess.get(SaasTenant, tenant_id)
        if not t:
            return 404, {"detail": "企业空间不存在"}
        if payload.get("toggle_user_id"):
            uid = str(payload["toggle_user_id"])
            u = sess.get(SaasUser, uid)
            if u and u.tenant_id == tenant_id:
                if not u.active and t.seat_limit > 0:
                    active_cnt = int(sess.scalar(select(func.count(SaasUser.user_id)).where(SaasUser.tenant_id == tenant_id, SaasUser.active.is_(True))) or 0)
                    if active_cnt >= t.seat_limit:
                        return 402, {"detail": f"成员席位已达套餐上限（{active_cnt}/{t.seat_limit}），请升级套餐后再启用"}
                u.active = not bool(u.active)
            return 200, list_tenant_users(tenant_id, db_path)

        if t.seat_limit > 0:
            active_cnt = int(sess.scalar(select(func.count(SaasUser.user_id)).where(SaasUser.tenant_id == tenant_id, SaasUser.active.is_(True))) or 0)
            if active_cnt >= t.seat_limit:
                return 402, {"detail": f"当前套餐成员席位已满（{active_cnt}/{t.seat_limit}），请前往「设置 -> 套餐与额度」升级至团队版"}

        email = str(payload.get("email") or "").strip().lower()
        name = str(payload.get("name") or "").strip()[:60]
        # NOTE: the admin UI (frontend/app.js) still pre-fills DEMO_PASS when the password box is empty.
        pw = str(payload.get("password") or DEMO_PASS)
        role = payload.get("role") if payload.get("role") in VALID_ROLES else "sales"
        dept = str(payload.get("dept") or ROLE_DEFAULT_DEPT.get(role, "国际业务部")).strip()[:60]
        if not email or "@" not in email or len(email) > 254 or not name:
            return 400, {"detail": "请填写员工姓名与登录邮箱"}
        if len(pw) < MIN_NEW_PASSWORD_LEN:
            return 400, {"detail": f"员工初始密码长度不能少于 {MIN_NEW_PASSWORD_LEN} 位"}
        if sess.scalar(select(SaasUser).where(func.lower(SaasUser.email) == email)):
            return 409, {"detail": "该邮箱已被占用"}
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        sess.add(SaasUser(user_id=f"u-{uuid.uuid4().hex[:8]}", tenant_id=tenant_id, email=email, password_hash=hash_password(pw), name=name, role=role, dept=dept, active=True, created_at=now))
    return 200, list_tenant_users(tenant_id, db_path)


def list_invitations(tenant_id: str, db_path: Path | str | None = None) -> list[dict[str, Any]]:
    with get_session(db_path) as sess:
        rows = sess.scalars(select(SaasInvitation).where(SaasInvitation.tenant_id == tenant_id).order_by(SaasInvitation.created_at.desc())).all()
        return [{
            "invite_id": i.invite_id, "token": i.token, "email": i.email, "role": i.role,
            "dept": i.dept, "invited_by": i.invited_by, "status": i.status,
            "expires_at": i.expires_at, "created_at": i.created_at,
        } for i in rows[:30]]


def create_invitation(tenant_id: str, invited_by: str, payload: dict[str, Any], db_path: Path | str | None = None) -> tuple[int, dict[str, Any]]:
    email = str(payload.get("email") or "").strip().lower()
    role = payload.get("role") if payload.get("role") in VALID_ROLES else "sales"
    dept = str(payload.get("dept") or ROLE_DEFAULT_DEPT.get(role, "国际业务部")).strip()
    if not email or "@" not in email:
        return 400, {"detail": "请输入有效的受邀员工邮箱"}
    with get_session(db_path) as sess:
        t = sess.get(SaasTenant, tenant_id)
        if not t:
            return 404, {"detail": "企业空间不存在"}
        if t.seat_limit > 0:
            active_cnt = int(sess.scalar(select(func.count(SaasUser.user_id)).where(SaasUser.tenant_id == tenant_id, SaasUser.active.is_(True))) or 0)
            if active_cnt >= t.seat_limit:
                return 402, {"detail": f"成员席位已满（{active_cnt}/{t.seat_limit}），请先升级套餐再邀请成员"}
        if sess.scalar(select(SaasUser).where(func.lower(SaasUser.email) == email)):
            return 409, {"detail": "该邮箱已存在账号，无需重复邀请"}
        now_dt = datetime.now(timezone.utc)
        tok = f"inv_{secrets.token_urlsafe(18)}"
        inv = SaasInvitation(
            invite_id=f"iv-{uuid.uuid4().hex[:8]}", tenant_id=tenant_id, token=tok, email=email,
            role=role, dept=dept, invited_by=invited_by, status="pending",
            expires_at=(now_dt + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            created_at=now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        sess.add(inv)
        return 200, {
            "invite_id": inv.invite_id, "token": inv.token, "email": inv.email, "role": inv.role,
            "dept": inv.dept, "status": inv.status, "expires_at": inv.expires_at,
        }


def revoke_invitation(tenant_id: str, invite_id: str, db_path: Path | str | None = None) -> bool:
    with get_session(db_path) as sess:
        inv = sess.get(SaasInvitation, invite_id)
        if not inv or inv.tenant_id != tenant_id:
            return False
        inv.status = "revoked"
        return True


def inspect_invitation(token: str, db_path: Path | str | None = None) -> tuple[int, dict[str, Any]]:
    with get_session(db_path) as sess:
        inv = sess.scalar(select(SaasInvitation).where(SaasInvitation.token == token.strip()))
        if not inv:
            return 404, {"detail": "邀请链接不存在或已失效"}
        t = sess.get(SaasTenant, inv.tenant_id)
        now_s = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        expired = inv.expires_at < now_s
        return 200, {
            "invite_id": inv.invite_id, "email": inv.email, "role": inv.role, "dept": inv.dept,
            "invited_by": inv.invited_by, "status": "expired" if (inv.status == "pending" and expired) else inv.status,
            "tenant_zh": t.name_zh if t else "", "tenant_en": t.name_en if t else "",
        }


def accept_invitation(token: str, payload: dict[str, Any], db_path: Path | str | None = None) -> tuple[int, dict[str, Any]]:
    name = str(payload.get("name") or "").strip()[:60]
    password = str(payload.get("password") or "")
    if not name or len(password) < MIN_NEW_PASSWORD_LEN:
        return 400, {"detail": f"请填写姓名与至少 {MIN_NEW_PASSWORD_LEN} 位登录密码"}
    with get_session(db_path) as sess:
        inv = sess.scalar(select(SaasInvitation).where(SaasInvitation.token == token.strip()))
        if not inv or inv.status != "pending":
            return 400, {"detail": "该邀请链接已使用或已撤销"}
        now_s = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        if inv.expires_at < now_s:
            return 400, {"detail": "邀请链接已过期，请联系管理员重新生成"}
        t = sess.get(SaasTenant, inv.tenant_id)
        if t and t.seat_limit > 0:
            active_cnt = int(sess.scalar(select(func.count(SaasUser.user_id)).where(SaasUser.tenant_id == inv.tenant_id, SaasUser.active.is_(True))) or 0)
            if active_cnt >= t.seat_limit:
                return 402, {"detail": f"企业成员席位已满（{active_cnt}/{t.seat_limit}），请联系管理员升级套餐"}
        if sess.scalar(select(SaasUser).where(func.lower(SaasUser.email) == inv.email.lower())):
            return 409, {"detail": "该邮箱已注册账号"}
        uid = f"u-{uuid.uuid4().hex[:8]}"
        sess.add(SaasUser(user_id=uid, tenant_id=inv.tenant_id, email=inv.email, password_hash=hash_password(password), name=name, role=inv.role, dept=inv.dept, active=True, created_at=now_s))
        inv.status = "accepted"
    user = authenticate_user(inv.email, password, db_path)
    return 200, {"token": issue_session_token(user), "user": user}
