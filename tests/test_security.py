# -*- coding: utf-8 -*-
"""Security hardening (C1/H1..H8/M1..M9/Low) & P0/P1 backend UX regression tests."""
from __future__ import annotations

import base64
import io
import logging
import re
import uuid
from pathlib import Path

import pymupdf as fitz
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import delete

from backend.ai_engine import ai_copilot_chat, resolve_runtime_ai_config, test_ai_connection as probe_ai_connection
from backend.app import app
from backend.auth_saas import _load_saas_secret
from backend.db import get_session
from backend.demo_guard import clear_rate_limit_buckets, reset_default_demo_workspace
from backend.governance_store import get_kv
from backend.media_intake import _ocr_image_bytes
from backend.models import GovernanceKV, SaasTenant
from backend.net_guard import check_public_host, check_public_https_url
from backend.outbound_channels import sanitize_channel_settings
from backend.store import DEFAULT_DB_PATH, ROOT
from backend.trade_tools import parse_inquiry_text

client = TestClient(app)


def _auth_hdr(email: str, password: str = "Trade2026!") -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, f"Login failed for {email}: {r.text}"
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _cleanup_tenant(tid: str) -> None:
    with get_session(DEFAULT_DB_PATH) as sess:
        sess.execute(delete(GovernanceKV).where(GovernanceKV.k.like(f"{tid}:%")))
        t_obj = sess.get(SaasTenant, tid)
        if t_obj:
            sess.delete(t_obj)


def _make_pdf_b64(pages: int = 1, width: float = 595, height: float = 842) -> str:
    doc = fitz.open()
    for i in range(pages):
        pg = doc.new_page(width=width, height=height)
        pg.insert_text((40, 60), f"Page {i + 1} Demo")
    raw = doc.tobytes()
    doc.close()
    return base64.b64encode(raw).decode("ascii")


def test_c1_no_hardcoded_secret_fallback(monkeypatch, caplog) -> None:
    import tempfile
    # C1: Unset secret falls back to unique random per-process key + warning (never a static string).
    monkeypatch.delenv("TRADEFLOW_SAAS_SECRET", raising=False)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        monkeypatch.setattr("backend.auth_saas._ROOT", Path(td))
        with caplog.at_level(logging.WARNING, logger="tradeflow.auth"):
            s1 = _load_saas_secret()
            s2 = _load_saas_secret()
    assert len(s1) == 64 and s1 != s2
    assert any("TRADEFLOW_SAAS_SECRET is not set" in rec.message for rec in caplog.records)

    compose_text = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert "TRADEFLOW_SAAS_SECRET: ${TRADEFLOW_SAAS_SECRET:?" in compose_text
    assert ":-tradeflow" not in next(ln for ln in compose_text.splitlines() if "TRADEFLOW_SAAS_SECRET" in ln)


def test_h1_pack_custom_bom_auth_and_bounds() -> None:
    sample_item = {
        "order_no": "1", "model": "T-1", "demand": "Test", "spec": "Std",
        "qty": 10, "unit": "PCS", "unit_price_cny": 50.0,
        "carton_l_cm": 50, "carton_w_cm": 40, "carton_h_cm": 35,
        "carton_kg": 15.0, "pcs_per_carton": 1, "cartons": 10,
    }
    # Anonymous custom_bom rejected with 401
    r_anon = client.post("/api/cases/standalone/pack", json={"container_type": "20GP", "custom_bom": [sample_item]})
    assert r_anon.status_code == 401

    amy_hdr = _auth_hdr("amy@tradeflow.io")
    # >5000 cartons -> 422
    assert client.post("/api/cases/standalone/pack", headers=amy_hdr, json={
        "container_type": "40HQ", "custom_bom": [{**sample_item, "cartons": 5001}],
    }).status_code == 422
    # Dim < 5 cm -> 422
    assert client.post("/api/cases/standalone/pack", headers=amy_hdr, json={
        "container_type": "20GP", "custom_bom": [{**sample_item, "carton_l_cm": 4.0}],
    }).status_code == 422
    # Dim > 500 cm -> 422
    assert client.post("/api/cases/standalone/pack", headers=amy_hdr, json={
        "container_type": "20GP", "custom_bom": [{**sample_item, "carton_w_cm": 501.0}],
    }).status_code == 422
    # Weight <= 0 -> 422
    assert client.post("/api/cases/standalone/pack", headers=amy_hdr, json={
        "container_type": "20GP", "custom_bom": [{**sample_item, "carton_kg": 0.0}],
    }).status_code == 422


