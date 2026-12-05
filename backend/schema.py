# -*- coding: utf-8 -*-
"""统一外贸单据流转契约（OrderCase Schema）。

将外贸一单的四个阶段绑定到同一份可追溯数据结构：
1. 询盘解析、货源比价与目的国合规核验（带原文引用与证据不足拒答）
2. 供应商目录 PDF 去品牌与报价单 BOM 结构化抽取（品牌残留必须为 0）
3. WhatsApp 跟单五维质检与 3B QLoRA 降本对照（含脱敏与无回复跳过留痕）
4. 承接 BOM 箱规的三维排柜与 9 项物理安全校验
"""
from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


class SourcingCandidate(BaseModel):
    platform: str
    supplier_alias: str
    title: str
    unit_price_cny: float
    unit_price_usd: float
    moq: int
    lead_time_days: int
    score: int = Field(ge=0, le=100)
    highlight: bool = Field(description="score >= 55 高亮候选，对齐 sourcing-agent 展示阈值")
    note: str


class ComplianceCitation(BaseModel):
    rule_id: str
    country: str
    hs_code: str
    title: str
    excerpt: str
    source_doc: str
    score: float


class ComplianceCheckResult(BaseModel):
    question: str
    status: Literal["grounded", "refused"]
    answer: str
    refusal_reason: str = ""
    citations: list[ComplianceCitation] = Field(default_factory=list)


class Stage1Sourcing(BaseModel):
    buyer_country: str
    destination_port: str
    incoterm: str
    fx_rate_cny_per_usd: float = 7.2
    inquiry_summary: str
    extracted_keywords: list[str]
    filtered_out_low_score: int = Field(
        description="按 score < 30 过滤掉的无效候选数，显式留痕避免静默丢弃"
    )
    candidates: list[SourcingCandidate]
    rejected_candidates: list[SourcingCandidate] = Field(
        default_factory=list,
        description="被门禁过滤的低分候选明细，供前端展开审计拦截原因",
    )
    compliance_grounded: ComplianceCheckResult
    compliance_refusal_demo: ComplianceCheckResult


class ExtractedBomItem(BaseModel):
    order_no: str
    model: str
    demand: str
    name_en: str = ""
    hs_code: str = ""
    spec: str
    qty: int
    unit: str
    unit_en: str = "PCS"
    unit_price_cny: float
    carton_l_cm: float
    carton_w_cm: float
    carton_h_cm: float
    carton_kg: float
    pcs_per_carton: int
    cartons: int
    allow_stack: bool = True
    flat_stack: bool = False
    max_top_load_kg: float = 0.0
    supplier_group: str = ""
    arrival_order: int = 1


class PagePlanRow(BaseModel):
    p: int
    type: str
    suggest: str
    why: str


class Stage2DocStudio(BaseModel):
    source_pdf_name: str
    brand_tokens: list[str]
    original_pages: int
    output_pages: int
    dropped_pages: list[int]
    logo_xrefs_deleted: int
    company_text_removed: int
    sentence_replaced: int
    contact_lines_removed: int
    residual_brand_count: int
    gate_passed: bool = Field(description="residual_brand_count == 0 才允许对外发送")
    page_plan: list[PagePlanRow]
    before_preview_images: list[str]
    after_preview_images: list[str]
    clean_pdf_url: str = ""
    offer_supplier_internal: str
    offer_total_cny: str
    extracted_bom: list[ExtractedBomItem]
    engine_provenance: str


class ChatMessage(BaseModel):
    ts: str
    from_me: bool
    text: str


class ReplyFeedback(BaseModel):
    idx: int
    verdict: Literal["good", "ok", "bad"]
    moment: str
    reply: str
    reply_zh: str


class ModelCostBenchmark(BaseModel):
    mode: str
    model_name: str
    avg_input_tokens: float
    avg_latency_ms: float
    strict_pass_rate: float | None = None
    verdict_acc: float | None = None
    throughput_tok_s: float | None = None
    note: str


class Stage3ReplyQC(BaseModel):
    conversation_id: str
    customer_name: str
    scenario_title: str
    bottom_lines: str = ""
    messages: list[ChatMessage]
    masked_preview: str
    masked_pii_count: int
    guard_status: Literal["ok", "empty", "invalid"]
    qc_status: Literal["ok", "skipped", "error"]
    qc_detail: str = ""
    total_score: int | None = None
    scores: dict[str, int] = Field(default_factory=dict)
    replies: list[ReplyFeedback] = Field(default_factory=list)
    bad_count: int = 0
    clamped_count: int = 0
    dropped_replies: int = 0
    api_prompt_tokens: int = 0
    api_completion_tokens: int = 0
    api_latency_ms: int = 0
    benchmarks: list[ModelCostBenchmark]
    engine_provenance: str


class PlacedBox(BaseModel):
    sku_model: str
    instance_id: int
    x: float
    y: float
    z: float
    length: float
    width: float
    height: float
    weight: float
    color: str
    rotated: bool


class PackIssue(BaseModel):
    severity: str
    code: str
    message: str
    item: str | None = None
    instance_id: int | None = None


class WeightSegment(BaseModel):
    segment: int
    x_start_cm: float
    x_end_cm: float
    weight_kg: float


class Stage4ContainerPack(BaseModel):
    container_type: str
    container_name: str
    container_dims_cm: dict[str, float]
    max_kg: float
    pack_mode_requested: str
    total_cartons_requested: int
    total_cartons_placed: int
    unfitted_count: int
    volume_utilization_pct: float
    total_weight_kg: float
    weight_utilization_pct: float
    cog_x_pct: float
    cog_y_pct: float
    issues: list[PackIssue]
    gate_passed: bool = Field(description="无 error 级别物理违规才放行装柜")
    negative_gate_demo: list[PackIssue] = Field(
        description="刻意注入悬空/越界/超重后的校验器真实拦截记录，证明门禁非摆设"
    )
    weight_segments: list[WeightSegment]
    placed_items: list[PlacedBox]
    engine_provenance: str


class CaseROISummary(BaseModel):
    manual_minutes_est: int
    workbench_minutes_est: int
    brand_leaks_blocked: int
    qc_risks_intercepted: int
    pack_checks_passed: int
    token_reduction_pct: float
    cost_note: str


class OrderCase(BaseModel):
    case_id: str
    title: str
    subtitle: str
    industry_tag: str
    order_value_usd: float
    stage1_sourcing: Stage1Sourcing
    stage2_doc: Stage2DocStudio
    stage3_qc: Stage3ReplyQC
    stage4_pack: Stage4ContainerPack
    roi: CaseROISummary


class ShowcaseBundle(BaseModel):
    schema_version: str = "1.0.0"
    generated_at: str
    generator_note: str
    cases: list[OrderCase]
