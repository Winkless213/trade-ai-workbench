# -*- coding: utf-8 -*-
"""TradeFlow 11.0 采购脱敏询价、口语报价拆解、历史基准议价参谋、提单对单与经验飞轮专项验收测试。"""
from __future__ import annotations

import json
import uuid
from fastapi.testclient import TestClient

from backend.app import app


client = TestClient(app)


def _login_hdr(email: str, password: str = "Trade2026!") -> dict[str, str]:
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_v11_factory_rfq_strips_buyer_and_foreign_price() -> None:
    chen_hdr = _login_hdr("chen@tradeflow.io")
    fin_hdr = _login_hdr("fin@tradeflow.io")
    ceo_hdr = _login_hdr("lin@tradeflow.io")

    # 财务角色禁止发起寻源询价
    assert client.post("/api/orders/valve-de-2026/ai-factory-rfq", headers=fin_hdr).status_code == 403

    r = client.post("/api/orders/valve-de-2026/ai-factory-rfq", headers=chen_hdr)
    assert r.status_code == 200, r.text
    d = r.json()
    rfq = d["rfq_text_zh"]
    assert "BV-DN80-316" in rfq
    assert "13%" in rfq
    assert "3.1" in rfq or "PED" in rfq
    # 严禁泄露海外买家抬头、外币售价与毛利
    raw_dump = json.dumps(d, ensure_ascii=False)
    for secret in ("Marcus Weber", "DE Pipeline", "42841", "42,841", "USD 68"):
        assert secret not in raw_dump

    # 新建含买方邮箱、公司抬头与美元目标价的询盘，验证自动脱敏剥离
    cr = client.post(
        "/api/orders",
        headers=ceo_hdr,
        json={
            "title": "测试脱敏询盘",
            "customer_name": "Hans Meyer (Alpine Fluid GmbH)",
            "buyer_country": "Germany",
            "destination_port": "Hamburg",
            "currency": "EUR",
            "inquiry_requirements": "Buyer Hans Meyer from Alpine Fluid GmbH (hans@alpine.de) wants target price EUR 38.50/pc or USD 42/pc for 300 pcs.",
            "client_target_note": "Target EUR 38.50",
            "skus": [{"model": "VLV-300", "demand": "不锈钢止回阀", "name_en": "SS316 Check Valve", "qty": 300, "unit_price_cny": 0}],
        },
    )
    assert cr.status_code == 200, cr.text
    cid = cr.json()["case_id"]
    try:
        r2 = client.post(f"/api/orders/{cid}/ai-factory-rfq", headers=chen_hdr)
        assert r2.status_code == 200
        txt2 = r2.json()["rfq_text_zh"]
        assert "hans@alpine.de" not in txt2
        assert "Alpine Fluid GmbH" not in txt2
        assert "38.50" not in txt2
        assert "USD 42" not in txt2
    finally:
        client.delete(f"/api/orders/{cid}", headers=ceo_hdr)


def test_v11_parse_supplier_quote_vat_conversion_and_cartons() -> None:
    chen_hdr = _login_hdr("chen@tradeflow.io")
    amy_hdr = _login_hdr("amy@tradeflow.io")

    # 业务员不可调用采购报价录入拆解接口
    assert client.post(
        "/api/orders/valve-de-2026/ai-parse-supplier-quote",
        headers=amy_hdr,
        json={"raw_text": "报450不含税"},
    ).status_code == 403

    raw_wechat = (
        "【温州精工阀门制造厂】陈经理你好，DN80 316法兰球阀大货实价450元/台不含税，"
        "开13%增值税专票另加8个点，起订50台，定金后16天交货，出口纸箱60*45*42cm一箱装2台毛重38kg，不含进仓运费。"
    )
    r = client.post(
        "/api/orders/valve-de-2026/ai-parse-supplier-quote",
        headers=chen_hdr,
        json={"raw_text": raw_wechat},
    )
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["supplier_alias"] == "温州精工阀门制造厂"
    assert d["raw_price_cny"] == 450.0
    assert d["tax_included"] is False
    assert d["tax_point_add_pct"] == 8.0
    assert d["unit_price_cny"] == 486.0  # 450 * 1.08 折算含税价
    assert d["moq"] == 50
    assert d["lead_time_days"] == 16
    assert (d["carton_l_cm"], d["carton_w_cm"], d["carton_h_cm"]) == (60.0, 45.0, 42.0)
    assert d["carton_kg"] == 38.0
    assert d["pcs_per_carton"] == 2
    assert any("不含税" in w for w in d["warnings"])
    assert any("运费" in w or "进仓" in w for w in d["warnings"])