def test_h3_h5_debrand_auth_pdf_geometry_and_ocr_pixel_cap(monkeypatch) -> None:
    small_pdf = _make_pdf_b64(pages=1)
    # H3: unauthenticated /api/debrand/upload -> 401
    assert client.post("/api/debrand/upload", json={"filename": "a.pdf", "pdf_base64": small_pdf}).status_code == 401

    amy_hdr = _auth_hdr("amy@tradeflow.io")
    # >30 pages -> 400
    big_pages_pdf = _make_pdf_b64(pages=31)
    assert client.post("/api/debrand/upload", headers=amy_hdr, json={"filename": "many.pdf", "pdf_base64": big_pages_pdf}).status_code == 400
    # >3000pt page dimension -> 400
    huge_page_pdf = _make_pdf_b64(pages=1, width=3200, height=842)
    assert client.post("/api/debrand/upload", headers=amy_hdr, json={"filename": "huge.pdf", "pdf_base64": huge_page_pdf}).status_code == 400

    # H3: debrand rate limit -> 429
    clear_rate_limit_buckets()
    monkeypatch.setenv("TRADEFLOW_DEBRAND_HOURLY_LIMIT", "1")
    rl_hdr = {**amy_hdr, "CF-Connecting-IP": "198.51.100.11"}
    assert client.post("/api/debrand/upload", headers=rl_hdr, json={"filename": "ok.pdf", "pdf_base64": small_pdf}).status_code == 200
    assert client.post("/api/debrand/upload", headers=rl_hdr, json={"filename": "ok.pdf", "pdf_base64": small_pdf}).status_code == 429
    clear_rate_limit_buckets()

    # H5: OCR pixel cap refuses >25MP decompression bomb before decode
    monkeypatch.setattr("backend.media_intake.MAX_OCR_PIXELS", 1000)
    buf = io.BytesIO()
    Image.new("RGB", (60, 60), color=(255, 255, 255)).save(buf, format="PNG")
    txt, status = _ocr_image_bytes(buf.getvalue())
    assert txt == "" and status.startswith("image_too_large:")


def test_h4_body_size_413_and_upload_file_count_cap() -> None:
    # ASGI BodySizeLimitMiddleware rejects >25MB declared Content-Length with 413 + security headers
    r_413 = client.post("/api/auth/login", content=b"{}", headers={
        "Content-Type": "application/json",
        "Content-Length": str(26 * 1024 * 1024),
    })
    assert r_413.status_code == 413
    assert r_413.headers.get("x-content-type-options") == "nosniff"
    assert r_413.headers.get("x-frame-options") == "SAMEORIGIN"
    assert r_413.headers.get("referrer-policy") == "strict-origin-when-cross-origin"

    # >8 files in /api/media/upload -> 400
    amy_hdr = _auth_hdr("amy@tradeflow.io")
    files = [("files", (f"f{i}.txt", b"hello", "text/plain")) for i in range(9)]
    r_many = client.post("/api/media/upload", headers=amy_hdr, files=files)
    assert r_many.status_code == 400


