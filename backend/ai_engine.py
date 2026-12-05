# -*- coding: utf-8 -*-
"""TradeFlow 6.5 统一 AI 引擎层（OpenAI 兼容协议 + 显式规则兜底 + 角色权限隔离）。

设计原则：
1. 支持任意 OpenAI 兼容端点（DeepSeek / OpenAI / Gemini OpenAI-compat / 本地反代）。
2. 未配置 API Key 或外部接口异常时，绝不静默假装 AI 成功，显式返回 `engine_mode="rule_fallback"` 与原因。
3. 严格执行角色隔离：采购角色绝不接触客户售价、毛利与海外买家隐私。
"""
from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any

import httpx

from backend.draft_auditor import audit_sales_draft
from backend.erp_fulfillment import apply_role_view, is_proc_role
from backend.governance_store import get_kv
from backend.net_guard import check_public_https_url
from backend.store import DEFAULT_DB_PATH, list_orders
from backend.trade_tools import parse_inquiry_text, verify_trade_documents

ROOT = Path(__file__).resolve().parent.parent

logger = logging.getLogger(__name__)

DEFAULT_AI_SETTINGS: dict[str, Any] = {
    "provider_preset": "deepseek",
    "base_url": "https://api.deepseek.com/v1",
    "api_key": "",
    "model": "deepseek-chat",
    "temperature": 0.25,
    "timeout_sec": 28,
    "enabled": True,
}


def _read_env_var(name: str) -> str:
    if name in os.environ:
        return os.environ[name].strip()
    env_file = ROOT / ".env"
    if env_file.is_file():
        prefix = f"{name}="
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and line.startswith(prefix):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""

AI_PROVIDER_PRESETS: dict[str, dict[str, str]] = {
    "deepseek": {"label": "DeepSeek", "base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat"},
    "openai": {"label": "OpenAI", "base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini"},
    "gemini": {"label": "Gemini", "base_url": "https://generativelanguage.googleapis.com/v1beta/openai", "model": "gemini-2.5-flash"},
    "custom": {"label": "自定义服务商", "base_url": "https://api.example.com/v1", "model": "gpt-4o-mini"},
}


def mask_api_key(key: str) -> str:
    k = str(key or "").strip()
    if not k:
        return ""
    if len(k) <= 8:
        return "*" * len(k)
    return f"{k[:4]}****{k[-4:]}"


def sanitize_ai_settings_for_client(cfg: dict[str, Any]) -> dict[str, Any]:
    merged = {**DEFAULT_AI_SETTINGS, **(cfg or {})}
    raw_key = str(merged.get("api_key") or "").strip()
    env_key = _read_env_var("TRADEFLOW_LLM_API_KEY")
    has_tenant_key = bool(raw_key)
    has_env_key = bool(env_key)
    active_key = raw_key or env_key
    base_url = str(merged.get("base_url") or DEFAULT_AI_SETTINGS["base_url"]).strip()
    model = str(merged.get("model") or DEFAULT_AI_SETTINGS["model"]).strip()
    if not has_tenant_key and has_env_key:
        base_url = _read_env_var("TRADEFLOW_LLM_BASE_URL") or base_url
        model = _read_env_var("TRADEFLOW_LLM_MODEL") or model
    return {
        "provider_preset": merged.get("provider_preset", "deepseek"),
        "base_url": base_url,
        "model": model,
        "temperature": float(merged.get("temperature", 0.25)),
        "timeout_sec": int(merged.get("timeout_sec", 28)),
        "enabled": bool(merged.get("enabled", True)),
        "api_key_masked": mask_api_key(active_key),
        "has_api_key": has_tenant_key or has_env_key,
        "key_source": "tenant" if has_tenant_key else ("env" if has_env_key else "none"),
        "engine_mode": "llm" if (merged.get("enabled", True) and (has_tenant_key or has_env_key)) else "rule_fallback",
        "presets": AI_PROVIDER_PRESETS,
    }


def merge_ai_settings_update(existing: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    base = {**DEFAULT_AI_SETTINGS, **(existing or {})}
    out = {
        "provider_preset": str(incoming.get("provider_preset") or base["provider_preset"]).strip(),
        "base_url": str(incoming.get("base_url") or base["base_url"]).strip().rstrip("/"),
        "model": str(incoming.get("model") or base["model"]).strip(),
        "temperature": max(0.0, min(1.2, float(incoming.get("temperature", base["temperature"])))),
        "timeout_sec": max(5, min(90, int(incoming.get("timeout_sec", base["timeout_sec"])))),
        "enabled": bool(incoming.get("enabled", base["enabled"])),
        "api_key": str(base.get("api_key") or "").strip(),
    }
    if incoming.get("clear_api_key"):
        out["api_key"] = ""
    elif "api_key" in incoming:
        cand = str(incoming.get("api_key") or "").strip()
        if cand and "****" not in cand:
            out["api_key"] = cand
    return out


def resolve_runtime_ai_config(tenant_id: str, db_path: Path = DEFAULT_DB_PATH, override: dict[str, Any] | None = None) -> dict[str, Any]:
    try:
        stored = get_kv("ai_settings", db_path, tenant_id)
    except Exception as exc:  # 数据库不可达：退回默认配置 + 环境变量密钥，绝不让调用方 500
        logger.warning("读取租户 %s 的 AI 配置失败，改用默认配置：%s: %s", tenant_id, type(exc).__name__, str(exc)[:200])
        stored = {}
    if not isinstance(stored, dict):
        stored = {}
    cfg = {**DEFAULT_AI_SETTINGS, **stored}
    if override:
        cfg = merge_ai_settings_update(cfg, override)
    if not str(cfg.get("api_key") or "").strip():
        env_key = _read_env_var("TRADEFLOW_LLM_API_KEY")
        if env_key:
            cfg["api_key"] = env_key
            # The operator's env key may only ever be sent to the operator's endpoint: a tenant-stored or
            # overridden base_url is discarded here (never forward the shared key to a tenant URL).
            env_url = _read_env_var("TRADEFLOW_LLM_BASE_URL")
            env_model = _read_env_var("TRADEFLOW_LLM_MODEL")
            cfg["base_url"] = (env_url or DEFAULT_AI_SETTINGS["base_url"]).rstrip("/")
            if env_model:
                cfg["model"] = env_model
            cfg["_trusted_endpoint"] = True
    return cfg


def _extract_json_block(text: str) -> dict[str, Any] | None:
    s = str(text or "").strip()
    if not s:
        return None
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", s, re.I)
    if fenced:
        s = fenced.group(1).strip()
    try:
        parsed = json.loads(s)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        pass
    first = s.find("{")
    last = s.rfind("}")
    if first >= 0 and last > first:
        try:
            parsed = json.loads(s[first : last + 1])
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            return None
    return None


def call_openai_chat(
    cfg: dict[str, Any],
    messages: list[dict[str, str]],
    json_mode: bool = False,
    max_tokens: int = 900,
) -> dict[str, Any]:
    """调用 OpenAI 兼容 Chat Completions 接口，返回统一结构并显式记录降级原因。"""
    if not cfg.get("enabled", True):
        return {"ok": False, "engine_mode": "rule_fallback", "reason": "ai_disabled", "detail": "AI 辅助功能已关闭，使用内置模板处理"}
    api_key = str(cfg.get("api_key") or "").strip()
    base_url = str(cfg.get("base_url") or "").strip().rstrip("/")
    model = str(cfg.get("model") or "").strip()
    if not api_key or not base_url or not model:
        return {"ok": False, "engine_mode": "rule_fallback", "reason": "no_api_key", "detail": "未配置 API Key，使用内置模板处理"}
    if not cfg.get("_trusted_endpoint"):
        # Tenant-supplied endpoint: block SSRF to loopback / private / cloud-metadata addresses.
        url_err = check_public_https_url(base_url)
        if url_err:
            return {"ok": False, "engine_mode": "rule_fallback", "reason": "blocked_endpoint", "detail": f"接口地址不可用：{url_err}"}

    endpoint = base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": float(cfg.get("temperature", 0.25)),
        "max_tokens": max_tokens,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}

    t0 = time.perf_counter()
    try:
        with httpx.Client(timeout=float(cfg.get("timeout_sec", 28)), follow_redirects=False) as client:
            resp = client.post(
                endpoint,
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json=body,
            )
        latency_ms = int((time.perf_counter() - t0) * 1000)
        if resp.status_code >= 400 and json_mode:
            # 某些兼容反代不支持 response_format=json_object，降级去掉该字段重试一次
            body.pop("response_format", None)
            with httpx.Client(timeout=float(cfg.get("timeout_sec", 28)), follow_redirects=False) as client:
                resp = client.post(
                    endpoint,
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json=body,
                )
            latency_ms = int((time.perf_counter() - t0) * 1000)
        if resp.status_code >= 400:
            # Never echo upstream bodies (SSRF read-back / secret leakage); status code only.
            return {
                "ok": False,
                "engine_mode": "rule_fallback",
                "reason": f"http_{resp.status_code}",
                "detail": f"模型服务返回状态码 {resp.status_code}，已改用内置模板处理",
                "latency_ms": latency_ms,
            }
        data = resp.json()
        choices = data.get("choices") or []
        content = str(((choices[0] or {}).get("message") or {}).get("content") or "").strip() if choices else ""
        if not content:
            return {"ok": False, "engine_mode": "rule_fallback", "reason": "empty_completion", "detail": "模型未返回内容，已改用内置模板处理", "latency_ms": latency_ms}
        return {
            "ok": True,
            "engine_mode": "llm",
            "model": str(data.get("model") or model),
            "content": content,
            "usage": data.get("usage") or {},
            "latency_ms": latency_ms,
        }
    except Exception:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        return {
            "ok": False,
            "engine_mode": "rule_fallback",
            "reason": "network_error",
            "detail": "连接模型服务失败，请检查接口地址与网络后重试",
            "latency_ms": latency_ms,
        }


