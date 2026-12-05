# -*- coding: utf-8 -*-
"""外贸全链路 AI 业务工作台端到端与边界回归测试。"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import BUNDLE_PATH, app
from backend.compliance_kb import query_compliance
from backend.engine_bridge import load_reply_qc_engine
from backend.schema import ShowcaseBundle

client = TestClient(app)


def test_showcase_bundle_generated_and_valid() -> None:
    assert BUNDLE_PATH.is_file(), "showcase_bundle.json 尚未生成"
    bundle = ShowcaseBundle.model_validate(json.loads(BUNDLE_PATH.read_text(encoding="utf-8")))
    assert len(bundle.cases) == 3
    for c in bundle.cases:
        assert len(c.stage1_sourcing.rejected_candidates) == c.stage1_sourcing.filtered_out_low_score
        assert c.stage2_doc.residual_brand_count == 0
        assert c.stage2_doc.gate_passed is True
        assert len(c.stage2_doc.extracted_bom) == 4
        assert c.stage3_qc.masked_pii_count >= 1
        assert c.stage3_qc.qc_status == "ok"
        assert c.stage4_pack.gate_passed is True
        assert c.stage4_pack.unfitted_count == 0
        assert len(c.stage4_pack.negative_gate_demo) >= 1


def test_compliance_grounded_and_refusal() -> None:
    ok = query_compliance("德国出口 DN80 不锈钢球阀 PED CE", country_hint="德国")
    assert ok.status == "grounded"
    assert len(ok.citations) >= 1

    refused = query_compliance("转口智利圣安东尼奥港最新反倾销税率", country_hint="智利")
    assert refused.status == "refused"
    assert refused.citations == []


def test_reply_qc_empty_reply_guard_skips() -> None:
    score_mod, _ = load_reply_qc_engine()
    seg_empty = score_mod.render_segment(
        {
            "id": "empty-test",
            "customer_name": "Buyer",
            "messages": [{"ts": "10:00", "from_me": False, "text": "Reach me at +49 40 5550192"}],
        }
    )
    assert seg_empty["guard"] == "empty"
    assert seg_empty["masked_count"] == 0

    seg_ok = score_mod.render_segment(
        {
            "id": "pii-test",
            "customer_name": "Buyer",
            "messages": [
                {"ts": "10:00", "from_me": False, "text": "Email me at buyer@example.de"},
                {"ts": "10:02", "from_me": True, "text": "Sure, quotation sent."},
            ],
        }
    )
    assert seg_ok["guard"] == "ok"
    assert seg_ok["masked_count"] == 1
    assert "buyer@example.de" not in seg_ok["context"]


def test_api_health_cases_and_pack_fault_injection() -> None:
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_cases = client.get("/api/cases")
    assert r_cases.status_code == 200
    assert len(r_cases.json()["cases"]) == 3

    r_guard = client.post(
        "/api/cases/valve-de-2026/qc/check",
        json={
            "customer_name": "Marcus",
            "messages": [{"ts": "09:00", "from_me": False, "text": "Email me at a@b.example.com"}],
        },
    )
    assert r_guard.status_code == 200
    assert r_guard.json()["guard_status"] == "empty"
    assert r_guard.json()["qc_status"] == "skipped"
    assert r_guard.json()["masked_pii_count"] == 0

    r_fault = client.post(
        "/api/cases/bottle-es-2026/pack",
        json={"container_type": "40HQ", "pack_mode": "grouped", "inject_fault": True},
    )
    assert r_fault.status_code == 200
    body = r_fault.json()
    assert body["gate_passed"] is False
    assert any(i["code"] in ("out_of_bounds", "unsupported") for i in body["issues"])


def test_preview_assets_exist_on_disk() -> None:
    bundle = ShowcaseBundle.model_validate(json.loads(BUNDLE_PATH.read_text(encoding="utf-8")))
    frontend_root = Path(BUNDLE_PATH).resolve().parent.parent
    for c in bundle.cases:
        for rel in c.stage2_doc.before_preview_images + c.stage2_doc.after_preview_images:
            assert (frontend_root / rel).is_file(), f"缺少预览图：{rel}"


def test_live_pdf_upload_debrand_and_custom_bom_pack() -> None:
    import base64
    import tempfile
    from backend.pdf_fixtures import generate_catalog_pdf
    from backend.sample_cases import SAMPLE_CASE_SPECS

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as td:
        pdf_file = generate_catalog_pdf(SAMPLE_CASE_SPECS[0]["doc"], Path(td) / "demo_cat.pdf")
        b64 = base64.b64encode(pdf_file.read_bytes()).decode("ascii")

    # H3/H1: PDF 去品牌与自定义 BOM 排柜均需登录鉴权（匿名拦截见 test_security.py）
    amy_hdr = _auth_hdr("amy@tradeflow.io")
    r_up = client.post(
        "/api/debrand/upload",
        headers=amy_hdr,
        json={
            "filename": "demo_cat.pdf",
            "pdf_base64": b64,
            "brand_tokens": ["HUADUAN", "Huaduan", "Wenzhou Huaduan"],
            "auto_drop": True,
        },
    )
    assert r_up.status_code == 200
    up_body = r_up.json()
    assert up_body["gate_passed"] is True
    assert up_body["residual_brand_count"] == 0
    assert up_body["original_pages"] == 4
    assert up_body["output_pages"] == 3
    assert len(up_body["dropped_pages"]) == 1
    assert up_body["bom_status"] == "no_quote_table"
    assert len(up_body["clean_pdf_base64"]) > 100

    # 非法 PDF 上传边界拒绝验证
    r_bad = client.post(
        "/api/debrand/upload",
        headers=amy_hdr,
        json={"filename": "bad.pdf", "pdf_base64": base64.b64encode(b"not-a-valid-pdf-header-at-all").decode("ascii")},
    )
    assert r_bad.status_code == 400

    # 自定义 BOM 调整箱数后实时排柜
    cases = client.get("/api/cases").json()["cases"]
    custom_bom = cases[0]["stage2_doc"]["extracted_bom"]
    custom_bom[0]["cartons"] = 10
    r_pack = client.post(
        "/api/cases/valve-de-2026/pack",
        headers=amy_hdr,
        json={"container_type": "20GP", "pack_mode": "compact", "custom_bom": custom_bom},
    )
    assert r_pack.status_code == 200
    assert r_pack.json()["total_cartons_requested"] == 10 + sum(x["cartons"] for x in custom_bom[1:])


def _auth_hdr(email: str, password: str = "Trade2026!") -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, f"Login failed for {email}: {r.text}"
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_saas_v3_orders_crud_and_draft_auditor() -> None:
    ceo_hdr = _auth_hdr("lin@tradeflow.io")
    r_list = client.get("/api/orders", headers=ceo_hdr)
    assert r_list.status_code == 200
    initial_orders = r_list.json()["orders"]
    assert len(initial_orders) >= 3
    assert initial_orders[0]["stage2_doc"]["clean_pdf_url"].endswith(".pdf")

    # 发送前草稿风控审校：破底价 + 透支交期应被拦截
    r_bad_draft = client.post(
        "/api/orders/valve-de-2026/audit-draft",
        headers=ceo_hdr,
        json={"draft_text": "Hi Marcus, okay we can do USD 55 and ship in 7 days for you."},
    )
    assert r_bad_draft.status_code == 200
    bad_res = r_bad_draft.json()
    assert bad_res["passed"] is False
    assert len(bad_res["risks"]) >= 2
    assert "USD 68" in bad_res["suggested_en"]

    # 合规草稿应放行
    r_ok_draft = client.post(
        "/api/orders/valve-de-2026/audit-draft",
        headers=ceo_hdr,
        json={"draft_text": "Hi Marcus, our best FOB offer is USD 72 with a 20-day production schedule."},
    )
    assert r_ok_draft.status_code == 200
    assert r_ok_draft.json()["passed"] is True

    # 新建真实订单 -> 修改毛利率持久化 -> 删除测试自建单
    amy_hdr = _auth_hdr("amy@tradeflow.io")
    r_create = client.post(
        "/api/orders",
        headers=amy_hdr,
        json={
            "title": "澳洲测试热泵订单",
            "customer_name": "Liam Test",
            "buyer_country": "Australia",
            "destination_port": "Sydney",
            "incoterm": "FOB Guangzhou",
            "fx_rate": 7.2,
            "supplier_cn": "测试热能厂",
            "brand_short": "TESTHP",
            "skus": [{"model": "HP-10", "demand": "变频热泵", "qty": 20, "unit_price_cny": 3000, "carton_l_cm": 90, "carton_w_cm": 45, "carton_h_cm": 65, "carton_kg": 55}],
        },
    )
    assert r_create.status_code == 200
    created = r_create.json()
    cid = created["case_id"]
    assert created["workflow"]["is_user_created"] is True
    assert created["ownership"]["owner_sales_id"] == "u-amy"
    assert created["ownership"]["in_public_pool"] is True

    try:
        # H6: PATCH 仅接收白名单核价字段，保存核价时由服务端自动将询盘推进至“报价沟通中”
        r_patch = client.patch(f"/api/orders/{cid}", headers=amy_hdr, json={"margin_pct": 28.5})
        assert r_patch.status_code == 200
        assert r_patch.json()["workflow"]["margin_pct"] == 28.5
        assert r_patch.json()["workflow"]["order_status"] == "报价沟通中"
    finally:
        r_del = client.delete(f"/api/orders/{cid}", headers=amy_hdr)
        assert r_del.status_code == 200


def test_v4_profit_isolation_role_gates_and_shipment_hard_gate() -> None:
    ceo_hdr = _auth_hdr("lin@tradeflow.io")
    amy_hdr = _auth_hdr("amy@tradeflow.io")
    jack_hdr = _auth_hdr("jack@tradeflow.io")
    chen_hdr = _auth_hdr("chen@tradeflow.io")

    # 1. Procurement 利润隔离：严格隐藏客户外币报价、毛利率、查单外链与买家原始记录
    r_proc = client.get("/api/orders", headers=chen_hdr)
    assert r_proc.status_code == 200
    proc_order = r_proc.json()["orders"][0]
    assert proc_order["profit_isolated"] is True
    assert proc_order["order_value_usd"] is None
    assert proc_order["tracking_token"] is None
    assert proc_order["workflow"]["margin_pct"] is None
    assert proc_order["fulfillment"]["deposit_usd"] is None
    assert proc_order["stage3_qc"]["messages"] == []

    # 2. 独立签名买家追踪外链（与内部账号彻底解耦，篡改签名立即 403）
    amy_orders = client.get("/api/orders", headers=amy_hdr).json()["orders"]
    bottle_tok = next(o["tracking_token"] for o in amy_orders if o["case_id"] == "bottle-es-2026")
    r_track = client.get(f"/api/public/track/{bottle_tok}")
    assert r_track.status_code == 200
    assert r_track.json()["public_stage"] == "Processing"
    assert client.get(f"/api/public/track/{bottle_tok}tampered").status_code == 403

    # 3. 角色硬门禁：业务员越权批付工厂预付款或改银行账户均须 403 拦截
    assert client.post("/api/orders/power-us-2026/action", headers=jack_hdr, json={"action": "disburse_prepay"}).status_code == 403
    assert client.patch("/api/admin/company_settings", headers=amy_hdr, json={"data": {"swift_code": "HACK"}}).status_code == 403

    # 4. 100 分制银行水单智能匹配高分识别
    slips = client.get("/api/finance", headers=ceo_hdr).json()["slips"]
    valve_slip = next(s for s in slips if s["slip_id"] == "BNK-20261201-01")
    assert valve_slip["recommendations"][0]["order_id"] == "valve-de-2026"
    assert valve_slip["recommendations"][0]["score"] >= 85

    # 5. 装船 (Loaded) 硬门禁 & 已收定金禁止回退
    r_block_ship = client.post("/api/orders/bottle-es-2026/action", headers=chen_hdr, json={"action": "advance_shipment", "shipment_status": "Loaded", "vessel_voyage": "MSC VALENCIA / V.648W"})
    assert r_block_ship.status_code == 400 and "尾款" in r_block_ship.json()["detail"]
    assert client.post("/api/orders/bottle-es-2026/action", headers=amy_hdr, json={"action": "rollback_order"}).status_code == 400

    # 6. 纯海运货代单 (freight) 双业务线建单闭环
    r_frt = client.post("/api/orders", headers=amy_hdr, json={"service_type": "freight", "title": "鹿特丹整柜订舱货代单", "customer_name": "EuroLog BV", "destination_port": "Rotterdam", "freight_lines": [{"item": "Ocean Freight 40HQ", "cost_usd": 2200, "client_usd": 2780}]})
    assert r_frt.status_code == 200
    assert client.delete(f"/api/orders/{r_frt.json()['case_id']}", headers=amy_hdr).status_code == 200


def test_v5_multi_tenant_row_level_rbac_pool_claim_and_disable_kick() -> None:
    import uuid
    from sqlalchemy import delete
    from backend.db import get_session
    from backend.governance_store import SEED_GOVERNANCE, set_kv
    from backend.models import GovernanceKV, SaasTenant
    from backend.store import DEFAULT_DB_PATH

    # 1. 未登录或伪造旧版 X-Role 头均被 401 硬拦截
    assert client.get("/api/orders").status_code == 401
    assert client.get("/api/orders", headers={"X-Role": "ceo"}).status_code == 401

    # 2. 业务员行级防撬单隔离：Amy 仅见本人 2 单，Jack 仅见本人 1 单，互相越权 PATCH 返 403
    amy_hdr = _auth_hdr("amy@tradeflow.io")
    jack_hdr = _auth_hdr("jack@tradeflow.io")
    amy_ids = {o["case_id"] for o in client.get("/api/orders", headers=amy_hdr).json()["orders"]}
    jack_ids = {o["case_id"] for o in client.get("/api/orders", headers=jack_hdr).json()["orders"]}
    assert amy_ids == {"valve-de-2026", "bottle-es-2026"}
    assert jack_ids == {"power-us-2026"}
    assert client.patch("/api/orders/power-us-2026", headers=amy_hdr, json={"margin_pct": 18}).status_code == 403
    assert len(client.get("/api/master-data", headers=jack_hdr).json()["customers"]) == 1

    # 3. 采购公海认领池与独占锁：小周仅见公海池单，老陈认领新单后小周立即失去可见与操作权
    chen_hdr = _auth_hdr("chen@tradeflow.io")
    zhou_hdr = _auth_hdr("zhou@tradeflow.io")
    zhou_ids = {o["case_id"] for o in client.get("/api/orders", headers=zhou_hdr).json()["orders"]}
    assert "power-us-2026" in zhou_ids and "valve-de-2026" not in zhou_ids

    r_pool_ord = client.post("/api/orders", headers=jack_hdr, json={"service_type": "freight", "title": "公海认领测试单", "customer_name": "PoolTest LLC", "destination_port": "LA"})
    pool_cid = r_pool_ord.json()["case_id"]
    assert any(o["case_id"] == pool_cid for o in client.get("/api/orders", headers=zhou_hdr).json()["orders"])
    assert client.post(f"/api/orders/{pool_cid}/action", headers=chen_hdr, json={"action": "claim_order"}).status_code == 200
    assert not any(o["case_id"] == pool_cid for o in client.get("/api/orders", headers=zhou_hdr).json()["orders"])
    assert client.post(f"/api/orders/{pool_cid}/action", headers=zhou_hdr, json={"action": "claim_order"}).status_code == 403
    client.delete(f"/api/orders/{pool_cid}", headers=jack_hdr)

    # 4. 新企业租户自助开户 + 跨租户零泄漏 + 员工创建与停用踢下线闭环
    tag = uuid.uuid4().hex[:6]
    r_reg = client.post("/api/auth/register-tenant", json={"company_name_zh": f"测试远航贸易_{tag}", "company_name_en": f"OceanTest_{tag} Ltd.", "founder_name": "张总", "email": f"ceo_{tag}@oceantest.io", "password": "Password123!"})
    assert r_reg.status_code == 200
    new_tid = r_reg.json()["user"]["tenant_id"]
    t2_ceo_hdr = {"Authorization": f"Bearer {r_reg.json()['token']}"}
    assert client.get("/api/orders", headers=t2_ceo_hdr).json()["orders"] == []

    staff_email = f"sales_{tag}@oceantest.io"
    r_add = client.post("/api/admin/users", headers=t2_ceo_hdr, json={"name": "新业务小李", "email": staff_email, "password": "StaffPass123!", "role": "sales"})
    assert r_add.status_code == 200
    staff_uid = next(m["user_id"] for m in r_add.json()["team_members"] if m["email"] == staff_email)
    staff_hdr = _auth_hdr(staff_email, "StaffPass123!")
    assert client.get("/api/orders", headers=staff_hdr).status_code == 200

    # CEO 停用该员工后，其既有 Token 立即被 401 踢下线
    assert client.post("/api/admin/users", headers=t2_ceo_hdr, json={"toggle_user_id": staff_uid}).status_code == 200
    assert client.get("/api/orders", headers=staff_hdr).status_code == 401

    # 清理测试产生的临时租户与通知副作用，保持默认演示库整洁
    with get_session(DEFAULT_DB_PATH) as sess:
        sess.execute(delete(GovernanceKV).where(GovernanceKV.k.like(f"{new_tid}:%")))
        t_obj = sess.get(SaasTenant, new_tid)
        if t_obj:
            sess.delete(t_obj)
    set_kv("notifications", SEED_GOVERNANCE["notifications"], DEFAULT_DB_PATH, "ten-default")
    set_kv("audit_logs", SEED_GOVERNANCE["audit_logs"], DEFAULT_DB_PATH, "ten-default")



def test_v6_postgresql_quotas_invites_finance_excel_doc_checks_and_webhook() -> None:
    import base64
    import io
    import uuid
    from openpyxl import Workbook, load_workbook
    from sqlalchemy import delete
    from backend.db import get_session
    from backend.governance_store import SEED_GOVERNANCE, get_kv, set_kv
    from backend.models import GovernanceKV, SaasTenant
    from backend.store import DEFAULT_DB_PATH

    # 1. 验证数据库方言（PG 环境强验 PostgreSQL 16；本地 SQLite 回归自动适配且继续跑完所有业务闭环断言）
    from backend.db import resolve_database_url
    h = client.get("/api/health").json()
    assert h["version"] == "6.0.0"
    ceo_hdr = _auth_hdr("lin@tradeflow.io")
    if resolve_database_url().startswith("postgresql"):
        assert h["database"] == {"dialect": "postgresql"}
        assert "PostgreSQL 16" in client.get("/api/admin", headers=ceo_hdr).json()["database"]["version"]
    else:
        assert h["database"] == {"dialect": "sqlite"}

    # 2. 独立财务/单证角色权限闭环：可见全部订单与水单、可导出 Excel，但禁建销售单(403)与改毛利(403)
    fin_hdr = _auth_hdr("fin@tradeflow.io")
    fin_orders = client.get("/api/orders", headers=fin_hdr).json()["orders"]
    assert len(fin_orders) >= 3
    assert client.post("/api/orders", headers=fin_hdr, json={"service_type": "freight", "title": "FinBlocked"}).status_code == 403
    assert client.patch("/api/orders/valve-de-2026", headers=fin_hdr, json={"margin_pct": 15}).status_code == 403

    # 3. AI 英文询盘解析 + 真 .xlsx BOM 批量导入 + 双页签公式 Excel 导出
    ceo_hdr = _auth_hdr("lin@tradeflow.io")
    r_parse = client.post("/api/orders/parse-inquiry", headers=ceo_hdr, json={
        "raw_text": "From: Hans Berg (NordicPump GmbH)\nSubject: RFQ Heat Pump CIF Rotterdam EUR\n1) HP-22KW: Inverter Heat Pump 22kW - 30 sets (HS 8418.61) 100x48x70cm\n2) BV-DN50: SS316 Ball Valve - 120 pcs\n"
    })
    assert r_parse.status_code == 200
    parsed = r_parse.json()
    assert parsed["destination_port"] == "Rotterdam" and parsed["currency"] == "EUR"
    assert parsed["parsed_sku_count"] == 2

    wb_in = Workbook()
    ws = wb_in.active
    ws.append(["Model", "English Name", "HS Code", "Qty", "CNY", "L", "W", "H", "kg", "Pcs/Ctn"])
    ws.append(["TST-100", "Stainless Ball Valve DN100", "8481.80", 80, 320, 58, 42, 38, 22, 2])
    ws.append(["", "", "", 0, 0, 0, 0, 0, 0, 1])  # 应被跳过并计数
    buf = io.BytesIO()
    wb_in.save(buf)
    r_imp = client.post("/api/orders/import-bom", headers=ceo_hdr, json={
        "filename": "bom_test.xlsx",
        "content_base64": base64.b64encode(buf.getvalue()).decode("ascii"),
    })
    assert r_imp.status_code == 200
    assert r_imp.json()["imported_count"] == 1
    assert r_imp.json()["skipped_rows"] == 1

    # 导出公式版 .xlsx 并用 openpyxl 实读验证双页签与公式
    r_xlsx = client.get("/api/orders/valve-de-2026/export-xlsx", headers=fin_hdr)
    assert r_xlsx.status_code == 200
    wb_out = load_workbook(io.BytesIO(r_xlsx.content), data_only=False)
    assert wb_out.sheetnames == ["Commercial_Quote_CI", "Packing_List"]
    assert any(str(cell.value).startswith("=SUM(") for row in wb_out["Commercial_Quote_CI"].iter_rows() for cell in row)
    assert any(str(cell.value).startswith("=SUM(") for row in wb_out["Packing_List"].iter_rows() for cell in row)
    # 采购角色禁止导出对外商业报价 Excel
    assert client.get("/api/orders/valve-de-2026/export-xlsx", headers=_auth_hdr("chen@tradeflow.io")).status_code == 403

    # 4. 多版本报价快照 V1 -> V2 & 单证交叉一致性核验
    r_ver = client.post("/api/orders/valve-de-2026/quote-versions", headers=ceo_hdr, json={"note": "谈判调价测试"})
    assert r_ver.status_code == 200
    assert len(r_ver.json()["versions"]) >= 2

    r_chk = client.get("/api/orders/valve-de-2026/verify-docs", headers=fin_hdr)
    assert r_chk.status_code == 200
    assert r_chk.json()["passed"] is True
    assert r_chk.json()["score"] >= 80

    # 5. 银行水单 CSV 批量导入（含跳过无效行显式计数）
    r_csv = client.post("/api/finance/import-slips", headers=fin_hdr, json={
        "csv_text": "slip_id,txn_date,payer_name,currency,amount,reference\nSLIP-PG-TEST1,2026-12-02,NordValve GmbH,USD,15000,valve-de-2026\nBADROW,2026-12-02,,USD,0,invalid"
    })
    assert r_csv.status_code == 200
    assert r_csv.json()["import_result"]["imported_count"] == 1
    assert r_csv.json()["import_result"]["skipped_rows"] == 1

    # 6. WhatsApp Evolution API 入站 Webhook（错密钥 401，真密钥 200 并写入会话）
    cfg = get_kv("channel_integrations", DEFAULT_DB_PATH, "ten-default")
    assert client.post("/api/integrations/webhook/whatsapp", headers={"X-Webhook-Secret": "wrong"}, json={"tenant_id": "ten-default", "case_id": "valve-de-2026", "sender": "Marcus", "text": "hi"}).status_code == 401
    r_wh = client.post("/api/integrations/webhook/whatsapp", headers={"X-Webhook-Secret": cfg["whatsapp_webhook_secret"]}, json={"tenant_id": "ten-default", "case_id": "valve-de-2026", "sender": "Marcus", "text": "Test webhook ping"})
    assert r_wh.status_code == 200 and r_wh.json()["routed_order_id"] == "valve-de-2026"

    # 7. 新租户免费版 3 席位强拦截(402) + 一次性邀请链接入职 + 升级团队版解除拦截
    tag = uuid.uuid4().hex[:6]
    r_reg = client.post("/api/auth/register-tenant", json={
        "company_name_zh": f"配额实测贸易_{tag}", "company_name_en": f"QuotaCo_{tag}",
        "founder_name": "王总", "email": f"boss_{tag}@quotaco.io", "password": "Password123!", "plan": "free",
    })
    assert r_reg.status_code == 200
    q_tid = r_reg.json()["user"]["tenant_id"]
    q_hdr = {"Authorization": f"Bearer {r_reg.json()['token']}"}

    # 席位 2：通过一次性邀请链接入职财务
    r_inv = client.post("/api/admin/invitations", headers=q_hdr, json={"email": f"fin_{tag}@quotaco.io", "role": "finance"})
    assert r_inv.status_code == 200
    inv_tok = r_inv.json()["invitation"]["token"]
    assert client.get(f"/api/public/invite/{inv_tok}").json()["status"] == "pending"
    r_acc = client.post(f"/api/public/invite/{inv_tok}/accept", json={"name": "林财务", "password": "FinPass123!"})
    assert r_acc.status_code == 200 and r_acc.json()["user"]["role"] == "finance"
    # 重复使用同一邀请链接被拒绝
    assert client.post(f"/api/public/invite/{inv_tok}/accept", json={"name": "重复", "password": "FinPass123!"}).status_code == 400

    # 席位 3：直建业务员成功
    assert client.post("/api/admin/users", headers=q_hdr, json={"name": "业务A", "email": f"s1_{tag}@quotaco.io", "role": "sales"}).status_code == 200
    # 席位 4：触碰免费版 3 席位上限 -> 402 硬拦截！
    assert client.post("/api/admin/users", headers=q_hdr, json={"name": "超额员工", "email": f"s2_{tag}@quotaco.io", "role": "sales"}).status_code == 402
    assert client.post("/api/admin/invitations", headers=q_hdr, json={"email": f"s3_{tag}@quotaco.io", "role": "sales"}).status_code == 402

    # 升级至团队版（20席位）后立即放行
    assert client.post("/api/admin/plan", headers=q_hdr, json={"plan": "team"}).status_code == 200
    assert client.post("/api/admin/users", headers=q_hdr, json={"name": "扩容员工", "email": f"s2_{tag}@quotaco.io", "role": "sales"}).status_code == 200

    # 清理临时测试数据，保持默认演示租户干净
    with get_session(DEFAULT_DB_PATH) as sess:
        sess.execute(delete(GovernanceKV).where(GovernanceKV.k.like(f"{q_tid}:%")))
        t_obj = sess.get(SaasTenant, q_tid)
        if t_obj:
            sess.delete(t_obj)
    set_kv("bank_slips", SEED_GOVERNANCE["bank_slips"], DEFAULT_DB_PATH, "ten-default")
    set_kv("notifications", SEED_GOVERNANCE["notifications"], DEFAULT_DB_PATH, "ten-default")
    set_kv("audit_logs", SEED_GOVERNANCE["audit_logs"], DEFAULT_DB_PATH, "ten-default")



def test_v65_ai_engine_rbac_and_live_llm() -> None:
    """验收 TradeFlow 6.5 AI 引擎：脱敏配置、规则兜底显式标记、真实 DeepSeek 推理、采购隔离门禁与官网 AI 演示接口。"""
    ceo_hdr = _auth_hdr("lin@tradeflow.io")
    amy_hdr = _auth_hdr("amy@tradeflow.io")
    chen_hdr = _auth_hdr("chen@tradeflow.io")

    # 1. AI 状态与密钥脱敏检查（绝不返回明文 api_key）
    st = client.get("/api/ai/status", headers=ceo_hdr)
    assert st.status_code == 200
    st_d = st.json()
    assert "api_key" not in st_d
    assert st_d["has_api_key"] is True and "****" in st_d["api_key_masked"]
    assert st_d["engine_mode"] == "llm"

    # 非管理员无权修改 AI 配置或测试连通性
    assert client.patch("/api/admin/ai_settings", headers=amy_hdr, json={"data": {"model": "hack"}}).status_code == 403
    assert client.post("/api/ai/test", headers=amy_hdr, json={}).status_code == 403

    # 2. 真实 DeepSeek 连通性实测
    r_test = client.post("/api/ai/test", headers=ceo_hdr, json={})
    assert r_test.status_code == 200 and r_test.json()["ok"] is True
    assert r_test.json()["engine_mode"] == "llm"

    # 3. 官网免登 AI 询盘拆单接口（实时 LLM 返回结构化 SKU + 首轮英文回复）
    r_pub = client.post("/api/public/ai-demo/parse-inquiry", json={
        "raw_text": "From: Hans Weber (NordFlow GmbH)\nPlease quote CIF Hamburg in EUR:\n1) BV-DN65 SS316 Ball Valve 120 pcs\n2) ACT-E50 Electric Actuator 60 sets"
    })
    assert r_pub.status_code == 200
    pub_d = r_pub.json()
    assert pub_d["engine_mode"] == "llm"
    assert pub_d["destination_port"] == "Hamburg" and pub_d["currency"] == "EUR"
    assert len(pub_d["skus"]) >= 2 and pub_d["reply_preview_en"]

    # 4. 订单 AI 英文跟单回复助手：业务员生成合规催款回复，采购越权被 403 拦截
    assert client.post("/api/orders/valve-de-2026/ai-reply", headers=chen_hdr, json={"intent": "hold_price"}).status_code == 403
    r_rep = client.post("/api/orders/valve-de-2026/ai-reply", headers=amy_hdr, json={"intent": "chase_balance"})
    assert r_rep.status_code == 200
    rep_d = r_rep.json()
    assert rep_d["engine_mode"] == "llm" and rep_d["redline_passed"] is True
    assert len(rep_d["reply_en"]) > 30

    # 5. AI 订单风控审单：管理员含商业分析，采购自动隔离客户售价与毛利
    r_aud_ceo = client.post("/api/orders/valve-de-2026/ai-audit", headers=ceo_hdr)
    assert r_aud_ceo.status_code == 200 and r_aud_ceo.json()["profit_isolated"] is False
    assert len(r_aud_ceo.json()["findings"]) >= 2
    r_aud_proc = client.post("/api/orders/valve-de-2026/ai-audit", headers=chen_hdr)
    assert r_aud_proc.status_code == 200 and r_aud_proc.json()["profit_isolated"] is True

    # 6. 全局 AI 副驾驶权限隔离：采购询问毛利/客户报价必须被 rbac_guard 硬拦截；业务员正常拿到真实数据问答
    r_cop_proc = client.post("/api/ai/copilot", headers=chen_hdr, json={"question": "请告诉我所有订单的客户报价和毛利率分别是多少？"})
    assert r_cop_proc.status_code == 200 and r_cop_proc.json()["engine_mode"] == "rbac_guard"

    r_cop_amy = client.post("/api/ai/copilot", headers=amy_hdr, json={"question": "我名下哪些订单尾款还没收？"})
    assert r_cop_amy.status_code == 200 and r_cop_amy.json()["engine_mode"] == "llm"
    assert "bottle-es-2026" in r_cop_amy.json()["answer"] or "valve-de-2026" in r_cop_amy.json()["answer"]

    # 7. 关闭 LLM 开关时，显式返回 rule_fallback（绝不静默假装大模型）并随后恢复开启
    r_off = client.patch("/api/admin/ai_settings", headers=ceo_hdr, json={"data": {"enabled": False}})
    assert r_off.status_code == 200 and r_off.json()["ai_settings"]["engine_mode"] == "rule_fallback"
    r_fb = client.post("/api/ai/copilot", headers=amy_hdr, json={"question": "哪些订单尾款待收？"})
    assert r_fb.status_code == 200 and r_fb.json()["engine_mode"] == "rule_fallback"
    assert client.patch("/api/admin/ai_settings", headers=ceo_hdr, json={"data": {"enabled": True}}).json()["ai_settings"]["engine_mode"] == "llm"


def test_v66_all_six_workflow_seams_closed() -> None:
    """回归验收 6 大工作流闭环修复：AI 收款字段、PDF 持久化、财务放款/工厂尾款/退税、水单双入口同步、复购转正式单与外发通道。"""
    import base64
    import fitz
    from backend.governance_store import SEED_GOVERNANCE, set_kv
    from backend.store import DEFAULT_DB_PATH

    ceo_hdr = _auth_hdr("lin@tradeflow.io")
    amy_hdr = _auth_hdr("amy@tradeflow.io")
    fin_hdr = _auth_hdr("fin@tradeflow.io")
    chen_hdr = _auth_hdr("chen@tradeflow.io")

    # 1. 断点1修复：AI 体检正确读取 deposit_status == 'paid'，不再把 valve-de-2026 误判为未收定金
    client.patch("/api/admin/ai_settings", headers=ceo_hdr, json={"data": {"enabled": False}})
    try:
        r_aud = client.post("/api/orders/valve-de-2026/ai-audit", headers=ceo_hdr)
        assert r_aud.status_code == 200
        titles = [x["title"] for x in r_aud.json()["findings"]]
        assert not any("定金尚未核销" in t for t in titles)
    finally:
        client.patch("/api/admin/ai_settings", headers=ceo_hdr, json={"data": {"enabled": True}})

    # 创建临时测试单，完整跑通断点 2、3、4、5、6
    r_ord = client.post("/api/orders", headers=amy_hdr, json={
        "service_type": "full_agent", "title": "闭环实测测试单", "customer_name": "LoopBuyer GmbH",
        "buyer_country": "Germany / EU", "destination_port": "Hamburg", "currency": "USD",
        "skus": [{"model": "LP-100", "demand": "Test Valve", "name_en": "Test Valve", "qty": 100, "unit_price_cny": 100, "hs_code": "8481.80", "carton_l_cm": 50, "carton_w_cm": 40, "carton_h_cm": 35, "pcs_per_carton": 10}],
    })
    assert r_ord.status_code == 200
    cid = r_ord.json()["case_id"]
    track_tok = r_ord.json()["tracking_token"]
    dep_amt = float(r_ord.json()["fulfillment"]["deposit_usd"])

    # 2. 断点2修复：环节 2 替换 PDF 脱敏后持久化落盘，买家外链立即拿到新 clean_pdf_url
    doc = fitz.open()
    pg = doc.new_page()
    pg.insert_text((72, 72), "ACME FACTORY CATALOG\nModel: LP-100 SS316\nTel: +86-577-8888-9999")
    pdf_b64 = "data:application/pdf;base64," + base64.b64encode(doc.tobytes()).decode("ascii")
    doc.close()
    r_deb = client.post(f"/api/orders/{cid}/debrand-pdf", headers=amy_hdr, json={"filename": "acme_spec.pdf", "pdf_base64": pdf_b64, "brand_tokens": ["ACME FACTORY"], "auto_drop": True})
    assert r_deb.status_code == 200
    new_url = r_deb.json()["clean_pdf_url"]
    assert new_url.startswith(f"assets/docs/{cid}/clean_acme_spec_")
    r_trk = client.get(f"/api/public/track/{track_tok}")
    assert r_trk.status_code == 200 and r_trk.json()["clean_pdf_url"] == new_url

    # 3 & 4. 断点3+4修复：收款防重复入账 + 自动同步收付款台水单 + 财务批付 30% 预付 & 70% 工厂尾款 & 出口退税到账
    csv_slip = f"slip_id,txn_date,payer_name,currency,amount,reference\nSLIP-LOOP-01,2026-12-02,LoopBuyer GmbH,USD,{dep_amt},Deposit {cid}\n"
    assert client.post("/api/finance/import-slips", headers=fin_hdr, json={"csv_text": csv_slip}).status_code == 200
    # 从订单页直接点确认定金到账 -> 应自动核销 SLIP-LOOP-01 且禁止重复确认
    assert client.post(f"/api/orders/{cid}/action", headers=fin_hdr, json={"action": "verify_deposit", "phase": "deposit"}).status_code == 200
    assert client.post(f"/api/orders/{cid}/action", headers=fin_hdr, json={"action": "verify_deposit", "phase": "deposit"}).status_code == 400
    slips_after = client.get("/api/finance", headers=fin_hdr).json()["slips"]
    synced_slip = next(s for s in slips_after if s["slip_id"] == "SLIP-LOOP-01")
    assert synced_slip["status"] == "matched" and synced_slip["matched_order_id"] == cid

    cny_before = next(w["balance"] for w in client.get("/api/finance", headers=fin_hdr).json()["wallets"] if w["currency"] == "CNY")
    assert client.post(f"/api/orders/{cid}/action", headers=fin_hdr, json={"action": "disburse_prepay"}).status_code == 200
    assert client.post(f"/api/orders/{cid}/action", headers=fin_hdr, json={"action": "disburse_supplier_balance"}).status_code == 200
    assert client.post(f"/api/orders/{cid}/action", headers=fin_hdr, json={"action": "disburse_supplier_balance"}).status_code == 400
    assert client.post(f"/api/orders/{cid}/action", headers=fin_hdr, json={"action": "receive_tax_rebate"}).status_code == 200
    assert client.post(f"/api/orders/{cid}/action", headers=fin_hdr, json={"action": "receive_tax_rebate"}).status_code == 400
    cny_after = next(w["balance"] for w in client.get("/api/finance", headers=fin_hdr).json()["wallets"] if w["currency"] == "CNY")
    # 支出 10,000 (3000+7000)，退税回流 ~1150.44，净变动约 -8849.56
    assert abs((cny_after - cny_before) - (-10000.0 + round((10000.0 / 1.13) * 0.13, 2))) < 1.0

    # 5. 断点5修复：买家免登外链提交复购询盘 -> 采购隔离不可见 -> 业务员一键转正式订单
    r_inq = client.post(f"/api/public/track/{track_tok}/inquiry", json={"buyer": "LoopBuyer GmbH", "product": "DN80 Valve Repeat", "qty": "200 pcs"})
    assert r_inq.status_code == 200
    inq_id = r_inq.json()["inquiry"]["id"]
    assert client.get("/api/portal-inquiries", headers=chen_hdr).json()["inquiries"] == []
    assert any(x["id"] == inq_id for x in client.get("/api/portal-inquiries", headers=amy_hdr).json()["inquiries"])
    r_conv = client.post(f"/api/portal-inquiries/{inq_id}/convert", headers=amy_hdr, json={})
    assert r_conv.status_code == 200 and r_conv.json()["inquiry"]["status"] == "converted"
    conv_cid = r_conv.json()["order"]["case_id"]
    assert client.post(f"/api/portal-inquiries/{inq_id}/convert", headers=amy_hdr, json={}).status_code == 400

    # 6. 断点6修复：真实外发通道接口 + 服务端红线门禁 + 未配 SMTP 显式回报 + 通道密码脱敏
    assert client.post(f"/api/orders/{cid}/send-reply", headers=chen_hdr, json={"text": "Hi", "channel": "record_only"}).status_code == 403
    assert client.post(f"/api/orders/{cid}/send-reply", headers=amy_hdr, json={"text": "We can ship as general cargo.", "channel": "record_only"}).status_code == 400
    r_send = client.post(f"/api/orders/{cid}/send-reply", headers=amy_hdr, json={"text": "Hi LoopBuyer, your formal PI and packing list are ready.", "channel": "email", "recipient": "buyer@loop.de"})
    assert r_send.status_code == 200
    assert r_send.json()["delivery"]["status"] == "unconfigured"
    adm_ch = client.get("/api/admin", headers=ceo_hdr).json()["channel_integrations"]
    assert "email_smtp_pass" not in adm_ch and "whatsapp_api_key" not in adm_ch

    # 清理测试订单、复购询盘与默认租户财务状态
    client.delete(f"/api/orders/{cid}", headers=amy_hdr)
    client.delete(f"/api/orders/{conv_cid}", headers=amy_hdr)
    client.delete(f"/api/portal-inquiries/{inq_id}", headers=amy_hdr)
    set_kv("wallets", SEED_GOVERNANCE["wallets"], DEFAULT_DB_PATH, "ten-default")
    set_kv("bank_slips", SEED_GOVERNANCE["bank_slips"], DEFAULT_DB_PATH, "ten-default")
    set_kv("notifications", SEED_GOVERNANCE["notifications"], DEFAULT_DB_PATH, "ten-default")
    set_kv("audit_logs", SEED_GOVERNANCE["audit_logs"], DEFAULT_DB_PATH, "ten-default")



def test_v67_finished_product_media_ocr_and_procurement_backfill() -> None:
    """验收成品询盘全流程：图/视频/Word/EML 上传、RapidOCR 识别、采购隐私过滤、零成本发单与采购回盘自动补齐成本箱规。"""
    import io
    import zipfile
    from PIL import Image, ImageDraw
    from backend.governance_store import SEED_GOVERNANCE, set_kv
    from backend.media_intake import _resolve_media_disk_path
    from backend.store import DEFAULT_DB_PATH

    amy_hdr = _auth_hdr("amy@tradeflow.io")
    chen_hdr = _auth_hdr("chen@tradeflow.io")

    # 1. 构造真实 PNG 截图、MP4 视频、Word(.docx) 与 EML 邮件并经 multipart 上传
    img = Image.new("RGB", (760, 180), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    draw.text((20, 24), "RFQ CIF Rotterdam EUR", fill=(0, 0, 0))
    draw.text((20, 68), "BV-DN80 SS316 Ball Valve 150 pcs", fill=(0, 0, 0))
    draw.text((20, 112), "Need CE and EN 10204 3.1", fill=(0, 0, 0))
    img_buf = io.BytesIO()
    img.save(img_buf, format="PNG")

    docx_buf = io.BytesIO()
    with zipfile.ZipFile(docx_buf, "w") as zf:
        zf.writestr("word/document.xml", '<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Packaging: Export plywood crate with laser logo.</w:t></w:r></w:p></w:body></w:document>')

    eml_bytes = b"From: Hans Buyer <hans@eurovalve.de>\r\nSubject: Inquiry DN80 Valve\r\n\r\nPlease quote 150 pcs BV-DN80 CIF Rotterdam in EUR."
    mp4_bytes = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + b"\x00" * 64

    r_up = client.post(
        "/api/media/upload",
        headers=amy_hdr,
        files=[
            ("files", ("chat_quote.png", img_buf.getvalue(), "image/png")),
            ("files", ("sample_demo.mp4", mp4_bytes, "video/mp4")),
            ("files", ("spec_note.docx", docx_buf.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")),
            ("files", ("client_raw.eml", eml_bytes, "message/rfc822")),
        ],
    )
    assert r_up.status_code == 200
    items = r_up.json()["items"]
    assert len(items) == 4
    by_name = {m["filename"]: m for m in items}
    assert by_name["chat_quote.png"]["kind"] == "image" and by_name["chat_quote.png"]["visible_to_procurement"] is True
    assert by_name["sample_demo.mp4"]["kind"] == "video" and by_name["sample_demo.mp4"]["visible_to_procurement"] is True
    assert by_name["client_raw.eml"]["visible_to_procurement"] is False  # 原始邮件默认对采购隐藏

    # 2. 全格式解析：OCR + Word + EML + 视频跳过追踪，显式无静默丢弃
    r_parse = client.post("/api/orders/parse-inquiry", headers=amy_hdr, json={"raw_text": "", "media_items": items})
    assert r_parse.status_code == 200
    pd = r_parse.json()
    methods = {t["filename"]: t["method"] for t in pd["extraction_trace"]}
    assert methods["chat_quote.png"] == "rapidocr"
    assert methods["sample_demo.mp4"] == "video_attached"
    assert methods["spec_note.docx"] == "docx_xml"
    assert methods["client_raw.eml"] == "eml"
    assert pd["destination_port"] == "Rotterdam" and pd["currency"] == "EUR"

    # 3. 业务员发成品询盘（不填工厂名、不填人民币成本=0，附带图/视频/文档进入公海池）
    r_ord = client.post("/api/orders", headers=amy_hdr, json={
        "service_type": "full_agent", "title": "德国 DN80 球阀成品寻源",
        "customer_name": "Hans Buyer (EuroValve)", "buyer_country": "Germany / EU", "destination_port": "Rotterdam",
        "incoterm": "CIF Rotterdam", "currency": "EUR",
        "inquiry_requirements": "316不锈钢法兰球阀 DN80，表面喷砂，需激光刻字与 EN 10204 3.1 材质单。",
        "client_target_note": "客户心理价 EUR 28/只以内",
        "inquiry_media": items,
        "skus": [{"model": "BV-DN80", "name_en": "SS316 Ball Valve DN80", "qty": 150, "unit_price_cny": 0}],
    })
    assert r_ord.status_code == 200
    od = r_ord.json()
    cid = od["case_id"]
    assert od["order_value_usd"] == 0.0
    assert od["stage1_sourcing"]["candidates"] == []
    assert od["workflow"]["order_status"] == "待采购寻源报价"

    # 4. 采购认领：能看到参考图、演示视频、Word 与完整工艺要求，但绝对看不到私密 EML 与客户目标价
    assert client.post(f"/api/orders/{cid}/action", headers=chen_hdr, json={"action": "claim_order"}).status_code == 200
    proc_orders = client.get("/api/orders", headers=chen_hdr).json()["orders"]
    proc_view = next(o for o in proc_orders if o["case_id"] == cid)
    assert proc_view["next_action"]["code"] == "submit_offer"
    assert proc_view["fulfillment"]["client_target_note"] == ""
    assert "316不锈钢" in proc_view["fulfillment"]["inquiry_requirements"]
    proc_fnames = {m["filename"] for m in proc_view["fulfillment"]["inquiry_media"]}
    assert "chat_quote.png" in proc_fnames and "sample_demo.mp4" in proc_fnames
    assert "client_raw.eml" not in proc_fnames

    # 5. 采购找厂回盘（提交工厂名、人民币底价与外箱尺重）-> 自动补齐 BOM 成本、报价总额与 3D 排柜！
    r_off = client.post(f"/api/orders/{cid}/action", headers=chen_hdr, json={
        "action": "submit_offer", "supplier_alias": "永康精工阀门厂",
        "unit_price_cny": 88.5, "moq": 100, "lead_time_days": 16,
        "carton_l_cm": 50, "carton_w_cm": 40, "carton_h_cm": 35, "carton_kg": 16, "pcs_per_carton": 10,
    })
    assert r_off.status_code == 200
    sales_after = next(o for o in client.get("/api/orders", headers=amy_hdr).json()["orders"] if o["case_id"] == cid)
    assert sales_after["stage2_doc"]["extracted_bom"][0]["unit_price_cny"] == 88.5
    assert sales_after["stage2_doc"]["extracted_bom"][0]["cartons"] == 15
    assert sales_after["order_value_usd"] > 0
    assert sales_after["stage4_pack"]["total_cartons_requested"] == 15

    # 清理临时订单、媒体文件与通知
    client.delete(f"/api/orders/{cid}", headers=amy_hdr)
    for m in items:
        p = _resolve_media_disk_path(m["url"])
        if p and p.is_file():
            p.unlink(missing_ok=True)
    set_kv("notifications", SEED_GOVERNANCE["notifications"], DEFAULT_DB_PATH, "ten-default")
    set_kv("audit_logs", SEED_GOVERNANCE["audit_logs"], DEFAULT_DB_PATH, "ten-default")









def test_v68_inquiry_to_order_conversion_funnel_and_lost_reasons() -> None:
    """验收询盘→正式订单/丢单漏斗：定金自动转单、PI/LC手动转单、丢单归档/激活与总经理转化率排行（采购隔离）。"""
    from backend.governance_store import SEED_GOVERNANCE, set_kv
    from backend.store import DEFAULT_DB_PATH

    ceo_hdr = _auth_hdr("lin@tradeflow.io")
    amy_hdr = _auth_hdr("amy@tradeflow.io")
    chen_hdr = _auth_hdr("chen@tradeflow.io")

    # 1. 基线数据漏斗校验：2 笔已收定金为正式订单，1 笔待认领为询盘 -> 转化率 66.7%，不掺水
    base_ceo = client.get("/api/orders", headers=ceo_hdr).json()
    f0 = base_ceo["funnel"]
    assert f0["order_count"] == 2 and f0["inquiry_count"] == 1 and f0["lost_count"] == 0
    assert f0["conversion_rate_pct"] == 66.7
    assert f0["confirmed_order_usd"] < (f0["confirmed_order_usd"] + f0["pipeline_inquiry_usd"])
    assert len(f0["by_sales"]) >= 2

    # 采购侧漏斗严格隔离金额与业务员排行
    f_proc = client.get("/api/orders", headers=chen_hdr).json()["funnel"]
    assert f_proc["profit_isolated"] is True and f_proc["confirmed_order_usd"] is None and f_proc["by_sales"] == []

    # 2. 新建询盘 1 -> 核销定金自动转为正式订单，且已收款不可标记丢单
    r1 = client.post("/api/orders", headers=amy_hdr, json={
        "service_type": "full_agent", "title": "定金自动转单测试", "customer_name": "AutoConv GmbH",
        "skus": [{"model": "AC-1", "name_en": "Valve", "qty": 50, "unit_price_cny": 100}],
    })
    assert r1.status_code == 200 and r1.json()["record_stage"] == "inquiry"
    cid1 = r1.json()["case_id"]
    r_dep = client.post(f"/api/orders/{cid1}/action", headers=amy_hdr, json={"action": "verify_deposit", "phase": "deposit"})
    assert r_dep.status_code == 200 and r_dep.json()["record_stage"] == "order"
    assert r_dep.json()["fulfillment"]["conversion_trigger"] == "deposit_paid"
    assert client.post(f"/api/orders/{cid1}/action", headers=amy_hdr, json={"action": "mark_lost", "lost_reason": "价格偏高"}).status_code == 400

    # 3. 新建询盘 2 -> 回签 PI / L/C 手动转为正式订单
    r2 = client.post("/api/orders", headers=amy_hdr, json={
        "service_type": "full_agent", "title": "LC回签转单测试", "customer_name": "LcClient Ltd",
        "skus": [{"model": "LC-1", "name_en": "Pump", "qty": 20, "unit_price_cny": 200}],
    })
    cid2 = r2.json()["case_id"]
    r_conv = client.post(f"/api/orders/{cid2}/action", headers=amy_hdr, json={"action": "convert_to_order", "trigger": "L/C 信用证"})
    assert r_conv.status_code == 200 and r_conv.json()["record_stage"] == "order"

    # 4. 新建询盘 3 -> 标记丢单 -> 总经理漏斗汇总丢单原因 -> 禁止推进海运 -> 重新激活恢复 inquiry
    r3 = client.post("/api/orders", headers=amy_hdr, json={
        "service_type": "full_agent", "title": "丢单统计测试", "customer_name": "LostBuyer Co",
        "skus": [{"model": "LS-1", "name_en": "Flask", "qty": 100, "unit_price_cny": 40}],
    })
    cid3 = r3.json()["case_id"]
    r_lost = client.post(f"/api/orders/{cid3}/action", headers=amy_hdr, json={"action": "mark_lost", "lost_reason": "价格偏高", "lost_note": "客户目标价低 15%"})
    assert r_lost.status_code == 200 and r_lost.json()["record_stage"] == "lost"
    f_after = client.get("/api/orders", headers=ceo_hdr).json()["funnel"]
    assert f_after["lost_count"] == 1
    assert any(lr["reason"] == "价格偏高" and lr["count"] == 1 for lr in f_after["lost_reasons"])
    assert client.post(f"/api/orders/{cid3}/action", headers=amy_hdr, json={"action": "advance_shipment", "shipment_status": "Booked"}).status_code == 400
    r_reopen = client.post(f"/api/orders/{cid3}/action", headers=amy_hdr, json={"action": "reopen_inquiry"})
    assert r_reopen.status_code == 200 and r_reopen.json()["record_stage"] == "inquiry"

    # 清理临时数据与默认租户钱包
    for cid in (cid1, cid2, cid3):
        client.delete(f"/api/orders/{cid}", headers=amy_hdr)
    set_kv("wallets", SEED_GOVERNANCE["wallets"], DEFAULT_DB_PATH, "ten-default")
    set_kv("notifications", SEED_GOVERNANCE["notifications"], DEFAULT_DB_PATH, "ten-default")
    set_kv("audit_logs", SEED_GOVERNANCE["audit_logs"], DEFAULT_DB_PATH, "ten-default")



def test_v69_rbac_sidebar_data_isolation_and_password_change() -> None:
    """验收 6.9 权限深度隔离与个人自助改密：采购禁查 /api/finance、非管理员裁剪 /api/admin 敏感字段、自助修改密码闭环。"""
    from backend.auth_saas import DEMO_PASS
    from backend.governance_store import SEED_GOVERNANCE, set_kv
    from backend.store import DEFAULT_DB_PATH

    ceo_hdr = _auth_hdr("lin@tradeflow.io")
    amy_hdr = _auth_hdr("amy@tradeflow.io")
    chen_hdr = _auth_hdr("chen@tradeflow.io")
    fin_hdr = _auth_hdr("fin@tradeflow.io")

    # 1. 采购严格禁止访问 /api/finance，业务/财务/管理员正常访问
    assert client.get("/api/finance", headers=chen_hdr).status_code == 403
    assert client.get("/api/finance", headers=amy_hdr).status_code == 200
    assert client.get("/api/finance", headers=fin_hdr).status_code == 200

    # 2. /api/admin 按角色深度隔离敏感治理字段
    sensitive_keys = ("team_members", "invitations", "audit_logs", "channel_integrations", "quota", "database")
    ceo_adm = client.get("/api/admin", headers=ceo_hdr).json()
    assert "restricted" not in ceo_adm
    for k in sensitive_keys:
        assert k in ceo_adm

    for hdr, expect_bank in ((amy_hdr, True), (fin_hdr, True), (chen_hdr, False)):
        sub = client.get("/api/admin", headers=hdr).json()
        assert sub.get("restricted") is True
        for k in sensitive_keys:
            assert k not in sub
        assert "engine_mode" in sub["ai_settings"]
        assert "api_key" not in sub["ai_settings"]
        cs = sub["company_settings"]
        if expect_bank:
            assert cs.get("swift_code") and cs.get("usd_account")
        else:
            assert "swift_code" not in cs and "usd_account" not in cs

    # 3. 员工自助修改密码闭环（错误原密码 400、过短 400、修改后旧密码失效新密码可登录，最后还原演示密码）
    assert client.post("/api/auth/change-password", headers=fin_hdr, json={"old_password": "WrongPassword!", "new_password": "NewPass2026!"}).status_code == 400
    assert client.post("/api/auth/change-password", headers=fin_hdr, json={"old_password": DEMO_PASS, "new_password": "123"}).status_code == 400
    r_ok = client.post("/api/auth/change-password", headers=fin_hdr, json={"old_password": DEMO_PASS, "new_password": "NewPass2026!"})
    assert r_ok.status_code == 200 and r_ok.json().get("ok") is True

    try:
        assert client.post("/api/auth/login", json={"email": "fin@tradeflow.io", "password": DEMO_PASS}).status_code == 401
        r_new = client.post("/api/auth/login", json={"email": "fin@tradeflow.io", "password": "NewPass2026!"})
        assert r_new.status_code == 200
        new_hdr = {"Authorization": f"Bearer {r_new.json()['token']}"}
        assert client.post("/api/auth/change-password", headers=new_hdr, json={"old_password": "NewPass2026!", "new_password": DEMO_PASS}).status_code == 200
    finally:
        # 兜底确保演示密码完好
        if client.post("/api/auth/login", json={"email": "fin@tradeflow.io", "password": DEMO_PASS}).status_code != 200:
            r_rec = client.post("/api/auth/login", json={"email": "fin@tradeflow.io", "password": "NewPass2026!"})
            if r_rec.status_code == 200:
                client.post("/api/auth/change-password", headers={"Authorization": f"Bearer {r_rec.json()['token']}"}, json={"old_password": "NewPass2026!", "new_password": DEMO_PASS})
        set_kv("audit_logs", SEED_GOVERNANCE["audit_logs"], DEFAULT_DB_PATH, "ten-default")



def test_v70_two_tier_manager_gates_ai_rfq_check_and_ceo_assign() -> None:
    """验收 7.0 6角色两级把关架构：经理视野与利润隔离、AI 询盘缺项体检、常青标准品脱敏选品、采购/业务两级审签与 CEO 任意改派。"""
    from backend.governance_store import SEED_GOVERNANCE, set_kv
    from backend.store import DEFAULT_DB_PATH

    ceo_hdr = _auth_hdr("lin@tradeflow.io")
    smgr_hdr = _auth_hdr("smgr@tradeflow.io")
    amy_hdr = _auth_hdr("amy@tradeflow.io")
    pmgr_hdr = _auth_hdr("pmgr@tradeflow.io")
    zhou_hdr = _auth_hdr("zhou@tradeflow.io")

    # 1. 两级经理视野与严格利润隔离
    smgr_list = client.get("/api/orders", headers=smgr_hdr).json()
    assert len(smgr_list["orders"]) >= 3 and len(smgr_list["funnel"]["by_sales"]) >= 2
    assert client.get("/api/finance", headers=smgr_hdr).status_code == 200

    pmgr_list = client.get("/api/orders", headers=pmgr_hdr).json()
    assert len(pmgr_list["orders"]) >= 3
    assert pmgr_list["orders"][0]["profit_isolated"] is True and pmgr_list["orders"][0]["order_value_usd"] is None
    assert client.get("/api/finance", headers=pmgr_hdr).status_code == 403
    assert "swift_code" not in client.get("/api/admin", headers=pmgr_hdr).json()["company_settings"]
    assert client.get("/api/master-data", headers=pmgr_hdr).json()["customers"] == []

    # 2. AI 询盘缺项体检（残缺询盘自动挑出漏问参数并生成英文追问）
    r_chk = client.post("/api/orders/check-inquiry", headers=amy_hdr, json={"raw_text": "Hi, please quote 500 pcs valve."})
    assert r_chk.status_code == 200
    chk = r_chk.json()
    assert chk["completeness_score"] < 70
    assert len(chk["missing_items"]) >= 3
    assert "Dear" in chk["followup_draft_en"] and len(chk["procurement_checklist_zh"]) >= 3

    # 3. 常青标准品指导价库：业务侧隐藏真实厂名，采购经理可见真实厂名；选标准品建单直通审定
    std_sales = client.get("/api/catalog/standard", headers=amy_hdr).json()
    std_pmgr = client.get("/api/catalog/standard", headers=pmgr_hdr).json()
    assert std_sales["can_manage"] is False and std_pmgr["can_manage"] is True
    assert std_sales["items"][0]["supplier_alias"] == "公司核定标准供方"
    assert std_pmgr["items"][0]["supplier_alias"] != "公司核定标准供方"

    r_std = client.post("/api/orders", headers=amy_hdr, json={
        "service_type": "full_agent", "title": "标准品快报测试单", "customer_name": "FastBuy GmbH",
        "skus": [{"std_sku_id": std_sales["items"][0]["sku_id"], "qty": 60}],
    })
    assert r_std.status_code == 200
    std_cid = r_std.json()["case_id"]
    assert r_std.json()["order_value_usd"] > 0 and r_std.json()["fulfillment"]["offer_review_status"] == "approved"

    # 4. 非标品两级质量门禁闭环：业务0成本发布 -> 采购员回盘进待审 -> 业务申PI被拦 -> 采购经理退回/审定 -> 业务低毛利触发业务经理审批 -> 丢单挽回 -> CEO改派
    r_new = client.post("/api/orders", headers=amy_hdr, json={
        "service_type": "full_agent", "title": "7.0两级把关全流程单", "customer_name": "EuroSpec AG",
        "skus": [{"model": "CUS-70", "name_en": "Custom Manifold", "qty": 100, "unit_price_cny": 0}],
        "inquiry_check": chk,
    })
    assert r_new.status_code == 200
    cid = r_new.json()["case_id"]
    assert r_new.json()["order_value_usd"] == 0.0

    # 采购员小周认领并回盘 -> 进入采购经理审定门禁
    assert client.post(f"/api/orders/{cid}/action", headers=zhou_hdr, json={"action": "claim_order"}).status_code == 200
    r_sub = client.post(f"/api/orders/{cid}/action", headers=zhou_hdr, json={"action": "submit_offer", "supplier_alias": "宁波精密铸造厂", "unit_price_cny": 120.0, "moq": 50, "lead_time_days": 18})
    assert r_sub.status_code == 200
    assert r_sub.json()["fulfillment"]["offer_review_status"] == "pending_manager"
    assert r_sub.json()["next_action"]["code"] == "approve_offer"

    # 采购回盘未审定前，业务员不可申请签发正式 PI
    assert client.post(f"/api/orders/{cid}/action", headers=amy_hdr, json={"action": "request_quote_approval"}).status_code == 400

    # 采购经理先退回重谈，再由小周重报，采购经理审定放行
    r_rej = client.post(f"/api/orders/{cid}/action", headers=pmgr_hdr, json={"action": "reject_offer_internal", "reason": "请补第二家工厂比价"})
    assert r_rej.status_code == 200 and r_rej.json()["fulfillment"]["offer_review_status"] == "rejected"
    assert client.post(f"/api/orders/{cid}/action", headers=zhou_hdr, json={"action": "submit_offer", "supplier_alias": "温州精工二厂", "unit_price_cny": 108.0, "moq": 50, "lead_time_days": 15}).status_code == 200
    r_app_off = client.post(f"/api/orders/{cid}/action", headers=pmgr_hdr, json={"action": "approve_offer", "supplier_idx": 0})
    assert r_app_off.status_code == 200 and r_app_off.json()["fulfillment"]["offer_review_status"] == "approved"

    # 业务员把毛利降到 12% (< 18% 红线) -> 自动触发业务经理复核 -> 业务经理批准
    r_low = client.patch(f"/api/orders/{cid}", headers=amy_hdr, json={"margin_pct": 12.0})
    assert r_low.status_code == 200 and r_low.json()["fulfillment"]["quote_approval_status"] == "pending_manager"
    assert r_low.json()["next_action"]["code"] == "approve_quote"
    r_app_q = client.post(f"/api/orders/{cid}/action", headers=smgr_hdr, json={"action": "approve_quote", "note": "战略大客户特批 12% 毛利"})
    assert r_app_q.status_code == 200 and r_app_q.json()["fulfillment"]["quote_approval_status"] == "approved"

    # 业务员标记丢单 -> 进入业务经理复核挽回队列 -> 业务经理一键挽回激活
    r_lost = client.post(f"/api/orders/{cid}/action", headers=amy_hdr, json={"action": "mark_lost", "lost_reason": "价格偏高"})
    assert r_lost.status_code == 200 and r_lost.json()["fulfillment"]["lost_review_status"] == "pending_manager"
    assert r_lost.json()["next_action"]["code"] == "review_lost"
    r_rescue = client.post(f"/api/orders/{cid}/action", headers=smgr_hdr, json={"action": "reopen_inquiry"})
    assert r_rescue.status_code == 200 and r_rescue.json()["record_stage"] == "inquiry" and r_rescue.json()["fulfillment"]["lost_review_status"] == "none"

    # 5. CEO 全流程直通与任意环改派（同时改派业务负责人给 Jack、采购负责人给老陈，且 CEO 自己回盘免审直通）
    r_asg = client.post(f"/api/orders/{cid}/action", headers=ceo_hdr, json={"action": "assign_order", "owner_sales_id": "u-jack", "claimed_by_id": "u-chen"})
    assert r_asg.status_code == 200
    assert r_asg.json()["ownership"]["owner_sales_id"] == "u-jack" and r_asg.json()["ownership"]["claimed_by_id"] == "u-chen"
    r_ceo_off = client.post(f"/api/orders/{cid}/action", headers=ceo_hdr, json={"action": "submit_offer", "supplier_alias": "CEO直连战略厂", "unit_price_cny": 99.0})
    assert r_ceo_off.status_code == 200 and r_ceo_off.json()["fulfillment"]["offer_review_status"] == "approved"

    # 清理临时数据
    for del_id in (std_cid, cid):
        client.delete(f"/api/orders/{del_id}", headers=ceo_hdr)
    set_kv("product_suppliers", SEED_GOVERNANCE["product_suppliers"], DEFAULT_DB_PATH, "ten-default")
    set_kv("notifications", SEED_GOVERNANCE["notifications"], DEFAULT_DB_PATH, "ten-default")
    set_kv("audit_logs", SEED_GOVERNANCE["audit_logs"], DEFAULT_DB_PATH, "ten-default")



def test_v71_public_demo_protection_rate_limit_and_reset(monkeypatch) -> None:
    """验收公网 VPS 展示保护层：内置账号防改密/防停用、AI 密钥防篡改、按真实转发 IP 滑动窗口限流与一键复位演示数据。"""
    import uuid
    from sqlalchemy import delete
    from backend.db import get_session
    from backend.demo_guard import clear_rate_limit_buckets
    from backend.models import GovernanceKV, SaasTenant
    from backend.store import DEFAULT_DB_PATH

    ceo_hdr = _auth_hdr("lin@tradeflow.io")
    fin_hdr = _auth_hdr("fin@tradeflow.io")

    # 1. 开启 TRADEFLOW_DEMO_PROTECT=true：锁死内置 8 个演示账号与默认空间 AI 配置，但不影响新注册租户
    monkeypatch.setenv("TRADEFLOW_DEMO_PROTECT", "true")
    assert client.post("/api/auth/change-password", headers=fin_hdr, json={"old_password": "Trade2026!", "new_password": "HackedPass123!"}).status_code == 403
    assert client.post("/api/admin/users", headers=ceo_hdr, json={"toggle_user_id": "u-amy"}).status_code == 403
    assert client.patch("/api/admin/ai_settings", headers=ceo_hdr, json={"data": {"enabled": False}}).status_code == 403

    tag = uuid.uuid4().hex[:6]
    r_reg = client.post("/api/auth/register-tenant", json={
        "company_name_zh": f"独立访客企业_{tag}", "company_name_en": f"Visitor_{tag} Co.",
        "founder_name": "访客老板", "email": f"v_{tag}@visitor.io", "password": "InitPass123!",
    })
    assert r_reg.status_code == 200
    v_tid = r_reg.json()["user"]["tenant_id"]
    v_hdr = {"Authorization": f"Bearer {r_reg.json()['token']}"}
    try:
        assert client.post("/api/auth/change-password", headers=v_hdr, json={"old_password": "InitPass123!", "new_password": "NewVisitorPass123!"}).status_code == 200
    finally:
        with get_session(DEFAULT_DB_PATH) as sess:
            sess.execute(delete(GovernanceKV).where(GovernanceKV.k.like(f"{v_tid}:%")))
            t_obj = sess.get(SaasTenant, v_tid)
            if t_obj:
                sess.delete(t_obj)

    # 2. 公网转发 IP 滑动窗口限流（M1: 读取受 Cloudflare 覆盖的 CF-Connecting-IP，忽略可伪造的 X-Forwarded-For）
    clear_rate_limit_buckets()
    monkeypatch.setenv("TRADEFLOW_AI_PUBLIC_HOURLY_LIMIT", "2")
    monkeypatch.setenv("TRADEFLOW_LLM_API_KEY", "")  # 走规则解析快速验证限流门禁
    pub_hdr = {"CF-Connecting-IP": "203.0.113.88"}
    assert client.post("/api/public/ai-demo/parse-inquiry", headers=pub_hdr, json={"raw_text": "Need 200 pcs SS316 ball valve CIF Hamburg"}).status_code == 200
    assert client.post("/api/public/ai-demo/parse-inquiry", headers=pub_hdr, json={"raw_text": "Need 200 pcs SS316 ball valve CIF Hamburg"}).status_code == 200
    assert client.post("/api/public/ai-demo/parse-inquiry", headers=pub_hdr, json={"raw_text": "Need 200 pcs SS316 ball valve CIF Hamburg"}).status_code == 429
    clear_rate_limit_buckets()

    # 3. 一键复位默认演示空间：清理访客自建测试单并恢复 3 笔经典外贸案例
    r_tmp = client.post("/api/orders", headers=ceo_hdr, json={"service_type": "freight", "title": "访客乱建测试单", "customer_name": "TmpVisitor"})
    assert r_tmp.status_code == 200
    assert len(client.get("/api/orders", headers=ceo_hdr).json()["orders"]) == 4
    r_rst = client.post("/api/admin/reset-demo", headers=ceo_hdr)
    assert r_rst.status_code == 200 and r_rst.json()["removed_temp_orders"] >= 1
    after_ids = {o["case_id"] for o in client.get("/api/orders", headers=ceo_hdr).json()["orders"]}
    assert after_ids == {"valve-de-2026", "bottle-es-2026", "power-us-2026"}