def test_h6_order_patch_strict_whitelist() -> None:
    amy_hdr = _auth_hdr("amy@tradeflow.io")
    chen_hdr = _auth_hdr("chen@tradeflow.io")
    fin_hdr = _auth_hdr("fin@tradeflow.io")

    # Forbidden fields rejected with 422
    for bad_patch in (
        {"order_status": "已电放完结"},
        {"candidates": []},
        {"owner_sales_id": "u-jack"},
        {"fulfillment": {"deposit_status": "paid"}},
        {"fulfillment": {"shipment_status": "Released"}},
        {"append_message": {"ts": "00:00", "from_me": True, "text": "spoof"}},
    ):
        r = client.patch("/api/orders/valve-de-2026", headers=amy_hdr, json=bad_patch)
        assert r.status_code == 422, f"Expected 422 for {bad_patch}, got {r.status_code}"

    # Procurement and finance rejected with 403
    assert client.patch("/api/orders/valve-de-2026", headers=chen_hdr, json={"margin_pct": 25.0}).status_code == 403
    assert client.patch("/api/orders/valve-de-2026", headers=fin_hdr, json={"margin_pct": 25.0}).status_code == 403


def test_h7_frontend_escaping_and_server_candidate_coercion() -> None:
    s1_js = (ROOT / "frontend" / "stage1.js").read_text(encoding="utf-8")
    adm_js = (ROOT / "frontend" / "admin_portal.js").read_text(encoding="utf-8")
    assert "¥${esc(x.unit_price_cny)}" in s1_js
    assert "${esc(x.lead_time_days)}" in s1_js
    assert "${esc(x.moq)}" in s1_js
    assert "${esc(x.score)}" in s1_js
    assert "order_status:" not in s1_js  # H6: stage1.js no longer sends order_status in PATCH
    assert "${esc(h.model)} · ${esc(tAuto(h.supplier))} ¥${esc(h.price_cny)}" in adm_js
    assert "${esc(s.lead_days)}" in adm_js and "${esc(s.score)}" in adm_js


def test_h8_procurement_stage3_strip_and_endpoint_blocks() -> None:
    chen_hdr = _auth_hdr("chen@tradeflow.io")
    pmgr_hdr = _auth_hdr("pmgr@tradeflow.io")
    jack_hdr = _auth_hdr("jack@tradeflow.io")

    for hdr in (chen_hdr, pmgr_hdr):
        orders = client.get("/api/orders", headers=hdr).json()["orders"]
        for o in orders:
            s3 = o["stage3_qc"]
            assert s3["bottom_lines"] == ""
            assert s3["replies"] == []
            assert s3["scenario_title"] == ""
            assert s3["masked_preview"] == ""
            assert s3["messages"] == []

        assert client.get("/api/orders/valve-de-2026/verify-docs", headers=hdr).status_code == 403
        assert client.post("/api/orders/valve-de-2026/audit-draft", headers=hdr, json={"draft_text": "USD 60"}).status_code == 403

    # H8: audit-draft enforces row-level access (Jack does not own valve-de-2026 -> 403)
    assert client.post("/api/orders/valve-de-2026/audit-draft", headers=jack_hdr, json={"draft_text": "USD 70"}).status_code == 403


def test_m1_rate_limit_ignores_spoofed_xff(monkeypatch) -> None:
    clear_rate_limit_buckets()
    monkeypatch.setenv("TRADEFLOW_AI_PUBLIC_HOURLY_LIMIT", "2")
    monkeypatch.setenv("TRADEFLOW_LLM_API_KEY", "")
    monkeypatch.setenv("TRADEFLOW_FORCE_RATE_LIMIT", "true")
    try:
        # Rotating X-Forwarded-For (including 127.0.0.1) MUST NOT bypass rate limit
        r1 = client.post("/api/public/ai-demo/parse-inquiry", headers={"X-Forwarded-For": "1.1.1.1"}, json={"raw_text": "Quote 100 pcs valve"})
        r2 = client.post("/api/public/ai-demo/parse-inquiry", headers={"X-Forwarded-For": "127.0.0.1"}, json={"raw_text": "Quote 100 pcs valve"})
        r3 = client.post("/api/public/ai-demo/parse-inquiry", headers={"X-Forwarded-For": "8.8.8.8"}, json={"raw_text": "Quote 100 pcs valve"})
        assert r1.status_code == 200 and r2.status_code == 200 and r3.status_code == 429
    finally:
        clear_rate_limit_buckets()


