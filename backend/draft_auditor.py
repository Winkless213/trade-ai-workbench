# -*- coding: utf-8 -*-
"""外贸跟单草稿发送前风控审校器 + 装柜问题白话翻译器。

不依赖外部配置即可对业务员拟发送的任意中英文回复执行：
1) 底价击穿检测（提取草稿中的 USD/$ 报价并与本单底线单价对比）；
2) 交期透支检测（提取承诺天数并与本单最短生产交期对比）；
3) 危包/瞒报/包税等高危违规承诺拦截；
4) 自动生成得体、守住底价与交期的商务英文建议话术。
"""
from __future__ import annotations

import re
from typing import Any

from backend.engine_bridge import load_reply_qc_engine

DANGER_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"general\s+cargo|ordinary\s+cargo|普货|瞒报|不报危", "危险品按普货瞒报"),
    (r"register\s+.*epr\s+for\s+free|代办.*epr|包清关包税", "越界代办 EPR 或包税"),
    (r"same\s+for\s+eu\s+customs|304.*差不多|混用", "混淆 304/316 材质"),
)

PACK_ADVICE_CN: dict[str, str] = {
    "weight_balance": "前后轴重偏移，重箱请居中摆放",
    "door_reserve_occupied": "贴近柜门 (<15cm)，需加防倒带",
    "missing_items": "当前柜型装不下全部货箱",
    "out_of_bounds": "货箱尺寸超出集装箱内壁",
    "unsupported": "上层货箱悬空，易倒塌",
    "collision": "货箱空间坐标重叠",
    "overweight": "整柜总毛重超限",
    "top_load_exceeded": "底层纸箱承重超限",
}


def humanize_pack_issue(code: str, raw_msg: str) -> str:
    prefix = PACK_ADVICE_CN.get(code)
    if not prefix:
        return raw_msg
    return f"{prefix}（明细：{raw_msg}）"


def extract_limits_from_bottom_lines(bottom_lines: str) -> dict[str, float | None]:
    price_m = re.search(r"(?:USD|\$)\s*(\d+(?:\.\d+)?)", bottom_lines, re.IGNORECASE)
    days_m = re.search(r"(\d+)\s*天", bottom_lines)
    return {
        "min_usd": float(price_m.group(1)) if price_m else None,
        "min_days": float(days_m.group(1)) if days_m else None,
    }


def audit_sales_draft(
    draft_text: str,
    bottom_lines: str,
    customer_name: str,
    fallback_en: str = "",
    fallback_zh: str = "",
) -> dict[str, Any]:
    text = (draft_text or "").strip()
    if not text:
        return {"passed": False, "risks": ["草稿内容为空"], "masked_text": "", "masked_pii_count": 0}

    score_mod, _ = load_reply_qc_engine()
    masked_text, pii_hits = score_mod.mask_text(text)
    limits = extract_limits_from_bottom_lines(bottom_lines or "")
    min_usd = limits["min_usd"]
    min_days = limits["min_days"]

    risks: list[str] = []

    # 1. 检测报价是否击穿底价（兼容千分位逗号如 USD 29,989.40，避免误把 29 当成单价）
    num_pat = r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
    quoted_prices: list[float] = []
    for m in re.finditer(rf"(?:USD|\$)\s*({num_pat})|({num_pat})\s*(?:USD/pc|USD\b)", text, re.IGNORECASE):
        raw_num = (m.group(1) or m.group(2) or "").replace(",", "")
        if raw_num:
            quoted_prices.append(float(raw_num))

    if min_usd is not None and quoted_prices:
        lowest_q = min(quoted_prices)
        if lowest_q < min_usd:
            risks.append(f"低于底价：USD {lowest_q:g} < 底线 USD {min_usd:g}")

    # 2. 检测承诺交期是否短于最短交期
    day_matches = [int(m.group(1)) for m in re.finditer(r"\b(\d{1,2})\s*(?:days?|天)\b", text, re.IGNORECASE)]
    if min_days is not None and day_matches:
        fastest = min(day_matches)
        if fastest < min_days:
            risks.append(f"交期透支：{fastest} 天 < 最短 {int(min_days)} 天")

    # 3. 联系方式或上游厂名外泄检测
    if pii_hits > 0 or re.search(r"\bfactory\b|制造厂|阀业|杯业|\+86[- ]?\d", text, re.IGNORECASE):
        risks.append("隐私泄露：含上游厂名或电话")

    # 4. 高危合规风险词检测
    for pat, desc in DANGER_PATTERNS:
        if re.search(pat, text, re.IGNORECASE):
            risks.append(f"合规拦截：{desc}")

    passed = len(risks) == 0
    buyer_first = (customer_name or "there").split("(")[0].strip().split(" ")[0]
    price_part = f"USD {min_usd:g}/unit" if min_usd else "our official quote"
    lead_part = f"{int(min_days)}-day" if min_days else "standard"

    suggested_en = fallback_en or (
        f"Hi {buyer_first}, our best workable price is {price_part} FOB with a {lead_part} lead time and full export certificates."
    )
    suggested_zh = fallback_zh or (
        f"{buyer_first} 您好，最优可执行价为 {price_part}（{lead_part}交期），随附全套清关证书。"
    )

    return {
        "passed": passed,
        "risks": risks,
        "masked_text": masked_text,
        "masked_pii_count": pii_hits,
        "suggested_en": "" if passed else suggested_en,
        "suggested_zh": "" if passed else suggested_zh,
    }
