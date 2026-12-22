---
title: "E88-S14 · 单独向客户端报告 AI 服务调用失败"
ticket: 14
baseline_revision: "fb5cc66c9f92623ad81afdbc48865a2d8c5fd6f7"
status: built
---

## Tasks & Acceptance

作为客户端开发者，我需要识别上游 AI 服务调用失败，才能单独提示用户并保留当前会话。对应 Goal-6 R32、E88 R12。

- [x] 执行器最终抛出 `ProviderError` 或子类时，运行进入 `failed`，仅发送一次 `error` 终态，包含 `error_code=ai_server_error`。
- [x] SSE、WebSocket 运行事件和进程内运行详情使用同一错误码。流式输出中断也能识别。
- [x] 提示使用固定文案，避免透传上游响应或密钥。非上游异常、取消、运行时限和正常完成沿用原协议。
- [x] 失败后仍可提交下一次运行。覆盖上游超时、普通异常、部分输出后失败及恢复。

## Verification

`python -m pytest -q tests/test_http_agent_api.py tests/network/test_ws_e2e.py tests/network/test_http_run_service.py tests/network/test_run_detail_endpoint.py tests/network/test_ws_event_contract.py tests/network/test_ws_protocol.py`

222 项通过。使用模拟上游和本地 HTTP、WebSocket 连接验证。

2026-12-22 在 `c488e660` 上补强 WS 断言后重跑上述六文件，223 passed，退出 0。`ruff check src tests scripts examples`、`ruff format --check src tests scripts examples`（638 文件）、`mypy src`（257 文件）均通过。

## Implementation Notes

- R1 对账通过。`http_server/service.py` 识别 ProviderError 及子类，错误码由事件传至详情。HTTP 用例覆盖唯一错误终态、固定文案、超时、恢复和普通异常。原计划没有冻结标记，按现有四项验收逐条复核，保留原始基线与历史结果。
- Medium 已修复。`tests/network/test_ws_e2e.py::test_ws_ai_server_error_after_partial_output` 现在核对首个错误前收到的文本及错误提示。R2 在临时副本移除 `publisher.text("partial")` 后，断言因空串与 partial 不符失败 1 项，删除副本后原用例 1 项通过。无未决 Critical。验证范围为客户端协议，不包含服务端日志内容。
