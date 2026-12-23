---
title: "E94-S03 · 下一条提示词预览与采纳"
ticket: 3
baseline_revision: f246811347330312e919afc87e83e30b806082f9
risk: medium
status: done
---

# E94-S03 · 下一条提示词预览与采纳

## Tasks & Acceptance

在 `tests/test_chat_input.py` 编写用例，在 `cli/slash.py` 和 `cli/chat_input.py` 实现交互，接入 `cli/interactive.py`。

1. 给定成功完成的一轮对话，打开下一次输入时根据本轮问题及回答提供可编辑预览。
2. 给定预览，按 Tab 采纳，Enter 才提交。直接输入或执行斜杠命令时不混入建议。
3. 给定中断、失败或会话清空，下一次输入不沿用旧建议。

## Verification

`python -m pytest -q tests/test_chat_input.py tests/test_slash.py tests/test_cli_run_prompt.py tests/network/test_cli_event_hub.py`

## Review & Acceptance

只在收到 done 且有回答时，根据本轮提示与回答用本地规则生成建议，不新增模型请求。修复长中文建议截断，验证 80 列预览、空 Enter、Tab 采纳、普通输入和未完成流。Linux 伪终端验证采纳后可继续编辑。

2026-12-23 联合回归 309 项通过。Ruff 检查变更 Python 文件通过，mypy 检查三个 CLI 模块通过。

```sh
python -m pytest -q tests/test_chat_input.py tests/test_slash.py tests/test_cli_run_prompt.py tests/network/test_cli_event_hub.py tests/network/test_cli_ws_e2e.py tests/test_architecture_contracts.py tests/test_cli.py tests/test_context_rules.py tests/test_cli_http_lifecycle.py tests/test_patch_targets_resolve.py tests/network/test_terminal_recovery.py
```
