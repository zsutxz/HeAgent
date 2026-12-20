---
id: 10
type: bug
title: "E89-S10 · 核对启停操作的原始相对路径"
parent: epic-89-context-rules
covers: [R1, R4, R7]
after: [8]
refined: true
hitl: false
risk: high
---

# E89-S10 · 核对启停操作的原始相对路径

## Description

快照与目录的唯一匹配原名不同时拒绝操作。双向空白变化、歧义、目标消失和系统来源关闭时状态文件均不变。唯一双空格文件仍可正常启停。

## Requirements

- 双向空白改名后拒绝启停，既有状态文件逐字节不变，无文件时不得创建。
- 任一侧歧义、目标消失或系统来源关闭时拒绝写入。
- 唯一双空格原名允许启停，持久化原名并核对下一请求。

Verify: python -m pytest -q tests/test_context_rules_controls.py tests/test_context_rules.py tests/test_context_loader.py

## References

- parent — docs/Goal-6/tickets/epic-89-context-rules/epic-89-context-rules.md

## Notes

- F03，比较实际落盘状态，保留 D03。
