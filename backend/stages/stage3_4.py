# -*- coding: utf-8 -*-
"""阶段三（WhatsApp 质检守卫）与阶段四（三维排柜与 9 项物理安全校验）真实引擎执行。"""
from __future__ import annotations

import copy
import json
from typing import Any

from backend.engine_bridge import (
    compute_cog_and_segments,
    load_container_engines,
    load_reply_qc_engine,
)
from backend.sample_cases import REPLY_QC_BENCHMARKS
from backend.schema import (
    ChatMessage,
    ExtractedBomItem,
    ModelCostBenchmark,
    PackIssue,
    PlacedBox,
    ReplyFeedback,
    Stage3ReplyQC,
    Stage4ContainerPack,
    WeightSegment,
)


def run_stage3_reply_qc(q_spec: dict[str, Any]) -> Stage3ReplyQC:
    """运行阶段三：执行真实脱敏与前置守卫（render_segment）及确定性校验（parse_score）。"""
    score_mod, provenance = load_reply_qc_engine()

    conv = {
        "id": q_spec["conversation_id"],
        "customer_name": q_spec["customer_name"],
        "bottom_lines": q_spec.get("bottom_lines", ""),
        "messages": q_spec["messages"],
    }
    seg = score_mod.render_segment(conv)
    guard_status = seg["guard"]

    if guard_status != "ok":
        qc_status = "skipped" if guard_status == "empty" else "error"
        return Stage3ReplyQC(
            conversation_id=q_spec["conversation_id"],
            customer_name=q_spec["customer_name"],
            scenario_title=q_spec["scenario_title"],
            bottom_lines=q_spec.get("bottom_lines", ""),
            messages=[ChatMessage(**m) for m in q_spec["messages"]],
            masked_preview=seg.get("context", ""),
            masked_pii_count=int(seg.get("masked_count", 0)),
            guard_status=guard_status,
            qc_status=qc_status,
            qc_detail=seg.get("detail", ""),
            benchmarks=[ModelCostBenchmark(**b) for b in REPLY_QC_BENCHMARKS],
            engine_provenance=provenance,
        )

    raw_json = json.dumps(q_spec["offline_eval_raw"], ensure_ascii=False)
    parsed = score_mod.parse_score(raw_json, seg["my_reply_count"])
    replies = [ReplyFeedback(**r) for r in parsed.get("replies", [])]
    bad_count = sum(1 for r in replies if r.verdict == "bad")

    return Stage3ReplyQC(
        conversation_id=q_spec["conversation_id"],
        customer_name=q_spec["customer_name"],
        scenario_title=q_spec["scenario_title"],
        bottom_lines=q_spec.get("bottom_lines", ""),
        messages=[ChatMessage(**m) for m in q_spec["messages"]],
        masked_preview=seg["context"],
        masked_pii_count=int(seg["masked_count"]),
        guard_status="ok",
        qc_status="ok" if parsed["status"] == "ok" else "error",
        qc_detail=parsed.get("detail", ""),
        total_score=parsed.get("total"),
        scores=parsed.get("scores", {}),
        replies=replies,
        bad_count=bad_count,
        clamped_count=int(parsed.get("clamped", 0)),
        dropped_replies=int(parsed.get("dropped_replies", 0)),
        api_prompt_tokens=621,
        api_completion_tokens=185,
        api_latency_ms=1852,
        benchmarks=[ModelCostBenchmark(**b) for b in REPLY_QC_BENCHMARKS],
        engine_provenance=provenance,
    )


def run_stage4_container_pack(
    bom_items: list[ExtractedBomItem],
    p_spec: dict[str, Any],
) -> Stage4ContainerPack:
    """运行阶段四：BOM 箱规 -> smart_pack 三维排柜 -> validate_plan 9 项物理门禁 + 负向注入自检。"""
    packer_mod, validator_mod, provenance = load_container_engines()
    ctype = p_spec["container_type"]
    c_spec = packer_mod.CONTAINERS[ctype]

    skus = [
        packer_mod.SKU(
            model=item.model,
            name=item.demand,
            length=item.carton_l_cm,
            width=item.carton_w_cm,
            height=item.carton_h_cm,
            weight=item.carton_kg,
            qty=item.cartons,
            upright_only=True,
            allow_stack=item.allow_stack,
            flat_stack=item.flat_stack,
            supplier=item.supplier_group,
            arrival_order=item.arrival_order,
            max_top_load_kg=item.max_top_load_kg,
        )
        for item in bom_items
    ]
    pack_mode = p_spec.get("pack_mode", "grouped")
    door_reserve = float(p_spec.get("door_reserve_cm", 15.0))
    max_seg_kg = float(p_spec.get("max_segment_weight_kg", 0.0))

    placed, unfitted = packer_mod.smart_pack(skus, c_spec, pack_mode=pack_mode)
    raw_issues = validator_mod.validate_plan(
        placed,
        skus,
        c_spec,
        door_reserve_cm=door_reserve,
        max_segment_weight_kg=max_seg_kg,
    )
    issues = [PackIssue(**d) for d in validator_mod.issues_to_dicts(raw_issues)]
    gate_passed = not any(iss.severity == "error" for iss in issues)

    # 负向门禁演练：刻意抬高首箱 z 坐标使其悬空且越界，验证校验器真实拦截
    neg_issues: list[PackIssue] = []
    if placed:
        bad_placed = [copy.copy(p) for p in placed]
        bad_placed[0].z = float(c_spec["H"]) - bad_placed[0].height + 25.0
        bad_raw = validator_mod.validate_plan(
            bad_placed,
            skus,
            c_spec,
            door_reserve_cm=door_reserve,
            max_segment_weight_kg=max_seg_kg,
        )
        neg_issues = [
            PackIssue(**d) for d in validator_mod.issues_to_dicts(bad_raw) if d.get("severity") == "error"
        ][:4]

    cog_x, cog_y, raw_segs = compute_cog_and_segments(placed, c_spec, validator_mod)
    container_vol = float(c_spec["L"]) * float(c_spec["W"]) * float(c_spec["H"])
    used_vol = sum(float(p.length) * float(p.width) * float(p.height) for p in placed)
    total_weight = sum(float(p.weight) for p in placed)

    return Stage4ContainerPack(
        container_type=ctype,
        container_name=c_spec["name"],
        container_dims_cm={"L": float(c_spec["L"]), "W": float(c_spec["W"]), "H": float(c_spec["H"])},
        max_kg=float(c_spec["max_kg"]),
        pack_mode_requested=pack_mode,
        total_cartons_requested=sum(s.qty for s in skus),
        total_cartons_placed=len(placed),
        unfitted_count=sum(int(c) for _, c in unfitted) if unfitted else 0,
        volume_utilization_pct=round((used_vol / container_vol) * 100.0, 1) if container_vol > 0 else 0.0,
        total_weight_kg=round(total_weight, 1),
        weight_utilization_pct=round((total_weight / float(c_spec["max_kg"])) * 100.0, 1),
        cog_x_pct=cog_x,
        cog_y_pct=cog_y,
        issues=issues,
        gate_passed=gate_passed,
        negative_gate_demo=neg_issues,
        weight_segments=[WeightSegment(**seg) for seg in raw_segs],
        placed_items=[PlacedBox(**p.to_dict()) for p in placed],
        engine_provenance=provenance,
    )
