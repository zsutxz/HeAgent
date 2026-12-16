---
title: "E88-S02 · 容器默认 CLI 能独立启动"
ticket: 2
status: built
baseline_revision: "bd8efaccc45fdc233998be647534369ccf047b9c"
---

# E88-S02 · 容器默认 CLI 能独立启动

<frozen-after-approval>

## Tasks & Acceptance

1. 修改 `Dockerfile`、`deploy/README.md`。干净镜像使用文档所列单次、交互命令可进入运行流程，无可选依赖错误。
2. 在 `tests/test_image_start.py` 补充回归，验证目标行为与失败分支。外部环境验证按增量 PRD 单列。

## Verification

`python -m pytest -q tests/test_image_start.py`

</frozen-after-approval>

## Implementation Notes

`python -m pytest -q tests/test_image_start.py`（附 --tb=short，禁用缓存）。仅将 `Dockerfile` 临时注入回归（撤回修复或翻转判据），4 errors in 2.11s。恢复实现后 4 passed in 1.60s。

`python -m pytest -q tests/test_image_start.py`（附 --tb=short，禁用缓存）。仅将 `Dockerfile` 临时注入回归（撤回修复或翻转判据），6 errors in 2.25s。恢复实现后 6 passed in 1.91s。

收口审查：通过。镜像关闭两类监听，覆盖单次和交互、覆盖开关。真实 Docker 待验证。
