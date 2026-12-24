---
id: 6
type: bug
title: "E94-S06 · 剪贴板目录解析失败后保留草稿"
parent: e94-terminal-recovery
covers: [R19]
after: [4]
refined: true
hitl: false
risk: medium
---

# E94-S06 · 剪贴板目录解析失败后保留草稿

## Description

剪贴板目录指向循环链接时提示失败并保留原文，后续编辑与提交可用。

## Requirements
剪贴板目录解析异常须显示提示、保留草稿并允许继续编辑提交。

Verify: python -m pytest -q tests/test_chat_input.py

## References

- parent — docs/g7-multi-project/tickets/e94-terminal-recovery/e94-terminal-recovery.md
