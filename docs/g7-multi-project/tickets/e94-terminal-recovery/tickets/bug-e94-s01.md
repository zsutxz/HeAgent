---
id: 1
type: bug
title: "E94-S01 · 恢复服务端确认的中止终态"
parent: e94-terminal-recovery
covers: [R15, R17, R18]
after: []
refined: true
hitl: false
risk: high
---

# E94-S01 · 恢复服务端确认的中止终态

## Description

淘汰和重启后按原 ID 只读恢复可信的取消与超时终态，无证据不推断。

## Requirements

- G7-R1：首帧后取消，历史 GET 显示 cancelled；旧快照显式取消标记可读，保留可信完成或失败。
- G7-R2：请求、空闲及工具超时后返回 timed_out 和对应原因。关停及无标记中断不推断。
- 淘汰和重新构建服务后重复 GET 原 ID，验证项目与零新增执行。

Verify: python -m pytest -q tests/network/test_terminal_recovery.py tests/network/test_run_detail_endpoint.py，覆盖取消、三类超时、关停、普通中断、历史兼容、项目归属和重复 GET。

## References

- parent — docs/g7-multi-project/tickets/e94-terminal-recovery/e94-terminal-recovery.md
