# PRD · 主循环崩溃后自动续跑（默认关 / 首期 report）

- goal：`Goal-5`
- 来源：`brief.md`（原始需求 + 总结的需求）、`step-03-analyze-requirements/report.md`（AC1–AC12 / S1–S6 / O1–O5）、`step-02-brainstorm-options/report.md`（收敛轮 M1–M6）
- 状态：已写，待 Step 04 审批门放行

## 1 背景与问题

- 主循环 run 崩溃后，陈旧 RUNNING 由 `close_stale_runs_once` 三信号判死后**收尾为 FAILED**（`src/heagent/agent/run_lifecycle.py:171` → `src/heagent/engine/container.py:295-319`），恢复要人手动点一次。
- 唯一现成的 run 级 resume 消费方是 GUI（`src/heagent/gui/screens/runs.py:134`）；CLI `--resume` 是会话级（`src/heagent/cli/console.py:351-356`），HTTP/WS 无 run 级 resume。
- 同仓编排层已自动续跑（`src/heagent/engine/workflow_runner.py:134-150`）⇒ 两条崩溃语义并存，缺的只是主循环这一侧，且恢复起点不透明。

## 2 假设

- H1 默认关是前提：副作用不可逆，先给「看得见」再给「自动做」。**待验证**：开启 `report` 档跑一段时间，确认可续清单真被消费。
- H2 每次进程启动最多续跑 1 次/run 即够，不需要退避与重试循环。
- H3 工具侧既有 `run_id:call.id` 幂等缓存（`src/heagent/agent/tool_execution.py:221`）足以兜底「整轮重放必重复执行工具」的悲观预期。**待验证**：量「幂等记录已丢」的实际占比。

## 3 优先级

- **P0（必须）**：默认关时行为与今天逐字一致；三信号 + 在途证据门的可续判定；重放起点三件可见。
- **P1（本期做）**：`report` 档可续清单零执行；失败回落 `auto-resume attempted:` + 1 次上限；被取代 / 带旁路标记的 run 不复活。
- **P2（明确延后）**：多进程 claim/租约；工具级幂等白名单；resume 会话整份覆盖根治；`/api/runs` 增可续字段。

## 4 非目标

- 不解决多进程 claim/租约：跨进程仍只靠既有文件锁（`src/heagent/engine/container.py:378` `enable_file_locks=True`）加心跳兜底。
- 不追求无人介入：目标 = 省一次人工点击 + 必须看得见续了什么。
- 不动编排层崩溃语义：两条语义并存并写进文档，不在本期统一。
- 不做工具级幂等白名单、不新增 `RunStatus.CANCELLED`、不改快照格式与 `SCHEMA_VERSION`。
- 不在本 goal 内修 resume 的会话覆盖缺陷（`session.save(base=None)` 整份覆盖），只登记台账。

## 5 Requirements

- `P-R1` 默认配置下零行为变化：无 run 被续跑，收尾集合 / 日志 / 终态 / `error` 文案逐字一致（来源：step-03 AC1）
- `P-R2` 仅「三信号全真 + 快照无在途工具证据」才进入续跑路径，其余按现状写 FAILED（来源：step-03 AC2、AC4）
- `P-R3` 续跑对象只来自本次 sweep 产出，不二次扫盘（来源：step-03 AC3）
- `P-R4` 重放起点三件齐备：`run_started.details.trigger="auto"`、`RunContext.metadata["resumed_from_iteration"]`、一条 `run_auto_resume` WARNING（来源：step-03 AC5）
- `P-R5` 契约零破坏：无新 `RunEventKind`、`SCHEMA_VERSION` 不变、不挪用 `run_resumed`、`RunStatus` 仍三档、旧快照可续（来源：step-03 AC6；brief F6）
- `P-R6` 不复活 + 失败回落：被取代 / 带旁路取消标记即跳过；自身失败写 FAILED 且 `error` 前缀 `auto-resume attempted:`，上限 1 次/进程启动（来源：step-03 AC7、AC8；brief R9）
- `P-R7` 单一执行者：投递前二次 `load` 确认 + 进程内「已续集合」，单进程两扫描器只有一个进入续跑（来源：step-03 AC9）
- `P-R8` `report` 档产出可续清单（`run_id` + 重放起点 + 在途证据标注）且零执行；`off` 时不构造扫描器、不新增日志行（来源：step-03 AC12）

## 6 未决的产品决策

- `report` 档兑现场所：默认处置 = 首期仅日志 + `metadata`；`/api/runs` 增字段记「后续增强」不立项。
- 在途证据门默认「拒放行」的命中率：默认处置 = 先拒（最保守）；要覆盖率则先量「在途窗口占比」。
- 多进程验收口径：默认处置 = 降级为「单进程内唯一」，双跑记 `open-items.md`，不引入 `.claim`。

## 7 验收基线

- 准备：默认配置起进程，制造一个「停在执行中」的 run 并让心跳过期（闲置超 `RUN_STALE_IDLE_HOURS`）。
- 步 1：开关 `off` ⇒ run 收尾为 FAILED，日志与终态与今天逐字一致，无 `run_auto_resume` 行。
- 步 2：`true` + `MODE=report` ⇒ 一行 `run_auto_resume` WARNING + 可续清单，run 仍 FAILED，零执行。
- 步 3：`MODE=resume` 同盘面 ⇒ run 被续跑至最近轮边界，事件见 `trigger="auto"`、元数据见 `resumed_from_iteration`。
- 步 4：再种一次 provider 抛错的续跑 ⇒ 终态 FAILED、`error` 以 `auto-resume attempted:` 开头，同进程不重试第二次。
