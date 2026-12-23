---
id: 2
type: story
title: "E94-S02 · 技能候选、多行输入与图片收发"
parent: e94-terminal-recovery
covers: ["R19"]
after: []
refined: true
hitl: false
risk: medium
---

# E94-S02 · 技能候选、多行输入与图片收发

来源为 [TODO 收集池](../../../../../todo/todo.md) 的 T-20261223-1，包含合并的 T-20261223-2 和 T-20261223-3。对应 R19，追踪见 [E94 说明](../e94-terminal-recovery.md)。

## Requirements

1. 给定磁盘技能与命令，输入 / 时分层展示，输入非连续字符时显示匹配项，Tab 可补全并保留原命令。
2. 给定交互终端，换行或粘贴多行后按 Enter，作为一个提示词提交。粘贴剪贴板图片后可编辑本地引用。
3. 给定 CLI WS 旁路，显式发送工作区图片时客户端能还原图片，越界、过大、无通道时给出提示。

Verify: python -m pytest -q tests/test_chat_input.py tests/test_slash.py tests/test_cli_run_prompt.py tests/network/test_cli_event_hub.py tests/network/test_cli_ws_e2e.py
