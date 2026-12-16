---
title: "E88-S04 · 一次性任务跨分钟不重复执行"
ticket: 4
status: built
baseline_revision: "8d7e486e3d88d86f9a6238c06d147b9389cdd045"
---

# E88-S04 · 一次性任务跨分钟不重复执行

<frozen-after-approval>

## Tasks & Acceptance

1. 修改 `src/heagent/cron/scheduler.py`。首次仍在运行时再次匹配，调用总数保持 1，成功后移除。失败重试规则有测试。
2. 在 `tests/test_cron_once.py` 补充回归，验证目标行为与失败分支。外部环境验证按增量 PRD 单列。

## Verification

`python -m pytest -q tests/test_cron_once.py`

</frozen-after-approval>

## Implementation Notes

`python -m pytest -q tests/test_cron_once.py`（附 --tb=short，禁用缓存）。仅将 `src/heagent/cron/scheduler.py` 临时注入回归（撤回修复或翻转判据），2 failed, 1 passed in 1.90s。恢复实现后 3 passed in 1.27s。

`python -m pytest -q tests/test_cron_once.py`（附 --tb=short，禁用缓存）。仅将 `src/heagent/cron/scheduler.py` 临时注入回归（撤回修复或翻转判据），3 failed, 1 passed in 3.21s。恢复实现后 4 passed in 1.56s。

收口审查：通过。成功落账后删除中断，下次调度只补删除，回归通过。
