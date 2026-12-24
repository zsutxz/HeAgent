---
id: 5
type: bug
title: "E94-S05 · 维护旧取消快照时保留项目归属"
parent: e94-terminal-recovery
covers: [R15, R17, R18]
after: [1]
refined: true
hitl: false
risk: high
---

# E94-S05 · 维护旧取消快照时保留项目归属

## Description

旧快照缺工作区字段，服务目录不同，陈旧维护后仍能在原项目按原 ID 重复回查取消，明确外项目仍拒绝。

## Requirements
旧快照无工作区、服务目录与项目不同，陈旧维护后取消状态可重复查询。显式外项目仍拒绝。

Verify: python -m pytest -q tests/network/test_terminal_recovery.py tests/network/test_run_detail_endpoint.py

## References

- parent — docs/g7-multi-project/tickets/e94-terminal-recovery/e94-terminal-recovery.md
