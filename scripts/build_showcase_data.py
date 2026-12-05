# -*- coding: utf-8 -*-
"""生成前端静态演示包 frontend/data/showcase_bundle.json 与 PDF 前后对比预览图。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.pipeline import build_showcase_bundle


def main() -> None:
    out_json = ROOT / "frontend" / "data" / "showcase_bundle.json"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    bundle = build_showcase_bundle()
    out_json.write_text(bundle.model_dump_json(indent=2), encoding="utf-8")

    print(f"Generated: {out_json} ({out_json.stat().st_size} bytes)")
    for c in bundle.cases:
        s2, s3, s4 = c.stage2_doc, c.stage3_qc, c.stage4_pack
        print(
            f"  [{c.case_id}] residual={s2.residual_brand_count} bom={len(s2.extracted_bom)} "
            f"pii={s3.masked_pii_count} qc={s3.total_score} bad={s3.bad_count} "
            f"pack={s4.total_cartons_placed}/{s4.total_cartons_requested} "
            f"vol={s4.volume_utilization_pct}% gate={s4.gate_passed} neg_demo={len(s4.negative_gate_demo)}"
        )


if __name__ == "__main__":
    main()