def test_m2_m3_m4_demo_locks_webhook_plan_and_settings_schema(monkeypatch) -> None:
    ceo_hdr = _auth_hdr("lin@tradeflow.io")
    monkeypatch.setenv("TRADEFLOW_DEMO_PROTECT", "true")

    # M2: WhatsApp webhook blocked on ten-default in demo mode; sanitized channel hides secret
    cfg = get_kv("channel_integrations", DEFAULT_DB_PATH, "ten-default")
    san = sanitize_channel_settings(cfg)
    assert "whatsapp_webhook_secret" not in san and san["has_whatsapp_webhook_secret"] is True
    assert client.post(
        "/api/integrations/webhook/whatsapp",
        headers={"X-Webhook-Secret": cfg["whatsapp_webhook_secret"]},
        json={"tenant_id": "ten-default", "case_id": "valve-de-2026", "sender": "Marcus", "text": "ping"},
    ).status_code == 403

    # M3: ten-default admin writes blocked in demo mode
    assert client.post("/api/admin/plan", headers=ceo_hdr, json={"plan": "free"}).status_code == 403
    assert client.post("/api/admin/users", headers=ceo_hdr, json={"name": "Hack", "email": "hack@x.io", "role": "sales"}).status_code == 403
    assert client.post("/api/admin/invitations", headers=ceo_hdr, json={"email": "inv@x.io", "role": "sales"}).status_code == 403
    for sec, body in (
        ("company_settings", {"company_name_en": "Pwned"}),
        ("departments", []),
        ("product_categories", []),
        ("notices", []),
        ("inspection_rules", []),
    ):
        assert client.patch(f"/api/admin/{sec}", headers=ceo_hdr, json={"data": body}).status_code == 403

    # M4: register-tenant forces plan="free" even if enterprise requested
    tag = uuid.uuid4().hex[:6]
    r_reg = client.post("/api/auth/register-tenant", json={
        "company_name_zh": f"安全测试贸易_{tag}", "company_name_en": f"SecTest_{tag}",
        "founder_name": "测试总", "email": f"sec_{tag}@sectest.io",
        "password": "Password123!", "plan": "enterprise",
    })
    assert r_reg.status_code == 200
    new_tid = r_reg.json()["user"]["tenant_id"]
    t_hdr = {"Authorization": f"Bearer {r_reg.json()['token']}"}
    try:
        assert r_reg.json()["user"]["plan"] == "free"
        assert r_reg.json()["user"]["seat_limit"] == 3
        assert r_reg.json()["user"]["order_limit"] == 20

        # Real tenant CAN edit settings, and gets 422 on wrong schema or >64KB payload
        assert client.patch("/api/admin/company_settings", headers=t_hdr, json={"data": {"tax_id": "CN-12345"}}).status_code == 200
        assert client.patch("/api/admin/departments", headers=t_hdr, json={"data": {"not": "a-list"}}).status_code == 422
        assert client.patch("/api/admin/notices", headers=t_hdr, json={"data": [{"id": "n1", "title": "A" * 70_000}]}).status_code == 422

        # M2: Real tenant webhook works with valid secret and caps message text to <=4000 chars
        r_ord = client.post("/api/orders", headers=t_hdr, json={"service_type": "freight", "title": "WH Test", "customer_name": "WH Buyer", "destination_port": "Rotterdam"})
        assert r_ord.status_code == 200
        wh_cid = r_ord.json()["case_id"]
        t_cfg = get_kv("channel_integrations", DEFAULT_DB_PATH, new_tid)
        r_wh = client.post(
            "/api/integrations/webhook/whatsapp",
            headers={"X-Webhook-Secret": t_cfg["whatsapp_webhook_secret"]},
            json={"tenant_id": new_tid, "case_id": wh_cid, "sender": "WH Buyer", "text": "X" * 5500},
        )
        assert r_wh.status_code == 200
        msgs = client.get("/api/orders", headers=t_hdr).json()["orders"][0]["stage3_qc"]["messages"]
        assert len(msgs[-1]["text"]) <= 4050  # "[WhatsApp · WH Buyer] " + 4000 chars max
        client.delete(f"/api/orders/{wh_cid}", headers=t_hdr)
    finally:
        _cleanup_tenant(new_tid)

    # M4: register-tenant rate limited per IP
    clear_rate_limit_buckets()
    monkeypatch.setenv("TRADEFLOW_REGISTER_LIMIT_15MIN", "1")
    rl_hdr = {"CF-Connecting-IP": "198.51.100.77"}
    try:
        assert client.post("/api/auth/register-tenant", headers=rl_hdr, json={"company_name_zh": "", "email": "bad", "password": "123"}).status_code == 400
        assert client.post("/api/auth/register-tenant", headers=rl_hdr, json={"company_name_zh": "", "email": "bad", "password": "123"}).status_code == 429
    finally:
        clear_rate_limit_buckets()


