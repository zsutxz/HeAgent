---
title: "E94-S01 · 恢复服务端确认的中止终态"
ticket: 1
baseline_revision: 298a21284436e379118111d74c6ba043366c8c01
risk: high
status: built
---

# E94-S01 恢复服务端确认的中止终态

## Tasks & Acceptance

<frozen-after-approval>

1. 只记录服务端确认的取消和三类超时原因，保持关停、无证据中断与已完成、失败记录的语义。
2. 在原项目按运行 ID 恢复，兼容显式取消旧标记。回查不写盘、不触发模型。
3. 验证内存淘汰及新服务实例通过 HTTP 回查，覆盖 AC07、AC11。

</frozen-after-approval>

## Verification

`python -m pytest -q tests/network/test_terminal_recovery.py tests/network/test_run_detail_endpoint.py`

## Implementation Notes

单一写集共用历史详情投影，无其他可并行条目。

入口注册超时写入回调，服务层确定归因后在公开终态前写入。持执行锁复核原 ID、落盘根和状态，仅在 running 快照添加时限元数据。历史投影优先保留已有完成和失败，旧记录只认布尔取消标记。持久化失败只保留实时结果并记录警告。

验证实测 51 通过。隔离副本禁用取消标记投影后 legacy 组 1 红 5 绿，原版 6 绿。Ruff、格式、mypy、Bandit 通过。

只读收口审查 R1 规格和 R2 反证通过，无必须整改项。

Step 07 补充维护、锁、时限、异 ID 等验证后，计划命令 59 通过。见同 Epic 三审报告。
