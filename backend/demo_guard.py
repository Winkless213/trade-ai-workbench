# -*- coding: utf-8 -*-
"""TradeFlow 公网作品展示保护层：内置演示账号防篡改、一键复位基线数据与按 IP 滑动窗口 AI 限流。"""
from __future__ import annotations

import os
import shutil
import time
from collections import deque
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request
from sqlalchemy import delete, select

from backend.db import get_session
from backend.governance_store import SEED_GOVERNANCE, set_kv
from backend.models import OrderItemRecord, OrderRecord, QuoteVersionRecord
from backend.store import DEFAULT_DB_PATH, ROOT, ensure_seeded

PROTECTED_DEMO_UIDS: frozenset[str] = frozenset({
    "u-lin", "u-smgr", "u-amy", "u-jack", "u-pmgr", "u-chen", "u-zhou", "u-fin",
})

_AI_BUCKETS: dict[tuple[str, str], deque[float]] = {}


def _read_flag(name: str, default: str = "") -> str:
    val = os.environ.get(name)
    if val is not None and val.strip():
        return val.strip()
    env_file = ROOT / ".env"
    if env_file.is_file():
        prefix = f"{name}="
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and line.startswith(prefix):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return default


def is_demo_protect_enabled() -> bool:
    return _read_flag("TRADEFLOW_DEMO_PROTECT", "false").lower() in ("1", "true", "yes", "on")


_MAX_BUCKET_KEYS = 20_000


def extract_client_ip(request: Request) -> str:
    """Client IP used for rate limiting.

    Cloudflare Tunnel delivers requests from 127.0.0.1/::1 and sets CF-Connecting-IP (overwritten by
    Cloudflare, not client-controllable through the tunnel). Only loopback/in-process peers may supply
    CF-Connecting-IP; if request.client.host is already an external IP (direct socket or proxy-resolved),
    any client-supplied CF-Connecting-IP header is ignored so it cannot be forged to rotate identities.
    """
    peer = (request.client.host if request.client else "") or ""
    if peer in ("127.0.0.1", "::1", "localhost", "testclient"):
        cf_ip = request.headers.get("cf-connecting-ip", "").strip()
        if cf_ip:
            return cf_ip[:64]
    return peer or "unknown"


def clear_rate_limit_buckets() -> None:
    _AI_BUCKETS.clear()


def _limiter_exempt(request: Request, ip: str) -> bool:
    # Only the in-process TestClient peer is exempt (its socket host is the literal "testclient",
    # which no real network peer can produce). Header values never grant an exemption.
    if _read_flag("TRADEFLOW_FORCE_RATE_LIMIT", "false").lower() in ("1", "true", "yes", "on"):
        return False
    peer = (request.client.host if request.client else "") or ""
    return peer == "testclient" and ip == "testclient"


