---
ticket: 15
title: "E88-S15 · 保证运行终态可靠交付"
baseline_revision: "b7b33470598aa6ae5d141715fdedae0985f8a869"
status: built
---

## Tasks & Acceptance

对应 E88 R12、Goal-6 R32，承接 88.14。

- [x] SSE 与 WS 实时订阅在事件窗口为 1 时收到唯一终态，在窗口为 2 时依次收到文本、唯一终态，再正常结束。上游失败沿用固定提示和 `ai_server_error`。
- [x] 抢占终态后仍能写入该终态。迟到的文本、工具调用与结果不改变事件序列、活动记录和运行详情。
- [x] 第 N+1 个未消费事件仍触发原背压恢复，掉队者退出，其他订阅者和重连窗口不受影响。

## Verification

`python -m pytest -q tests/network tests/test_http_agent_api.py`

2026-12-22 宿主实测 835 passed，1 条 Starlette 弃用告警。Ruff 检查与格式（638 文件）、mypy（257 文件）均通过。旧逻辑在恰满时为结束标记移除首条事件，容量 1 会丢终态，容量 2 会丢文本。迟到增量还会覆盖详情读取的最后一条事件，使错误码消失。回归用例分别断言完整顺序、结束、详情及越界行为。

## Implementation Notes

订阅队列为 `None` 单独预留一格，以原事件窗口限制广播。使用同步队列操作，不修改 asyncio 私有字段，不创建后台投放任务。仅拦截发布器的迟到增量，保留服务层终态写入路径。

单条审查通过。R1 核实 endpoints_run.py:102 与 ws_server.py:403 均按 subscriber_queue_size 建队。R2 用 b7b33470 源码副本运行 `python -m pytest -q tests/network/test_http_run_service.py tests/network/test_ws_e2e.py -k "full_window or only_the_end_marker"` 得到 5 项失败，当前实现 5 项通过。容量 1 保留 error，容量 2 保留 text 和 error，均以结束信号收尾。迟到回调后详情仍为 ai_server_error。