def test_ai_connection(tenant_id: str, override: dict[str, Any] | None = None, db_path: Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    if override and str(override.get("base_url") or "").strip():
        ov_url = str(override["base_url"]).strip().rstrip("/")
        stored = get_kv("ai_settings", db_path, tenant_id)
        stored_key = str((stored if isinstance(stored, dict) else {}).get("api_key") or "").strip()
        ov_key = str(override.get("api_key") or "").strip()
        has_own_key = bool((ov_key and "****" not in ov_key) or stored_key)
        env_url = (_read_env_var("TRADEFLOW_LLM_BASE_URL") or DEFAULT_AI_SETTINGS["base_url"]).rstrip("/")
        if ov_url != env_url:
            url_err = check_public_https_url(ov_url)
            if url_err:
                return {"ok": False, "engine_mode": "rule_fallback", "model": str(override.get("model") or ""), "detail": f"接口地址不可用：{url_err}"}
            if not has_own_key:
                return {"ok": False, "engine_mode": "rule_fallback", "model": str(override.get("model") or ""), "detail": "使用自定义接口地址时，请填写对应的自有 API Key"}
    cfg = resolve_runtime_ai_config(tenant_id, db_path, override)
    if not str(cfg.get("api_key") or "").strip():
        return {"ok": False, "engine_mode": "rule_fallback", "detail": "请先填写 API Key 再测试连通性", "model": cfg.get("model", "")}
    res = call_openai_chat(
        cfg,
        [
            {"role": "system", "content": "You are a connectivity probe. Reply with exactly: OK"},
            {"role": "user", "content": "ping"},
        ],
        json_mode=False,
        max_tokens=16,
    )
    if res["ok"]:
        return {
            "ok": True,
            "engine_mode": "llm",
            "model": res["model"],
            "latency_ms": res["latency_ms"],
            "reply": res["content"][:60],
            "detail": f"连接成功 · {res['model']} ({res['latency_ms']} ms)",
        }
    return {
        "ok": False,
        "engine_mode": "rule_fallback",
        "model": cfg.get("model", ""),
        "latency_ms": res.get("latency_ms", 0),
        "detail": res.get("detail") or "连接失败",
    }


def _engine_badge(res: dict[str, Any], cfg: dict[str, Any]) -> tuple[str, str, str]:
    if res.get("ok"):
        mdl = res.get("model") or cfg.get("model") or "AI"
        return "llm", str(mdl), ""
    return "rule_fallback", "基础模式", res.get("detail", "")


def build_inquiry_completeness_check(
    raw_text: str,
    parsed: dict[str, Any] | None = None,
    media_items: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """AI 询盘缺项体检：帮助 0 经验业务员发现漏问参数、一键生成英文追问话术，并给采购附带避坑清单。"""
    p = parsed or {}
    reqs = str(p.get("inquiry_requirements") or "")
    sku_text = " ".join(
        f"{s.get('model', '')} {s.get('demand', '')} {s.get('name_en', '')} {s.get('spec', '')}"
        for s in (p.get("skus") or []) if isinstance(s, dict)
    )
    corpus = f"{raw_text}\n{reqs}\n{sku_text}".strip()
    media = [m for m in (media_items or []) if isinstance(m, dict)]
    has_visual = any(m.get("kind") in ("image", "video") for m in media)

    checks = [
        (
            "material_spec",
            "材质与关键规格参数",
            "Material & Technical Specs",
            bool(re.search(r"(304|316|ss\d+|dn\d+|pn\d+|\d+\s*(mm|cm|ml|l|w|wh|v|hz|mah|kg)|材质|规格|尺寸|功率|容量|工艺|不锈钢|铝合金|硅胶|喷砂|烤漆|法兰|螺纹)", corpus, re.I)) or has_visual,
            "Could you confirm the exact material grade, key dimensions, or surface finish requirements (or share reference drawings/photos)?",
        ),
        (
            "quantity",
            "采购数量与起订量",
            "Order Quantity",
            bool(p.get("skus")) or bool(re.search(r"\b\d+\s*(pcs|pc|sets|set|units|unit|ctns|boxes)\b|\d+\s*(只|台|套|件|个|箱)", corpus, re.I)),
            "What is your estimated order quantity per SKU (and trial vs. repeat volume)?",
        ),
        (
            "packaging_logo",
            "包装方式与 Logo 定制",
            "Packaging & Logo",
            bool(re.search(r"(gift\s*box|color\s*box|carton|pallet|pack|logo|oem|odm|laser|engrav|print|label|彩盒|包装|木箱|托盘|刻字|印字|贴牌|中性|外箱|定制)", corpus, re.I)),
            "Do you need custom logo imprinting or color gift-box packaging, or is standard neutral export carton packing acceptable?",
        ),
        (
            "certification",
            "目的国认证与合规要求",
            "Target Market Certifications",
            bool(re.search(r"(ce|rohs|fda|lfgb|ul\d*|un38\.?3|msds|iso|en\s*10204|ped|reach|fcc|sgs|认证|证书|危包|材质单|检验证)", corpus, re.I)),
            "Are any specific destination certifications or test reports required for customs clearance (e.g., CE, LFGB, UL, UN38.3, or EN 10204 3.1)?",
        ),
        (
            "trade_terms",
            "贸易条款与目的港",
            "Incoterm & Destination Port",
            bool(str(p.get("destination_port") or "").strip()) and bool(re.search(r"\b(fob|cif|cnf|cfr|exw|ddp|dap)\b|港", f"{corpus} {p.get('incoterm', '')} {p.get('destination_port', '')}", re.I)),
            "Which Incoterm and destination port/address would you prefer for our quotation (e.g., FOB Ningbo or CIF your nearest port)?",
        ),
        (
            "lead_time",
            "期望交期或目标船期",
            "Target Lead Time / ETD",
            bool(re.search(r"(lead\s*time|delivery|etd|ship\s*by|before\s+\w+|\d+\s*(days|weeks)|urgent|asap|交期|船期|发货|出货|天内|周内)", corpus, re.I)),
            "What is your target delivery schedule or latest acceptable ETD?",
        ),
    ]

    passed_items: list[dict[str, str]] = []
    missing_items: list[dict[str, str]] = []
    for key, zh, en, ok, q_en in checks:
        item = {"key": key, "label_zh": zh, "label_en": en, "question_en": q_en}
        if ok:
            passed_items.append(item)
        else:
            missing_items.append(item)

    score = round((len(passed_items) / len(checks)) * 100)
    buyer = str(p.get("customer_name") or "Valued Partner").strip()
    if missing_items:
        q_lines = "\n".join(f"{idx}. {m['question_en']}" for idx, m in enumerate(missing_items, start=1))
        followup_en = (
            f"Dear {buyer},\n\n"
            f"Thank you for your inquiry. To make sure our factory costing and formal quotation are 100% accurate, "
            f"could you please help clarify the following quick details?\n\n{q_lines}\n\n"
            f"Once confirmed, we will send you our complete quotation with packing specs and lead time promptly.\n\nBest regards,"
        )
    else:
        followup_en = (
            f"Dear {buyer},\n\n"
            f"Thank you for the detailed inquiry specifications. Our sourcing team is already verifying factory pricing, "
            f"carton dimensions, and lead time, and we will revert with our formal quotation shortly.\n\nBest regards,"
        )

    proc_tips = [
        "向工厂确认报价是否含 13% 增值税专票（便于出口退税测算）及港口拖车费。",
        "核实实测外箱尺寸（长×宽×高 cm）、单箱毛重与装箱数，防止 3D 排柜超重或装不下。",
        "至少比价 2 家合规工厂并留存样品实拍图/视频，提交采购经理审定后再推给业务。",
    ]
    if any(m["key"] == "certification" for m in missing_items):
        proc_tips.append("客户尚未明示认证，找厂时顺带询问工厂是否已有 CE / LFGB / UN38.3 现成检测报告。")

    level = "ready" if score >= 80 else ("warn" if score >= 50 else "incomplete")
    return {
        "completeness_score": score,
        "level": level,
        "passed_count": len(passed_items),
        "total_checks": len(checks),
        "passed_items": passed_items,
        "missing_items": missing_items,
        "followup_draft_en": followup_en,
        "procurement_checklist_zh": proc_tips,
    }


def ai_parse_inquiry(raw_text: str, tenant_id: str = "ten-default", db_path: Path = DEFAULT_DB_PATH) -> dict[str, Any]:
    """优先调用 OpenAI 兼容大模型结构化解析外贸询盘，未配置或异常时降级至规则解析并显式标注。"""
    baseline = parse_inquiry_text(raw_text)
    cfg = resolve_runtime_ai_config(tenant_id, db_path)

    sys_prompt = (
        "You are a senior B2B export operations specialist. Extract structured RFQ fields from an inquiry email, WhatsApp chat, or OCR text "
        "into strict JSON with keys: customer_name (string), buyer_country (string), destination_port (string), incoterm (string, e.g. 'FOB Ningbo' or 'CIF Rotterdam'), "
        "currency ('USD' or 'EUR'), inquiry_requirements (concise Chinese summary of product specs, material, craftsmanship, packaging, certifications & lead-time requirements for procurement — DO NOT include buyer email, phone, or company name), "
        "client_target_note (string: buyer's target price or budget if mentioned, else empty string), "
        "ai_summary (concise Chinese 1-sentence summary of buyer intent and risk hints), "
        "reply_preview_en (concise 2-sentence polite English acknowledgement confirming receipt without leaking factory cost), "
        "skus (array of objects with keys: model, demand, name_en, spec, qty (int), unit (e.g. '件'/'套'), unit_en (e.g. 'PCS'/'SETS'), "
        "unit_price_cny (number: ONLY fill if CNY factory cost is explicitly given, otherwise use 0 so procurement quotes it), hs_code (6-digit like '8481.80'), "
        "carton_l_cm (number), carton_w_cm (number), carton_h_cm (number), carton_kg (number), pcs_per_carton (int)). "
        "Return ONLY valid JSON."
    )
    llm = call_openai_chat(cfg, [{"role": "system", "content": sys_prompt}, {"role": "user", "content": raw_text[:3000]}], json_mode=True, max_tokens=1100)
    mode, label, fallback_note = _engine_badge(llm, cfg)

    if llm["ok"]:
        parsed = _extract_json_block(llm["content"])
        if parsed and isinstance(parsed.get("skus"), list) and parsed["skus"]:
            clean_skus = []
            for idx, item in enumerate(parsed["skus"][:12], start=1):
                if not isinstance(item, dict):
                    continue
                qty = max(1, int(float(item.get("qty") or 100)))
                pcs = max(1, int(float(item.get("pcs_per_carton") or 10)))
                clean_skus.append({
                    "model": str(item.get("model") or f"SKU-{idx}")[:40],
                    "demand": str(item.get("demand") or item.get("name_en") or f"Export Item {idx}")[:80],
                    "name_en": str(item.get("name_en") or item.get("demand") or f"Export Item {idx}")[:80],
                    "spec": str(item.get("spec") or "Standard export grade")[:80],
                    "qty": qty,
                    "unit": str(item.get("unit") or "件")[:12],
                    "unit_en": str(item.get("unit_en") or "PCS")[:12],
                    "unit_price_cny": max(0.0, float(item.get("unit_price_cny") or 0.0)),
                    "hs_code": str(item.get("hs_code") or "8481.80")[:16],
                    "carton_l_cm": max(10.0, float(item.get("carton_l_cm") or 52.0)),
                    "carton_w_cm": max(10.0, float(item.get("carton_w_cm") or 38.0)),
                    "carton_h_cm": max(10.0, float(item.get("carton_h_cm") or 34.0)),
                    "carton_kg": max(1.0, float(item.get("carton_kg") or 18.0)),
                    "pcs_per_carton": pcs,
                })
            if clean_skus:
                cur = "EUR" if str(parsed.get("currency") or "").upper() == "EUR" else "USD"
                out_llm = {
                    **baseline,
                    "customer_name": str(parsed.get("customer_name") or baseline["customer_name"]),
                    "buyer_country": str(parsed.get("buyer_country") or baseline["buyer_country"]),
                    "destination_port": str(parsed.get("destination_port") or baseline["destination_port"]),
                    "incoterm": str(parsed.get("incoterm") or baseline["incoterm"]),
                    "currency": cur,
                    "inquiry_requirements": str(parsed.get("inquiry_requirements") or "").strip(),
                    "client_target_note": str(parsed.get("client_target_note") or "").strip(),
                    "skus": clean_skus,
                    "parsed_sku_count": len(clean_skus),
                    "matched_sku_count": len(clean_skus),
                    "confidence": "high",
                    "ai_summary": str(parsed.get("ai_summary") or ""),
                    "reply_preview_en": str(parsed.get("reply_preview_en") or ""),
                    "engine_mode": mode,
                    "engine_label": label,
                    "fallback_reason": "",
                }
                out_llm["inquiry_check"] = build_inquiry_completeness_check(raw_text, out_llm)
                return out_llm
        mode, label, fallback_note = "rule_fallback", "基础模式", "模型返回格式异常，已改用内置模板处理"

    sku_preview = ", ".join(f"{s['model']} ({s['qty']} pcs)" for s in baseline["skus"][:3])
    port_txt = baseline["destination_port"] or "your destination port"
    reply_preview = (
        f"Dear {baseline['customer_name']},\n"
        f"Thank you for your inquiry regarding {sku_preview} ({baseline['incoterm']} / {port_txt}). "
        f"We are finalizing our official {baseline['currency']} quotation with packing details and HS classification, and will send the formal QT shortly."
    )
    sku_cnt = int(baseline.get("parsed_sku_count") or len(baseline.get("skus") or []))
    dest_summary = (
        f"目的港 {baseline['destination_port']}" + (f"（{baseline['buyer_country']}）" if baseline["buyer_country"] else "")
        if baseline["destination_port"]
        else "目的港待补充"
    )
    ai_summary = (
        f"识别到 {sku_cnt} 个型号，{dest_summary}，"
        f"建议按 {baseline['incoterm']} / {baseline['currency']} 核价并复核对应认证要求。"
    )
    out_fb = {
        **baseline,
        "parsed_sku_count": sku_cnt,
        "matched_sku_count": sku_cnt,
        "ai_summary": ai_summary,
        "reply_preview_en": reply_preview,
        "engine_mode": mode,
        "engine_label": label,
        "fallback_reason": fallback_note,
    }
    out_fb["inquiry_check"] = build_inquiry_completeness_check(raw_text, out_fb)
    return out_fb


def _calc_order_quote_totals(order: dict[str, Any]) -> dict[str, Any]:
    wf = order.get("workflow") or {}
    f = order.get("fulfillment") or {}
    bom = [b for b in (order.get("stage2_doc") or {}).get("extracted_bom", []) if not b.get("not_procured")]
    goods_cny = sum(float(b.get("qty", 0)) * float(b.get("unit_price_cny", 0)) for b in bom)
    fx = max(1.0, float(wf.get("fx_rate") or 7.2))
    margin = float(wf.get("margin_pct") or 22.0)
    port_cny = float(wf.get("port_fee_cny") or 3200.0)
    rebate_pct = float(f.get("tax_rebate_pct", 13.0))
    rebate_cny = goods_cny * (rebate_pct / 100.0) / 1.13
    if f.get("service_type") != "freight" and goods_cny > 0:
        # Always compute live quote total from BOM + workflow params (matches Dashboard & QT/PI).
        total_quote = round(((goods_cny + port_cny) / max(0.2, 1.0 - margin / 100.0)) / fx, 2)
    else:
        total_quote = float(order.get("order_value_usd") or 0)
    deposit_pct = float(f.get("deposit_pct", 30))
    deposit_amt = round(total_quote * deposit_pct / 100.0, 2)
    balance_amt = round(total_quote - deposit_amt, 2)
    currency = str(f.get("currency") or "USD")
    return {
        "currency": currency,
        "total_quote": round(total_quote, 2),
        "deposit_pct": int(deposit_pct),
        "deposit_amt": deposit_amt,
        "balance_amt": balance_amt,
        "margin_pct": round(margin, 1),
        "goods_cny": round(goods_cny, 2),
        "rebate_cny": round(rebate_cny, 2),
        "fx_rate": fx,
        "bom": bom,
    }


def ai_draft_sales_reply(
    order: dict[str, Any],
    intent: str = "hold_price",
    custom_note: str = "",
    lang_out: str = "en",
    tenant_id: str = "ten-default",
    db_path: Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """AI 英文跟单回复助手：结合订单实数与底线生成商务回复，并强制经过红线防泄露校验。"""
    s1 = order.get("stage1_sourcing") or {}
    s3 = order.get("stage3_qc") or {}
    f = order.get("fulfillment") or {}
    totals = _calc_order_quote_totals(order)
    customer = str(s3.get("customer_name") or "Valued Partner")
    bottom_lines = str(s3.get("bottom_lines") or "Maintain target margin, T/T 30% deposit + 70% before shipment, strict export compliance.")
    recent_msgs = (s3.get("messages") or [])[-5:]
    sku_lines = ", ".join(f"{b['model']} x {b['qty']}" for b in totals["bom"][:4])
    incoterm = str(f.get("incoterm") or s1.get("incoterm") or "FOB Ningbo")
    port = str(s1.get("destination_port") or "destination port")
    etd = str(f.get("etd") or "scheduled ETD")
    vessel = str(f.get("vessel_voyage") or "assigned vessel")

    intent_desc = {
        "hold_price": "Politely defend our official quotation and bottom line without conceding margin or lowering compliance standards.",
        "chase_deposit": f"Politely follow up on the {totals['deposit_pct']}% deposit ({totals['currency']} {totals['deposit_amt']:,.2f}) so factory raw-material booking can start immediately.",
        "chase_balance": f"Inform buyer that production & QC inspection are ready and politely request the remaining {100 - totals['deposit_pct']}% balance ({totals['currency']} {totals['balance_amt']:,.2f}) before B/L release.",
        "shipment_update": f"Provide a clear, reassuring production & shipment update ({vessel}, ETD {etd}, port {port}) with compliant packing & documents ready.",
        "custom": f"Draft a professional export sales reply addressing the user instruction: {custom_note or 'follow up politely'}",
    }.get(intent, "Draft a concise, professional export sales reply.")

    cfg = resolve_runtime_ai_config(tenant_id, db_path)
    sys_prompt = (
        "You are an experienced B2B export sales manager writing WhatsApp/email replies to overseas buyers. "
        "STRICT SECURITY RULES: NEVER mention factory names, supplier names, CNY factory costs, internal profit margins, or undeclared/general-cargo shortcuts. "
        "Return strict JSON with keys: reply_en (concise, natural, polite business message in target language), reply_zh (accurate Chinese translation/summary for internal review), key_points (array of 2-3 short Chinese bullet strings explaining strategy)."
    )
    user_ctx = {
        "customer_name": customer,
        "order_id": order.get("case_id"),
        "incoterm": incoterm,
        "destination_port": port,
        "currency": totals["currency"],
        "total_amount": totals["total_quote"],
        "deposit_amount": totals["deposit_amt"],
        "balance_amount": totals["balance_amt"],
        "skus": sku_lines,
        "shipment_status": f.get("shipment_status", "Pending"),
        "etd": etd,
        "redlines_to_obey": bottom_lines,
        "recent_chat": recent_msgs,
        "target_language": lang_out,
        "goal": intent_desc,
        "extra_instruction": custom_note,
    }
    llm = call_openai_chat(
        cfg,
        [{"role": "system", "content": sys_prompt}, {"role": "user", "content": json.dumps(user_ctx, ensure_ascii=False)}],
        json_mode=True,
        max_tokens=700,
    )
    mode, label, fallback_note = _engine_badge(llm, cfg)

    reply_en, reply_zh, key_points = "", "", []
    if llm["ok"]:
        parsed = _extract_json_block(llm["content"])
        if parsed and parsed.get("reply_en"):
            reply_en = str(parsed["reply_en"]).strip()
            reply_zh = str(parsed.get("reply_zh") or "").strip()
            key_points = [str(x) for x in (parsed.get("key_points") or [])[:4]]
        else:
            mode, label, fallback_note = "rule_fallback", "基础模式", "模型返回格式异常，已采用订单实数模板"

    if not reply_en:
        if intent == "chase_deposit":
            reply_en = (
                f"Hi {customer},\n"
                f"Hope you are doing well. Following up on our confirmed {incoterm} order ({sku_lines}, total {totals['currency']} {totals['total_quote']:,.2f}): "
                f"once we receive the {totals['deposit_pct']}% deposit bank slip ({totals['currency']} {totals['deposit_amt']:,.2f}), "
                f"we will immediately lock production capacity and share the exact schedule for {port}."
            )
            reply_zh = f"跟进 {incoterm} 订单（总额 {totals['currency']} {totals['total_quote']:,.2f}），提醒客户安排 {totals['deposit_pct']}% 定金（{totals['currency']} {totals['deposit_amt']:,.2f}），到账后立即安排排产。"
            key_points = ["明确列出合同总额与定金金额", "说明定金到账后立即安排排产", "保护供应商与内部成本信息"]
        elif intent == "chase_balance":
            reply_en = (
                f"Hi {customer},\n"
                f"Good news — your order ({sku_lines}) has passed final QC inspection and export packing is ready for {port}. "
                f"Kindly arrange the remaining {100 - totals['deposit_pct']}% balance ({totals['currency']} {totals['balance_amt']:,.2f}) as per our PI so we can proceed with container loading and release the shipping documents promptly."
            )
            reply_zh = f"告知客户货物已完成质检包装，请按 PI 支付 {100 - totals['deposit_pct']}% 尾款（{totals['currency']} {totals['balance_amt']:,.2f}），以便安排装柜与放单。"
            key_points = ["先同步验货完成进展再提醒尾款", "按合同约定款清后安排放单", "金额与 PI 保持一致"]
        elif intent == "shipment_update":
            reply_en = (
                f"Hi {customer},\n"
                f"Quick update on your shipment to {port}: production and export documentation are progressing smoothly on schedule ({vessel}, target ETD {etd}). "
                f"We will send the full Commercial Invoice, Packing List, and B/L copy right after loading."
            )
            reply_zh = f"同步排产与船期进展（{vessel}，预计 ETD {etd}，目的港 {port}），装柜后发送 CI/PL 与提单副本。"
            key_points = ["同步船名航次与预计开船日", "说明装柜后提供全套清关单证"]
        else:
            extra_en = f" Regarding your note ({custom_note}), we will handle it strictly under our agreed terms." if custom_note else ""
            reply_en = (
                f"Hi {customer},\n"
                f"Thank you for your feedback on {sku_lines}. Our {incoterm} offer of {totals['currency']} {totals['total_quote']:,.2f} already reflects our best factory-direct tier with full export compliance and strict QC inspection, so we cannot reduce the unit price further.{extra_en} "
                f"If you would like to optimize landed cost, we can review container utilization or consolidate quantities on the next batch."
            )
            reply_zh = f"礼貌维持 {incoterm} 正式报价（{totals['currency']} {totals['total_quote']:,.2f}）与品质标准，暂不降价，建议通过整柜配载或后续返单优化综合成本。"
            key_points = ["维持核定单价与质量标准", "建议通过整柜配载或返单优化成本", "保护供应商与内部成本信息"]

    gate = audit_sales_draft(draft_text=reply_en, bottom_lines=bottom_lines, customer_name=customer)
    return {
        "reply_en": reply_en,
        "reply_zh": reply_zh,
        "key_points": key_points,
        "intent": intent,
        "redline_passed": bool(gate.get("passed", True)),
        "redline_risks": gate.get("risks") or [],
        "engine_mode": mode,
        "engine_label": label,
        "fallback_reason": fallback_note,
    }


def ai_audit_order_risks(
    order: dict[str, Any],
    company_settings: dict[str, Any],
    role: str = "ceo",
    tenant_id: str = "ten-default",
    db_path: Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """AI 订单风控与单证审单官：整合毛利、单证 7 项核验、排柜利用率、回款与合规，输出可执行体检报告。"""
    isolated = is_proc_role(role)
    s1 = order.get("stage1_sourcing") or {}
    f = order.get("fulfillment") or {}
    pack = order.get("stage4_pack") or {}
    totals = _calc_order_quote_totals(order)
    doc_check = verify_trade_documents(order, company_settings)

    findings: list[dict[str, str]] = []
    if not isolated:
        if totals["margin_pct"] < 15.0:
            findings.append({
                "category": "毛利提醒",
                "severity": "high",
                "title": f"毛利率偏低（{totals['margin_pct']}%）",
                "action": "低于常规 15% 参考线，汇率波动或港杂增加可能影响净利，建议复核报价或确认贸易条款。",
            })
        elif totals["margin_pct"] >= 20.0:
            findings.append({
                "category": "毛利结构",
                "severity": "ok",
                "title": f"毛利健康（{totals['margin_pct']}%）",
                "action": f"叠加出口退税预估 +¥{totals['rebate_cny']:,.0f}，利润空间充足。",
            })
        dep_paid = f.get("deposit_status") == "paid"
        bal_paid = f.get("balance_status") == "paid"
        if not dep_paid:
            findings.append({
                "category": "定金跟进",
                "severity": "warn",
                "title": f"定金尚未核销（{totals['deposit_pct']}%）",
                "action": f"建议先确认 {totals['currency']} {totals['deposit_amt']:,.2f} 定金水单到账，再安排支付工厂备料款。",
            })
        elif not bal_paid and f.get("production_stage") in ("qc", "packed"):
            findings.append({
                "category": "尾款跟进",
                "severity": "high",
                "title": "货已齐备但 70% 尾款未收",
                "action": f"请先向客户发送 PI 与验货照片，收齐尾款 {totals['currency']} {totals['balance_amt']:,.2f} 后再办理提单放行。",
            })
        if f.get("service_type") != "freight" and f.get("supplier_prepay_status") == "disbursed" and f.get("supplier_balance_status") != "disbursed" and f.get("production_stage") == "packed":
            findings.append({
                "category": "工厂结算",
                "severity": "warn",
                "title": "工厂 70% 货款尚未结清",
                "action": f"货物已完箱入仓，请按约安排工厂尾款 ¥{float(f.get('supplier_balance_cny') or round(totals['goods_cny'] * 0.70, 2)):,.2f} 以顺利提货装柜。",
            })

    if f.get("supplier_prepay_status") == "awaiting_ceo_approval":
        findings.append({
            "category": "工厂预付",
            "severity": "warn",
            "title": "工厂 30% 备料款待审批",
            "action": "请管理员尽快审批放款，避免影响车间排产与 ETD 船期。",
        })

    vol_pct = float(pack.get("volume_utilization_pct") or 0)
    unfitted = max(0, int(pack.get("total_cartons_requested") or 0) - int(pack.get("total_cartons_placed") or 0))
    ctype = str(pack.get("container_type") or "40GP")
    container_advice = f"{ctype} 装载率 {vol_pct}%。"
    if unfitted > 0:
        findings.append({
            "category": "排柜告警",
            "severity": "high",
            "title": f"{ctype} 装不下，余 {unfitted} 箱溢出",
            "action": "建议立即在排柜页升级至 40HQ/45HQ 或拆单走拼箱，避免装柜日爆舱。",
        })
        container_advice = f"当前 {ctype} 溢出 {unfitted} 箱，建议升档柜型。"
    elif ctype in ("40GP", "40HQ") and 0 < vol_pct < 48:
        sim20_unfitted: int | None = None
        sim20_vol: float = 0.0
        sim20_ok = False
        bom_rows = [b for b in (order.get("stage2_doc") or {}).get("extracted_bom", []) if not b.get("not_procured") and int(b.get("cartons") or 0) > 0]
        if bom_rows:
            try:
                from backend.schema import ExtractedBomItem
                from backend.stages.stage3_4 import run_stage4_container_pack

                sim20 = run_stage4_container_pack(
                    [ExtractedBomItem(**b) for b in bom_rows],
                    {"container_type": "20GP", "pack_mode": "grouped", "door_reserve_cm": 15.0, "max_segment_weight_kg": 4500.0},
                )
                sim20_unfitted = sim20.unfitted_count
                sim20_vol = float(sim20.volume_utilization_pct)
                sim20_ok = sim20.unfitted_count == 0 and sim20.gate_passed
            except Exception:
                sim20_unfitted = None
        if sim20_ok:
            findings.append({
                "category": "海运降本",
                "severity": "warn",
                "title": f"{ctype} 装载率 {vol_pct}% · 可改配 20GP ({sim20_vol:.1f}%)",
                "action": "3D 实算 20GP 可全装且无超重，改柜可节省海运费。",
            })
            container_advice = f"20GP 可全装 ({sim20_vol:.1f}%)，建议改柜省运费。"
        elif sim20_unfitted is not None:
            findings.append({
                "category": "排柜评估",
                "severity": "info",
                "title": f"{ctype} 装载率 {vol_pct}% · 20GP 超 {sim20_unfitted} 箱",
                "action": f"20GP 装不下，维持 {ctype}；可建议客户补货凑满以摊薄运费。",
            })
            container_advice = f"{ctype} ({vol_pct}%) · 20GP 超 {sim20_unfitted} 箱，维持 {ctype}。"
        else:
            findings.append({
                "category": "海运降本",
                "severity": "warn",
                "title": f"{ctype} 装载率 {vol_pct}%，空舱偏高",
                "action": "可评估客户补货凑满整柜以摊薄单件海运费。",
            })
            container_advice = f"{ctype} 占 {vol_pct}%，可评估补货凑满。"
    else:
        findings.append({
            "category": "排柜评估",
            "severity": "ok",
            "title": f"{ctype} 装载率 {vol_pct}% · 全部装下",
            "action": "重心与装柜校验正常，可按计划订舱。",
        })

    if not doc_check.get("passed"):
        failed_titles = [c["title"] for c in (doc_check.get("checks") or []) if not c.get("passed")]
        findings.append({
            "category": "单证审单",
            "severity": "warn",
            "title": f"单证交叉核验 {doc_check.get('score', 0)}/100（{len(failed_titles)} 项待补）",
            "action": f"请补全：{', '.join(failed_titles[:3])}，确保报关与结汇一致。",
        })

    country = str(s1.get("buyer_country") or "")
    if "EU" in country or "Germany" in country or "Spain" in country:
        findings.append({
            "category": "目的港合规",
            "severity": "info",
            "title": f"欧盟清关提醒（{s1.get('destination_port')}）",
            "action": "核查 CE / EN 10204 3.1 或 LFGB 食品接触声明，避免目的港滞箱。",
        })
    elif "United States" in country or "USA" in country:
        findings.append({
            "category": "目的港合规",
            "severity": "info",
            "title": f"北美清关提醒（{s1.get('destination_port')}）",
            "action": "提前 10 天锁定 ISF 10+2 申报与危包/UN38.3 证书（如含锂电）。",
        })

    high_cnt = sum(1 for x in findings if x["severity"] == "high")
    warn_cnt = sum(1 for x in findings if x["severity"] == "warn")
    risk_level = "high" if high_cnt > 0 else ("medium" if warn_cnt > 0 else "low")
    headline = (
        f"发现 {high_cnt} 项重点事项与 {warn_cnt} 项待确认项，建议先处理后再安排出运。"
        if high_cnt
        else (f"整体正常，有 {warn_cnt} 项待跟进事项（含配载优化或单证核对）。" if warn_cnt else "毛利、排柜与单证核查正常，可按计划推进。")
    )

    cfg = resolve_runtime_ai_config(tenant_id, db_path)
    llm_input = {
        "order_id": order.get("case_id"),
        "title": order.get("title"),
        "role": role,
        "destination": f"{s1.get('buyer_country')} / {s1.get('destination_port')}",
        "incoterm": f.get("incoterm") or s1.get("incoterm"),
        "doc_check_score": doc_check.get("score"),
        "container": {"type": ctype, "vol_pct": vol_pct, "unfitted": unfitted, "weight_kg": pack.get("total_weight_kg")},
        "production_stage": f.get("production_stage"),
        "shipment_status": f.get("shipment_status"),
        "baseline_findings": findings,
    }
    if not isolated:
        llm_input["commercial"] = {
            "currency": totals["currency"],
            "total_quote": totals["total_quote"],
            "margin_pct": totals["margin_pct"],
            "deposit_paid": f.get("deposit_status") == "paid",
            "balance_paid": f.get("balance_status") == "paid",
            "supplier_balance_paid": f.get("supplier_balance_status") == "disbursed",
            "tax_rebate_received": f.get("tax_rebate_status") == "received",
        }

    sys_prompt = (
        "You are a senior export trade risk auditor. Review the structured order telemetry and return strict JSON with keys: "
        "risk_level ('low'|'medium'|'high'), headline (1 concise Chinese sentence), container_advice (1 concise Chinese sentence), "
        "findings (array of 3-5 objects: {category, severity ('high'|'warn'|'ok'|'info'), title, action} in concise Chinese). "
        + ("STRICT: Role is procurement; NEVER mention client price, USD/EUR revenue, or profit margin." if isolated else "")
    )
    llm = call_openai_chat(
        cfg,
        [{"role": "system", "content": sys_prompt}, {"role": "user", "content": json.dumps(llm_input, ensure_ascii=False)}],
        json_mode=True,
        max_tokens=850,
    )
    mode, label, fallback_note = _engine_badge(llm, cfg)

    if llm["ok"]:
        parsed = _extract_json_block(llm["content"])
        if parsed and isinstance(parsed.get("findings"), list) and parsed["findings"]:
            risk_level = str(parsed.get("risk_level") or risk_level)
            headline = str(parsed.get("headline") or headline)
            container_advice = str(parsed.get("container_advice") or container_advice)
            findings = [
                {
                    "category": str(x.get("category") or "综合"),
                    "severity": str(x.get("severity") or "info"),
                    "title": str(x.get("title") or ""),
                    "action": str(x.get("action") or ""),
                }
                for x in parsed["findings"][:6]
                if isinstance(x, dict) and x.get("title")
            ] or findings
        else:
            mode, label, fallback_note = "rule_fallback", "基础模式", "模型返回格式异常，已采用内置核查结果"

    return {
        "order_id": order.get("case_id"),
        "risk_level": risk_level,
        "headline": headline,
        "container_advice": container_advice,
        "doc_score": doc_check.get("score", 0),
        "findings": findings,
        "profit_isolated": isolated,
        "engine_mode": mode,
        "engine_label": label,
        "fallback_reason": fallback_note,
    }


def ai_copilot_chat(
    question: str,
    user: dict[str, Any],
    active_case_id: str = "",
    history: list[dict[str, str]] | None = None,
    db_path: Path = DEFAULT_DB_PATH,
) -> dict[str, Any]:
    """全局角色 AI 助手：仅检索当前用户可见范围内的数据。"""
    role = user["role"]
    tid = user["tenant_id"]
    isolated = is_proc_role(role)
    raw_orders = list_orders(db_path, user=user)
    safe_orders = [apply_role_view(o, role) for o in raw_orders]

    role_scope_map = {
        "ceo": f"管理员视图（{len(safe_orders)} 笔单据 + 收付款水单）",
        "sales_manager": f"业务经理视图（业务部 {len(safe_orders)} 笔询盘与订单）",
        "sales": f"业务员视图（本人名下 {len(safe_orders)} 笔单据）",
        "procurement_manager": f"采购经理视图（{len(safe_orders)} 笔寻源与排产单据）",
        "procurement": f"采购跟单视图（{len(safe_orders)} 笔寻源与排柜单据）",
        "finance": f"财务单证视图（{len(safe_orders)} 笔单据 + 银行水单）",
    }
    role_scope_note = role_scope_map.get(role, f"当前可见 {len(safe_orders)} 笔单据")

    # 采购岗位查询客户价格/毛利时直接友好说明
    if isolated and re.search(r"毛利|利润|客户报价|售价|卖价|margin|profit|client\s*price|revenue", question, re.I):
        return {
            "answer": "当前采购岗位不显示客户外币报价与毛利数据。我可以帮你查看工厂成本、生产交期、排柜装载率或待认领询盘。",
            "suggested_actions": [{"label": "查看装柜测算", "nav": "planner"}],
            "role_scope_note": role_scope_note,
            "engine_mode": "rbac_guard",
            "engine_label": "权限说明",
            "fallback_reason": "",
        }

    order_briefs = []
    for o in safe_orders:
        f = o.get("fulfillment") or {}
        p = o.get("stage4_pack") or {}
        s1 = o.get("stage1_sourcing") or {}
        item: dict[str, Any] = {
            "case_id": o["case_id"],
            "title": o["title"],
            "record_stage": o.get("record_stage") or f.get("record_stage") or "inquiry",
            "lost_reason": f.get("lost_reason") or "",
            "owner_sales": (o.get("ownership") or {}).get("owner_sales_name", ""),
            "port": s1.get("destination_port"),
            "status": (o.get("workflow") or {}).get("order_status"),
            "production": f.get("production_stage"),
            "shipment": f.get("shipment_status"),
            "container": f"{p.get('container_type', '')} {p.get('volume_utilization_pct', 0)}% ({p.get('total_cartons_placed', 0)}/{p.get('total_cartons_requested', 0)} ctns)",
            "prepay_status": f.get("supplier_prepay_status"),
            "in_pool": bool((o.get("ownership") or {}).get("in_public_pool")),
        }
        if not isolated:
            t = _calc_order_quote_totals(o)
            dep_paid = f.get("deposit_status") == "paid"
            bal_paid = f.get("balance_status") == "paid"
            item.update({
                "customer": (o.get("stage3_qc") or {}).get("customer_name"),
                "currency": t["currency"],
                "total_quote": t["total_quote"],
                "margin_pct": t["margin_pct"],
                "deposit_paid": dep_paid,
                "balance_paid": bal_paid,
                "balance_due": 0 if bal_paid else t["balance_amt"],
                "supplier_balance_paid": f.get("supplier_balance_status") == "disbursed",
                "tax_rebate_received": f.get("tax_rebate_status") == "received",
            })
        order_briefs.append(item)

    wallets = [] if isolated else get_kv("wallets", db_path, tid)
    slips = [] if isolated else [s for s in get_kv("bank_slips", db_path, tid) if s.get("status") not in ("matched", "verified")]

    snapshot = {
        "user": {"name": user["name"], "role": role},
        "active_case_id": active_case_id,
        "orders": order_briefs,
        "wallets": [{"currency": w.get("currency"), "balance": w.get("balance")} for w in wallets],
        "pending_bank_slips": [{"slip_id": s.get("slip_id"), "payer": s.get("payer_name"), "currency": s.get("currency"), "amount": s.get("amount")} for s in slips[:6]],
    }

    cfg = resolve_runtime_ai_config(tenant_id=tid, db_path=db_path)
    sys_prompt = (
        "You are TradeFlow AI Copilot for an international trade workbench. Answer strictly using the provided JSON workspace snapshot in concise, practical Chinese (or English if user asks in English). "
        "Cite exact order IDs, amounts, ports, and container numbers from the snapshot. Do NOT fabricate orders or numbers. "
        + ("CRITICAL: This user is procurement. NEVER output or guess client selling prices, margins, or buyer contacts." if isolated else "")
    )
    msgs: list[dict[str, str]] = [
        {"role": "system", "content": sys_prompt},
        {"role": "system", "content": f"WORKSPACE_SNAPSHOT:\n{json.dumps(snapshot, ensure_ascii=False)}"},
    ]
    for h in (history or [])[-6:]:
        if h.get("role") in ("user", "assistant") and h.get("content"):
            msgs.append({"role": h["role"], "content": str(h["content"])[:600]})
    msgs.append({"role": "user", "content": question[:1200]})

    llm = call_openai_chat(cfg, msgs, json_mode=False, max_tokens=800)
    mode, label, fallback_note = _engine_badge(llm, cfg)

    suggested_actions: list[dict[str, str]] = []
    if safe_orders:
        target = next((o for o in safe_orders if o["case_id"] == active_case_id), safe_orders[0])
        suggested_actions.append({"label": f"打开 {target['case_id']}", "case_id": target["case_id"], "stage": "1"})

    if llm["ok"]:
        return {
            "answer": llm["content"],
            "suggested_actions": suggested_actions,
            "role_scope_note": role_scope_note,
            "engine_mode": mode,
            "engine_label": label,
            "fallback_reason": "",
        }

    # 显式标注的规则兜底精准问答（基于当前租户真实快照计算，零编造）
    def _fmt_currency_totals(rows: list[dict[str, Any]]) -> str:
        by_cur: dict[str, float] = {}
        for row in rows:
            cur = str(row.get("currency") or "USD").upper()
            by_cur[cur] = round(by_cur.get(cur, 0.0) + float(row.get("total_quote") or 0.0), 2)
        if not by_cur:
            return "USD 0.00"
        return " + ".join(f"{cur} {amt:,.2f}" for cur, amt in sorted(by_cur.items()))

    qlow = question.lower()
    if any(k in qlow for k in ("尾款", "催款", "未收", "收款", "水单", "balance", "payment", "slip")) and not isolated:
        unpaid_bal = [o for o in order_briefs if not o.get("balance_paid")]
        lines = [f"当前你名下/可见范围内共有 **{len(unpaid_bal)} 笔**订单尾款尚未结清："]
        for o in unpaid_bal:
            st = "定金已收，待收尾款" if o.get("deposit_paid") else "定金与尾款均未核销"
            lines.append(f"- `{o['case_id']}`（{o['customer']} · {o['port']}）：总额 {o['currency']} {o['total_quote']:,.2f}，待收尾款约 **{o['currency']} {o['balance_due']:,.2f}**（{st}）")
        if slips:
            lines.append(f"\n此外财务池还有 **{len(slips)} 笔**待认领银行水单（如 `{slips[0]['slip_id']}` · {slips[0]['currency']} {slips[0]['amount']:,.2f}），可前往收付款台一键核销。")
        suggested_actions = [{"label": "前往收付款核销", "nav": "finance"}] + [{"label": f"跟进 {o['case_id']}", "case_id": o["case_id"], "stage": "4"} for o in unpaid_bal[:2]]
        answer = "\n".join(lines)
    elif any(k in qlow for k in ("利润", "毛利", "总额", "业绩", "汇总", "统计", "概况", "订单", "询盘", "profit", "margin", "revenue", "total", "summary", "overview", "orders")):
        if isolated:
            ord_cnt = sum(1 for o in order_briefs if o.get("record_stage") == "order")
            inq_cnt = sum(1 for o in order_briefs if o.get("record_stage") == "inquiry")
            pool_cnt = sum(1 for o in order_briefs if o.get("in_pool"))
            lines = [f"当前采购视图可见 **{len(order_briefs)} 笔**单据（正式单 {ord_cnt} 笔 · 询盘 {inq_cnt} 笔 · 待认领 {pool_cnt} 笔）："]
            for o in order_briefs:
                lines.append(f"- `{o['case_id']}`（{o['title']}）：状态 {o['status']} · 生产 {o['production']} · 排柜 {o['container']}")
            answer = "\n".join(lines)
        else:
            formal = [o for o in order_briefs if o.get("record_stage") == "order"]
            inqs = [o for o in order_briefs if o.get("record_stage") == "inquiry"]
            avg_m = round(sum(o["margin_pct"] for o in order_briefs) / max(1, len(order_briefs)), 1) if order_briefs else 0.0
            lines = [
                f"在你的权限范围内，共有 **{len(order_briefs)} 笔**可见记录（正式单 {len(formal)} 笔 · 询盘 {len(inqs)} 笔），平均核定毛利率 **{avg_m}%**：",
                f"- **正式订单分币种合计**：{_fmt_currency_totals(formal) if formal else '暂无正式单'}",
                f"- **在跟询盘分币种合计**：{_fmt_currency_totals(inqs) if inqs else '暂无在跟询盘'}",
            ]
            for o in order_briefs:
                stage_lbl = "正式单" if o.get("record_stage") == "order" else ("已丢单" if o.get("record_stage") == "lost" else "询盘")
                lines.append(f"- `{o['case_id']}`（{stage_lbl} · {o['title']}）：{o['currency']} {o['total_quote']:,.2f} · 毛利 {o['margin_pct']}% · 状态 {o['status']}")
            answer = "\n".join(lines)
    elif any(k in qlow for k in ("排柜", "装柜", "柜型", "20gp", "40gp", "40hq", "container", "pack")):
        lines = ["当前可见订单的 3D 排柜装载情况如下："]
        for o in order_briefs:
            lines.append(f"- `{o['case_id']}`（{o['port']}）：**{o['container']}**")
        lines.append("\n如需单独试算混装或对比 20GP / 40GP / 40HQ，可直接打开「装柜测算」导入订单一键对比。")
        suggested_actions = [{"label": "打开装柜测算", "nav": "planner"}] + suggested_actions
        answer = "\n".join(lines)
    elif any(k in qlow for k in ("回复", "邮件", "催", "英文", "whatsapp", "draft", "email")) and not isolated:
        target_raw = next((o for o in raw_orders if o["case_id"] == active_case_id), raw_orders[0] if raw_orders else None)
        if target_raw:
            intent = "chase_balance" if "尾款" in qlow else ("chase_deposit" if "定金" in qlow else "hold_price")
            dr = ai_draft_sales_reply(target_raw, intent=intent, custom_note=question, tenant_id=tid, db_path=db_path)
            answer = f"已基于订单 `{target_raw['case_id']}` 生成合规英文草稿：\n\n{dr['reply_en']}\n\n中文对照：{dr['reply_zh']}"
            suggested_actions = [{"label": f"去 {target_raw['case_id']} 沟通页发送", "case_id": target_raw["case_id"], "stage": "3"}]
        else:
            answer = "当前没有可用于起草回复的可见订单。"
    elif any(k in qlow for k in ("预付", "审批", "公海", "认领", "风险", "待办", "prepay", "risk", "todo")):
        pending_pre = [o for o in order_briefs if o.get("prepay_status") == "awaiting_ceo_approval"]
        pool_ords = [o for o in order_briefs if o.get("in_pool")]
        lines = [f"当前工作台待优先关注事项（{role_scope_note}）："]
        if pending_pre:
            lines.append(f"- **工厂预付款待批**：{', '.join(o['case_id'] for o in pending_pre)}")
        if pool_ords:
            lines.append(f"- **待认领询盘**：{', '.join(o['case_id'] for o in pool_ords)}")
        if not isolated:
            unpaid = [o for o in order_briefs if not o.get("balance_paid")]
            if unpaid:
                lines.append(f"- **待跟进收款/尾款**：{', '.join(o['case_id'] for o in unpaid)}")
        if len(lines) == 1:
            lines.append("- 当前暂无紧急待办项，各订单按计划推进。")
        answer = "\n".join(lines)
    else:
        lines = [f"我已加载你的工作台数据（{role_scope_note}），你可以直接问我："]
        if not isolated:
            lines.append("- **查回款与水单**：如「哪些订单尾款待收？」")
            lines.append("- **算业绩与毛利**：如「汇总当前所有订单总额和毛利率」")
            lines.append("- **写英文跟单回复**：如「帮我写一封催收尾款的英文邮件」")
        lines.append("- **查排柜与待办提醒**：如「对比当前订单排柜装载率」或「今天有哪些待办事项？」")
        lines.append("\n提示：管理员在「设置 → AI 设置」填写 API Key 后，即可启用智能自由问答。")
        answer = "\n".join(lines)

    return {
        "answer": answer,
        "suggested_actions": suggested_actions,
        "role_scope_note": role_scope_note,
        "engine_mode": mode,
        "engine_label": label,
        "fallback_reason": fallback_note,
    }
