---
ticket: 16
title: "E88-S16 · 在登记订阅时固定重放窗口"
baseline_revision: "53dbd3386af5f0e24f4c5144306c368bef603458"
status: built
---

## Tasks & Acceptance

对应 E88 R12、Goal-6 R32，承接 88.15。SSE 和 WS 均验证容量 1、2。

- [x] 登记前已有文本，首次消费前写入终态。按登记时的窗口交付文本，再交付唯一终态，序号连续并正常结束。
- [x] 登记后才发布首条文本，消费首条后再发布终态。已消费事件不占实时配额，恰满仍按序交付。
- [x] 保留游标过滤、终态重连及真实溢出的背压恢复行为。

## Verification

`python -m pytest -q tests/network tests/test_http_agent_api.py`

旧实现在首次消费时读取滚动窗口，登记时可见的文本可能已被挤出。登记后发布的文本也可能从重放路径交付，副本仍占用实时队列，导致提前触发背压。用受控发布顺序覆盖两种情况。

2026-12-22 宿主实测 843 passed，1 条 Starlette 弃用告警。`python -m pytest -q tests/network/test_http_run_service.py tests/network/test_ws_server.py -k replay_is_fixed_at_registration` 在 53dbd338 源码副本 8 失败，当前实现 8 通过。Ruff 检查、格式与 mypy 均通过。

## Implementation Notes

登记成功时同步保存事件元组和当时的终态标志，首次消费取用对应快照。后续事件仅经原实时队列交付，沿用 88.15 的容量限制及结束标记。快照生命周期随订阅管理。

单条审查通过。登记快照以队列为弱键，取用后删除。R1 与 R2 均符合验收，容量 1 两种时序均收到连续序号 1、2。
