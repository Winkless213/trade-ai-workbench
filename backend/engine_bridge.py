# -*- coding: utf-8 -*-
"""引擎桥接层：优先加载同级真实仓库引擎，缺失时回退至内置同步副本。

这样在本机开发/生成演示数据时直接运行 Winkless213 的同级仓库源码，
而在任意外部环境（面试官本机、CI）单独克隆本仓库也能 100% 离线跑通全部引擎与测试。
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

WORKBENCH_ROOT = Path(__file__).resolve().parent.parent
BUNDLED_ENGINES_DIR = WORKBENCH_ROOT / "backend" / "engines"

DEFAULT_SIBLINGS = {
    "doc_studio": Path(os.environ.get("DOC_STUDIO_DIR", r"D:\oss-repos\doc-studio")),
    "reply_qc": Path(os.environ.get("REPLY_QC_DIR", r"D:\Saas\work\reply-qc-workflows")),
    "container_packer": Path(
        os.environ.get("CONTAINER_PACKER_DIR", r"D:\oss-repos\container-loading-planner")
    ),
}


def _load_module_from_file(mod_name: str, file_path: Path, extra_sys_path: Path | None = None) -> ModuleType:
    if extra_sys_path is not None:
        sp = str(extra_sys_path)
        if sp not in sys.path:
            sys.path.insert(0, sp)
    spec = importlib.util.spec_from_file_location(mod_name, str(file_path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载模块：{file_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)
    return module


def load_doc_studio_engines() -> tuple[ModuleType, ModuleType, str]:
    """返回 (debrand_mod, structify_mod, provenance)。"""
    sib = DEFAULT_SIBLINGS["doc_studio"]
    if (sib / "debrand.py").is_file() and (sib / "engine_structify.py").is_file():
        debrand_mod = _load_module_from_file("wb_doc_debrand", sib / "debrand.py", sib)
        structify_mod = _load_module_from_file("wb_doc_structify", sib / "engine_structify.py", sib)
        return debrand_mod, structify_mod, f"sibling:{sib.as_posix()}"

    debrand_mod = _load_module_from_file(
        "wb_doc_debrand", BUNDLED_ENGINES_DIR / "debrand.py", BUNDLED_ENGINES_DIR
    )
    structify_mod = _load_module_from_file(
        "wb_doc_structify", BUNDLED_ENGINES_DIR / "engine_structify.py", BUNDLED_ENGINES_DIR
    )
    return debrand_mod, structify_mod, "bundled:doc-studio"


def load_reply_qc_engine() -> tuple[ModuleType, str]:
    """返回 (score_mod, provenance)。"""
    sib = DEFAULT_SIBLINGS["reply_qc"]
    sib_score = sib / "code-version" / "score.py"
    if sib_score.is_file() and (sib / "prompts" / "score-v5.txt").is_file():
        score_mod = _load_module_from_file("wb_reply_qc_score", sib_score, sib / "code-version")
        return score_mod, f"sibling:{sib.as_posix()}"

    # 内置副本将 score.py 放在 engines/ 下，需确保 ROOT 指向 engines/ 以找到 prompts/score-v5.txt
    bundled = BUNDLED_ENGINES_DIR / "reply_qc_score.py"
    # reply_qc_score.py 内用 Path(__file__).resolve().parent.parent / "prompts"，
    # 为避免改动上游文件，在 backend/ 下或临时对齐路径；这里优先检查同级或通过 patch 加载
    spec = importlib.util.spec_from_file_location("wb_reply_qc_score", str(bundled))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载 reply_qc 模块：{bundled}")
    source = bundled.read_text(encoding="utf-8").replace(
        "ROOT = Path(__file__).resolve().parent.parent",
        f"ROOT = Path(r'{BUNDLED_ENGINES_DIR}')",
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["wb_reply_qc_score"] = module
    exec(compile(source, str(bundled), "exec"), module.__dict__)
    return module, "bundled:reply-qc-workflows"


def load_container_engines() -> tuple[ModuleType, ModuleType, str]:
    """返回 (packer_mod, validator_mod, provenance)。"""
    sib = DEFAULT_SIBLINGS["container_packer"]
    if (sib / "_packer.py").is_file() and (sib / "_validator.py").is_file():
        # _validator.py 内部执行 `from _packer import PlacedItem, SKU`
        packer_mod = _load_module_from_file("_packer", sib / "_packer.py", sib)
        validator_mod = _load_module_from_file("wb_container_validator", sib / "_validator.py", sib)
        return packer_mod, validator_mod, f"sibling:{sib.as_posix()}"

    packer_mod = _load_module_from_file(
        "_packer", BUNDLED_ENGINES_DIR / "_packer.py", BUNDLED_ENGINES_DIR
    )
    validator_mod = _load_module_from_file(
        "wb_container_validator", BUNDLED_ENGINES_DIR / "_validator.py", BUNDLED_ENGINES_DIR
    )
    return packer_mod, validator_mod, "bundled:container-loading-planner"


def compute_cog_and_segments(
    placed: list[Any],
    container_spec: dict[str, Any],
    validator_mod: ModuleType,
) -> tuple[float, float, list[dict[str, Any]]]:
    """计算重心百分比与 6 段分段载重分布。"""
    L = float(container_spec["L"])
    W = float(container_spec["W"])
    total_w = sum(float(p.weight) for p in placed)
    if total_w <= 0:
        cog_x_pct = 50.0
        cog_y_pct = 50.0
    else:
        cx = sum((float(p.x) + float(p.length) / 2.0) * float(p.weight) for p in placed) / total_w
        cy = sum((float(p.y) + float(p.width) / 2.0) * float(p.weight) for p in placed) / total_w
        cog_x_pct = round((cx / L) * 100.0, 1) if L > 0 else 50.0
        cog_y_pct = round((cy / W) * 100.0, 1) if W > 0 else 50.0

    raw_segs = validator_mod._weight_segments(placed, L, segment_count=6)
    segments = [
        {
            "segment": int(seg_no),
            "x_start_cm": round(float(x0), 1),
            "x_end_cm": round(float(x1), 1),
            "weight_kg": round(float(wt), 1),
        }
        for seg_no, x0, x1, wt in raw_segs
    ]
    return cog_x_pct, cog_y_pct, segments
