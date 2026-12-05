# -*- coding: utf-8 -*-
"""TradeFlow 11.0 全链路采购议价参谋、工厂口语报价拆解、货代提单对单与经验飞轮扩展引擎。

严格遵循两大铁律：
1. 岗位隔离：采购相关生成与议价接口绝不读取或暴露买方名称、外币售价、客户目标价与毛利率。
2. 证据真实：优先锚定本企业真实历史成交记录 (`product_suppliers`) 与标准产品库 (`standard_catalog`)；
   无历史记录时明确标注“首单无历史基准”，绝不编造虚假历史成交。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from backend.ai_engine import _extract_json_block, call_openai_chat, resolve_runtime_ai_config
from backend.erp_fulfillment import is_proc_role
from backend.governance_store import get_kv
from backend.store import DEFAULT_DB_PATH


_FOREIGN_PRICE_RE = re.compile(
    r"(?:USD|EUR|GBP|US\$|€|\$)\s*\d[\d,.]*(?:\s*[/／]\s*[A-Za-z\u4e00-\u9fa5]+)?",
    re.I,
)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_BUYER_CORP_RE = re.compile(
    r"\b[A-Z][A-Za-z0-9&.\- ]{1,36}\s+(?:GmbH|S\.L\.|AB|Inc\.|LLC|Ltd\.|Corp\.|PLC|B\.V\.)\b"
)


def _strip_client_sensitive_text(text: str, customer_name: str = "") -> str:
    """剥离原始需求描述中可能夹带的海外客户名、外币目标价、邮箱等敏感商业信息。"""
    s = str(text or "").strip()
    if not s:
        return ""
    if customer_name:
        for tok in re.split(r"[()\s,/]+", customer_name):
            t = tok.strip()
            if len(t) >= 3 and t.lower() not in ("the", "and", "ltd", "inc"):
                s = re.sub(re.escape(t), "海外买方", s, flags=re.I)
    s = _EMAIL_RE.sub("[已隐去邮箱]", s)
    s = _BUYER_CORP_RE.sub("海外买方", s)
    s = _FOREIGN_PRICE_RE.sub("[已屏蔽外币价格]", s)
    return s


def _collect_compliance_asks(order: dict[str, Any]) -> list[str]:
    s1 = order.get("stage1_sourcing") or {}
    grounded = s1.get("compliance_grounded") or {}
    cites = grounded.get("citations") or []
    asks: list[str] = []
    for ct in cites[:3]:
        title = str(ct.get("title") or "").strip()
        if title:
            asks.append(title)
    if not asks:
        for kw in (s1.get("extracted_keywords") or [])[:4]:
            if any(tok in str(kw).upper() for tok in ("CE", "PED", "3.1", "LFGB", "1935", "UL", "FCC", "UN38", "UN3480", "EPR", "ROHS")):
                asks.append(str(kw))
    return asks


def ai_generate_factory_rfq(
    order: dict[str, Any],
    tenant_id: str,
    db_path: Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """将业务侧外贸订单/询盘转换为【脱敏中文工厂询价单】，供采购直接复制发微信或 1688。"""
    bom = [b for b in (order.get("stage2_doc", {}).get("extracted_bom") or []) if not b.get("not_procured")]
    s1 = order.get("stage1_sourcing") or {}
    f = order.get("fulfillment") or {}
    buyer_name_for_strip = str((order.get("stage3_qc") or {}).get("customer_name") or "")
    raw_req = str(f.get("inquiry_requirements") or s1.get("inquiry_summary") or "").strip()
    clean_req = _strip_client_sensitive_text(raw_req, buyer_name_for_strip)

    cert_asks = _collect_compliance_asks(order)
    cert_line = "、".join(cert_asks) if cert_asks else "出口常规材质检验报告与出厂合格证"

    sku_lines: list[str] = []
    for idx, b in enumerate(bom, 1):
        model = str(b.get("model") or f"SKU-{idx}").strip()
        demand = str(b.get("demand") or b.get("name_en") or "出口成品").strip()
        spec = str(b.get("spec") or "").strip()
        qty = int(b.get("qty") or 0)
        unit = str(b.get("unit") or "件").strip()
        spec_part = f"（规格：{spec}）" if spec else ""
        sku_lines.append(f"  {idx}) {model}｜{demand}{spec_part}｜实单数量：{qty} {unit}")

    if not sku_lines:
        sku_lines.append("  1) 详见规格要求说明")

    key_ask_items = [
        "含 13% 增值税专用发票出厂单价（及包送指定港口仓库费用）",
        "最小起订量（MOQ）、打样周期与 30% 预付后大货最快交期（天）",
        "实测出口外箱尺寸（长×宽×高 cm）、每箱装数与单箱毛重（kg）",
        f"出口合规与随货文件：{cert_line}",
    ]

    rfq_lines = [
        "【出口实单寻源询价 · 请报含 13% 专票实盘价】",
        "你好，我司现有出口实单正在比价定厂，烦请按以下技术规格核算最优大货底价：",
        "",
        "一、采购明细：",
        *sku_lines,
    ]
    if clean_req:
        rfq_lines.extend(["", f"二、技术与包装要求：{clean_req}"])
    rfq_lines.extend([
        f"三、认证与唛头要求：需配合提供 {cert_line}；大货采用出口标准中性外箱（严禁印刷贵司厂名、商标及联络方式）。",
        "",
        "四、请一并回复以下 4 项要素以便今日锁单：",
        "1. 含 13% 增值税专票单价（注明是否含送仓运费）；",
        "2. 最小起订量（MOQ）及定金到账后最快交期（自然日）；",
        "3. 准确实测外箱长×宽×高（cm）、装箱率（只/箱）与单箱毛重（kg）；",
        "4. 现有检测报告或材质证明样本（可拍图发微信核对）。",
    ])
    rfq_text_zh = "\n".join(rfq_lines)
    engine_mode = "rule_fallback"
    engine_label = "澜途 AI 引擎"

    cfg = resolve_runtime_ai_config(tenant_id, db_path)
    if str(cfg.get("api_key") or "").strip() and cfg.get("enabled", True):
        prompt = (
            "你是资深外贸采购主管。请根据以下已脱敏的采购明细，生成一份简练、专业、适合直接发给中国工厂老板微信的中文询价清单。\n"
            "必须逐条原样保留每个商品的型号编码（如 BV-DN80-316 等）、品名规格与实单数量；严禁出现任何海外客户名、目的港买方身份、美元/欧元售价或利润字样。\n"
            "必须明确索要：13%增值税专票含税价、MOQ、大货交期、实测外箱长宽高(cm)与单箱毛重(kg)、所需认证。\n"
            f"明细：\n{chr(10).join(sku_lines)}\n要求：{clean_req}\n认证：{cert_line}\n"
            '返回 JSON：{"rfq_text_zh": "..."}'
        )
        llm_res = call_openai_chat(
            cfg,
            [{"role": "system", "content": "只输出合法 JSON。"}, {"role": "user", "content": prompt}],
            json_mode=True,
            max_tokens=650,
        )
        if llm_res.get("ok"):
            parsed = _extract_json_block(llm_res.get("content", ""))
            cand_txt = _strip_client_sensitive_text(str((parsed or {}).get("rfq_text_zh") or ""), buyer_name_for_strip)
            models_ok = all(str(b.get("model") or "") in cand_txt for b in bom[:3] if b.get("model"))
            if len(cand_txt) >= 40 and models_ok:
                rfq_text_zh = cand_txt
                engine_mode = "llm"
                engine_label = f"澜途 AI · {cfg.get('model', 'LLM')}"

    return {
        "case_id": order.get("case_id", ""),
        "engine_mode": engine_mode,
        "engine_label": engine_label,
        "rfq_text_zh": rfq_text_zh,
        "key_ask_items": key_ask_items,
        "desensitized_items": [
            "已自动隐去买方名称、国家终端身份与联络方式",
            "已剥离外币目标单价、对外合同额与毛利核算参数",
            "已强制补齐 13% 增值税专票、实测箱规毛重与中性包装条款",
        ],
    }


def ai_parse_supplier_quote(
    order: dict[str, Any],
    raw_quote_text: str,
    tenant_id: str,
    db_path: Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """拆解工厂微信/1688口语化报价：自动识别未税加点折算 13% 含税价、提取交期/MOQ/实测外箱尺重并提示隐性坑点。"""
    txt = str(raw_quote_text or "").strip()[:3000]
    bom = [b for b in (order.get("stage2_doc", {}).get("extracted_bom") or []) if not b.get("not_procured")]
    primary = bom[0] if bom else {}

    # 1. 提取工厂名称
    supplier_alias = ""
    m_br = re.search(r"【([^】]{2,24})】", txt)
    if m_br:
        supplier_alias = m_br.group(1).strip()
    if not supplier_alias:
        m_sup = re.search(
            r"(?:我是|厂家|工厂|供方|公司)[:：]?\s*([^\s，,。；;\n]{2,24})",
            txt,
        )
        if m_sup:
            supplier_alias = m_sup.group(1).strip()
    if not supplier_alias:
        m_head = re.search(
            r"([\u4e00-\u9fa5A-Za-z0-9]{2,18}(?:阀门厂|阀业|杯业|器皿厂|储能|新能源|科技|实业|机电|流体|制造厂|制品厂|工厂|有限公?司))",
            txt,
        )
        if m_head:
            supplier_alias = m_head.group(1).strip()
    if not supplier_alias:
        supplier_alias = "待确认报价工厂"

    # 2. 提取箱规 L*W*H (支持 cm 或 mm 自动换算) 与先行剥离避免干扰单价正则
    carton_l_cm = carton_w_cm = carton_h_cm = 0.0
    m_dim = re.search(
        r"(\d{2,4}(?:\.\d+)?)\s*[*×xX]\s*(\d{2,4}(?:\.\d+)?)\s*[*×xX]\s*(\d{2,4}(?:\.\d+)?)\s*(mm|MM|毫米|cm|CM|厘米)?",
        txt,
    )
    txt_no_dim = txt
    if m_dim:
        l_raw, w_raw, h_raw = float(m_dim.group(1)), float(m_dim.group(2)), float(m_dim.group(3))
        unit_hint = (m_dim.group(4) or "").lower()
        if unit_hint in ("mm", "毫米") or (l_raw >= 180 and w_raw >= 150 and h_raw >= 120):
            carton_l_cm, carton_w_cm, carton_h_cm = round(l_raw / 10.0, 1), round(w_raw / 10.0, 1), round(h_raw / 10.0, 1)
        else:
            carton_l_cm, carton_w_cm, carton_h_cm = round(l_raw, 1), round(w_raw, 1), round(h_raw, 1)
        txt_no_dim = txt[: m_dim.start()] + " " + txt[m_dim.end() :]

    # 3. 提取税点与单价（核心：区分不含税 vs 含13%专票）
    no_tax = bool(re.search(r"不含税|未税|不开票|现金价|出厂裸价", txt))
    has_vat = bool(re.search(r"含\s*13%\s*(?:专票|增值税)|含专票|含税价|含13点|含税", txt)) and not no_tax
    tax_add_pct = 0.0
    m_tax_pt = re.search(r"(?:开票|专票|13%\s*专票|含税|税点)?\s*(?:另|再|需)?加\s*(\d{1,2}(?:\.\d+)?)\s*(?:个点|点|%)", txt)
    if m_tax_pt:
        tax_add_pct = float(m_tax_pt.group(1))
        no_tax = True

    raw_price_cny = 0.0
    price_patterns = [
        r"(?:单价|报价|出厂价|实价|底价|给到|报)\s*[:：]?\s*(?:¥|￥|RMB\s*)?(\d+(?:\.\d+)?)\s*(?:元|块)?",
        r"(?:¥|￥|RMB\s*)(\d+(?:\.\d+)?)\s*(?:元|块)?(?:\s*[/／每]\s*(?:台|只|件|套|个|pc|pcs|set))?",
        r"(\d+(?:\.\d+)?)\s*(?:元|块)?\s*(?:[/／每]\s*(?:台|只|件|套|个|pc|pcs|set))",
        r"(\d+(?:\.\d+)?)\s*(?:元|块)?\s*(?:不含税|未税|含税|含13%|含专票)",
    ]
    for pat in price_patterns:
        mp = re.search(pat, txt_no_dim, re.I)
        if mp:
            val = float(mp.group(1))
            if val > 0 and val != 13.0:
                raw_price_cny = val
                break

    if raw_price_cny <= 0 and primary.get("unit_price_cny"):
        raw_price_cny = float(primary["unit_price_cny"])

    warnings: list[str] = []
    if no_tax:
        eff_add = tax_add_pct if tax_add_pct > 0 else 10.0
        unit_price_cny = round(raw_price_cny * (1.0 + eff_add / 100.0), 2)
        warnings.append(f"不含税 ¥{raw_price_cny:g} +{eff_add:g}% → 含税 ¥{unit_price_cny:g}")
    else:
        unit_price_cny = round(raw_price_cny, 2)
        if not has_vat:
            warnings.append("未注明是否含13%专票")

    # 4. 提取 MOQ、交期、每箱装数与单箱毛重
    moq = int(primary.get("qty") or 100)
    m_moq = re.search(r"(?:起订量?|MOQ|最低起订)\s*[:：]?\s*(\d+)", txt_no_dim, re.I)
    if m_moq:
        moq = max(1, int(m_moq.group(1)))

    lead_time_days = 18
    m_lead = re.search(r"(?:交期|货期|生产周期|工期|大货)\s*(?:约|大概|最快)?\s*[:：]?\s*(\d{1,3})\s*天", txt_no_dim)
    if not m_lead:
        m_lead = re.search(r"(\d{1,3})\s*天\s*(?:交货|出货|内发|可发|完工)", txt_no_dim)
    if m_lead:
        lead_time_days = max(1, int(m_lead.group(1)))

    pcs_per_carton = 0
    m_ppc = re.search(r"(?:一箱|每箱)\s*(?:装)?\s*(\d{1,5})\s*(?:台|只|件|套|个|pcs?)", txt_no_dim, re.I)
    if not m_ppc:
        m_ppc = re.search(r"(\d{1,5})\s*(?:台|只|件|套|个|pcs?)\s*[/／]\s*(?:箱|ctn)", txt_no_dim, re.I)
    if m_ppc:
        pcs_per_carton = max(1, int(m_ppc.group(1)))

    carton_kg = 0.0
    m_kg = re.search(r"(?:毛重|单箱重?|一箱重?|箱重|G\.?W\.?)\s*(?:约)?\s*[:：]?\s*(\d+(?:\.\d+)?)\s*(?:kg|公斤)", txt_no_dim, re.I)
    if not m_kg:
        m_kg = re.search(r"(\d+(?:\.\d+)?)\s*(?:kg|公斤)\s*(?:[/／]箱|一箱)?", txt_no_dim, re.I)
    if m_kg:
        carton_kg = round(float(m_kg.group(1)), 2)

    if re.search(r"不含.{0,6}运费|不包.{0,4}进仓|运费自理|出厂自提", txt):
        warnings.append("不含进仓运费")
    if lead_time_days >= 24:
        warnings.append(f"交期 {lead_time_days} 天偏紧")
    if carton_l_cm <= 0 or carton_kg <= 0:
        warnings.append("缺实测外箱尺重")

    # 若配置了在线 LLM，仅用于补全规则未命中字段，已明确提取的税点算术绝不被大模型覆盖
    det_had_price = raw_price_cny > 0 and any(re.search(pat, txt_no_dim, re.I) for pat in price_patterns)
    engine_mode = "rule_fallback"
    engine_label = "澜途 AI 引擎"
    cfg = resolve_runtime_ai_config(tenant_id, db_path)
    if str(cfg.get("api_key") or "").strip() and cfg.get("enabled", True):
        prompt = (
            "请从以下中国工厂微信报价文本中提取结构化字段。若文本写了“另加X个点”则按 raw_price_cny*(1+X/100) 折算 unit_price_cny。\n"
            f"文本：{txt}\n"
            '只输出 JSON：{"supplier_alias":str,"raw_price_cny":float,"tax_included":bool,"unit_price_cny":float,"moq":int,"lead_time_days":int,"carton_l_cm":float,"carton_w_cm":float,"carton_h_cm":float,"carton_kg":float,"pcs_per_carton":int}'
        )
        llm_res = call_openai_chat(
            cfg,
            [{"role": "system", "content": "只输出合法 JSON。"}, {"role": "user", "content": prompt}],
            json_mode=True,
            max_tokens=450,
        )
        if llm_res.get("ok"):
            parsed = _extract_json_block(llm_res.get("content", ""))
            if parsed:
                if supplier_alias == "待确认报价工厂" and parsed.get("supplier_alias"):
                    supplier_alias = str(parsed["supplier_alias"])[:60]
                if not det_had_price and float(parsed.get("unit_price_cny") or 0) > 0:
                    unit_price_cny = round(float(parsed["unit_price_cny"]), 2)
                if not m_moq and int(parsed.get("moq") or 0) > 0:
                    moq = max(1, int(parsed["moq"]))
                if not m_lead and int(parsed.get("lead_time_days") or 0) > 0:
                    lead_time_days = max(1, int(parsed["lead_time_days"]))
                if carton_l_cm <= 0 and float(parsed.get("carton_l_cm") or 0) > 0:
                    carton_l_cm = float(parsed.get("carton_l_cm") or 0)
                    carton_w_cm = float(parsed.get("carton_w_cm") or 0)
                    carton_h_cm = float(parsed.get("carton_h_cm") or 0)
                if carton_kg <= 0 and float(parsed.get("carton_kg") or 0) > 0:
                    carton_kg = float(parsed.get("carton_kg") or 0)
                if pcs_per_carton <= 0 and int(parsed.get("pcs_per_carton") or 0) > 0:
                    pcs_per_carton = int(parsed.get("pcs_per_carton") or 0)
                engine_mode = "llm"
                engine_label = f"澜途 AI · {cfg.get('model', 'LLM')}"

    return {
        "engine_mode": engine_mode,
        "engine_label": engine_label,
        "supplier_alias": supplier_alias,
        "raw_price_cny": round(raw_price_cny, 2),
        "tax_included": not no_tax,
        "tax_point_add_pct": tax_add_pct,
        "unit_price_cny": unit_price_cny,
        "moq": moq,
        "lead_time_days": lead_time_days,
        "carton_l_cm": carton_l_cm,
        "carton_w_cm": carton_w_cm,
        "carton_h_cm": carton_h_cm,
        "carton_kg": carton_kg,
        "pcs_per_carton": pcs_per_carton,
        "warnings": warnings,
    }


def ai_advise_procurement_negotiation(
    order: dict[str, Any],
    candidate_override: dict[str, Any] | None,
    tenant_id: str,
    db_path: Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """AI 采购议价评估参谋：对比本企业沉淀的历史成交底价、常青标准库与同单候选厂，输出议价区间、谈判抓手与微信话术。"""
    bom = [b for b in (order.get("stage2_doc", {}).get("extracted_bom") or []) if not b.get("not_procured")]
    s1 = order.get("stage1_sourcing") or {}
    wf = order.get("workflow") or {}
    cands = list(s1.get("candidates") or [])
    sel_idx = max(0, min(len(cands) - 1, int(wf.get("selected_supplier_idx") or 0))) if cands else 0
    active_cand = cands[sel_idx] if cands else {}

    primary_sku = bom[0] if bom else {}
    # 若存在与当前主选供方匹配的 SKU 行，优先用该 SKU（如 valve-de-2026 的 BV-DN80-316 ¥495 对应候选厂 ¥495）
    cand_price_hint = float((candidate_override or {}).get("unit_price_cny") or active_cand.get("unit_price_cny") or 0)
    if cand_price_hint > 0 and bom:
        matched_bom = min(bom, key=lambda b: abs(float(b.get("unit_price_cny") or 0) - cand_price_hint))
        if abs(float(matched_bom.get("unit_price_cny") or 0) - cand_price_hint) <= max(5.0, cand_price_hint * 0.15):
            primary_sku = matched_bom

    sku_model = str(primary_sku.get("model") or "主力SKU").strip()
    sku_name = str(primary_sku.get("demand") or primary_sku.get("name_en") or "出口成品").strip()
    order_qty = max(1, int(primary_sku.get("qty") or sum(int(b.get("qty") or 0) for b in bom) or 100))

    ov = candidate_override if isinstance(candidate_override, dict) else {}
    supplier_name = str(ov.get("supplier_alias") or active_cand.get("supplier_alias") or primary_sku.get("supplier_group") or "当前候选工厂").strip()
    current_price = float(ov.get("unit_price_cny") or active_cand.get("unit_price_cny") or primary_sku.get("unit_price_cny") or 0.0)
    moq = max(1, int(ov.get("moq") or active_cand.get("moq") or 50))
    lead_days = max(1, int(ov.get("lead_time_days") or active_cand.get("lead_time_days") or 18))

    if current_price <= 0:
        return {
            "engine_mode": "rule_fallback",
            "engine_label": "澜途 AI 引擎",
            "verdict": "pending",
            "headline": "请先录入工厂报价",
            "sku_model": sku_model,
            "supplier_name": supplier_name,
            "current_price_cny": 0,
            "benchmark_price_cny": 0,
            "benchmark_source": "待录入报价",
            "delta_pct": 0.0,
            "target_low_cny": 0,
            "target_high_cny": 0,
            "estimated_saving_cny": 0,
            "levers": [],
            "script_zh": "",
        }

    # 1. 查找真实历史成交沉淀 (product_suppliers) 与标准产品库 (standard_catalog)
    hist_list = get_kv("product_suppliers", db_path, tenant_id)
    if not isinstance(hist_list, list):
        hist_list = []
    std_list = get_kv("standard_catalog", db_path, tenant_id)
    if not isinstance(std_list, list):
        std_list = []

    benchmark_price = 0.0
    benchmark_source = ""
    has_precipitated = False

    exact_hist = next(
        (h for h in hist_list if isinstance(h, dict) and str(h.get("model") or "").upper() == sku_model.upper() and float(h.get("price_cny") or 0) > 0),
        None,
    )
    if exact_hist:
        benchmark_price = float(exact_hist["price_cny"])
        benchmark_source = f"历史成交 · {exact_hist.get('supplier', '合作厂')} ¥{benchmark_price:g}"
        has_precipitated = True

    if benchmark_price <= 0:
        exact_std = next(
            (s for s in std_list if isinstance(s, dict) and (str(s.get("model") or "").upper() == sku_model.upper() or sku_model.split("-")[0].upper() in str(s.get("model") or "").upper()) and float(s.get("guide_price_cny") or 0) > 0),
            None,
        )
        if exact_std and abs(float(exact_std["guide_price_cny"]) - current_price) / max(1.0, current_price) < 0.45:
            benchmark_price = float(exact_std["guide_price_cny"])
            benchmark_source = f"标准指导价 · ¥{benchmark_price:g}"
            has_precipitated = True

    qualified_peers = [c for c in cands if int(c.get("score") or 70) >= 60 and float(c.get("unit_price_cny") or 0) > 0]
    lowest_peer = min(qualified_peers, key=lambda c: float(c["unit_price_cny"])) if qualified_peers else None

    if benchmark_price <= 0 and lowest_peer and float(lowest_peer["unit_price_cny"]) < current_price:
        benchmark_price = float(lowest_peer["unit_price_cny"])
        benchmark_source = f"同单最低 · {lowest_peer.get('supplier_alias')} ¥{benchmark_price:g}"

    if benchmark_price <= 0:
        benchmark_price = round(current_price * 0.96, 2)
        benchmark_source = "首单无历史成交"

    delta_pct = round(((current_price - benchmark_price) / max(0.01, benchmark_price)) * 100.0, 1)

    if delta_pct <= 1.0:
        verdict = "good"
        target_low = round(min(current_price, benchmark_price) * 0.985, 2)
        target_high = round(current_price * 0.995, 2)
        headline = f"贴近基准 ({delta_pct:+.1f}%) · 锁包进仓与交期"
    elif delta_pct <= 6.5:
        verdict = "negotiable"
        target_low = round(benchmark_price, 2)
        target_high = round(benchmark_price + (current_price - benchmark_price) * 0.35, 2)
        headline = f"高于基准 {delta_pct:+.1f}% · 建议还价 ¥{target_low:g}–¥{target_high:g}"
    else:
        verdict = "high"
        target_low = round(benchmark_price, 2)
        target_high = round(min(current_price * 0.94, benchmark_price * 1.03), 2)
        headline = f"偏高 {delta_pct:+.1f}% · 建议压至 ¥{target_low:g}–¥{target_high:g}"

    if target_high >= current_price:
        target_high = round(current_price * 0.98, 2)
    if target_low > target_high:
        target_low = target_high

    unit_save = max(0.0, current_price - target_high)
    estimated_saving_cny = int(round(unit_save * order_qty))

    qty_ratio = round(order_qty / max(1, moq), 1)
    lever_qty = (
        f"量级：{order_qty}件 ({qty_ratio:g}×MOQ)"
        if order_qty >= moq * 1.5
        else f"返单：首单 {order_qty}件按长协谈"
    )
    lever_anchor = (
        f"锚点：{benchmark_source}"
        if has_precipitated
        else f"比价：{max(1, len(qualified_peers))}家同审锁 ¥{target_high:g}"
    )
    lever_terms = f"条件：包进仓 · {max(12, lead_days - 2)}天交货"

    script_zh = (
        f"{supplier_name}你好，{sku_model} 实单 {order_qty} 件按 ¥{target_low:g}–¥{target_high:g} 含13%专票包进仓，"
        f"{lead_days} 天交货，今天定标付30%定金。"
    )

    return {
        "case_id": order.get("case_id", ""),
        "engine_mode": "rule_fallback",
        "engine_label": "澜途 AI 引擎",
        "verdict": verdict,
        "headline": headline,
        "sku_model": sku_model,
        "sku_name": sku_name,
        "order_qty": order_qty,
        "supplier_name": supplier_name,
        "current_price_cny": round(current_price, 2),
        "benchmark_price_cny": round(benchmark_price, 2),
        "benchmark_source": benchmark_source,
        "has_precipitated_history": has_precipitated,
        "delta_pct": delta_pct,
        "target_low_cny": target_low,
        "target_high_cny": target_high,
        "estimated_saving_cny": estimated_saving_cny,
        "levers": [lever_qty, lever_anchor, lever_terms],
        "script_zh": script_zh,
    }


def _norm_date(s: str) -> str:
    m = re.search(r"(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})", str(s or ""))
    if not m:
        return ""
    return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"


def ai_audit_shipping_bl(
    order: dict[str, Any],
    raw_so_bl_text: str,
    role: str,
    tenant_id: str,
    db_path: Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """货代订舱确认书 (S/O) 与海运提单草稿 (B/L Draft) 智能提取回填 + 跨单证核对（箱数/毛重/HS/目的港/截关与放单门禁）。"""
    txt = str(raw_so_bl_text or "").strip()[:5000]
    f = order.get("fulfillment") or {}
    s1 = order.get("stage1_sourcing") or {}
    pack = order.get("stage4_pack") or {}
    bom = [b for b in (order.get("stage2_doc", {}).get("extracted_bom") or []) if not b.get("not_procured")]
    isolated = is_proc_role(role)

    # 1. 提取海运四要素 + 对单校验指标
    vessel_voyage = str(f.get("vessel_voyage") or "").strip()
    m_vsl = re.search(
        r"(?:VESSEL\s*[/&]?\s*VOY(?:AGE)?|VSL\s*[/]\s*VOY|OCEAN\s*VESSEL|船名航次|船名)\s*[:：]?\s*([^\n\r;|]{4,48})",
        txt,
        re.I,
    )
    if m_vsl:
        vessel_voyage = m_vsl.group(1).strip()

    etd = str(f.get("etd") or "").strip()
    m_etd = re.search(r"(?:ETD|预计开船|开船日?|离港日?)\s*(?:[:：]|[A-Z ]{0,14})?\s*(20\d{2}[-/.]\d{1,2}[-/.]\d{1,2})", txt, re.I)
    if m_etd:
        etd = _norm_date(m_etd.group(1))

    cutoff_date = ""
    m_cut = re.search(r"(?:SI\s*CUT[- ]?OFF|CY\s*CUT[- ]?OFF|CUT[- ]?OFF|截关|截单)\s*[:：]?\s*(20\d{2}[-/.]\d{1,2}[-/.]\d{1,2})", txt, re.I)
    if m_cut:
        cutoff_date = _norm_date(m_cut.group(1))

    bl_no = str(f.get("bl_no") or "").strip()
    m_bl = re.search(
        r"(?:(?:B/L|BL|BOOKING|S/O)\s*(?:NO\.?|NUMBER|#)\s*[:：#]?|(?:提单号|订舱号)\s*[:：#]?|(?:B/L|BL)\s*[:：])\s*((?=[A-Z0-9-]*\d)[A-Z0-9-]{7,22})",
        txt,
        re.I,
    )
    if m_bl:
        bl_no = m_bl.group(1).strip().upper()

    container_no = str(f.get("container_no") or "").strip()
    m_cntr = re.search(
        r"(?:CONTAINER\s*(?:[/&]\s*SEAL)?(?:\s*NO\.?)?|CNTR\s*(?:[/]\s*SEAL)?|箱号(?:[/]封号)?)\s*[:：]?\s*([A-Z]{4}\d{7}(?:\s*[/]\s*[A-Z0-9-]{4,14})?)",
        txt,
        re.I,
    )
    if not m_cntr:
        m_cntr = re.search(r"\b([A-Z]{4}\d{7}(?:\s*/\s*[A-Z0-9-]{4,12})?)\b", txt)
    if m_cntr:
        container_no = re.sub(r"\s+", "", m_cntr.group(1).upper())

    stated_pod = ""
    m_pod = re.search(r"(?:PORT\s*OF\s*DISCHARGE|POD|目的港|卸货港)\s*[:：]?\s*([^\n\r;|]{2,36})", txt, re.I)
    if m_pod:
        stated_pod = m_pod.group(1).strip()

    stated_cartons = 0
    m_ctns = re.search(r"(?:PACKAGES|CARTONS|TOTAL\s*PKGS|件数|总箱数|包装件数)\s*[:：]?\s*(\d[\d,]*)\s*(?:CTNS?|CARTONS?|PKGS?|箱)?", txt, re.I)
    if not m_ctns:
        m_ctns = re.search(r"\b(\d[\d,]*)\s*(?:CTNS|CARTONS|EXPORT\s*CARTONS)\b", txt, re.I)
    if m_ctns:
        stated_cartons = int(m_ctns.group(1).replace(",", ""))

    stated_gross_kg = 0.0
    m_gw = re.search(r"(?:GROSS\s*WEIGHT|G\.?W\.?|总毛重|毛重)\s*[:：]?\s*([\d,]+(?:\.\d+)?)\s*(?:KGS?|KG|公斤)?", txt, re.I)
    if m_gw:
        stated_gross_kg = float(m_gw.group(1).replace(",", ""))

    stated_hs = ""
    m_hs = re.search(r"(?:HS\s*CODE|H\.S\.\s*CODE|海关编码)\s*[:：]?\s*(\d{4}\.?\d{2,6})", txt, re.I)
    if m_hs:
        stated_hs = m_hs.group(1).strip()

    # 2. 与系统内 3D 排柜单 / BOM / 目的港做交叉对单核验
    exp_port = str(s1.get("destination_port") or "").strip()
    exp_cartons = int(pack.get("total_cartons_placed") or sum(int(b.get("cartons") or 0) for b in bom))
    exp_gross_kg = round(float(pack.get("total_weight_kg") or sum(float(b.get("cartons") or 0) * float(b.get("carton_kg") or 0) for b in bom)), 1)
    exp_hs_list = sorted({str(b.get("hs_code") or "").strip() for b in bom if b.get("hs_code")})
    exp_ctype = str(pack.get("container_type") or "40GP")
    vol_pct = float(pack.get("volume_utilization_pct") or 0.0)

    checks: list[dict[str, str]] = []

    # (a) 目的港核对
    if stated_pod:
        exp_city = exp_port.split(",")[0].strip().lower()
        pod_ok = bool(exp_city and exp_city in stated_pod.lower()) or stated_pod.lower() in exp_port.lower()
        checks.append({
            "label": "目的港",
            "status": "ok" if pod_ok else "bad",
            "detail": f"{stated_pod} · 一致" if pod_ok else f"提单 {stated_pod} ≠ 订单 {exp_port}",
        })

    # (b) 箱数核对
    if stated_cartons > 0 and exp_cartons > 0:
        diff_c = stated_cartons - exp_cartons
        checks.append({
            "label": "总箱数",
            "status": "ok" if diff_c == 0 else "bad",
            "detail": f"{exp_cartons} 箱 · 一致" if diff_c == 0 else f"提单 {stated_cartons} 箱 ≠ 箱单 {exp_cartons} 箱 ({diff_c:+d})",
        })

    # (c) 总毛重与 VGM 核对
    if stated_gross_kg > 0 and exp_gross_kg > 0:
        diff_kg = round(stated_gross_kg - exp_gross_kg, 1)
        pct_kg = abs(diff_kg) / max(1.0, exp_gross_kg) * 100.0
        if pct_kg <= 1.5:
            st_kg, dt_kg = "ok", f"{stated_gross_kg:g} kg · 一致"
        elif pct_kg <= 6.0:
            st_kg, dt_kg = "warn", f"提单 {stated_gross_kg:g} vs 箱单 {exp_gross_kg:g} kg ({diff_kg:+.0f} kg)"
        else:
            st_kg, dt_kg = "bad", f"提单 {stated_gross_kg:g} ≠ 箱单 {exp_gross_kg:g} kg ({pct_kg:.1f}%)"
        checks.append({"label": "总毛重", "status": st_kg, "detail": dt_kg})

    # (d) HS 编码核对
    if stated_hs and exp_hs_list:
        s6 = stated_hs.replace(".", "")[:6]
        e6_set = {h.replace(".", "")[:6] for h in exp_hs_list}
        hs_ok = s6 in e6_set
        checks.append({
            "label": "HS 编码",
            "status": "ok" if hs_ok else "bad",
            "detail": f"{stated_hs} · 一致" if hs_ok else f"提单 {stated_hs} ≠ 单证 {', '.join(exp_hs_list)}",
        })

    # (e) 生产截关与收汇放单门禁
    prod_stage = str(f.get("production_stage") or "not_started")
    if prod_stage != "packed":
        cut_note = f" · 截关 {cutoff_date}" if cutoff_date else ""
        checks.append({
            "label": "装柜进度",
            "status": "warn",
            "detail": f"大货未完箱{cut_note}",
        })
    else:
        checks.append({"label": "装柜进度", "status": "ok", "detail": "已完箱可进港"})

    if f.get("balance_status") != "paid":
        checks.append({
            "label": "放单门禁",
            "status": "warn",
            "detail": "待核销收汇 · 正本已锁" if isolated else "70% 尾款未核销 · 正本已锁",
        })
    else:
        checks.append({"label": "放单门禁", "status": "ok", "detail": "尾款已结清 · 可放单"})

    bad_cnt = sum(1 for c in checks if c["status"] == "bad")
    warn_cnt = sum(1 for c in checks if c["status"] == "warn")
    if bad_cnt > 0:
        risk_level = "bad"
        headline = f"发现 {bad_cnt} 项单证不符"
    elif warn_cnt > 0:
        risk_level = "warn"
        headline = f"要素已回填 · {warn_cnt} 项提醒"
    else:
        risk_level = "ok"
        headline = "提单核对通过"

    container_advice = f"{exp_ctype} · {exp_cartons} 箱 / {exp_gross_kg:g} kg ({vol_pct:.1f}%)"
    if exp_ctype in ("40GP", "40HQ") and 0 < vol_pct < 48.0 and bom:
        try:
            from backend.schema import ExtractedBomItem
            from backend.stages.stage3_4 import run_stage4_container_pack

            bom_models = [ExtractedBomItem(**b) for b in bom if int(b.get("cartons") or 0) > 0]
            if bom_models:
                sim20 = run_stage4_container_pack(
                    bom_models,
                    {"container_type": "20GP", "pack_mode": "grouped", "door_reserve_cm": 15.0, "max_segment_weight_kg": 4500.0},
                )
                if sim20.unfitted_count == 0 and sim20.gate_passed:
                    container_advice = f"柜型建议：20GP 可全装 ({sim20.volume_utilization_pct:.1f}%)，改柜可省运费"
                else:
                    container_advice = f"{exp_ctype} ({vol_pct:.1f}%) · 20GP 超 {sim20.unfitted_count} 箱，维持 {exp_ctype}"
        except Exception as exc:
            container_advice = f"{exp_ctype} · {exp_cartons} 箱 / {exp_gross_kg:g} kg ({vol_pct:.1f}%) · 20GP 校验异常({type(exc).__name__})"

    return {
        "case_id": order.get("case_id", ""),
        "engine_mode": "rule_fallback",
        "engine_label": "澜途 AI 引擎",
        "risk_level": risk_level,
        "headline": headline,
        "extracted_fields": {
            "vessel_voyage": vessel_voyage,
            "etd": etd,
            "cutoff_date": cutoff_date,
            "bl_no": bl_no,
            "container_no": container_no,
        },
        "checks": checks,
        "container_advice": container_advice,
    }