def test_m5_ssrf_guard_and_env_key_isolation(monkeypatch) -> None:
    monkeypatch.delenv("TRADEFLOW_ALLOW_PRIVATE_OUTBOUND", raising=False)
    for bad_url in (
        "http://api.deepseek.com/v1",
        "https://127.0.0.1/v1",
        "https://[::1]/v1",
        "https://localhost:8080/v1",
        "https://10.0.0.1/v1",
        "https://192.168.1.1/v1",
        "https://169.254.169.254/latest/meta-data",
        "https://100.100.100.200/latest/meta-data",
        "https://user:pass@api.openai.com/v1",
    ):
        assert check_public_https_url(bad_url) is not None, f"Should block {bad_url}"

    for bad_host in ("127.0.0.1", "169.254.169.254", "100.100.100.200", "10.1.2.3", "localhost", "db.internal"):
        assert check_public_host(bad_host, 465) is not None

    # M5: Overriding base_url without tenant api_key must NOT send env API key
    res_meta = probe_ai_connection("ten-default", override={"base_url": "http://100.100.100.200/v1"})
    assert res_meta["ok"] is False

    # Deterministic public DNS mock so test doesn't depend on local proxy/fake-IP DNS
    import socket as _sock
    orig_getaddrinfo = _sock.getaddrinfo

    def _mock_dns(host, port, *a, **kw):
        if host == "public-llm.example":
            return [(_sock.AF_INET, _sock.SOCK_STREAM, _sock.IPPROTO_TCP, "", ("93.184.216.34", port or 443))]
        return orig_getaddrinfo(host, port, *a, **kw)

    monkeypatch.setattr("backend.net_guard.socket.getaddrinfo", _mock_dns)
    res_ext = probe_ai_connection("ten-default", override={"base_url": "https://public-llm.example/v1"})
    assert res_ext["ok"] is False and "API Key" in res_ext["detail"]
    cfg_rt = resolve_runtime_ai_config("ten-default", override={"base_url": "https://public-llm.example/v1"})
    assert cfg_rt["base_url"] != "https://public-llm.example/v1"


def test_m7_health_and_low_hardening() -> None:
    r_h = client.get("/api/health")
    assert r_h.status_code == 200
    body = r_h.json()
    assert set(body.keys()) == {"status", "version", "database"}
    assert set(body["database"].keys()) == {"dialect"}
    assert "version" not in body["database"]

    # Low: memo toggle owner check (Jack cannot toggle Amy's memo mm-1)
    jack_hdr = _auth_hdr("jack@tradeflow.io")
    assert client.post("/api/memos", headers=jack_hdr, json={"toggle_id": "mm-1"}).status_code == 403

    # Low: unknown action rejected
    assert client.post("/api/orders/power-us-2026/action", headers=jack_hdr, json={"action": "drop_table"}).status_code == 403

    # Low: new password <8 chars rejected
    assert client.post("/api/auth/register-tenant", json={
        "company_name_zh": "短密公司", "email": f"short_{uuid.uuid4().hex[:6]}@x.io", "password": "1234567",
    }).status_code == 400

    # M8: add_inquiry_media rejects cross-tenant or arbitrary URLs
    amy_hdr = _auth_hdr("amy@tradeflow.io")
    assert client.post("/api/orders/valve-de-2026/action", headers=amy_hdr, json={
        "action": "add_inquiry_media",
        "items": [{"url": "assets/inquiry_media/ten-other/20261203/secret.png", "filename": "secret.png"}],
    }).status_code == 400
    assert client.post("/api/orders/valve-de-2026/action", headers=amy_hdr, json={
        "action": "add_inquiry_media",
        "items": [{"url": "https://evil.example/x.png", "filename": "x.png"}],
    }).status_code == 400

    # M9: BOM spreadsheet import rejects >2000 rows
    big_csv = "Model,Name,HS,Qty,CNY\n" + "\n".join(f"M{i},Valve {i},8481.80,10,100" for i in range(2005))
    r_big = client.post("/api/orders/import-bom", headers=amy_hdr, json={
        "filename": "big.csv",
        "content_base64": base64.b64encode(big_csv.encode("utf-8")).decode("ascii"),
    })
    assert r_big.status_code == 400


