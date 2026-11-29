---
title: "E81-S07 · 续跑与前台 run 的 workspace 互斥（A79 下半）"
ticket: 7
status: blocked
blocked_at: "2026-11-29"
blocked_reason: "票面的 workspace 互斥闸门与触发点自相矛盾：sweep 由前台 run 的 init_new_run 触发 ⇒ 该前台 run 必然在执行中，严格按「前台 run 已在同一 workspace 执行则不并发进入」实现会让 resume 档永远 workspace_busy（实测 test_auto_resume_failure_does_not_disturb_the_new_run 转红 = 自动续跑整体失效）。需在两种形态里裁决：A) 豁免「触发本次 sweep 的那个 run」（保持并发，违背 R2 字面）；B) 把续跑排到触发 run 结束之后（真正的 run 串行，需改调度点）。"
---

# E81-S07 · 续跑与前台 run 的 workspace 互斥（A79 下半）

## 为什么 blocked（不是实现失败，是规格自相矛盾）

按票面实现到一半时，判据立刻暴露出**触发点与闸门互斥**：

- 票面要求：`mode=resume` 下续跑进入执行面前取 workspace 粒度互斥，「**前台 run 若已在同一 workspace
  执行则不并发进入**」并记 `reason=workspace_busy`。
- 现实：续跑的**唯一触发点**是 `run_lifecycle.init_new_run`（`close_stale_runs_once` 之后投递），也就是
  **一个前台 run 刚刚启动的那一刻**。⇒ 后台续跑开始执行时，那个触发它的前台 run 必然仍在跑（它正是
  当前这次 `run()`/`run_stream()`）。
- 于是「前台 run 在执行 ⇒ 跳过」这条闸门在**每一次真实触发**上都会命中：`resume` 档变成
  永远 `workspace_busy`、一条 run 都不会被续 = **自动续跑整体失效**（比 A79 的「续两遍」更糟）。

**实测证据**：按该形态实现后

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_contract.py -q
FAILED tests/test_auto_resume_contract.py::test_auto_resume_failure_does_not_disturb_the_new_run
```

该用例的语义是「后台续跑的失败不得影响触发它的那个新 run」——它转红即「后台续跑根本没跑起来」。
同一轮里 `tests/test_auto_resume_claim.py::test_two_processes_resume_the_run_exactly_once` 的败者也从
`cross_process_claimed` 变成 `workspace_busy`（跨进程那一层被更外层的 workspace 闸门先挡下），说明这条
闸门确实在最外层、也确实会挡住「本该执行」的那一次。

已回退该形态的源码改动（工作树回到 `42e41128` 的干净状态，26 条相关判据全绿），未提交任何半成品。

## 两种可选形态（需裁决，二选一）

**A. 豁免「触发本次 sweep 的那个 run」**

- 做法：`_schedule_auto_resume` 记录 `owner_task = asyncio.current_task()`，workspace 闸门忽略这个 task；
  其它前台 run 仍会挡下续跑（同进程第二个 run、以及跨进程 workspace 文件锁那一面保留）。
- 优点：改动小（`run_lifecycle.py` + `auto_resume.py` + 测试），不碰调度点；续跑仍与**触发者**并发。
- 代价：**违背 R2 字面**（「后台续跑与前台 run 不并发改同一 workspace」）—— A79 下半描述的正是
  「二者可同时改同一批文件或执行 shell」，A 只把范围缩小到「其它前台 run」，最危险的那一对（触发者
  与续跑）仍在并发。

**B. 把续跑排到触发 run 结束之后（真正的 run 串行）**

- 做法：`init_new_run` 只做 sweep、把清单挂起；续跑在一次 run 的**终结**点（`finish_run` /
  `on_run_failed`，或 `AgentLoop` 的 run 生命周期外层）才投递。等价于「同 workspace 一次只跑一条 run」。
- 优点：真正满足 R2 / A79 下半的意图；`workspace_busy` 退化成异常路径（正常流程不会命中）。
- 代价：改动面跨出本 entry 的 `write_set`（`run_lifecycle.py` 的终结三处 + 可能需要 `loop.py` 的
  run 生命周期外层），要重切 `write_set`；且语义变化可观察（续跑延后到「下一次 run 结束」，
  若进程此后不再跑任何 run，续跑要等到下一次启动 —— 需确认这是可接受的可用性代价）。

## 若裁决 B 需要同步的信息

- `write_set` 追加：`src/heagent/agent/run_lifecycle.py` 已有的三处终结（`finish_run` / `on_run_failed` /
  取消路径）与可能的 `src/heagent/agent/loop.py`；
- `mode=report` / `off` 档仍须零行为变化（清单仍由 sweep 产出、`report` 档仍只列不跑）；
- 判据要覆盖「续跑确实在触发 run 结束之后才开始」（时序判据，靠事件/日志顺序断言，
  不能只断言 `workspace_busy` 不出现）。