def enforce_rate_limit(request: Request, scope: str, limit: int, window_sec: float, detail: str) -> dict[str, Any]:
    """Generic per-IP sliding-window limiter shared by AI, auth and heavy upload endpoints."""
    ip = extract_client_ip(request)
    if _limiter_exempt(request, ip):
        return {"limited": False, "ip": ip, "remaining": 999}
    now = time.time()
    if len(_AI_BUCKETS) > _MAX_BUCKET_KEYS:
        # Bound memory: drop buckets whose newest hit is older than the longest window (1 h).
        for key in [k for k, dq in _AI_BUCKETS.items() if not dq or (now - dq[-1]) > 3600.0]:
            _AI_BUCKETS.pop(key, None)
    q = _AI_BUCKETS.setdefault((scope, ip), deque())
    while q and (now - q[0]) > window_sec:
        q.popleft()
    if len(q) >= limit:
        retry_after = max(1, int(window_sec - (now - q[0])))
        raise HTTPException(status_code=429, detail=detail.format(limit=limit, minutes=max(1, retry_after // 60)))
    q.append(now)
    return {"limited": True, "ip": ip, "remaining": max(0, limit - len(q)), "limit": limit}


def enforce_ai_rate_limit(request: Request, scope: str = "auth") -> dict[str, Any]:
    """按客户端真实 IP 执行 1 小时滑动窗口限流，防止公网爬虫或恶意脚本刷空 LLM API 额度。"""
    limit = int(_read_flag("TRADEFLOW_AI_PUBLIC_HOURLY_LIMIT" if scope == "public" else "TRADEFLOW_AI_AUTH_HOURLY_LIMIT", "25" if scope == "public" else "90"))
    return enforce_rate_limit(
        request, scope, limit, 3600.0,
        "试用请求较频繁（每小时限 {limit} 次），请在 {minutes} 分钟后重试",
    )


def enforce_auth_rate_limit(request: Request, scope: str = "login") -> dict[str, Any]:
    """Brute-force / signup-spam guard for login, register, invite-accept (per IP, 15-minute window)."""
    defaults = {"login": "20", "register": "5", "invite": "10"}
    limit = int(_read_flag(f"TRADEFLOW_{scope.upper()}_LIMIT_15MIN", defaults.get(scope, "20")))
    return enforce_rate_limit(
        request, f"auth_{scope}", limit, 900.0,
        "请求过于频繁（每 15 分钟限 {limit} 次），请在 {minutes} 分钟后重试",
    )


def enforce_heavy_rate_limit(request: Request, scope: str, hourly_default: int) -> dict[str, Any]:
    """Limiter for CPU/memory heavy endpoints (PDF debrand, public inquiries, webhooks)."""
    limit = int(_read_flag(f"TRADEFLOW_{scope.upper()}_HOURLY_LIMIT", str(hourly_default)))
    return enforce_rate_limit(
        request, scope, limit, 3600.0,
        "请求过于频繁（每小时限 {limit} 次），请在 {minutes} 分钟后重试",
    )


DEMO_TENANT_ID = "ten-default"
DEMO_LOCKED_DETAIL = "示例空间暂不支持修改此项，欢迎免费注册专属企业工作台体验完整功能"


def ensure_not_demo_locked(tenant_id: str) -> None:
    """Demo mode: the shared tenant stays usable but its plan/members/governance cannot be altered."""
    if is_demo_protect_enabled() and tenant_id == DEMO_TENANT_ID:
        raise HTTPException(status_code=403, detail=DEMO_LOCKED_DETAIL)


def reset_default_demo_workspace(db_path: Path | str | None = DEFAULT_DB_PATH) -> dict[str, Any]:
    """将默认演示租户 ten-default 一键恢复至初始 3 笔经典外贸案例与初始资金/水单/标准品状态。"""
    tid = "ten-default"
    with get_session(db_path) as sess:
        user_cids = list(sess.scalars(select(OrderRecord.case_id).where(OrderRecord.tenant_id == tid, OrderRecord.is_user_created.is_(True))).all())
        sess.execute(delete(QuoteVersionRecord).where(QuoteVersionRecord.tenant_id == tid))
        sess.execute(delete(OrderItemRecord).where(OrderItemRecord.tenant_id == tid))
        sess.execute(delete(OrderRecord).where(OrderRecord.tenant_id == tid))
    for cid in user_cids:
        if cid.startswith("ord-"):
            for d in (ROOT / "frontend" / "assets" / "previews" / cid, ROOT / "frontend" / "assets" / "docs" / cid, ROOT / ".cache" / "pdfs" / cid):
                shutil.rmtree(d, ignore_errors=True)
    ensure_seeded(db_path, force=True)
    for k in ("company_settings", "wallets", "bank_slips", "notifications", "memos", "portal_inquiries", "product_suppliers", "standard_catalog", "audit_logs"):
        if k in SEED_GOVERNANCE:
            set_kv(k, SEED_GOVERNANCE[k], db_path, tid)
    return {"ok": True, "removed_temp_orders": len(user_cids), "restored_cases": 3}
