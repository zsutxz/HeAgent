---
title: "E88-S03 · 创建与运行使用一致的 Cron 语法"
ticket: 3
status: built
baseline_revision: "bd8efaccc45fdc233998be647534369ccf047b9c"
---

# E88-S03 · 创建与运行使用一致的 Cron 语法

<frozen-after-approval>

## Tasks & Acceptance

1. 修改 `src/heagent/cron/expr.py`、`src/heagent/tools/builtins/cron.py`、`src/heagent/gui/screens/cron_add.py`。越界、倒序范围和缺步长在入库前拒绝，合法范围与步进仍正常。 空字段、连续逗号及首尾空片段抛出 ValueError，合法列表正常。
2. 在 `tests/test_cron_validation.py` 补充回归，验证目标行为与失败分支。外部环境验证按增量 PRD 单列。

## Verification

`python -m pytest -q tests/test_cron_validation.py`

</frozen-after-approval>

## Implementation Notes

`python -m pytest -q tests/test_cron_validation.py`（附 --tb=short，禁用缓存）。仅将 `src/heagent/cron/expr.py` 临时注入回归（撤回修复或翻转判据），10 failed, 13 passed in 2.08s。恢复实现后 23 passed in 1.44s。

`python -m pytest -q tests/test_cron_validation.py`（附 --tb=short，禁用缓存）。仅将 `src/heagent/cron/expr.py` 临时注入回归（撤回修复或翻转判据），11 failed, 13 passed in 2.71s。恢复实现后 24 passed in 1.65s。

收口审查：通过。完整解析五字段避免时间不匹配短路掩盖非法后段，创建端同域验证。