def test_p0_global_exception_handler_returns_clean_json(monkeypatch) -> None:
    def _boom(*_a, **_kw):
        raise RuntimeError("secret-db-password-leak-check")

    monkeypatch.setattr("backend.app.list_orders", _boom)
    no_raise_client = TestClient(app, raise_server_exceptions=False)
    amy_hdr = _auth_hdr("amy@tradeflow.io")
    r = no_raise_client.get("/api/orders", headers=amy_hdr)
    assert r.status_code == 500
    assert r.json() == {"detail": "Internal server error"}
    assert "secret-db-password-leak-check" not in r.text


def test_p0_self_registered_tenant_create_order_without_os_cjk_fonts(monkeypatch) -> None:
    """Reproduce live ECS P0: fresh tenant POST /api/orders (ceo_direct=False & True) on bare Linux without Windows CJK fonts."""
    monkeypatch.setenv("TRADEFLOW_LLM_API_KEY", "")
    # Simulate bare Linux/Docker container with no Windows/OS CJK font files installed!
    monkeypatch.setattr("backend.pdf_fixtures._find_cjk_font", lambda: None)

    tag = uuid.uuid4().hex[:6]
    r_reg = client.post("/api/auth/register-tenant", json={
        "company_name_zh": f"新建单实测贸易_{tag}", "company_name_en": f"OrderFlow_{tag} Ltd",
        "founder_name": "林创始人", "email": f"founder_{tag}@orderflow.io", "password": "Password123!",
    })
    assert r_reg.status_code == 200
    tid = r_reg.json()["user"]["tenant_id"]
    hdr = {"Authorization": f"Bearer {r_reg.json()['token']}"}

    raw_sample = (
        "From: Stefan Mueller (RheinTech GmbH)\n"
        "Subject: RFQ Industrial Valves CIF Rotterdam EUR\n"
        "Hi team, please quote CIF Rotterdam in EUR:\n"
        "1) BV-DN65: SS316 Flanged Ball Valve DN65 PN40 - 120 pcs (HS 8481.80) 54x40x36cm\n"
        "2) ACT-E50: Electric Valve Actuator 24V - 60 sets\n"
        "Need CE & EN 10204 3.1 mill cert, target under EUR 42,000 total.\n"
        "Best regards,\nStefan Mueller"
    )
    created_ids: list[str] = []
    try:
        r_parse = client.post("/api/orders/parse-inquiry", headers=hdr, json={"raw_text": raw_sample, "media_items": []})
        assert r_parse.status_code == 200
        d = r_parse.json()
        assert d["engine_mode"] == "rule_fallback"
        assert d["destination_port"] == "Rotterdam" and d["currency"] == "EUR"
        assert len(d["skus"]) == 2

        for ceo_direct in (False, True):
            payload = {
                "service_type": d.get("service_type") or "full_agent",
                "title": d.get("title") or "成品寻源询盘",
                "customer_name": d.get("customer_name") or "Overseas Buyer",
                "buyer_country": d.get("buyer_country") or "EU",
                "destination_port": d.get("destination_port") or "Rotterdam",
                "incoterm": d.get("incoterm") or "CIF Rotterdam",
                "currency": d.get("currency") or "EUR",
                "supplier_cn": "温州测试阀业" if ceo_direct else "",
                "brand_short": "SUPPLIER",
                "margin_pct": 22,
                "min_lead_days": 20,
                "inquiry_requirements": d.get("inquiry_requirements") or d.get("ai_summary") or raw_sample[:400],
                "client_target_note": d.get("client_target_note") or "",
                "inquiry_media": [],
                "inquiry_check": d.get("inquiry_check") or {},
                "buyer_message": raw_sample,
                "skus": [
                    {
                        **s,
                        "model": s.get("model") or "SKU-01",
                        "demand": s.get("name_en") or s.get("demand") or "出口成品",
                        "name_en": s.get("name_en") or s.get("demand") or "Export Product",
                        "unit_price_cny": 180.0 if ceo_direct else 0,
                    }
                    for s in d["skus"]
                ],
                "freight_lines": [],
            }
            r_ord = client.post("/api/orders", headers=hdr, json=payload)
            assert r_ord.status_code == 200, f"ceo_direct={ceo_direct} failed: {r_ord.text}"
            od = r_ord.json()
            created_ids.append(od["case_id"])
            assert len(od["stage2_doc"]["extracted_bom"]) == 2
            assert all(item["demand"] for item in od["stage2_doc"]["extracted_bom"])
            assert od["fulfillment"]["production_stage"] == "not_started"
    finally:
        for cid in created_ids:
            client.delete(f"/api/orders/{cid}", headers=hdr)
        _cleanup_tenant(tid)


