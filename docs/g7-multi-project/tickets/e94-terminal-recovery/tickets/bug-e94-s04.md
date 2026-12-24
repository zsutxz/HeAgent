---
id: 4
type: bug
title: "E94-S04 · 修复交互输入保真与提交回归"
parent: e94-terminal-recovery
covers: [R19, R20]
after: [3]
refined: true
hitl: false
risk: medium
---

# E94-S04 · 修复交互输入保真与提交回归

## Description

编辑、采纳和提交保留原文，跨轮清除建议，异常回收监听，WS 图片可逐轮还原。

## Requirements

1. 历史退格后重新补全，精确唯一命令允许回看历史，行中 Tab 不跳位，Esc 后不吞普通键，粘贴保留 Unicode 连接符。
2. 验证本地建议编辑与跨轮清除，异常退出回收监听，保留原取消语义。
3. WS 连续两轮按独立帧数和字节核对 PNG、JPEG、1 MiB 边界与错误提示。

Verify: python -m pytest -q tests/test_chat_input.py tests/test_cli_run_prompt.py tests/test_slash.py tests/network/test_cli_ws_e2e.py tests/network/test_cli_event_hub.py

## References

- parent — docs/g7-multi-project/tickets/e94-terminal-recovery/e94-terminal-recovery.md
