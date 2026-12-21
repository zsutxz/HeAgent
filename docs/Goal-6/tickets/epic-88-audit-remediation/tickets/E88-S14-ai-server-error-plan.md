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