def test_p0_rfq_rule_parser_gothenburg_and_unknown_port(monkeypatch) -> None:
    monkeypatch.setenv("TRADEFLOW_LLM_API_KEY", "")
    clear_rate_limit_buckets()

    raw = "From: Alice (Nordic Home AB) Please quote FOB Ningbo in USD for 500 pcs SS316 Vacuum Flask 500ml HS 9617.00, delivery to Gothenburg."
    r = client.post("/api/public/ai-demo/parse-inquiry", json={"raw_text": raw})
    assert r.status_code == 200
    d = r.json()
    assert d["engine_mode"] == "rule_fallback"
    assert d["customer_name"] == "Alice (Nordic Home AB)"
    assert d["destination_port"] == "Gothenburg"
    assert d["buyer_country"] == "Sweden"
    assert d["currency"] == "USD"
    assert d["incoterm"] == "FOB Ningbo"
    assert len(d["skus"]) == 1
    assert d["skus"][0]["name_en"] == "SS316 Vacuum Flask 500ml"
    assert d["skus"][0]["qty"] == 500
    assert d["skus"][0]["hs_code"] == "9617.00"

    # Unknown destination must NOT falsely default to Hamburg / Germany
    unk = parse_inquiry_text("Please quote 250 pcs Titanium CNC Bracket in USD.")
    assert unk["destination_port"] == ""
    assert unk["buyer_country"] == ""
    assert unk["skus"][0]["name_en"] == "Titanium CNC Bracket"
    assert unk["skus"][0]["qty"] == 250


