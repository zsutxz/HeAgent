---
title: "E88-S11 · 长任务续租"
ticket: 11
baseline_revision: "9eacd895748297b80c9815c63d894b42637acb56"
status: built
---

<frozen-after-approval>

## Tasks & Acceptance

成功续租同步刷新活动时间，超六小时的重叠任务保留终态，仍清理陈旧任务。

## Verification

`python -m pytest -q tests/test_cron_overlap.py tests/test_cron_once.py`

</frozen-after-approval>

## Code Map

["src/heagent/cron/jobs.py", "src/heagent/cron/scheduler.py", "tests/test_cron_overlap.py", "README.md"]

## Implementation Notes

R6（medium）修复。台账续租成功后，调度器在线程中调用 `JobStore.touch_run`，在文件锁内只刷新仍登记的当前运行。`last_started` 和最近完成结果保持不变。写入异常记入日志，下一轮继续续租。README 的 `cron status` 已补充 `interrupted`。

受控时间测试覆盖六小时边界、陈旧记录清理、重叠长任务收尾和迟到心跳。调度器接线测试覆盖真实台账成功续租及后续返回 `None` 停止续租。

`python -m pytest -q tests/test_cron_overlap.py tests/test_cron_once.py` 通过，17 passed。受控时间测试在 `TZ=Asia/Shanghai` 下也通过。三个 Python 文件均通过 Ruff 检查和格式校验。

## 收口审查

R1/R2 通过。17 项通过，移除 touch_run 后接线测试失败，恢复后转绿。
