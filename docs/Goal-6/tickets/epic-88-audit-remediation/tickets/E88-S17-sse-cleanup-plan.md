---
ticket: 17
title: "E88-S17 · 释放首次消费前断开的 SSE 订阅"
baseline_revision: "84aecb3e5b0e1888a99288d811606a5d8427efa7"
status: built
---

## Tasks & Acceptance

承接 88.16，覆盖 E88 R12、Goal-6 R32 的 F05。

- [x] 在真实 Starlette 响应发送 `http.response.start` 时分别注入失败和取消。保留队列强引用，确认响应退出时 SSE 订阅及其待重放快照均已释放。
- [x] 限额为 1 时可立即重订阅，原运行继续并正常交付终态。重复释放不影响其他订阅者，正常结束后无残留。
- [x] 订正 WS 游标注释，保持限额、可选依赖加载和 WS 行为不变。

## Verification

`python -m pytest -q tests/network tests/test_http_agent_api.py`

基线在发送响应头时尚未启动生成器，断开后生成器的清理不会执行。旧队列仍占唯一名额，快照仍在，重订阅会收到 429。2026-12-23 宿主实测上述命令 845 通过，1 条 Starlette 弃用告警。`python -m pytest -q tests/network/test_http_run_service.py -k disconnect_before_first_sse` 在 84aecb3e 源码副本两项均因订阅残留失败，在当前实现两项均通过。`ruff check src tests scripts examples` 退出 1，endpoints_run.py:37 C901（16 > 15）。该轮未运行格式检查和 mypy。

2026-12-23 提取模块级 `_build_sse_response` 后复验。上述基线定向 2 项因订阅残留失败，当前实现 2 项通过。计划回归 845 通过，1 条 Starlette 弃用告警。`ruff check src tests scripts examples`、`ruff format --check src tests scripts examples`（638 文件）、`mypy src`（257 文件）均通过。

## Implementation Notes

在实时 SSE 的 ASGI 响应调用外层使用 `try/finally`，与生成器的 `finally` 共用同步幂等清理。仅移除本队列及对应的 `_pending_replays` 条目，保留登记时固定窗口和历史回放路径。

单条审查通过。R1 确认失败和取消时立即恢复名额，重复释放不会摘除新订阅。R2 持有旧队列强引用验证快照释放，旧实现与修复版的结果见上。未修改复杂度阈值。
