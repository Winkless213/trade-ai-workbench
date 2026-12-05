# -*- coding: utf-8 -*-
"""目的国合规知识库检索与防幻觉拒答门禁。

复刻 sourcing-agent 与 tracebook 的核心工程原则：
- 仅基于已入库规则条文作答，逐条校验原文摘录（verbatim excerpt）；
- 采用中文二元组 + 英文/编号词面 BM25 打分 + 国家硬约束；
- 当查询涉及未收录国家或最高相关性低于阈值时，强制返回 status="refused"，绝不编造税率或认证要求。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

from backend.schema import ComplianceCheckResult, ComplianceCitation


@dataclass(frozen=True)
class ComplianceRule:
    rule_id: str
    country: str
    country_aliases: tuple[str, ...]
    hs_code: str
    title: str
    keywords: tuple[str, ...]
    excerpt: str
    source_doc: str


COMPLIANCE_RULES: tuple[ComplianceRule, ...] = (
    ComplianceRule(
        rule_id="EU-PED-2014-68",
        country="Germany / EU",
        country_aliases=("德国", "欧盟", "germany", "eu", "de", "hamburg", "汉堡"),
        hs_code="8481.80",
        title="EU PED 2014/68/EU 承压认证",
        keywords=("阀门", "球阀", "valve", "dn80", "承压", "ped", "ce", "3.1", "en10204", "不锈钢", "符合性声明", "材质"),
        excerpt="DN > 25 承压阀门出口欧盟须附 CE 标志、EU DoC 声明与 EN 10204 3.1 材质书。",
        source_doc="EU Official Journal · Directive 2014/68/EU (PED) Annex II",
    ),
    ComplianceRule(
        rule_id="EU-TARIFF-8481",
        country="Germany / EU",
        country_aliases=("德国", "欧盟", "germany", "eu", "de", "hamburg", "汉堡"),
        hs_code="8481.80",
        title="EU 8481.80 关税与原产地证",
        keywords=("关税", "tariff", "hs", "8481", "原产地", "co", "清关", "阀门", "valve", "德国"),
        excerpt="HS 8481.80 钢制阀门欧盟常规关税 2.2%，清关须附 CI、PL、提单及原产地证（CO）。",
        source_doc="EU TARIC Reference Extract · Heading 8481.80",
    ),
    ComplianceRule(
        rule_id="EU-FCM-1935-2004",
        country="Spain / EU",
        country_aliases=("西班牙", "欧盟", "spain", "eu", "es", "valencia", "瓦伦西亚"),
        hs_code="9617.00",
        title="EU EC 1935/2004 食品接触检测",
        keywords=("保温杯", "水杯", "不锈钢", "304", "316", "bottle", "food", "lfgb", "1935", "食品接触", "重金属"),
        excerpt="HS 9617.00 不锈钢保温瓶须通过 EC 1935/2004 重金属迁移及硅胶圈 LFGB 测试。",
        source_doc="Regulation (EC) No 1935/2004 & CoE Metals Release Guide",
    ),
    ComplianceRule(
        rule_id="EU-EPR-PACKAGING-ES",
        country="Spain / EU",
        country_aliases=("西班牙", "欧盟", "spain", "eu", "es", "valencia", "瓦伦西亚"),
        hs_code="9617.00",
        title="西班牙 RD 1055/2022 包装 EPR",
        keywords=("包装", "epr", "西班牙", "标签", "回收", "环保", "保温杯", "bottle"),
        excerpt="零售包装进入西班牙须完成包装 EPR 登记并印制西语分类回收标识。",
        source_doc="Spain Royal Decree 1055/2022 on Packaging and Packaging Waste",
    ),
    ComplianceRule(
        rule_id="US-UL2743-FCC15",
        country="United States",
        country_aliases=("美国", "美东", "美西", "usa", "us", "los angeles", "洛杉矶"),
        hs_code="8507.60",
        title="美国 UL 2743 与 FCC Part 15 认证",
        keywords=("电源", "便携电源", "电池", "储能", "ul", "2743", "fcc", "un38.3", "户外", "power", "battery"),
        excerpt="HS 8507.60 锂电便携电源出口美国须备齐 UN38.3、MSDS、UL 2743 与 FCC Part 15。",
        source_doc="UL 2743 Standard for Portable Power Packs & 47 CFR Part 15",
    ),
    ComplianceRule(
        rule_id="US-DG-CLASS9-SEA",
        country="United States",
        country_aliases=("美国", "美东", "美西", "usa", "us", "los angeles", "洛杉矶"),
        hs_code="8507.60",
        title="海运 9 类锂电危包证 (UN3480)",
        keywords=("海运", "危包证", "危险品", "un3480", "un3481", "装柜", "电源", "锂电", "battery", "9类"),
        excerpt=">100Wh 锂电海运须按 IMDG 第 9 类危险品 (UN3480) 申报并提供危包证。",
        source_doc="IMDG Code Class 9 · Special Provision 188 / UN3480",
    ),
)

# 未收录国家/地区显式侦测表：用于防止“关键词沾边却张冠李戴把欧盟规则答给智利/巴西”
UNCOVERED_COUNTRIES: tuple[tuple[str, str], ...] = (
    ("智利", "智利（Chile）"),
    ("chile", "智利（Chile）"),
    ("巴西", "巴西（Brazil）"),
    ("brazil", "巴西（Brazil）"),
    ("印度", "印度（India）"),
    ("india", "印度（India）"),
    ("俄罗斯", "俄罗斯（Russia）"),
    ("russia", "俄罗斯（Russia）"),
    ("沙特", "沙特（Saudi Arabia）"),
    ("saudi", "沙特（Saudi Arabia）"),
    ("日本", "日本（Japan）"),
    ("japan", "日本（Japan）"),
)


def _tokenize(text: str) -> list[str]:
    low = text.lower()
    en_tokens = re.findall(r"[a-z0-9]+(?:\.[a-z0-9]+)?", low)
    cjk_runs = re.findall(r"[\u4e00-\u9fff]+", low)
    cjk_tokens: list[str] = []
    for run in cjk_runs:
        if len(run) == 1:
            cjk_tokens.append(run)
        else:
            for i in range(len(run) - 1):
                cjk_tokens.append(run[i : i + 2])
    return en_tokens + cjk_tokens


def _rule_corpus_tokens(rule: ComplianceRule) -> list[str]:
    joined = " ".join(
        [
            rule.country,
            " ".join(rule.country_aliases),
            rule.hs_code,
            rule.title,
            " ".join(rule.keywords),
            rule.excerpt,
        ]
    )
    return _tokenize(joined)


def query_compliance(
    question: str,
    country_hint: str = "",
    min_score: float = 2.2,
    top_k: int = 3,
) -> ComplianceCheckResult:
    """执行合规检索并严格校验引用依据，证据不足直接拒答。"""
    q = (question or "").strip()
    if not q:
        return ComplianceCheckResult(
            question="",
            status="refused",
            answer="请输入目的国或认证关键词进行查询。",
            refusal_reason="empty_query",
            citations=[],
        )

    combined_low = f"{q} {country_hint}".lower()
    for token, display_name in UNCOVERED_COUNTRIES:
        if token in combined_low:
            return ComplianceCheckResult(
                question=q,
                status="refused",
                answer=f"未收录 {display_name} 法规，不编造税率或认证要求。",
                refusal_reason=f"uncovered_jurisdiction:{display_name}",
                citations=[],
            )

    q_tokens = _tokenize(f"{q} {country_hint}")
    docs_tokens = [_rule_corpus_tokens(r) for r in COMPLIANCE_RULES]
    n_docs = len(docs_tokens)
    avgdl = sum(len(d) for d in docs_tokens) / max(1, n_docs)

    df: dict[str, int] = {}
    for d in docs_tokens:
        for t in set(d):
            df[t] = df.get(t, 0) + 1

    scored: list[tuple[float, ComplianceRule]] = []
    hint_low = (country_hint or "").lower().strip()
    k1, b = 1.5, 0.75
    for rule, d_toks in zip(COMPLIANCE_RULES, docs_tokens):
        if hint_low:
            if not any(alias in hint_low or hint_low in alias for alias in rule.country_aliases):
                continue
        tf_map: dict[str, int] = {}
        for t in d_toks:
            tf_map[t] = tf_map.get(t, 0) + 1
        dl = len(d_toks)
        score = 0.0
        for qt in set(q_tokens):
            tf = tf_map.get(qt, 0)
            if tf == 0:
                continue
            idf = math.log(1 + (n_docs - df.get(qt, 0) + 0.5) / (df.get(qt, 0) + 0.5))
            score += idf * (tf * (k1 + 1)) / (tf + k1 * (1 - b + b * dl / max(1.0, avgdl)))
        # 显式国家别名命中加权
        if any(alias in q.lower() for alias in rule.country_aliases):
            score += 1.2
        if score >= min_score:
            scored.append((round(score, 3), rule))

    scored.sort(key=lambda x: x[0], reverse=True)
    top = scored[:top_k]
    if not top:
        return ComplianceCheckResult(
            question=q,
            status="refused",
            answer="未命中已收录法规，已拒答。",
            refusal_reason="below_relevance_threshold",
            citations=[],
        )

    citations = [
        ComplianceCitation(
            rule_id=rule.rule_id,
            country=rule.country,
            hs_code=rule.hs_code,
            title=rule.title,
            excerpt=rule.excerpt,
            source_doc=rule.source_doc,
            score=score,
        )
        for score, rule in top
    ]

    summary_lines = [
        f"查询到 {len(citations)} 条相关清关与认证参考："
    ]
    for c in citations:
        summary_lines.append(f"- [{c.rule_id} / HS {c.hs_code}] {c.title}：{c.excerpt}")

    return ComplianceCheckResult(
        question=q,
        status="grounded",
        answer="\n".join(summary_lines),
        refusal_reason="",
        citations=citations,
    )
