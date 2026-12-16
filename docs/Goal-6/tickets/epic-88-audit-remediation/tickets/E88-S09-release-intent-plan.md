---
title: "E88-S09 · 手动测试与发布意图分离"
ticket: 9
status: built
baseline_revision: "edf626c4711dd36f9256671bbd5cdc9ed26eb566"
---

# E88-S09 · 手动测试与发布意图分离

<frozen-after-approval>

## Tasks & Acceptance

1. 修改 `.github/workflows/ci.yml`、`tests/test_release_workflow_contract.py`。仅测试时发布 Job 跳过，显式发布与版本标签路径保留，用条件矩阵验证，不实际发布。
2. 在 `tests/test_release_intent.py` 补充回归，验证目标行为与失败分支。外部环境验证按增量 PRD 单列。

## Verification

`python -m pytest -q tests/test_release_intent.py`

</frozen-after-approval>

## Implementation Notes

`python -m pytest -q tests/test_release_intent.py`（附 --tb=short，禁用缓存）。仅将 `.github/workflows/ci.yml` 临时注入回归（撤回修复或翻转判据），5 failed, 7 passed in 1.67s。恢复实现后 12 passed in 1.07s。

收口审查：通过。实际布尔表达式 12 条路径已核验，未执行发布。
