# Bundled Engine Provenance

本目录保存用于独立克隆 / CI 运行时的纯 Python 引擎同步副本。在作者本机存在同级上游仓库时，`backend/engine_bridge.py` 会优先直接加载同级仓库源码，并在输出结果中的 `engine_provenance` 字段显式标明实际加载来源（`sibling:...` 或 `bundled:...`）。

| 文件 | 上游仓库 | 职责 |
|---|---|---|
| `debrand.py` | `Winkless213/doc-studio` | 矢量 PDF 跨页 Logo 自动检测删除、无填充品牌文本 redaction、页面分类与品牌残留自检 |
| `engine_structify.py` | `Winkless213/doc-studio` | 外贸报价单表格抽取与 BOM 结构化解析 |
| `reply_qc_score.py`、`prompts/score-v5.txt` | `Winkless213/reply-qc-workflows` | WhatsApp 跟单聊天脱敏、五维质检 Prompt、回复守卫与确定性结构校验 |
| `_packer.py`、`_validator.py` | `Winkless213/container-loading-planner` | 三维装柜算法（EP / 层式 / 混排）与 9 项物理安全校验（越界、碰撞、悬空、偏载、承重、超重等） |
