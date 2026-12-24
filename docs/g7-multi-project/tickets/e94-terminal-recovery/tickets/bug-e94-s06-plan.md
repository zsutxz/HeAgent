---
title: "E94-S06 · 剪贴板目录解析失败后保留草稿"
risk: medium
ticket: 6
created: 2026-12-24
baseline_revision: 81e83ad7a04628614c9200d5ad0346abf0f04f1d
status: built
---

<frozen-after-approval>

## Intent

剪贴板目录指向循环链接时提示失败并保留原文，后续编辑与提交可用。

## Code Map

chat_input.py 的 edit 调用 save_clipboard，test_chat_input.py 缺循环链接覆盖。

## Tasks & Acceptance

循环链接粘贴失败提示 [图片]，保留草稿与光标，续编提交“草新稿”。正常粘贴核对路径及 PNG 字节。

## Design Notes

仅将 resolve() 的 RuntimeError 转为 ValueError，复用既有异常处理。 本轮撤销并行授权，单票串行复验。

</frozen-after-approval>

## Verification

```sh
python -m pytest -q tests/test_chat_input.py tests/test_cli_run_prompt.py tests/test_slash.py tests/network/test_cli_ws_e2e.py tests/network/test_cli_event_hub.py
ruff check src/heagent/cli/chat_input.py tests/test_chat_input.py
ruff format --check src/heagent/cli/chat_input.py tests/test_chat_input.py
mypy src/heagent/cli/chat_input.py
```

## Plan Change Log

隔离旧工作区错误计划，按实际 HEAD 新建。

## Implementation Notes

旧实现循环链接触发 RuntimeError，正常对照通过。修复后 97 项通过，Ruff、格式与源码 mypy 通过。

## Review Triage Log

单条 R1、R2 通过，无遗留发现。
