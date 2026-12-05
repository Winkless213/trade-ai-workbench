# -*- coding: utf-8 -*-
"""TradeFlow 6.0 PostgreSQL 多租户外贸协同 SaaS 后端服务。"""
from __future__ import annotations

import base64
import hmac
import json
import logging
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.ai_engine import (
    ai_audit_order_risks, ai_copilot_chat, ai_draft_sales_reply, ai_parse_inquiry,
    build_inquiry_completeness_check, merge_ai_settings_update, sanitize_ai_settings_for_client, test_ai_connection,
)
from backend.ai_workflow_ext import (
    ai_advise_procurement_negotiation, ai_audit_shipping_bl, ai_generate_factory_rfq, ai_parse_supplier_quote,
)
from backend.auth_saas import (
    accept_invitation, authenticate_user, change_user_password, check_order_quota, create_invitation,
    create_or_toggle_user, ensure_saas_seeded, get_tenant_quota_summary,
    inspect_invitation, issue_session_token, list_invitations, list_tenant_users,
    register_tenant_and_ceo, resolve_bearer_user, revoke_invitation,
    update_tenant_plan, verify_tracking_token,
)
from backend.compliance_kb import query_compliance
from backend.db import db_health_info, db_ping
from backend.demo_guard import (
    PROTECTED_DEMO_UIDS, _read_flag, enforce_ai_rate_limit, enforce_auth_rate_limit, enforce_heavy_rate_limit,
    ensure_not_demo_locked, is_demo_protect_enabled, reset_default_demo_workspace,
)
from backend.domain_views import (
    compute_funnel_metrics, get_finance_overview, get_master_data, import_bank_slips_csv,
    run_inspection_scan, verify_bank_slip,
)
from backend.draft_auditor import audit_sales_draft
from backend.engine_bridge import load_container_engines, load_doc_studio_engines, load_reply_qc_engine
from backend.erp_fulfillment import (
    apply_role_view, check_role_permission, is_proc_approver, is_proc_role, is_sales_approver,
)
from backend.governance_store import get_kv, init_new_tenant_governance, push_audit, push_notification, set_kv
from backend.live_ops import process_uploaded_pdf, simulate_custom_pack, validate_pack_bom
from backend.media_intake import MAX_MEDIA_BYTES, extract_combined_inquiry_text, save_uploaded_media
from backend.order_actions import execute_order_action
from backend.order_creator import compare_container_options, create_user_order
from backend.outbound_channels import dispatch_outbound_reply, merge_channel_settings, sanitize_channel_settings
from backend.pipeline import build_showcase_bundle
from backend.schema import ExtractedBomItem, OrderCase, ShowcaseBundle
from backend.store import (
    DEFAULT_DB_PATH, delete_order, get_order, list_orders,
    list_quote_versions, save_quote_version, update_order,
)
from backend.trade_tools import (
    export_order_xlsx, parse_bom_spreadsheet, parse_inquiry_text, verify_trade_documents,
)

ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT / "frontend"
UPLOAD_ROOT = Path(os.environ.get("TRADEFLOW_UPLOAD_ROOT") or (FRONTEND_DIR / "assets"))
BUNDLE_PATH = FRONTEND_DIR / "data" / "showcase_bundle.json"

MAX_REQUEST_BODY_BYTES = int(float(_read_flag("TRADEFLOW_MAX_BODY_MB", "25")) * 1024 * 1024)
MAX_UPLOAD_FILES = 8
MAX_SETTINGS_BYTES = 64 * 1024


class _BodyTooLarge(HTTPException):
    def __init__(self) -> None:
        super().__init__(status_code=413, detail=f"请求体超过 {MAX_REQUEST_BODY_BYTES // (1024 * 1024)}MB 上限")


async def _send_plain_json(send: Any, status: int, detail: str) -> None:
    body = json.dumps({"detail": detail}, ensure_ascii=False).encode("utf-8")
    await send({"type": "http.response.start", "status": status, "headers": [
        (b"content-type", b"application/json; charset=utf-8"), (b"content-length", str(len(body)).encode("ascii")),
    ]})
    await send({"type": "http.response.body", "body": body})


class BodySizeLimitMiddleware:
    """Reject oversized request bodies before they are buffered in memory.

    Cloudflare Tunnel traffic reaches uvicorn directly (no Nginx client_max_body_size), so the app
    enforces the cap itself: Content-Length is checked up front; chunked/streaming bodies are counted
    while being received and aborted with 413 once they cross the limit."""

    def __init__(self, app: Any, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return
        for k, v in scope.get("headers") or []:
            if k == b"content-length":
                try:
                    declared = int(v)
                except ValueError:
                    await _send_plain_json(send, 400, "Invalid Content-Length")
                    return
                if declared > self.max_bytes:
                    await _send_plain_json(send, 413, _BodyTooLarge().detail)
                    return
        received = 0
        started = False

        async def limited_receive() -> dict[str, Any]:
            nonlocal received
            message = await receive()
            if message.get("type") == "http.request":
                received += len(message.get("body") or b"")
                if received > self.max_bytes:
                    # HTTPException subclass: FastAPI re-raises it from body parsing -> 413 response.
                    raise _BodyTooLarge()
            return message

        async def tracking_send(message: dict[str, Any]) -> None:
            nonlocal started
            if message.get("type") == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _BodyTooLarge as exc:
            if not started:
                await _send_plain_json(send, 413, str(exc.detail))


class SecurityHeadersMiddleware:
    """Baseline hardening headers and static asset Cache-Control policy."""

    _HEADERS = (
        (b"x-content-type-options", b"nosniff"),
        (b"x-frame-options", b"SAMEORIGIN"),
        (b"referrer-policy", b"strict-origin-when-cross-origin"),
    )
    _STATIC_EXTS = (".js", ".css", ".webp", ".svg", ".png", ".jpg", ".jpeg", ".woff2", ".ico")
    _PRIVATE_ASSET_PREFIXES = ("/assets/docs/", "/assets/previews/", "/assets/inquiry_media/")

    def __init__(self, app: Any) -> None:
        self.app = app

    @classmethod
    def _resolve_cache_control(cls, scope: dict[str, Any], status: int, headers: list[tuple[bytes, bytes]]) -> bytes | None:
        if scope.get("method") not in ("GET", "HEAD") or status not in (200, 304):
            return None
        path = scope.get("path") or ""
        if path.startswith("/api/"):
            return None
        if path.startswith(cls._PRIVATE_ASSET_PREFIXES):
            return b"private, no-cache"
        ctype = next((v.decode("latin-1", errors="ignore").lower() for k, v in headers if k.lower() == b"content-type"), "")
        if path == "/" or path.endswith(".html") or ctype.startswith("text/html"):
            return b"no-cache"
        low_path = path.lower()
        if low_path.endswith(cls._STATIC_EXTS):
            qs = (scope.get("query_string") or b"").decode("latin-1", errors="ignore")
            has_ver = any(p.startswith("v=") and len(p) > 2 for p in qs.split("&"))
            return b"public, max-age=31536000, immutable" if has_ver else b"public, max-age=3600"
        return None

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: dict[str, Any]) -> None:
            if message.get("type") == "http.response.start":
                status = int(message.get("status") or 200)
                headers = list(message.get("headers") or [])
                present = {k.lower() for k, _ in headers}
                headers.extend((k, v) for k, v in self._HEADERS if k not in present)
                if b"cache-control" not in present:
                    cc = self._resolve_cache_control(scope, status, headers)
                    if cc is not None:
                        headers.append((b"cache-control", cc))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


_LOG = logging.getLogger("tradeflow.app")

_FORCE_DOCS = _read_flag("TRADEFLOW_ENABLE_DOCS", "false").lower() in ("1", "true", "yes", "on")
_DOCS_ENABLED = _FORCE_DOCS or not is_demo_protect_enabled()
app = FastAPI(
    title="TradeFlow SaaS API", version="6.5.0",
    docs_url="/docs" if _DOCS_ENABLED else None,
    redoc_url="/redoc" if _DOCS_ENABLED else None,
    openapi_url="/openapi.json" if _DOCS_ENABLED else None,
)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.add_middleware(BodySizeLimitMiddleware, max_bytes=MAX_REQUEST_BODY_BYTES)
app.add_middleware(SecurityHeadersMiddleware)