def test_v11_negotiation_advisor_and_knowledge_precipitation_flywheel() -> None:
    chen_hdr = _login_hdr("chen@tradeflow.io")

    # 1. 默认示例空间：验证命中 SEED 沉淀的 BV-DN80-316 ¥475 历史成交基准，且绝无客户售价泄露
    r = client.post("/api/orders/valve-de-2026/ai-negotiation-advise", headers=chen_hdr, json={})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["sku_model"] == "BV-DN80-316"
    assert d["current_price_cny"] == 495.0
    assert d["benchmark_price_cny"] == 475.0
    assert d["has_precipitated_history"] is True
    assert d["delta_pct"] == 4.2
    assert d["target_low_cny"] <= d["target_high_cny"] < 495.0
    assert d["estimated_saving_cny"] > 0
    assert len(d["levers"]) == 3
    assert "温州华锻阀业" in d["script_zh"]
    raw_dump = json.dumps(d, ensure_ascii=False)
    for secret in ("Marcus Weber", "DE Pipeline", "42841", "margin_pct"):
        assert secret not in raw_dump

    # 2. 注册全新独立企业：验证初始零演示历史残留，审定回盘后自动沉淀并反哺下一次议价评估！
    uniq = uuid.uuid4().hex[:8]
    reg = client.post(
        "/api/auth/register-tenant",
        json={
            "company_name_zh": f"Flywheel Corp {uniq}",
            "founder_name": "Director Zhao",
            "email": f"zhao_{uniq}@example.com",
            "password": "StrongPassword123!",
        },
    )
    assert reg.status_code == 200, reg.text
    t_hdr = {"Authorization": f"Bearer {reg.json()['token']}"}

    md0 = client.get("/api/master-data", headers=t_hdr).json()
    assert md0["precipitated_history"] == []

    ord_res = client.post(
        "/api/orders",
        headers=t_hdr,
        json={
            "title": "新企业首单测试",
            "customer_name": "Euro Buyer",
            "buyer_country": "France",
            "destination_port": "Le Havre",
            "currency": "EUR",
            "skus": [{"model": "PUMP-X9", "demand": "高压水泵", "name_en": "High Pressure Pump", "qty": 120, "unit_price_cny": 0}],
        },
    )
    assert ord_res.status_code == 200, ord_res.text
    new_cid = ord_res.json()["case_id"]

    # 首单尚未沉淀时，评估草稿价 ¥350 明确标示 has_precipitated_history=False
    adv0 = client.post(
        f"/api/orders/{new_cid}/ai-negotiation-advise",
        headers=t_hdr,
        json={"candidate": {"supplier_alias": "宁波甲厂", "unit_price_cny": 350.0, "moq": 30, "lead_time_days": 15}},
    ).json()
    assert adv0["has_precipitated_history"] is False
    assert "首单" in adv0["benchmark_source"]

    # CEO 提交核定回盘 ¥320 -> 自动触发经验飞轮沉淀入 product_suppliers
    act = client.post(
        f"/api/orders/{new_cid}/action",
        headers=t_hdr,
        json={"action": "submit_offer", "supplier_alias": "台州精工泵业", "unit_price_cny": 320.0, "moq": 40, "lead_time_days": 16},
    )
    assert act.status_code == 200, act.text

    md1 = client.get("/api/master-data", headers=t_hdr).json()
    assert len(md1["precipitated_history"]) == 1
    assert md1["precipitated_history"][0]["model"] == "PUMP-X9"
    assert md1["precipitated_history"][0]["price_cny"] == 320.0

    # 下一家工厂报 ¥352 时，AI 议价参谋立即调用刚沉淀的 ¥320 历史底价给出 +10.0% 预警！
    adv1 = client.post(
        f"/api/orders/{new_cid}/ai-negotiation-advise",
        headers=t_hdr,
        json={"candidate": {"supplier_alias": "新接触乙厂", "unit_price_cny": 352.0, "moq": 50, "lead_time_days": 20}},
    ).json()
    assert adv1["has_precipitated_history"] is True
    assert adv1["benchmark_price_cny"] == 320.0
    assert adv1["delta_pct"] == 10.0
    assert adv1["verdict"] == "high"


