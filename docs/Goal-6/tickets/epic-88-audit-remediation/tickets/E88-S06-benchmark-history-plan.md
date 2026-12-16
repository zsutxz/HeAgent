---
title: "E88-S06 · CI 可获取历史性能基线"
ticket: 6
status: built
baseline_revision: "8d7e486e3d88d86f9a6238c06d147b9389cdd045"
---

# E88-S06 · CI 可获取历史性能基线

<frozen-after-approval>

## Tasks & Acceptance

1. 修改 `.github/workflows/ci.yml`、`scripts/benchmark_history.py`、`docs/decisions/adr-0001-benchmark-regression-gate.md`。区分首次、下载失败和有效历史基线。记录来源，已知均值退化超过 10% 时比较失败。
2. 在 `tests/test_benchmark_history.py` 补充回归，验证目标行为与失败分支。外部环境验证按增量 PRD 单列。

## Verification

`python -m pytest -q tests/test_benchmark_history.py`

</frozen-after-approval>

## Implementation Notes

`python -m pytest -q tests/test_benchmark_history.py`（附 --tb=short，禁用缓存）。仅将 `.github/workflows/ci.yml` 临时注入回归（撤回修复或翻转判据），1 failed, 20 passed in 3.47s。恢复实现后 21 passed in 3.67s。

`python -m pytest -q tests/test_benchmark_history.py`（附 --tb=short，禁用缓存）。仅将 `.github/workflows/ci.yml` 临时注入回归（撤回修复或翻转判据），1 failed, 22 passed in 5.41s。恢复实现后 23 passed in 4.01s。

收口审查：通过。工件过期与版本迁移需按来源 ID 显式重建，缺失部分基准阻断。新增测试先误用当前 run_id 导致一红，改用其他历史 ID 后 23 绿。
