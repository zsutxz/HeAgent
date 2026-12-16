---
title: "E88-S01 · 同一执行键只有一个持有者"
ticket: 1
status: built
baseline_revision: "bd8efaccc45fdc233998be647534369ccf047b9c"
---

# E88-S01 · 同一执行键只有一个持有者

<frozen-after-approval>

## Tasks & Acceptance

1. 修改 `src/heagent/engine/ledger.py`。开启文件锁后双实例 20 轮及双进程竞争每轮恰好一次成功，续租与完成交错时终态不回退。
2. 在 `tests/test_ledger_claim.py` 补充回归，验证目标行为与失败分支。外部环境验证按增量 PRD 单列。

## Verification

`python -m pytest -q tests/test_ledger_claim.py`

</frozen-after-approval>

## Implementation Notes

`python -m pytest -q tests/test_ledger_claim.py`（附 --tb=short，禁用缓存）。仅将 `src/heagent/engine/ledger.py` 还原到本条前版本，8 failed in 9.60s。恢复实现后 8 passed in 8.46s。

`python -m pytest -q tests/test_ledger_claim.py`（附 --tb=short，禁用缓存）。仅将 `src/heagent/engine/ledger.py` 临时注入回归（撤回修复或翻转判据），9 failed in 15.62s。恢复实现后 9 passed in 8.53s。

收口审查：通过。重复取消与写失败交错曾有 2 红，改为等待线程结束、记录错误并保留取消，复跑 11 passed。过期租约持有者隔离及锁原语取消边界需专项处理。