def test_v11_shipping_bl_parser_and_cross_doc_audit() -> None:
    chen_hdr = _login_hdr("chen@tradeflow.io")

    # 1. 正常提取（含 BOOKING & DRAFT B/L CONFIRMATION 抬头防误吸） + 托盘毛重轻微偏差提醒（warn）
    bl_warn_txt = (
        "BOOKING & DRAFT B/L CONFIRMATION\n"
        "VESSEL / VOYAGE: COSCO HAMBURG / V.109W\n"
        "SI CUT-OFF: 2026-12-15\n"
        "ETD: 2026-12-18\n"
        "B/L NO.: COSU689201440\n"
        "CONTAINER / SEAL: CSNU4091280 / SL90218\n"
        "PORT OF DISCHARGE: Hamburg, Germany\n"
        "PACKAGES: 230 CTNS\n"
        "GROSS WEIGHT: 8920 KGS\n"
        "HS CODE: 8481.80"
    )
    r1 = client.post("/api/orders/valve-de-2026/ai-shipping-check", headers=chen_hdr, json={"raw_text": bl_warn_txt})
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    ex = d1["extracted_fields"]
    assert ex["vessel_voyage"] == "COSCO HAMBURG / V.109W"
    assert ex["etd"] == "2026-12-18"
    assert ex["bl_no"] == "COSU689201440"
    assert ex["container_no"] == "CSNU4091280/SL90218"
    assert d1["risk_level"] == "warn"
    assert "42841" not in json.dumps(d1, ensure_ascii=False)

    # 2. 件数与 HS 编码冲突 -> 直接标红拦截（bad）
    bl_bad_txt = (
        "VESSEL / VOYAGE: EVER GIVEN / V.02W\n"
        "ETD: 2026/12/22\n"
        "B/L NO.: EGLV123456789\n"
        "POD: Rotterdam\n"
        "PACKAGES: 215 CTNS\n"
        "GROSS WEIGHT: 8600 KGS\n"
        "HS CODE: 7307.99"
    )
    r2 = client.post("/api/orders/valve-de-2026/ai-shipping-check", headers=chen_hdr, json={"raw_text": bl_bad_txt})
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["risk_level"] == "bad"
    bad_labels = [c["label"] for c in d2["checks"] if c["status"] == "bad"]
    assert len(bad_labels) >= 2


def test_v11_public_5step_try_endpoints() -> None:
    """验收官网 #/try 五步全流程在线实测公开接口（无需登录、限流保护、禁止访问私有租户单据）。"""
    r_bid = client.post(
        "/api/public/ai-demo/procurement-quote",
        json={"raw_text": "【温州精工阀业】DN80球阀报450不含税 开13%专票加8个点 起订50台 16天交货 60*45*42cm一箱2台毛重38kg", "case_id": "valve-de-2026"},
    )
    assert r_bid.status_code == 200, r_bid.text
    bd = r_bid.json()
    assert bd["parsed"]["unit_price_cny"] == 486.0
    assert bd["advice"]["benchmark_price_cny"] == 475.0

    r_drf = client.post(
        "/api/public/ai-demo/audit-draft",
        json={"draft_text": "Hi Marcus, okay we can do USD 62/pc and ship in 10 days.", "case_id": "valve-de-2026"},
    )
    assert r_drf.status_code == 200, r_drf.text
    assert r_drf.json()["passed"] is False

    r_bl = client.post(
        "/api/public/ai-demo/shipping-check",
        json={"raw_text": "BOOKING & DRAFT B/L CONFIRMATION\nB/L NO.: COSU689201440\nPOD: Hamburg\nPACKAGES: 230 CTNS\nHS CODE: 7307.99", "case_id": "arbitrary-private-id"},
    )
    assert r_bl.status_code == 200, r_bl.text
    assert r_bl.json()["extracted_fields"]["bl_no"] == "COSU689201440"
    assert r_bl.json()["risk_level"] == "bad"