def test_p1_copilot_live_totals_and_seed_integrity(monkeypatch) -> None:
    monkeypatch.setenv("TRADEFLOW_LLM_API_KEY", "")
    reset_default_demo_workspace(DEFAULT_DB_PATH)

    ceo_hdr = _auth_hdr("lin@tradeflow.io")
    chen_hdr = _auth_hdr("chen@tradeflow.io")

    orders = {o["case_id"]: o for o in client.get("/api/orders", headers=ceo_hdr).json()["orders"]}

    # P1: power-us-2026 unclaimed inquiry reflects pre-order stage (not "placed")
    pwr = orders["power-us-2026"]
    assert pwr["record_stage"] == "inquiry"
    assert pwr["ownership"]["in_public_pool"] is True
    assert pwr["fulfillment"]["production_stage"] == "not_started"
    assert pwr["fulfillment"]["claimed_by"] == ""

    # P1: valve-de-2026 total & 30%+70% split align with BOM QT ($42,841.88)
    vlv = orders["valve-de-2026"]
    assert abs(vlv["order_value_usd"] - 42841.88) < 0.05
    assert abs((vlv["fulfillment"]["deposit_usd"] + vlv["fulfillment"]["balance_usd"]) - vlv["order_value_usd"]) < 0.05

    # P1: Copilot rule_fallback reports real live totals per currency, never stale 94,800 / 58,400 / 42,600
    r_cop = client.post("/api/ai/copilot", headers=ceo_hdr, json={"question": "请汇总当前所有订单总额和毛利率"})
    assert r_cop.status_code == 200
    ans = r_cop.json()["answer"]
    assert r_cop.json()["engine_mode"] == "rule_fallback"
    assert "42,841.88" in ans and "56,018.52" in ans and "116,509.97" in ans
    assert "94,800" not in ans and "58,400" not in ans and "42,600" not in ans

    # Procurement Copilot overview never leaks client prices or margins
    r_proc = client.post("/api/ai/copilot", headers=chen_hdr, json={"question": "汇总当前可见订单概况"})
    assert r_proc.status_code == 200
    proc_ans = r_proc.json()["answer"]
    assert "42,841" not in proc_ans and "56,018" not in proc_ans and "USD" not in proc_ans


def test_forged_cf_connecting_ip_ignored_for_external_peer() -> None:
    from starlette.requests import Request as StarletteRequest
    from backend.demo_guard import extract_client_ip

    # External peer (e.g. direct hit or Nginx --proxy-headers resolved IP) cannot spoof CF-Connecting-IP
    ext_req = StarletteRequest({
        "type": "http",
        "client": ("203.0.113.77", 54321),
        "headers": [(b"cf-connecting-ip", b"198.51.100.99")],
    })
    assert extract_client_ip(ext_req) == "203.0.113.77"

    # Loopback tunnel peer (cloudflared on 127.0.0.1) properly extracts CF-Connecting-IP
    tun_req = StarletteRequest({
        "type": "http",
        "client": ("127.0.0.1", 54321),
        "headers": [(b"cf-connecting-ip", b"198.51.100.88")],
    })
    assert extract_client_ip(tun_req) == "198.51.100.88"


def test_static_cache_control_and_runtime_script_manifest() -> None:
    # HTML entry negotiates via ETag (never stale cached HTML)
    r_html = client.get("/")
    assert r_html.status_code == 200
    assert r_html.headers.get("cache-control") == "no-cache"

    # Versioned static assets get 1-year immutable cache; unversioned get 1h fallback; 404s are never cached
    r_ver = client.get("/styles.css?v=13.21")
    assert r_ver.status_code == 200
    assert r_ver.headers.get("cache-control") == "public, max-age=31536000, immutable"

    r_unver = client.get("/styles.css")
    assert r_unver.status_code == 200
    assert r_unver.headers.get("cache-control") == "public, max-age=3600"

    r_404 = client.get("/nonexistent_asset.js?v=99")
    assert r_404.status_code == 404
    assert r_404.headers.get("cache-control") is None

    # Every public <script> in index.html and every lazy WORKSPACE_SCRIPTS entry in app.js must exist on disk
    fe_dir = ROOT / "frontend"
    idx_html = (fe_dir / "index.html").read_text(encoding="utf-8")
    pub_srcs = re.findall(r'<script\s+defer\s+src="([^"?]+)(?:\?[^"]*)?"', idx_html)
    assert len(pub_srcs) == 7
    assert "admin_portal.js" not in idx_html and "stage1.js" not in idx_html
    for fn in pub_srcs:
        assert (fe_dir / fn).is_file(), f"Missing public script on disk: {fn}"

    app_js = (fe_dir / "app.js").read_text(encoding="utf-8")
    m = re.search(r"const WORKSPACE_SCRIPTS\s*=\s*\[(.*?)\];", app_js, re.S)
    assert m is not None
    ws_srcs = re.findall(r'"([^"?]+)(?:\?[^"]*)?"', m.group(1))
    assert len(ws_srcs) == 10
    for fn in ws_srcs:
        assert (fe_dir / fn).is_file(), f"Missing lazy workspace script on disk: {fn}"


