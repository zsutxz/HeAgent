---
title: "E94-S05 · 维护旧取消快照时保留项目归属"
risk: high
ticket: 5
created: 2026-12-24
baseline_revision: 5dc3867b83c3db22cc9df126c7e08859f41f49e8
status: built
---

<frozen-after-approval>

## Intent

旧快照缺工作区字段，服务目录不同，陈旧维护后仍能在原项目按原 ID 重复回查取消，明确外项目仍拒绝。

## Code Map

store.py 的 RunStore.close_stale_running 负责陈旧维护。test_terminal_recovery.py 缺少异目录旧快照归属回归。

## Tasks & Acceptance

维护后按原 ID 连查两次均为 cancelled，查询无副作用。显式外项目 workspace_root 或 state_root 仍返回 404。普通保存仍写入默认工作区。

## Design Notes

仅维护时依据 model_fields_set 排除原缺失的 workspace_root，保留显式归属及原子写入。 本轮撤销并行授权，单票串行复验。

</frozen-after-approval>

## Verification

```sh
python -m pytest -q tests/network/test_terminal_recovery.py tests/network/test_run_detail_endpoint.py tests/test_run_store_stale_running.py
ruff check src/heagent/engine/store.py tests/network/test_terminal_recovery.py
ruff format --check src/heagent/engine/store.py tests/network/test_terminal_recovery.py
mypy src/heagent/engine/store.py
```

## Plan Change Log

隔离旧工作区错误计划，按实际 HEAD 新建。

## Implementation Notes

旧实现两项失败，缺字段时取消详情返回 404，仅有 state_root 时写入错误工作区。修复后 88 项通过，Ruff、格式与源码 mypy 通过。

## Review Triage Log

单条 R1、R2 通过，无遗留发现。
