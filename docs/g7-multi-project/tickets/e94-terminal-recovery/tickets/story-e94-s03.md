---
id: 3
type: story
title: "E94-S03 · 下一条提示词预览与采纳"
parent: e94-terminal-recovery
covers: ["R20"]
after: [2]
refined: true
hitl: false
risk: medium
---

# E94-S03 · 下一条提示词预览与采纳

来源为 [TODO 收集池](../../../../../todo/todo.md) 的 T-20261223-4。对应 R20，追踪见 [E94 说明](../e94-terminal-recovery.md)。

## Requirements

1. 给定成功完成的一轮对话，打开下一次输入时根据本轮问题及回答提供可编辑预览。
2. 给定预览，按 Tab 采纳，Enter 才提交。直接输入或执行斜杠命令时不混入建议。
3. 给定中断、失败或会话清空，下一次输入不沿用旧建议。

Verify: python -m pytest -q tests/test_chat_input.py tests/test_slash.py tests/test_cli_run_prompt.py tests/network/test_cli_event_hub.py