@app.exception_handler(Exception)
async def _unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    _LOG.exception("Unhandled error on %s %s", request.method, request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Internal server error"})


def require_auth(authorization: str = Header(default="")) -> dict[str, Any]:
    user = resolve_bearer_user(authorization, DEFAULT_DB_PATH)
    if not user:
        raise HTTPException(status_code=401, detail="登录状态无效或账号已被停用，请重新登录")
    return user


def optional_user(authorization: str = Header(default="")) -> dict[str, Any] | None:
    """Resolve the bearer user when present; anonymous callers get None (public demo data only)."""
    return resolve_bearer_user(authorization, DEFAULT_DB_PATH) if authorization else None


def _load_bundle() -> ShowcaseBundle:
    if BUNDLE_PATH.is_file():
        return ShowcaseBundle.model_validate(json.loads(BUNDLE_PATH.read_text(encoding="utf-8")))
    return build_showcase_bundle()


def _order_case_from_record(rec: dict[str, Any]) -> OrderCase:
    skip = {"workflow", "fulfillment", "next_action", "profit_isolated", "ownership", "tracking_token", "tenant_id", "record_stage"}
    return OrderCase.model_validate({k: v for k, v in rec.items() if k not in skip})


def _find_case_or_order(case_id: str, user: dict[str, Any] | None = None) -> OrderCase:
    """Tenant-scoped lookup: logged-in users see orders they may access; everyone may read the public
    showcase bundle cases. Anonymous callers never reach tenant orders (previously any tenant's order
    could be read by id)."""
    rec = get_order(case_id, user=user) if user else None
    if rec:
        return _order_case_from_record(rec)
    for case in _load_bundle().cases:
        if case.case_id == case_id:
            return case
    raise HTTPException(status_code=404, detail=f"未找到订单：{case_id}")


class ComplianceReq(BaseModel):
    question: str = Field(min_length=1)
    country_hint: str = ""


class QcGuardReq(BaseModel):
    customer_name: str = "Demo Buyer"
    bottom_lines: str = ""
    messages: list[dict[str, Any]]


class DraftAuditReq(BaseModel):
    draft_text: str = Field(min_length=1)
    bottom_lines: str = ""
    customer_name: str = ""


class PackSimReq(BaseModel):
    container_type: Literal["20GP", "40GP", "40HQ", "45HQ"] = "40GP"
    pack_mode: Literal["grouped", "compact", "auto"] = "grouped"
    door_reserve_cm: float = 15.0
    inject_fault: bool = False
    custom_bom: list[ExtractedBomItem] | None = None
    persist: bool = False


class DebrandUploadReq(BaseModel):
    filename: str = "catalog.pdf"
    pdf_base64: str = Field(min_length=16)
    brand_tokens: list[str] = Field(default_factory=list)
    auto_drop: bool = True


@app.get("/api/health")
def health() -> Any:
    # Public liveness probe: no PG version banner, no cross-tenant counts, no per-request seeding.
    try:
        dialect = db_ping(DEFAULT_DB_PATH)
    except Exception:
        return JSONResponse(status_code=503, content={"status": "error", "version": "6.0.0", "database": {"dialect": "unavailable"}})
    return {"status": "ok", "version": "6.0.0", "database": {"dialect": dialect}}


@app.post("/api/auth/login")
def api_login(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    enforce_auth_rate_limit(request, "login")
    user = authenticate_user(str(payload.get("email") or "")[:254], str(payload.get("password") or "")[:256], DEFAULT_DB_PATH)
    if not user:
        raise HTTPException(status_code=401, detail="邮箱密码错误或该员工账号已被停用")
    return {"token": issue_session_token(user), "user": user}


@app.post("/api/auth/register-tenant")
def api_register_tenant(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    enforce_auth_rate_limit(request, "register")
    code, res = register_tenant_and_ceo(payload, DEFAULT_DB_PATH)
    if code != 200:
        raise HTTPException(status_code=code, detail=res.get("detail", "注册失败"))
    u = res["user"]
    init_new_tenant_governance(DEFAULT_DB_PATH, u["tenant_id"], u["tenant_zh"], u["tenant_en"])
    return res


@app.get("/api/auth/me")
def api_me(user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    return {"user": user, "quota": get_tenant_quota_summary(user["tenant_id"], DEFAULT_DB_PATH)}


@app.post("/api/auth/change-password")
def api_change_password(payload: dict[str, Any], user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    if is_demo_protect_enabled() and user["user_id"] in PROTECTED_DEMO_UIDS:
        raise HTTPException(status_code=403, detail="示例账号不支持修改密码，欢迎在登录页免费创建企业空间体验完整功能")
    code, res = change_user_password(
        user["user_id"],
        str(payload.get("old_password") or ""),
        str(payload.get("new_password") or ""),
        DEFAULT_DB_PATH,
    )
    if code != 200:
        raise HTTPException(status_code=code, detail=res.get("detail", "修改密码失败"))
    push_audit(DEFAULT_DB_PATH, f"{user['name']} ({user['role']})", "change_password", user["email"], "员工自助修改登录密码", user["tenant_id"])
    return res


@app.get("/api/public/invite/{token}")
def api_public_inspect_invite(token: str) -> dict[str, Any]:
    code, res = inspect_invitation(token, DEFAULT_DB_PATH)
    if code != 200:
        raise HTTPException(status_code=code, detail=res.get("detail", "邀请无效"))
    return res


@app.post("/api/public/invite/{token}/accept")
def api_public_accept_invite(token: str, payload: dict[str, Any], request: Request) -> dict[str, Any]:
    enforce_auth_rate_limit(request, "invite")
    code, res = accept_invitation(token, payload, DEFAULT_DB_PATH)
    if code != 200:
        raise HTTPException(status_code=code, detail=res.get("detail", "入职失败"))
    u = res["user"]
    push_audit(DEFAULT_DB_PATH, f"{u['name']} ({u['role']})", "accept_invite", u["email"], "通过一次性邀请链接完成入职", u["tenant_id"])
    return res


@app.get("/api/public/track/{share_token}")
def api_public_track(share_token: str) -> dict[str, Any]:
    claims = verify_tracking_token(share_token)
    if not claims:
        raise HTTPException(status_code=403, detail="Invalid or expired tracking link")
    rec = get_order(claims["cid"])
    if not rec or rec.get("tenant_id") != claims["tid"]:
        raise HTTPException(status_code=404, detail="Order not found")
    view = apply_role_view(rec, "portal")
    cs = get_kv("company_settings", DEFAULT_DB_PATH, claims["tid"])
    view["exporter_name_en"] = cs.get("company_name_en", "TradeFlow Supply Chain")
    view["exporter_name_zh"] = cs.get("company_name_zh", "智单云供应链")
    return view


@app.post("/api/public/track/{share_token}/inquiry")
def api_public_inquiry(share_token: str, payload: dict[str, Any], request: Request) -> dict[str, Any]:
    claims = verify_tracking_token(share_token)
    if not claims:
        raise HTTPException(status_code=403, detail="Invalid tracking link")
    enforce_heavy_rate_limit(request, "public_inquiry", 20)
    rec = get_order(claims["cid"])
    if not rec or rec.get("tenant_id") != claims["tid"]:
        raise HTTPException(status_code=404, detail="Order not found")
    tid = claims["tid"]
    owner_uid = rec.get("ownership", {}).get("owner_sales_id", "")
    inqs = get_kv("portal_inquiries", DEFAULT_DB_PATH, tid)
    if not isinstance(inqs, list):
        inqs = []
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    item = {
        "id": f"inq-{uuid.uuid4().hex[:6]}",
        "buyer": str(payload.get("buyer") or rec.get("stage3_qc", {}).get("customer_name") or "Buyer").strip()[:120],
        "product": str(payload.get("product") or "").strip()[:300],
        "qty": str(payload.get("qty") or "100").strip()[:40],
        "ref_order": rec["case_id"],
        "ref_title": rec.get("title", rec["case_id"]),
        "destination_port": rec.get("stage1_sourcing", {}).get("destination_port", "Hamburg"),
        "buyer_country": rec.get("stage1_sourcing", {}).get("buyer_country", "Germany / EU"),
        "currency": rec.get("fulfillment", {}).get("currency", "USD"),
        "owner_sales_id": owner_uid,
        "status": "new",
        "converted_order_id": "",
        "ts": now_str,
    }
    inqs.insert(0, item)
    set_kv("portal_inquiries", inqs[:200], DEFAULT_DB_PATH, tid)
    push_notification(DEFAULT_DB_PATH, "task", "sales", f"买家外链新询盘：{item['buyer']}", f"来自 {rec['case_id']} 外链：{item['product']} ({item['qty']})", rec["case_id"], "1", "urgent", tid, owner_uid)
    return {"ok": True, "inquiry": item}


@app.get("/api/portal-inquiries")
def api_list_portal_inquiries(user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    if is_proc_role(user["role"]):
        return {"inquiries": []}
    inqs = get_kv("portal_inquiries", DEFAULT_DB_PATH, user["tenant_id"])
    if user["role"] == "sales":
        inqs = [x for x in inqs if x.get("owner_sales_id", "") in ("", user["user_id"])]
    return {"inquiries": inqs}


@app.post("/api/portal-inquiries/{inquiry_id}/convert")
def api_convert_portal_inquiry(inquiry_id: str, user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    if user["role"] not in ("ceo", "sales_manager", "sales"):
        raise HTTPException(status_code=403, detail="仅业务员、业务经理或管理员可将买家复购询盘转为正式订单")
    tid = user["tenant_id"]
    q_err = check_order_quota(tid, DEFAULT_DB_PATH)
    if q_err:
        raise HTTPException(status_code=402, detail=q_err)
    inqs = get_kv("portal_inquiries", DEFAULT_DB_PATH, tid)
    target = next((x for x in inqs if x.get("id") == inquiry_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="未找到该复购询盘")
    if target.get("status") == "converted" and target.get("converted_order_id"):
        raise HTTPException(status_code=400, detail=f"该询盘已转为订单 {target['converted_order_id']}")
    if user["role"] == "sales" and target.get("owner_sales_id") not in ("", user["user_id"]):
        raise HTTPException(status_code=403, detail="无权转化其他业务员名下的买家复购询盘")

    raw_qty = re.search(r"\d+", str(target.get("qty") or "100"))
    qty_num = min(1_000_000, max(1, int(raw_qty.group(0)[:9]))) if raw_qty else 100
    prod_text = str(target.get("product") or "Repeat Export Order").strip()
    ref_ord = get_order(str(target.get("ref_order") or ""), DEFAULT_DB_PATH)
    ref_sku = (ref_ord.get("stage2_doc", {}).get("extracted_bom") or [{}])[0] if ref_ord else {}
    order_payload = {
        "service_type": "full_agent",
        "title": f"{target['buyer']} 复购 · {prod_text[:28]}",
        "customer_name": target["buyer"],
        "buyer_country": target.get("buyer_country") or (ref_ord.get("stage1_sourcing", {}).get("buyer_country") if ref_ord else "Germany / EU"),
        "destination_port": target.get("destination_port") or (ref_ord.get("stage1_sourcing", {}).get("destination_port") if ref_ord else "Hamburg"),
        "incoterm": (ref_ord.get("fulfillment", {}).get("incoterm") if ref_ord else "FOB Ningbo") or "FOB Ningbo",
        "currency": target.get("currency") or "USD",
        "margin_pct": float((ref_ord.get("workflow", {}).get("margin_pct") if ref_ord else 22.0) or 22.0),
        "skus": [{
            "model": f"RPT-{uuid.uuid4().hex[:4].upper()}",
            "demand": prod_text[:60],
            "name_en": prod_text[:60],
            "spec": str(ref_sku.get("spec") or "Repeat specification"),
            "qty": qty_num,
            "unit_price_cny": float(ref_sku.get("unit_price_cny") or 120.0),
            "hs_code": str(ref_sku.get("hs_code") or "8481.80"),
            "carton_l_cm": float(ref_sku.get("carton_l_cm") or 52.0),
            "carton_w_cm": float(ref_sku.get("carton_w_cm") or 38.0),
            "carton_h_cm": float(ref_sku.get("carton_h_cm") or 34.0),
            "carton_kg": float(ref_sku.get("carton_kg") or 18.0),
            "pcs_per_carton": int(ref_sku.get("pcs_per_carton") or 4),
        }],
    }
    created = _create_order_or_422(order_payload, user)
    target["status"] = "converted"
    target["converted_order_id"] = created["case_id"]
    set_kv("portal_inquiries", inqs, DEFAULT_DB_PATH, tid)
    push_audit(DEFAULT_DB_PATH, f"{user['name']} ({user['role']})", "convert_portal_inquiry", created["case_id"], f"将买家复购询盘 {inquiry_id} 转为正式订单", tid)
    return {"ok": True, "inquiry": target, "order": apply_role_view(created, user["role"])}


@app.delete("/api/portal-inquiries/{inquiry_id}")
def api_dismiss_portal_inquiry(inquiry_id: str, user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    if user["role"] not in ("ceo", "sales_manager", "sales"):
        raise HTTPException(status_code=403, detail="无权处理买家复购询盘")
    tid = user["tenant_id"]
    inqs = get_kv("portal_inquiries", DEFAULT_DB_PATH, tid)
    kept = [x for x in inqs if x.get("id") != inquiry_id]
    set_kv("portal_inquiries", kept, DEFAULT_DB_PATH, tid)
    return {"ok": True, "inquiries": kept}


@app.get("/api/cases", response_model=ShowcaseBundle)
def get_cases() -> ShowcaseBundle:
    return _load_bundle()


@app.get("/api/orders")
def api_list_orders(user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    role = user["role"]
    visible = [apply_role_view(o, role) for o in list_orders(user=user)]
    return {
        "role": role, "user": user,
        "quota": get_tenant_quota_summary(user["tenant_id"], DEFAULT_DB_PATH),
        "funnel": compute_funnel_metrics(visible, role),
        "orders": visible,
    }


@app.post("/api/media/upload")
async def api_upload_media(
    files: list[UploadFile] = File(...),
    category: str = Form(default="inquiry"),
    user: dict[str, Any] = Depends(require_auth),
) -> dict[str, Any]:
    """上传成品询盘/工厂样品的图片、视频、PDF/Word/Excel/EML/图纸资料，持久化落盘供跨角色流转。"""
    saved: list[dict[str, Any]] = []
    errors: list[str] = []
    if len(files) > MAX_UPLOAD_FILES:
        raise HTTPException(status_code=400, detail=f"单次最多上传 {MAX_UPLOAD_FILES} 个文件（本次 {len(files)} 个）")
    for uf in files:
        raw = await uf.read(MAX_MEDIA_BYTES + 1)  # bounded read: never buffer more than the cap + 1 byte
        try:
            item = save_uploaded_media(
                tenant_id=user["tenant_id"],
                filename=(uf.filename or "upload.bin")[:180],
                raw_bytes=raw,
                content_type=(uf.content_type or "")[:100],
                uploaded_by=user["name"],
                uploaded_role=user["role"],
                category="factory_sample" if is_proc_role(user["role"]) else ("factory_sample" if category == "factory_sample" else "inquiry"),
            )
            saved.append(item)
        except ValueError as exc:
            errors.append(f"{uf.filename}: {exc}")
    if not saved and errors:
        raise HTTPException(status_code=400, detail="；".join(errors))
    return {"items": saved, "errors": errors}


@app.post("/api/orders/parse-inquiry")
def api_parse_inquiry(payload: dict[str, Any], request: Request, user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    enforce_ai_rate_limit(request, scope="auth")
    raw_text = str(payload.get("raw_text") or "").strip()
    media_items = payload.get("media_items") if isinstance(payload.get("media_items"), list) else []
    combined, traces = extract_combined_inquiry_text(raw_text[:20000], media_items, tenant_id=user["tenant_id"])
    if len(combined) < 4:
        if any(t.get("kind") == "video" for t in traces):
            raise HTTPException(status_code=400, detail="视频已作为参考资料附加给采购，请补充几句产品需求或上传图片/文字文档再解析")
        raise HTTPException(status_code=400, detail="请粘贴文字需求，或上传包含文字的图片/PDF/Word/Excel/EML 询盘文件")
    res = ai_parse_inquiry(combined, user["tenant_id"], DEFAULT_DB_PATH)
    res["extraction_trace"] = traces
    res["extracted_text_preview"] = combined[:1600]
    res["inquiry_check"] = build_inquiry_completeness_check(combined, res, media_items)
    return res


@app.post("/api/orders/check-inquiry")
def api_check_inquiry(payload: dict[str, Any], user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    """对业务员正在填写的询盘草稿执行 AI 缺项体检并生成英文追问话术。"""
    raw_text = "\n".join(filter(None, [
        str(payload.get("raw_text") or "").strip(),
        str(payload.get("inquiry_requirements") or "").strip(),
        str(payload.get("title") or "").strip(),
    ]))
    media_items = payload.get("media_items") if isinstance(payload.get("media_items"), list) else []
    return build_inquiry_completeness_check(raw_text, payload, media_items)


@app.get("/api/team/assignables")
def api_team_assignables(user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    """供 CEO / 业务经理 / 采购经理改派负责人时获取本企业活跃业务与采购成员名单。"""
    if user["role"] not in ("ceo", "sales_manager", "procurement_manager"):
        return {"sales_team": [], "procurement_team": []}
    active_users = [u for u in list_tenant_users(user["tenant_id"], DEFAULT_DB_PATH) if u.get("active")]
    sales_team = [{"user_id": u["user_id"], "name": u["name"], "role": u["role"], "dept": u["dept"]} for u in active_users if u["role"] in ("ceo", "sales_manager", "sales")]
    proc_team = [{"user_id": u["user_id"], "name": u["name"], "role": u["role"], "dept": u["dept"]} for u in active_users if u["role"] in ("ceo", "procurement_manager", "procurement")]
    return {
        "sales_team": sales_team if is_sales_approver(user["role"]) else [],
        "procurement_team": proc_team if is_proc_approver(user["role"]) else [],
    }


@app.get("/api/catalog/standard")
def api_list_standard_catalog(user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    """公司已审定常青标准品指导价库：采购经理/CEO可见真实底牌工厂并维护有效期；业务侧自动隐藏工厂名。"""
    items = get_kv("standard_catalog", DEFAULT_DB_PATH, user["tenant_id"])
    if not isinstance(items, list):
        items = []
    today_ymd = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    hide_supplier = not is_proc_approver(user["role"])
    out: list[dict[str, Any]] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        row = dict(it)
        row["expired"] = bool(row.get("valid_until")) and str(row["valid_until"]) < today_ymd
        if hide_supplier:
            row["supplier_alias"] = "公司核定标准供方"
        out.append(row)
    return {"items": out, "can_manage": is_proc_approver(user["role"])}


@app.post("/api/catalog/standard")
def api_upsert_standard_catalog(payload: dict[str, Any], user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    if not is_proc_approver(user["role"]):
        raise HTTPException(status_code=403, detail="仅采购经理或管理员可维护标准产品库")
    tid = user["tenant_id"]
    items = get_kv("standard_catalog", DEFAULT_DB_PATH, tid)
    if not isinstance(items, list):
        items = []
    if payload.get("delete_sku_id"):
        items = [x for x in items if x.get("sku_id") != payload["delete_sku_id"]]
        set_kv("standard_catalog", items, DEFAULT_DB_PATH, tid)
        return api_list_standard_catalog(user)
    model = str(payload.get("model") or "").strip()
    demand = str(payload.get("demand") or "").strip()
    price = float(payload.get("guide_price_cny") or 0)
    if not model or not demand or price <= 0:
        raise HTTPException(status_code=400, detail="请填写标准品型号、品名与有效指导底价 (CNY)")
    sku_id = str(payload.get("sku_id") or f"std-{uuid.uuid4().hex[:6]}")
    entry = {
        "sku_id": sku_id,
        "model": model,
        "demand": demand,
        "name_en": str(payload.get("name_en") or demand).strip(),
        "spec": str(payload.get("spec") or "Export Standard").strip(),
        "hs_code": str(payload.get("hs_code") or "8481.80").strip(),
        "unit": str(payload.get("unit") or "件").strip(),
        "unit_en": str(payload.get("unit_en") or "PCS").strip(),
        "guide_price_cny": round(price, 2),
        "supplier_alias": str(payload.get("supplier_alias") or "认证合作工厂").strip(),
        "moq": max(1, int(payload.get("moq") or 50)),
        "lead_time_days": max(1, int(payload.get("lead_time_days") or 18)),
        "carton_l_cm": float(payload.get("carton_l_cm") or 52.0),
        "carton_w_cm": float(payload.get("carton_w_cm") or 38.0),
        "carton_h_cm": float(payload.get("carton_h_cm") or 34.0),
        "carton_kg": float(payload.get("carton_kg") or 18.0),
        "pcs_per_carton": max(1, int(payload.get("pcs_per_carton") or 10)),
        "valid_until": str(payload.get("valid_until") or "2027-06-30").strip(),
        "approved_by": user["name"],
        "active": bool(payload.get("active", True)),
    }
    replaced = False
    for idx, x in enumerate(items):
        if x.get("sku_id") == sku_id:
            items[idx] = entry
            replaced = True
            break
    if not replaced:
        items.insert(0, entry)
    set_kv("standard_catalog", items, DEFAULT_DB_PATH, tid)
    push_audit(DEFAULT_DB_PATH, f"{user['name']} ({user['role']})", "upsert_standard_catalog", model, f"维护标准产品 ¥{price:g} (有效至 {entry['valid_until']})", tid)
    return api_list_standard_catalog(user)


_PUBLIC_DEMO_CASES = frozenset({"valve-de-2026", "bottle-es-2026", "power-us-2026"})


def _get_public_demo_order(raw_cid: Any) -> dict[str, Any]:
    cid = str(raw_cid or "valve-de-2026").strip()
    if cid not in _PUBLIC_DEMO_CASES:
        cid = "valve-de-2026"
    rec = get_order(cid)
    if not rec or rec.get("tenant_id") != "ten-default":
        raise HTTPException(status_code=404, detail="示例订单未就绪")
    return rec


@app.post("/api/public/ai-demo/parse-inquiry")
def api_public_ai_demo_parse(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    """官网首页可互动 AI 询盘拆单演示接口（限长 2500 字，按 IP 限流，不读取任何企业私有订单数据）。"""
    enforce_ai_rate_limit(request, scope="public")
    raw_text = str(payload.get("raw_text") or "").strip()[:2500]
    if len(raw_text) < 6:
        raise HTTPException(status_code=400, detail="请粘贴至少 6 个字符的英文/中英询盘内容")
    return ai_parse_inquiry(raw_text, "ten-default", DEFAULT_DB_PATH)


@app.post("/api/public/ai-demo/procurement-quote")
def api_public_ai_demo_proc_quote(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    """官网在线实测 02：工厂微信口语报价含税折算 + 历史成交基准 AI 议价参谋（仅限内置公开示例单）。"""
    enforce_ai_rate_limit(request, scope="public")
    raw_text = str(payload.get("raw_text") or "").strip()[:2500]
    if len(raw_text) < 4:
        raise HTTPException(status_code=400, detail="请输入至少 4 个字符的工厂报价内容")
    rec = _get_public_demo_order(payload.get("case_id"))
    parsed = ai_parse_supplier_quote(rec, raw_text, "ten-default", DEFAULT_DB_PATH)
    advice = ai_advise_procurement_negotiation(rec, parsed, "ten-default", DEFAULT_DB_PATH)
    return {"parsed": parsed, "advice": advice}


@app.post("/api/public/ai-demo/audit-draft")
def api_public_ai_demo_audit_draft(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    """官网在线实测 03：对客英文回复防破底价、防虚假交期与防泄密 AI 审校。"""
    enforce_ai_rate_limit(request, scope="public")
    draft_text = str(payload.get("draft_text") or "").strip()[:2000]
    if len(draft_text) < 4:
        raise HTTPException(status_code=400, detail="请输入至少 4 个字符的英文回复草稿")
    rec = _get_public_demo_order(payload.get("case_id"))
    case = _order_case_from_record(rec)
    return audit_sales_draft(
        draft_text=draft_text,
        bottom_lines=case.stage3_qc.bottom_lines,
        customer_name=case.stage3_qc.customer_name,
    )


@app.post("/api/public/ai-demo/shipping-check")
def api_public_ai_demo_shipping_check(payload: dict[str, Any], request: Request) -> dict[str, Any]:
    """官网在线实测 05：货代订舱单 / 提单草稿提取与箱单/HS编码交叉排雷。"""
    enforce_ai_rate_limit(request, scope="public")
    raw_text = str(payload.get("raw_text") or "").strip()[:3000]
    if len(raw_text) < 6:
        raise HTTPException(status_code=400, detail="请输入订舱单或提单草稿内容")
    rec = _get_public_demo_order(payload.get("case_id"))
    return ai_audit_shipping_bl(rec, raw_text, "procurement", "ten-default", DEFAULT_DB_PATH)


@app.get("/api/ai/status")
def api_ai_status(user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    return sanitize_ai_settings_for_client(get_kv("ai_settings", DEFAULT_DB_PATH, user["tenant_id"]))


@app.post("/api/ai/test")
def api_ai_test(payload: dict[str, Any], user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    if user["role"] != "ceo":
        raise HTTPException(status_code=403, detail="仅管理员可测试模型连接")
    override = payload.get("config") if isinstance(payload.get("config"), dict) else None
    return test_ai_connection(user["tenant_id"], override, DEFAULT_DB_PATH)


@app.post("/api/orders/{case_id}/ai-reply")
def api_order_ai_reply(case_id: str, payload: dict[str, Any], request: Request, user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    if is_proc_role(user["role"]):
        raise HTTPException(status_code=403, detail="采购角色无权生成客户商务报价回复")
    enforce_ai_rate_limit(request, scope="auth")
    rec = get_order(case_id, user=user)
    if not rec:
        raise HTTPException(status_code=403, detail="无权访问该订单")
    return ai_draft_sales_reply(
        rec,
        intent=str(payload.get("intent") or "hold_price"),
        custom_note=str(payload.get("custom_note") or "").strip()[:500],
        lang_out=str(payload.get("lang") or "en"),
        tenant_id=user["tenant_id"],
        db_path=DEFAULT_DB_PATH,
    )


@app.post("/api/orders/{case_id}/ai-audit")
def api_order_ai_audit(case_id: str, request: Request, user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    enforce_ai_rate_limit(request, scope="auth")
    rec = get_order(case_id, user=user)
    if not rec:
        raise HTTPException(status_code=403, detail="无权访问该订单")
    cs = get_kv("company_settings", DEFAULT_DB_PATH, user["tenant_id"])
    return ai_audit_order_risks(rec, cs, user["role"], user["tenant_id"], DEFAULT_DB_PATH)


@app.post("/api/orders/{case_id}/ai-factory-rfq")
def api_order_ai_factory_rfq(case_id: str, request: Request, user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    """生成脱敏中文工厂询价单（自动剥离客户名、外币目标价与利润）。"""
    if user["role"] == "finance":
        raise HTTPException(status_code=403, detail="财务角色无权发起采购寻源询价")
    enforce_ai_rate_limit(request, scope="auth")
    rec = get_order(case_id, user=user)
    if not rec:
        raise HTTPException(status_code=403, detail="无权访问该订单")
    return ai_generate_factory_rfq(rec, user["tenant_id"], DEFAULT_DB_PATH)


@app.post("/api/orders/{case_id}/ai-parse-supplier-quote")
def api_order_ai_parse_supplier_quote(case_id: str, payload: dict[str, Any], request: Request, user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    """拆解工厂微信/1688口语报价并折算 13% 增值税专票含税价。"""
    if not (is_proc_role(user["role"]) or user["role"] == "ceo"):
        raise HTTPException(status_code=403, detail="仅采购人员或管理员可录入拆解工厂报价")
    enforce_ai_rate_limit(request, scope="auth")
    rec = get_order(case_id, user=user)
    if not rec:
        raise HTTPException(status_code=403, detail="无权访问该订单")
    raw_quote = str(payload.get("raw_text") or "").strip()[:3000]
    if len(raw_quote) < 4:
        raise HTTPException(status_code=400, detail="请粘贴至少 4 个字符的工厂微信或报价内容")
    return ai_parse_supplier_quote(rec, raw_quote, user["tenant_id"], DEFAULT_DB_PATH)


@app.post("/api/orders/{case_id}/ai-negotiation-advise")
def api_order_ai_negotiation_advise(case_id: str, payload: dict[str, Any], request: Request, user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    """基于本企业沉淀历史成交记录与同批比价，输出采购议价评估区间、谈判抓手与微信话术（零客户售价/利润泄露）。"""
    if user["role"] == "finance":
        raise HTTPException(status_code=403, detail="财务角色不参与供应商商务议价")
    enforce_ai_rate_limit(request, scope="auth")
    rec = get_order(case_id, user=user)
    if not rec:
        raise HTTPException(status_code=403, detail="无权访问该订单")
    override = payload.get("candidate") if isinstance(payload.get("candidate"), dict) else None
    return ai_advise_procurement_negotiation(rec, override, user["tenant_id"], DEFAULT_DB_PATH)


@app.post("/api/orders/{case_id}/ai-shipping-check")
def api_order_ai_shipping_check(case_id: str, payload: dict[str, Any], request: Request, user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    """解析货代订舱单 S/O 或提单草稿 B/L Draft，自动提取海运要素并与装箱单/HS编码/放单门禁交叉核对。"""
    enforce_ai_rate_limit(request, scope="auth")
    rec = get_order(case_id, user=user)
    if not rec:
        raise HTTPException(status_code=403, detail="无权访问该订单")
    raw_bl = str(payload.get("raw_text") or "").strip()[:5000]
    return ai_audit_shipping_bl(rec, raw_bl, user["role"], user["tenant_id"], DEFAULT_DB_PATH)


@app.post("/api/ai/copilot")
def api_ai_copilot(payload: dict[str, Any], request: Request, user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    enforce_ai_rate_limit(request, scope="auth")
    question = str(payload.get("question") or "").strip()
    if len(question) < 2:
        raise HTTPException(status_code=400, detail="请输入你想询问的外贸业务问题")
    active_case_id = str(payload.get("active_case_id") or "").strip()
    history = payload.get("history") if isinstance(payload.get("history"), list) else []
    return ai_copilot_chat(question, user, active_case_id, history, DEFAULT_DB_PATH)


@app.post("/api/orders/import-bom")
def api_import_bom(payload: dict[str, Any], user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    filename = str(payload.get("filename") or "bom.csv")
    b64 = str(payload.get("content_base64") or "")
    if not b64:
        raise HTTPException(status_code=400, detail="请上传 .xlsx 或 .csv 商品表格")
    try:
        res = parse_bom_spreadsheet(filename, b64)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"表格解析失败：{exc}")
    if not res.get("skus"):
        raise HTTPException(status_code=400, detail=res.get("warning") or "未解析出有效商品行")
    return res


@app.post("/api/orders")
def api_create_order(payload: dict[str, Any], user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    if is_proc_role(user["role"]) or user["role"] == "finance":
        raise HTTPException(status_code=403, detail="当前角色不可直接新建销售订单，请由业务员、业务经理或管理员建单")
    q_err = check_order_quota(user["tenant_id"], DEFAULT_DB_PATH)
    if q_err:
        raise HTTPException(status_code=402, detail=q_err)
    if payload.get("service_type") != "freight" and not payload.get("skus"):
        raise HTTPException(status_code=400, detail="货物代采单至少需要录入 1 条商品明细")
    created = _create_order_or_422(payload, user)
    return apply_role_view(created, user["role"])


def _create_order_or_422(payload: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    skus = payload.get("skus")
    if skus is not None and (not isinstance(skus, list) or len(skus) > 200):
        raise HTTPException(status_code=422, detail="商品明细格式无效或超过 200 行上限")
    try:
        return create_user_order(payload, DEFAULT_DB_PATH, user=user)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=422, detail=f"订单数据无效：{str(exc)[:160]}") from exc


# PATCH /api/orders/{id} is only for the quote/pricing editor (frontend/stage1.js "save & open quote").
# Status, approvals, ownership, fulfillment milestones, candidates, BOM and chat all go through
# POST /api/orders/{id}/action (role-checked state machine) or dedicated endpoints.
_PRICING_PATCH_FIELDS: dict[str, tuple[float, float]] = {
    "margin_pct": (0.0, 95.0),
    "fx_rate": (1.0, 50.0),
    "port_fee_cny": (0.0, 10_000_000.0),
    "order_value_usd": (0.0, 1_000_000_000.0),
}
_PRICING_FULFILLMENT_FIELDS: dict[str, tuple[float, float]] = {"tax_rebate_pct": (0.0, 17.0)}
ROLE_PATCH_FIELDS: dict[str, frozenset[str]] = {
    r: frozenset({*_PRICING_PATCH_FIELDS, "fulfillment", "quote_note"}) for r in ("ceo", "sales_manager", "sales")
}


def _sanitize_order_patch(patch: dict[str, Any], role: str) -> dict[str, Any]:
    allowed = ROLE_PATCH_FIELDS.get(role, frozenset())
    if not allowed:
        raise HTTPException(status_code=403, detail=check_role_permission(role, "save_pricing") or "当前角色无权修改订单")
    rejected = sorted(k for k in patch if k not in allowed)
    fpatch = patch.get("fulfillment")
    if fpatch is not None:
        if not isinstance(fpatch, dict):
            rejected.append("fulfillment")
        else:
            rejected += [f"fulfillment.{k}" for k in sorted(fpatch) if k not in _PRICING_FULFILLMENT_FIELDS]
    if rejected:
        raise HTTPException(status_code=422, detail=f"以下字段不支持直接修改：{', '.join(rejected)}")
    clean: dict[str, Any] = {}

    def _bounded(key: str, val: Any, lo: float, hi: float) -> float:
        try:
            num = float(val)
        except (TypeError, ValueError):
            raise HTTPException(status_code=422, detail=f"{key} 必须为数字") from None
        if not (lo <= num <= hi):  # also rejects NaN
            raise HTTPException(status_code=422, detail=f"{key} 超出允许范围 [{lo:g}, {hi:g}]")
        return num

    for k, (lo, hi) in _PRICING_PATCH_FIELDS.items():
        if k in patch and patch[k] is not None:
            clean[k] = _bounded(k, patch[k], lo, hi)
    if isinstance(fpatch, dict):
        clean["fulfillment"] = {k: _bounded(f"fulfillment.{k}", v, *_PRICING_FULFILLMENT_FIELDS[k]) for k, v in fpatch.items() if v is not None}
    if "quote_note" in patch:
        clean["quote_note"] = str(patch.get("quote_note") or "")[:200]
    return clean


@app.patch("/api/orders/{case_id}")
def api_patch_order(case_id: str, patch: dict[str, Any], user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    rec = get_order(case_id, user=user)
    if not rec:
        raise HTTPException(status_code=403, detail="无权访问或修改非本人名下订单")
    patch = _sanitize_order_patch(patch, user["role"])
    pricing_keys = ("margin_pct", "order_value_usd", "fx_rate", "port_fee_cny")
    if any(k in patch for k in ("margin_pct", "order_value_usd")):
        cs = get_kv("company_settings", DEFAULT_DB_PATH, user["tenant_id"])
        min_margin = float(cs.get("min_margin_pct", 18.0) or 18.0)
        new_margin = float(patch.get("margin_pct", rec["workflow"]["margin_pct"]))
        f_upd = dict(rec.get("fulfillment") or {})
        f_upd.update(patch.get("fulfillment") or {})
        patch["fulfillment"] = f_upd
        if user["role"] == "sales" and new_margin < min_margin:
            f_upd["quote_approval_status"] = "pending_manager"
            f_upd["quote_approval_reason"] = f"毛利率 {new_margin:g}% 低于公司审批线 {min_margin:g}%，待业务经理复核"
            f_upd["quote_approval_note"] = ""
            push_notification(DEFAULT_DB_PATH, "task", "sales_manager", f"低毛利报价待复核：{case_id}", f"{user['name']} 将毛利率调至 {new_margin:g}%（低于审批线 {min_margin:g}%），请复核", case_id, "1", "urgent", user["tenant_id"])
        elif is_sales_approver(user["role"]):
            f_upd["quote_approval_status"] = "approved"
            f_upd["quote_approved_by"] = user["name"]
    # Keep unpaid 30%/70% split aligned when order_value_usd is updated via pricing editor.
    if "order_value_usd" in patch:
        f_upd = dict(patch.get("fulfillment") or rec.get("fulfillment") or {})
        if f_upd.get("deposit_status") != "paid" and f_upd.get("balance_status") != "paid":
            new_tot = float(patch["order_value_usd"])
            f_upd["deposit_usd"] = round(new_tot * 0.30, 2)
            f_upd["balance_usd"] = round(new_tot - f_upd["deposit_usd"], 2)
            patch["fulfillment"] = f_upd
    # Saving a quote moves an open inquiry to "quoting"; the client can no longer set statuses.
    if (any(k in patch for k in pricing_keys) or patch.get("fulfillment")) and rec.get("record_stage") == "inquiry":
        patch["order_status"] = "报价沟通中"
    updated = update_order(case_id, patch)
    if updated and any(k in patch for k in pricing_keys):
        save_quote_version(updated, user["name"], str(patch.get("quote_note") or ""), DEFAULT_DB_PATH)
    return apply_role_view(updated, user["role"])


@app.get("/api/orders/{case_id}/quote-versions")
def api_list_quote_versions(case_id: str, user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    if is_proc_role(user["role"]):
        return {"versions": [], "profit_isolated": True}
    rec = get_order(case_id, user=user)
    if not rec:
        raise HTTPException(status_code=403, detail="无权访问该订单")
    return {"versions": list_quote_versions(case_id, user["tenant_id"], DEFAULT_DB_PATH), "profit_isolated": False}


@app.post("/api/orders/{case_id}/quote-versions")
def api_create_quote_version(case_id: str, payload: dict[str, Any], user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    err = check_role_permission(user["role"], "save_pricing")
    if err:
        raise HTTPException(status_code=403, detail=err)
    rec = get_order(case_id, user=user)
    if not rec:
        raise HTTPException(status_code=403, detail="无权操作该订单")
    ver = save_quote_version(rec, user["name"], str(payload.get("note") or ""), DEFAULT_DB_PATH)
    push_audit(DEFAULT_DB_PATH, f"{user['name']} ({user['role']})", "save_quote_version", case_id, f"留存报价快照 V{ver['version_no']} ({ver['note']})", user["tenant_id"])
    return {"version": ver, "versions": list_quote_versions(case_id, user["tenant_id"], DEFAULT_DB_PATH)}


@app.get("/api/orders/{case_id}/verify-docs")
def api_verify_docs(case_id: str, user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    if is_proc_role(user["role"]):
        raise HTTPException(status_code=403, detail="采购角色无权查看含客户商业金额与收款银行的单证核验")
    rec = get_order(case_id, user=user)
    if not rec:
        raise HTTPException(status_code=403, detail="无权访问该订单")
    cs = get_kv("company_settings", DEFAULT_DB_PATH, user["tenant_id"])
    return verify_trade_documents(rec, cs)


@app.get("/api/orders/{case_id}/export-xlsx")
def api_export_xlsx(case_id: str, user: dict[str, Any] = Depends(require_auth)) -> Response:
    if is_proc_role(user["role"]):
        raise HTTPException(status_code=403, detail="采购角色无权导出含客户售价的对外商业报价 Excel")
    rec = get_order(case_id, user=user)
    if not rec:
        raise HTTPException(status_code=403, detail="无权访问该订单")
    cs = get_kv("company_settings", DEFAULT_DB_PATH, user["tenant_id"])
    xlsx_bytes = export_order_xlsx(rec, cs)
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="TradeFlow_{case_id.upper()}_Quote_PL.xlsx"'},
    )


@app.post("/api/orders/{case_id}/action")
def api_order_action(case_id: str, payload: dict[str, Any], user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    code, res = execute_order_action(case_id, user, str(payload.get("action") or ""), payload)
    if code != 200:
        raise HTTPException(status_code=code, detail=res.get("detail", "操作拦截"))
    return apply_role_view(res, user["role"])


@app.delete("/api/orders/{case_id}")
def api_delete_order(case_id: str, user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    if not delete_order(case_id, user=user):
        raise HTTPException(status_code=400, detail="仅支持删除本人创建的自建订单")
    return {"deleted": case_id}


@app.get("/api/finance")
def api_finance(user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    if is_proc_role(user["role"]):
        raise HTTPException(status_code=403, detail="采购角色无权查看企业资金账户与外汇水单")
    return get_finance_overview(user)


@app.post("/api/finance/verify-slip")
def api_verify_slip(payload: dict[str, Any], user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    code, res = verify_bank_slip(user, str(payload.get("slip_id", "")), str(payload.get("order_id", "")), str(payload.get("phase", "deposit")))
    if code != 200:
        raise HTTPException(status_code=code, detail=res.get("detail", "核销失败"))
    return res


@app.post("/api/finance/import-slips")
def api_import_slips(payload: dict[str, Any], user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    code, res = import_bank_slips_csv(user, str(payload.get("csv_text") or ""), DEFAULT_DB_PATH)
    if code != 200:
        raise HTTPException(status_code=code, detail=res.get("detail", "导入失败"))
    return res


@app.get("/api/master-data")
def api_master_data(user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    return get_master_data(user)


@app.get("/api/notifications")
def api_notifications(user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    tid, role, uid = user["tenant_id"], user["role"], user["user_id"]
    all_nf = get_kv("notifications", DEFAULT_DB_PATH, tid)
    memos = get_kv("memos", DEFAULT_DB_PATH, tid)
    if role in ("ceo", "finance"):
        vis_nf = all_nf
    elif role == "sales_manager":
        vis_nf = [n for n in all_nf if n.get("target_role") in ("sales_manager", "sales", "all")]
    elif role == "procurement_manager":
        vis_nf = [n for n in all_nf if n.get("target_role") in ("procurement_manager", "procurement", "all")]
    else:
        vis_nf = [n for n in all_nf if n.get("target_role") in (role, "all") and n.get("target_user_id", "") in ("", uid)]
    vis_mm = memos if role == "ceo" else [m for m in memos if m.get("owner_user_id", "") in ("", uid) and m.get("owner_role") == role]
    return {"notifications": vis_nf, "memos": vis_mm}


@app.post("/api/notifications/read-all")
def api_read_notifications(user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    tid, role, uid = user["tenant_id"], user["role"], user["user_id"]
    all_nf = get_kv("notifications", DEFAULT_DB_PATH, tid)
    for n in all_nf:
        tr_role = n.get("target_role")
        if role in ("ceo", "finance"):
            n["unread"] = False
        elif role == "sales_manager" and tr_role in ("sales_manager", "sales", "all"):
            n["unread"] = False
        elif role == "procurement_manager" and tr_role in ("procurement_manager", "procurement", "all"):
            n["unread"] = False
        elif tr_role == role and n.get("target_user_id", "") in ("", uid):
            n["unread"] = False
    set_kv("notifications", all_nf, DEFAULT_DB_PATH, tid)
    return {"ok": True}


@app.post("/api/memos")
def api_save_memo(payload: dict[str, Any], user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    tid = user["tenant_id"]
    memos = get_kv("memos", DEFAULT_DB_PATH, tid)
    if payload.get("toggle_id"):
        target_id = str(payload["toggle_id"])
        found = next((m for m in memos if m.get("id") == target_id), None)
        if not found:
            raise HTTPException(status_code=404, detail="备忘录不存在")
        if user["role"] != "ceo":
            owner_uid = str(found.get("owner_user_id") or "")
            if owner_uid and owner_uid != user["user_id"]:
                raise HTTPException(status_code=403, detail="无权操作他人备忘录")
            if not owner_uid and found.get("owner_role") != user["role"]:
                raise HTTPException(status_code=403, detail="无权操作其他角色的备忘录")
        found["done"] = not bool(found.get("done"))
    else:
        title = str(payload.get("title", "")).strip()[:200]
        if not title:
            raise HTTPException(status_code=400, detail="备忘标题不能为空")
        memos.insert(0, {
            "id": f"mm-{uuid.uuid4().hex[:6]}",
            "owner_role": user["role"],
            "owner_user_id": user["user_id"],
            "title": title,
            "due_date": str(payload.get("due_date") or "2026-12-05")[:32],
            "repeat": str(payload.get("repeat") or "once")[:24],
            "done": False,
            "order_id": str(payload.get("order_id") or "")[:64],
        })
    set_kv("memos", memos, DEFAULT_DB_PATH, tid)
    return {"memos": memos if user["role"] == "ceo" else [m for m in memos if m.get("owner_user_id", "") in ("", user["user_id"]) and m.get("owner_role") == user["role"]]}


@app.get("/api/admin")
def api_get_admin(user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    tid = user["tenant_id"]
    ai_safe = sanitize_ai_settings_for_client(get_kv("ai_settings", DEFAULT_DB_PATH, tid))
    cs = get_kv("company_settings", DEFAULT_DB_PATH, tid)
    if user["role"] != "ceo":
        if is_proc_role(user["role"]):
            cs_out = {
                "company_name_zh": cs.get("company_name_zh", ""),
                "company_name_en": cs.get("company_name_en", ""),
                "shipping_marks": cs.get("shipping_marks", ""),
            }
        else:
            cs_out = cs
        return {
            "restricted": True,
            "company_settings": cs_out,
            "ai_settings": {
                "engine_mode": ai_safe.get("engine_mode", "rules"),
                "model": ai_safe.get("model", ""),
                "enabled": bool(ai_safe.get("enabled", True)),
            },
        }
    data = {k: get_kv(k, DEFAULT_DB_PATH, tid) for k in ("company_settings", "channel_integrations", "departments", "product_categories", "notices", "inspection_rules", "audit_logs")}
    data["team_members"] = list_tenant_users(tid, DEFAULT_DB_PATH)
    data["invitations"] = list_invitations(tid, DEFAULT_DB_PATH)
    data["quota"] = get_tenant_quota_summary(tid, DEFAULT_DB_PATH)
    data["database"] = db_health_info(DEFAULT_DB_PATH)
    data["channel_integrations"] = sanitize_channel_settings(data.get("channel_integrations") or {})
    data["ai_settings"] = ai_safe
    data["demo_protect"] = is_demo_protect_enabled()
    return data


@app.post("/api/admin/reset-demo")
def api_reset_demo(user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    if user["role"] != "ceo" or user["tenant_id"] != "ten-default":
        raise HTTPException(status_code=403, detail="仅示例空间管理员可重置示例数据")
    res = reset_default_demo_workspace(DEFAULT_DB_PATH)
    push_audit(DEFAULT_DB_PATH, f"{user['name']} (ceo)", "reset_demo", "ten-default", f"重置示例数据（清理临时单据 {res['removed_temp_orders']} 笔）", "ten-default")
    return res


@app.post("/api/admin/users")
def api_manage_users(payload: dict[str, Any], user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    if user["role"] != "ceo":
        raise HTTPException(status_code=403, detail="仅管理员可管理员工账号")
    ensure_not_demo_locked(user["tenant_id"])
    if payload.get("toggle_user_id") == user["user_id"]:
        raise HTTPException(status_code=400, detail="不可停用当前登录的管理员本人账号")
    if is_demo_protect_enabled() and str(payload.get("toggle_user_id") or "") in PROTECTED_DEMO_UIDS:
        raise HTTPException(status_code=403, detail="示例空间内置角色账号不支持停用")
    code, res = create_or_toggle_user(user["tenant_id"], payload, DEFAULT_DB_PATH)
    if code != 200:
        raise HTTPException(status_code=code, detail=res.get("detail", "操作失败") if isinstance(res, dict) else "操作失败")
    push_audit(DEFAULT_DB_PATH, f"{user['name']} (ceo)", "manage_user", str(payload.get("email") or payload.get("toggle_user_id")), "变更企业员工账号或启停状态", user["tenant_id"])
    return api_get_admin(user)


@app.post("/api/admin/invitations")
def api_create_invite(payload: dict[str, Any], user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    if user["role"] != "ceo":
        raise HTTPException(status_code=403, detail="仅管理员可生成员工邀请链接")
    ensure_not_demo_locked(user["tenant_id"])
    code, res = create_invitation(user["tenant_id"], user["name"], payload, DEFAULT_DB_PATH)
    if code != 200:
        raise HTTPException(status_code=code, detail=res.get("detail", "创建邀请失败"))
    push_audit(DEFAULT_DB_PATH, f"{user['name']} (ceo)", "create_invite", res["email"], f"生成一次性邀请链接 ({res['role']})", user["tenant_id"])
    return {"invitation": res, "admin": api_get_admin(user)}


@app.delete("/api/admin/invitations/{invite_id}")
def api_revoke_invite(invite_id: str, user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    if user["role"] != "ceo":
        raise HTTPException(status_code=403, detail="仅管理员可撤销邀请")
    ensure_not_demo_locked(user["tenant_id"])
    if not revoke_invitation(user["tenant_id"], invite_id, DEFAULT_DB_PATH):
        raise HTTPException(status_code=404, detail="邀请不存在")
    return api_get_admin(user)


@app.post("/api/admin/plan")
def api_update_plan(payload: dict[str, Any], user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    if user["role"] != "ceo":
        raise HTTPException(status_code=403, detail="仅管理员可变更企业套餐")
    ensure_not_demo_locked(user["tenant_id"])
    q = update_tenant_plan(user["tenant_id"], str(payload.get("plan") or "free"), DEFAULT_DB_PATH)
    push_audit(DEFAULT_DB_PATH, f"{user['name']} (ceo)", "switch_plan", q["plan"], f"切换企业套餐至 {q['label_zh']}", user["tenant_id"])
    return api_get_admin(user)


@app.post("/api/integrations/webhook/whatsapp")
def api_whatsapp_webhook(payload: dict[str, Any], request: Request, x_webhook_secret: str = Header(default="")) -> dict[str, Any]:
    """Evolution API / WhatsApp 入站消息真实 Webhook：校验密钥、匹配订单并实时写入会话与业务员铃铛。"""
    enforce_heavy_rate_limit(request, "whatsapp_webhook", 60)
    tid = str(payload.get("tenant_id") or "ten-default").strip()[:64]
    ensure_not_demo_locked(tid)
    cfg = get_kv("channel_integrations", DEFAULT_DB_PATH, tid)
    expected = str((cfg if isinstance(cfg, dict) else {}).get("whatsapp_webhook_secret") or "")
    provided = str(x_webhook_secret or payload.get("secret") or "")
    if not expected or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Webhook secret mismatch")
    text_msg = str(payload.get("text") or "").strip()[:4000]
    sender = str(payload.get("sender") or "WhatsApp Buyer").strip()[:100]
    if not text_msg:
        raise HTTPException(status_code=400, detail="Missing message text")

    target_case = str(payload.get("case_id") or "").strip()
    orders = list_orders(DEFAULT_DB_PATH, user={"tenant_id": tid, "role": "ceo"})
    rec = next((o for o in orders if o["case_id"] == target_case), None) if target_case else None
    if not rec:
        low_sender = sender.lower()
        rec = next((o for o in orders if low_sender in str(o.get("stage3_qc", {}).get("customer_name", "")).lower()), orders[0] if orders else None)
    if not rec:
        raise HTTPException(status_code=404, detail="No order found in tenant for webhook routing")

    now_hm = datetime.now(timezone.utc).strftime("%H:%M")
    update_order(rec["case_id"], {"append_message": {"ts": now_hm, "from_me": False, "text": f"[WhatsApp · {sender}] {text_msg}"}}, DEFAULT_DB_PATH)
    cfg["last_webhook_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    set_kv("channel_integrations", cfg, DEFAULT_DB_PATH, tid)
    owner_uid = rec.get("ownership", {}).get("owner_sales_id", "")
    push_notification(DEFAULT_DB_PATH, "chat", "sales", f"WhatsApp 新消息：{sender}", text_msg[:120], rec["case_id"], "3", "urgent", tid, owner_uid)
    push_audit(DEFAULT_DB_PATH, "WhatsApp Webhook", "inbound_message", rec["case_id"], f"收到 {sender} 入站消息", tid)
    return {"ok": True, "routed_order_id": rec["case_id"], "last_webhook_at": cfg["last_webhook_at"]}


_DICT_SECTIONS = frozenset({"company_settings", "channel_integrations", "ai_settings"})
_LIST_SECTIONS = frozenset({"departments", "product_categories", "notices", "inspection_rules"})


def _validate_admin_section_payload(section: str, incoming: Any) -> Any:
    try:
        raw_bytes = len(json.dumps(incoming, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError):
        raise HTTPException(status_code=422, detail="配置内容格式无效，请检查后重试") from None
    if raw_bytes > MAX_SETTINGS_BYTES:
        raise HTTPException(status_code=422, detail=f"配置内容超过 {MAX_SETTINGS_BYTES // 1024}KB 上限")
    if section in _DICT_SECTIONS:
        if not isinstance(incoming, dict):
            raise HTTPException(status_code=422, detail="配置内容格式不正确")
        if section == "company_settings":
            for k, v in incoming.items():
                if not isinstance(k, str) or len(k) > 64 or not isinstance(v, (str, int, float, bool, type(None))):
                    raise HTTPException(status_code=422, detail=f"企业设置项 {k} 格式无效")
        return incoming
    if section in _LIST_SECTIONS:
        if not isinstance(incoming, list) or len(incoming) > 100 or not all(isinstance(it, dict) for it in incoming):
            raise HTTPException(status_code=422, detail="列表配置格式不正确或超过 100 条上限")
        return incoming
    return incoming


@app.patch("/api/admin/{section}")
def api_patch_admin(section: str, payload: dict[str, Any], user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    if user["role"] != "ceo":
        raise HTTPException(status_code=403, detail="仅管理员可修改企业与银行设置")
    tid = user["tenant_id"]
    if section == "run_inspection":
        return run_inspection_scan(user, DEFAULT_DB_PATH)
    allowed = _DICT_SECTIONS | _LIST_SECTIONS
    if section not in allowed:
        raise HTTPException(status_code=400, detail=f"未知配置分组：{section}")
    ensure_not_demo_locked(tid)
    incoming = _validate_admin_section_payload(section, payload.get("data", payload))
    if section == "ai_settings":
        existing_ai = get_kv("ai_settings", DEFAULT_DB_PATH, tid)
        merged_ai = merge_ai_settings_update(existing_ai if isinstance(existing_ai, dict) else {}, incoming)
        set_kv("ai_settings", merged_ai, DEFAULT_DB_PATH, tid)
        push_audit(DEFAULT_DB_PATH, f"{user['name']} (ceo)", "update_ai_settings", merged_ai.get("model", ""), f"更新 AI 设置 ({merged_ai.get('provider_preset')})", tid)
        return api_get_admin(user)
    if section == "channel_integrations":
        existing_ch = get_kv("channel_integrations", DEFAULT_DB_PATH, tid)
        merged_ch = merge_channel_settings(existing_ch if isinstance(existing_ch, dict) else {}, incoming)
        set_kv("channel_integrations", merged_ch, DEFAULT_DB_PATH, tid)
        push_audit(DEFAULT_DB_PATH, f"{user['name']} (ceo)", "update_channel_integrations", "channels", "更新邮箱与 WhatsApp 外发配置", tid)
        return api_get_admin(user)
    if section == "company_settings":
        existing_cs = get_kv("company_settings", DEFAULT_DB_PATH, tid)
        merged_cs = {**(existing_cs if isinstance(existing_cs, dict) else {}), **incoming}
        set_kv("company_settings", merged_cs, DEFAULT_DB_PATH, tid)
    else:
        set_kv(section, incoming, DEFAULT_DB_PATH, tid)
    push_audit(DEFAULT_DB_PATH, f"{user['name']} (ceo)", f"update_{section}", section, "更新企业配置", tid)
    return api_get_admin(user)


@app.post("/api/orders/{case_id}/audit-draft")
def api_audit_draft(case_id: str, req: DraftAuditReq, user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    if is_proc_role(user["role"]):
        raise HTTPException(status_code=403, detail="采购角色无权审校对客报价草稿")
    rec = get_order(case_id, user=user)
    if not rec:
        raise HTTPException(status_code=403, detail="无权访问该订单")
    case = _order_case_from_record(rec)
    bad = next((r for r in case.stage3_qc.replies if r.verdict == "bad"), None)
    return audit_sales_draft(draft_text=req.draft_text, bottom_lines=req.bottom_lines or case.stage3_qc.bottom_lines, customer_name=req.customer_name or case.stage3_qc.customer_name, fallback_en=bad.reply if bad else "", fallback_zh=bad.reply_zh if bad else "")


@app.post("/api/orders/{case_id}/send-reply")
def api_send_order_reply(case_id: str, payload: dict[str, Any], user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    """发送客户回复：服务端强制过底线红线门禁，按所选通道调用真实 SMTP / Evolution API 外发并落库记录。"""
    if is_proc_role(user["role"]):
        raise HTTPException(status_code=403, detail="采购角色无权向海外客户发送商务回复")
    rec = get_order(case_id, user=user)
    if not rec:
        raise HTTPException(status_code=403, detail="无权访问该订单")
    text = str(payload.get("text") or "").strip()
    if not text:
        raise HTTPException(status_code=400, detail="回复内容不能为空")
    s3 = rec.get("stage3_qc") or {}
    gate = audit_sales_draft(draft_text=text, bottom_lines=s3.get("bottom_lines", ""), customer_name=s3.get("customer_name", ""))
    if not gate.get("passed"):
        raise HTTPException(status_code=400, detail="；".join(gate.get("risks") or ["回复内容存在价格或合规风险，请修改后再发送"]))

    channel = str(payload.get("channel") or "record_only").strip().lower()
    recipient = str(payload.get("recipient") or "").strip()
    ch_cfg = get_kv("channel_integrations", DEFAULT_DB_PATH, user["tenant_id"])
    delivery = dispatch_outbound_reply(
        ch_cfg if isinstance(ch_cfg, dict) else {},
        channel,
        recipient,
        subject=f"Order Update · {rec.get('title', case_id)} ({case_id})",
        text=text,
    )
    tag_map = {"sent": f"[{channel.upper()} 已发出]", "unconfigured": "[未配置外发 · 已留档]", "failed": "[外发未成功 · 已留档]", "recorded": ""}
    prefix = tag_map.get(delivery["status"], "")
    msg = {
        "ts": datetime.now(timezone.utc).strftime("%H:%M"),
        "from_me": True,
        "text": f"{prefix} {text}".strip() if prefix else text,
        "delivery_status": delivery["status"],
        "channel": delivery["channel"],
    }
    updated = update_order(case_id, {"append_message": msg}, DEFAULT_DB_PATH)
    push_audit(DEFAULT_DB_PATH, f"{user['name']} ({user['role']})", "send_reply", case_id, f"{delivery['channel']}:{delivery['status']} {delivery['detail'][:60]}", user["tenant_id"])
    return {"ok": True, "order": apply_role_view(updated, user["role"]), "delivery": delivery}


@app.get("/api/orders/{case_id}/container-options")
def api_container_options(case_id: str, user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    rec = get_order(case_id, user=user)
    if not rec:
        raise HTTPException(status_code=403, detail="无权访问该订单")
    case = _order_case_from_record(rec)
    return {"options": compare_container_options(case.stage2_doc.extracted_bom)}


@app.post("/api/debrand/upload")
def upload_and_debrand(req: DebrandUploadReq, request: Request, user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    enforce_heavy_rate_limit(request, "debrand", 30)
    return process_uploaded_pdf(req.filename, req.pdf_base64, req.brand_tokens, req.auto_drop)


@app.post("/api/orders/{case_id}/debrand-pdf")
def api_order_debrand_pdf(case_id: str, req: DebrandUploadReq, request: Request, user: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    """订单环节 2 替换工厂 PDF 脱敏并落盘持久化（同时更新买家查单外链下载的客户版规格书）。"""
    enforce_heavy_rate_limit(request, "debrand", 30)
    rec = get_order(case_id, user=user)
    if not rec:
        raise HTTPException(status_code=403, detail="无权访问或修改该订单")
    res = process_uploaded_pdf(req.filename, req.pdf_base64, req.brand_tokens, req.auto_drop)
    ts_tag = int(time.time())
    doc_dir = UPLOAD_ROOT / "docs" / case_id
    prev_dir = UPLOAD_ROOT / "previews" / case_id
    doc_dir.mkdir(parents=True, exist_ok=True)
    prev_dir.mkdir(parents=True, exist_ok=True)

    safe_stem = re.sub(r"[^A-Za-z0-9._-]", "_", Path(res["source_pdf_name"]).stem)[:48] or "catalog"
    pdf_filename = f"clean_{safe_stem}_{ts_tag}.pdf"
    (doc_dir / pdf_filename).write_bytes(base64.b64decode(res["clean_pdf_base64"]))
    clean_pdf_url = f"assets/docs/{case_id}/{pdf_filename}"

    def _save_preview_list(data_urls: list[str], prefix: str) -> list[str]:
        urls: list[str] = []
        for idx, du in enumerate(data_urls, start=1):
            raw_b64 = du.split(",", 1)[1] if "," in du else du
            fn = f"{prefix}_{ts_tag}_p{idx}.png"
            (prev_dir / fn).write_bytes(base64.b64decode(raw_b64))
            urls.append(f"assets/previews/{case_id}/{fn}")
        return urls

    before_urls = _save_preview_list(res.get("before_preview_images") or [], "before")
    after_urls = _save_preview_list(res.get("after_preview_images") or [], "after")
    stage2_patch = {
        "source_pdf_name": res["source_pdf_name"],
        "brand_tokens": res["brand_tokens"],
        "original_pages": res["original_pages"],
        "output_pages": res["output_pages"],
        "dropped_pages": res["dropped_pages"],
        "logo_xrefs_deleted": res["logo_xrefs_deleted"],
        "company_text_removed": res["company_text_removed"],
        "sentence_replaced": res["sentence_replaced"],
        "contact_lines_removed": res["contact_lines_removed"],
        "residual_brand_count": res["residual_brand_count"],
        "gate_passed": res["gate_passed"],
        "page_plan": res["page_plan"],
        "before_preview_images": before_urls,
        "after_preview_images": after_urls,
        "clean_pdf_url": clean_pdf_url,
    }
    updated = update_order(case_id, {"stage2_doc": stage2_patch}, DEFAULT_DB_PATH)
    push_audit(DEFAULT_DB_PATH, f"{user['name']} ({user['role']})", "debrand_order_pdf", case_id, f"更新客户版规格书: {res['source_pdf_name']}", user["tenant_id"])
    return {
        "ok": True,
        "order": apply_role_view(updated, user["role"]),
        "clean_pdf_url": clean_pdf_url,
        "clean_pdf_base64": res["clean_pdf_base64"],
    }


@app.post("/api/cases/{case_id}/compliance")
def check_compliance(case_id: str, req: ComplianceReq) -> dict[str, Any]:
    _find_case_or_order(case_id)
    return query_compliance(req.question, country_hint=req.country_hint).model_dump()


@app.post("/api/cases/{case_id}/qc/check")
def check_qc_guard(case_id: str, req: QcGuardReq) -> dict[str, Any]:
    _find_case_or_order(case_id)
    score_mod, provenance = load_reply_qc_engine()
    seg = score_mod.render_segment({"id": f"sim-{case_id}", "customer_name": req.customer_name, "bottom_lines": req.bottom_lines, "messages": req.messages})
    guard = seg["guard"]
    return {"guard_status": guard, "qc_status": "ok" if guard == "ok" else ("skipped" if guard == "empty" else "error"), "detail": seg["detail"], "my_reply_count": seg["my_reply_count"], "masked_pii_count": seg["masked_count"], "masked_preview": seg["context"], "engine_provenance": provenance}


@app.post("/api/cases/{case_id}/pack")
def simulate_pack(case_id: str, req: PackSimReq, authorization: str = Header(default="")) -> dict[str, Any]:
    if not (0.0 <= req.door_reserve_cm <= 200.0):
        raise HTTPException(status_code=422, detail="柜门预留空间需在 0–200 cm 之间")
    u = resolve_bearer_user(authorization, DEFAULT_DB_PATH) if authorization else None
    if req.custom_bom is not None:
        if not u:
            raise HTTPException(status_code=401, detail="自定义箱规排柜测算需要登录后使用")
        pack_err = validate_pack_bom(req.custom_bom)
        if pack_err:
            raise HTTPException(status_code=422, detail=pack_err)
        bom = req.custom_bom
    else:
        bom = _find_case_or_order(case_id, user=u).stage2_doc.extracted_bom
    res = simulate_custom_pack(bom, req.container_type, req.pack_mode, req.door_reserve_cm, req.inject_fault)
    if req.persist and not req.inject_fault and case_id != "standalone":
        if not u or not get_order(case_id, user=u):
            raise HTTPException(status_code=403, detail="需登录并具备该订单权限后方可保存排柜方案")
        update_order(case_id, {"bom_items": [b.model_dump() for b in bom], "stage4_pack": res})
    return res


if UPLOAD_ROOT.resolve() != (FRONTEND_DIR / "assets").resolve():
    for _sub in ("inquiry_media", "docs", "previews"):
        _sub_dir = UPLOAD_ROOT / _sub
        _sub_dir.mkdir(parents=True, exist_ok=True)
        app.mount(f"/assets/{_sub}", StaticFiles(directory=str(_sub_dir)), name=f"uploads_{_sub}")

if FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
