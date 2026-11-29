---
type: epic
code: E80
parent: brief
slug: epic-80-crash-auto-resume
covers: ["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8"]
sources: ["docs/Goal-5/prd-crash-auto-resume/prd-crash-auto-resume.md", "docs/Goal-5/step-03-analyze-requirements/report.md", "todo/solutions/引擎切换评估.md"]
after: []
risk: medium
refined: false
status: in-progress
---

# E80 · 主循环崩溃后自动续跑（默认关 / 首期 report）

## Description

主循环今天在「本进程首个新 run 启动」时把陈旧 `running` 快照**收尾为 FAILED**
（`src/heagent/agent/run_lifecycle.py:171` → `src/heagent/engine/container.py:295-319` →
`src/heagent/engine/store.py:223-289`），恢复只能由人显式点一次（GUI `src/heagent/gui/screens/runs.py:134`）。
本 epic 在这条既有收尾链上补一层**可选策略**：

- 默认 `RUN_AUTO_RESUME_ENABLED=false` / `MODE=off` ⇒ 收尾集合、日志、终态与 `error` 文案逐字零变化，无 run 被续跑。
- 开启后 `report` 档只产出「可续清单 + 重放起点 + 在途证据标注」且**零执行**；`resume` 档才复用既有
  `AgentLoop.resume()` / `resume_runtime.build_resume_state` 投递后台续跑。
- 可续判定只在收尾点求值一次：三信号全真（`status==RUNNING` / `updated_at` 闲置超阈 / `.alive` 心跳不新鲜）
  **且**快照无「已发 `tool_calls` 但缺对应结果」的在途证据；续跑对象只吃本次 sweep 产出，不二次扫盘。
- 重放起点三处可见：`run_started.details.trigger="auto"`、`RunContext.metadata["resumed_from_iteration"]`、
  一条 `run_auto_resume` WARNING。
- 事件 / 状态契约五不动：不新增 `RunEventKind`、不改 `SCHEMA_VERSION="2"`、不复用 `run_resumed`、
  不给 `RunStatus` 加值、不给快照加必填字段。
- 续跑自身失败写 FAILED 且 `error` 前缀 `auto-resume attempted:`，上限 1 次/进程启动。

## Outcome

默认配置下行为与今天逐字一致；开启 `report` 后在日志里能看到「哪些 run 可续、从哪个轮边界重放、为什么被拒」；
切到 `resume` 后崩溃的 run 会被自动续跑到最近轮边界，且三处证据可对账。

## Boundaries

- 不做无人介入的全自动恢复；不做跨进程 claim / run 级租约。
- 不动编排层崩溃语义（`src/heagent/engine/workflow_runner.py:134-150` 保持现状，两条语义并存并在文档写明）。
- 不做工具级幂等白名单、不新增 `RunStatus.CANCELLED`、不改快照文件格式与 `SCHEMA_VERSION`。
- 不修 resume 的会话整份覆盖缺陷（`session.save(base=None)`），只登记 `_bmad-output/open-items.md`。

## 已知的 Done when（Step 06 细化前）

- 默认配置下 `tests/test_run_store_stale_running.py` 全绿，且无任何 run 被续跑。
- 三信号组合表 + 在途证据两例由单测覆盖，只有全真且无在途证据的分支进入续跑路径。
- 事件黄金测试 + `tests/network/test_ws_event_contract.py` 全绿，旧快照夹具加载续跑通过。
- `report` 档在真机留下一行 `run_auto_resume` WARNING 与可续清单，run 终态仍 FAILED。
- `resume` 档续跑事件可见 `trigger="auto"` 与 `resumed_from_iteration`；失败例 `error` 前缀正确；两条 gap 已进台账。