def test_v12_multisku_offer_isolation_container_truth_and_eml_error() -> None:
    """v12 回归：多 SKU 核价不覆盖同行单价、排柜建议经 3D 实算防误荐 20GP、损坏 .eml 显式报错。"""
    from backend.media_intake import extract_text_from_media_item, save_uploaded_media

    ceo_hdr = _login_hdr("lin@tradeflow.io")
    # 1. 多 SKU 订单：按 sku_model 仅更新第 2 行，绝不覆盖第 1 行既有单价与箱规
    created = client.post(
        "/api/orders",
        headers=ceo_hdr,
        json={
            "customer_name": "Multi-SKU Regression Buyer",
            "buyer_country": "DE",
            "destination_port": "Hamburg",
            "skus": [
                {"model": "SKU-A", "demand": "球阀 A", "qty": 100, "unit_price_cny": 120.0, "carton_l_cm": 40, "carton_w_cm": 30, "carton_h_cm": 30, "pcs_per_carton": 10, "carton_kg": 12},
                {"model": "SKU-B", "demand": "球阀 B", "qty": 200, "unit_price_cny": 0.0, "carton_l_cm": 50, "carton_w_cm": 40, "carton_h_cm": 35, "pcs_per_carton": 5, "carton_kg": 18},
            ],
        },
    )
    assert created.status_code == 200, created.text
    cid = created.json()["case_id"]
    sub = client.post(
        f"/api/orders/{cid}/action",
        headers=ceo_hdr,
        json={"action": "submit_offer", "sku_model": "SKU-B", "unit_price_cny": 265.0, "carton_l_cm": 52, "carton_w_cm": 42, "carton_h_cm": 36, "pcs_per_carton": 4, "carton_kg": 20},
    )
    assert sub.status_code == 200, sub.text
    bom = sub.json()["stage2_doc"]["extracted_bom"]
    assert bom[0]["model"] == "SKU-A" and bom[0]["unit_price_cny"] == 120.0 and bom[0]["carton_l_cm"] == 40
    assert bom[1]["model"] == "SKU-B" and bom[1]["unit_price_cny"] == 265.0 and bom[1]["carton_l_cm"] == 52

    # 2. valve-de-2026 物理 3D 排柜校验：20GP 超 63 箱，绝不能盲目推荐“改柜 20GP 省 $1,100”
    bl_ok = client.post(
        "/api/orders/valve-de-2026/ai-shipping-check",
        headers=ceo_hdr,
        json={"raw_text": "B/L NO.: COSU689201440\nPOD: Hamburg\nPACKAGES: 230 CTNS\nGROSS WEIGHT: 8600 KGS\nHS CODE: 8481.80"},
    )
    assert bl_ok.status_code == 200, bl_ok.text
    adv_text = bl_ok.json().get("container_advice", "")
    assert "推荐改柜 20GP" not in adv_text
    assert "20GP" in adv_text and "40GP" in adv_text

    # 3. 种子订单合规引文自动与精简后的 COMPLIANCE_RULES 同步（含存量 PG 行）
    orders_list = client.get("/api/orders", headers=ceo_hdr).json()["orders"]
    valve = next(o for o in orders_list if o["case_id"] == "valve-de-2026")
    cite0 = valve["stage1_sourcing"]["compliance_grounded"]["citations"][0]
    assert cite0["title"] == "EU PED 2014/68/EU 承压认证"
    assert len(cite0["excerpt"]) <= 60

    # 4. 损坏编码 .eml 必须显式返回 decode_error / partial_decode_error 状态，不可静默吞掉（AG-6）
    bad_eml = b"From: buyer@example.com\r\nSubject: RFQ\r\nContent-Type: text/plain; charset=invalid-charset-xyz\r\n\r\nhello"
    meta = save_uploaded_media("ten-default", "broken_charset.eml", bad_eml, "message/rfc822", "Test", "sales")
    res = extract_text_from_media_item(meta)
    assert res["method"] == "eml"
    assert "decode_error" in res["status"], f"expected explicit decode_error status, got: {res}"


