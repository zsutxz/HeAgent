---
type: epic
code: E80
parent: brief
slug: epic-80-crash-auto-resume
covers: ["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8"]
sources: ["docs/Goal-5/prd-crash-auto-resume/prd-crash-auto-resume.md", "docs/Goal-5/architecture-crash-auto-resume/architecture-crash-auto-resume.md", "docs/Goal-5/step-03-analyze-requirements/report.md", "todo/solutions/T-20261130-7_引擎切换评估.md"]
after: []
risk: medium
refined: true
status: done
---

# E80 · 主循环崩溃后自动续跑（默认关 / 首期 report）

## Description

主循环今天在「本进程首个新 run 启动」时把陈旧 `running` 快照**收尾为 FAILED**
（`src/heagent/agent/run_lifecycle.py:240-242` → `src/heagent/engine/container.py:295-330` →
`src/heagent/engine/store.py:223-289`），恢复只能由人显式点一次（GUI `src/heagent/gui/screens/runs.py:134`）。
本 epic 在这条既有收尾链上补一层**可选策略**：

- 默认 `RUN_AUTO_RESUME_ENABLED=false` / `MODE=off` ⇒ 收尾集合、日志、终态与 `error` 文案逐字零变化，无 run 被续跑。
- 开启后 `report` 档只产出「可续清单 + 重放起点 + 在途证据标注」且**零执行**；`resume` 档才复用既有
  `AgentLoop.resume()` / `resume_runtime.build_resume_state` 投递后台续跑。
- 可续判定只在收尾点求值一次：三信号全真（`status==RUNNING` / `updated_at` 闲置超阈 / `.alive` 心跳不新鲜）
  **且**快照无「已发 `tool_calls` 但缺对应结果」的在途证据；续跑对象只吃本次 sweep 产出，不二次扫盘。
- 重放起点三处可见：`run_started.details.trigger="auto"`、`RunContext.metadata["resumed_from_iteration"]`、
  一条 `run_auto_resume` WARNING。
- 事件 / 状态契约五不动；续跑自身失败写 FAILED 且 `error` 前缀 `auto-resume attempted:`，上限 1 次/进程启动。

## Outcome

默认配置下行为与今天逐字一致；开启 `report` 后在日志里能看到「哪些 run 可续、从哪个轮边界重放、为什么被拒」；
切到 `resume` 后崩溃的 run 会被自动续跑到最近轮边界，且三处证据可对账。

## Requirements

- **R1**（← 父 R1）默认配置下无任何 run 被自动续跑；陈旧收尾的收尾集合、日志行、终态与 `error` 文案与今天逐字一致。
- **R2**（← 父 R2）只有三信号全真且快照无在途工具证据时才进入续跑路径；其余按现状写 FAILED，判定在收尾点一次求值。
- **R3**（← 父 R3）续跑对象只来自本次 sweep 产出（`close_stale_runs_once` 的返回清单），不二次扫盘、不重发现 RUNNING。
- **R4**（← 父 R4）任一自动续跑都能从三处读到重放起点：`run_started.details.trigger="auto"`、`RunContext.metadata["resumed_from_iteration"]`、一条 `run_auto_resume` WARNING。
- **R5**（← 父 R5）事件与状态契约零破坏：无新 `RunEventKind`、`SCHEMA_VERSION="2"` 不变、`run_resumed` 未挪用、`RunStatus` 仍三档、旧快照夹具可加载并走通续跑。
- **R6**（← 父 R6）被新 run 取代或 `metadata["cancelled"]` 为真的 run 不被续跑；续跑自身失败写 FAILED 且 `error` 以 `auto-resume attempted:` 开头，同一 run 同进程上限 1 次、不重试。
- **R7**（← 父 R7）同一 run 在同一进程内最多一个执行者：投递前二次 `load` 确认 + 进程内「本进程已续集合」；两扫描器并发只有一个进入续跑。
- **R8**（← 父 R8）`report` 档只产出可续清单（`run_id` + 重放起点 + 在途证据标注）且零执行；`off` 档不构造扫描器、不新增日志行。

## Boundaries

- 不做无人介入的全自动恢复；不做跨进程 claim / run 级租约。
- 不动编排层崩溃语义（`src/heagent/engine/workflow_runner.py:134-150` 保持现状，两条语义并存并在文档写明）。
- 不做工具级幂等白名单、不新增 `RunStatus.CANCELLED`、不改快照文件格式与 `SCHEMA_VERSION`。
- 不修 resume 的会话整份覆盖缺陷（`session.save(base=None)`），只登记 `_bmad-output/open-items.md`。

## 已知的 Done when

- 默认配置下 `tests/test_run_store_stale_running.py` 全绿，且无任何 run 被续跑。
- 三信号组合表 + 在途证据两例由单测覆盖，只有全真且无在途证据的分支进入续跑路径。
- 事件黄金测试 + `tests/network/test_ws_event_contract.py` 全绿，旧快照夹具加载续跑通过。
- `report` 档在真机留下一行 `run_auto_resume` WARNING 与可续清单，run 终态仍 FAILED。
- `resume` 档续跑事件可见 `trigger="auto"` 与 `resumed_from_iteration`；失败例 `error` 前缀正确；两条 gap 已进台账。

## Notes（Decision 日志，追加式）

- `Decision: 2026-11-29` 取消态旁路标记**只读不写**：判定只认 `RunContext.metadata["cancelled"]` 为真即跳过，缺失/假值视为「判不到、按不可续处理」；本 goal 不实现写入侧，落盘形态进 `open-items.md`。
- `Decision: 2026-11-29` **不拆观测票**：在途证据门命中率实测不立项，只进 `open-items.md`。
- `Decision: 2026-11-29` 两个新配置键**进 config 白名单**（`whitelist()` 计数 `56 → 58`，判据 `tests/test_config_catalog.py:384`）；不加「二次确认」键，档位切换凭证就是 `mode` 本身。
- `Decision: 2026-11-29` 契约守卫落**新文件** `tests/test_auto_resume_contract.py`，不改 `tests/test_architecture_contracts.py`（既有 `FORBIDDEN_RUNTIME_IMPORTS` 已覆盖 `engine → agent`；该文件是并行 lane 的固定互撞点）。
- `Decision: 2026-11-29` 拆 **6** 条 entry：骨架第 5 条再劈成「契约判据 + 旧快照夹具」与「文档 + 缺口 + 真机承兑」，两者 `write_set` 不重叠故同批 `pr-4`；唯一 `hitl=true` 挂在后者。
- `Decision: 2026-11-29` 编号口径：epic `covers` 与 `brief.md` 信封都是 `R1–R8`（`brief.md` 前段那份 R1–R9 是 Step 01 的分析编号，已被信封取代，entry 只引用信封编号）。
- `Decision: 2026-11-29（80.3 收口订正上一条）` 取消态旁路标记**只读不写**：判定只认 `RunContext.metadata["cancelled"]` 的**真值**即跳过（含 `"false"` / `"no"` / `1` / `["x"]` 等解释不了的真值，一律落「判到取消」侧，fail-closed）；**键缺失或假值（`False` / `0` / `None`）= 没有取消标记 ⇒ 放行**——写入侧本 goal 不实现、标记天然常缺，若缺失也判「不可续」则本功能恒不触发、R2 直接失效（与 R6「**为真**的 run 不被续跑」及 80.4 规格一致）。取代标记 `superseded_by` 反之：只认非空字符串，其余形态当「无标记」（判不出取代就不判，续跑资格仍由 sweep 清单本身承载）。落盘形态进 `open-items.md`。
- `Decision: 2026-11-29（80.4 收口）` **`superseded_by` 的写入侧不做**（R6「被新 run 取代」半边标**未覆盖**，与 brief `R9`「取消场景未覆盖」同款处置）：按时间推断的任何定义都会误杀功能 —— 触发扫描的入口本身就是「某个新 run 的初始化」，故「同 workspace 下存在更晚 `started_at` 的 run」在触发时刻**恒真**（退一步限定「更晚且仍 RUNNING」同样恒真，那个新 run 定义上就是 RUNNING）；批量候选里第二条起还会被自己前面的同批 run 判成取代。可行信号只能是**显式动作**（同 `session_id` 的 `request_id` 幂等命中 / 提交时写 `metadata["superseded_by"]`），属新需求面。判定器只读口径（非空字符串 + 作为否决信号）保留并由 80.4 用例钉住；缺口登记（新增 A 号 + 四处计数 + 速读分组，状态 `frozen` + 裁定指针指本条）归 **80.6**。
- `Decision: 2026-11-29（80.6 重切，用户裁决「2 3」）` 原 80.6 把「文档 + gap 登记」与「真机承兑」装进同一条，唯一 `hitl` 使整条无法在 `auto` 下推进；`verify` 又用了字面 `grep -h run_auto_resume logs/*.log`——`logs/*.log` 的 `tool_call_started|completed` 会把命令原文写进 `target=` 回显，命中数随每次 grep 自增（实测 55 → 59），恒不可能归零。重切为两条：**80.6 = 文档同步 + 三条 gap 登记（`hitl=false`，判据 = 台账/文档守卫 + `mkdocs build --strict`）**、**80.7 = 真机 `report` 档承兑（`hitl=true`，判据改为带转义的精确 grep）**；两条同批 `pr-5`，`80.7.after=[6]` 只表达表序（真机承兑不消费文档产物）。三条 gap 的 A 号取 **A79–A81**（A68–A70 已被历史闭合/退役占用，`test_deferred_ledger.py` 的互斥断言当场判红）。
- `Decision: 2026-11-29（80.6 收口审查后追加 80.8）` 三处越界发现不在 80.6 的冻结写集内 ⇒ 按闭环标准在本 epic 追加 **80.8**（`hitl=false`、`after=[6]`）：① `docs/framework.md` 的 frame 索引摘要未含「自动续跑」；② `tests/test_fixtures_contract.py` 的数据域白名单硬编码三域（`ws_tls`/`contract_baselines`/`js`）⇒ 对 `tests/fixtures/tls/` 与 `run_snapshots/` **不设防**（实证：`tls/` 从未登记而该测试全绿）；其余 2 处 Medium + 5 处 Low 属 80.6 写集内，当轮落改（不进新 entry）。
- `Decision: 2026-11-29（80.8 收口审查后追加 80.9）` 80.8 的 entry 级收口审查给出 5 条 Low，其中 4 条在冻结 `write_set` 内当轮落改（点前缀域目录不可见 / README 子串判据可被散文假通过 / plan 行数笔误 / `域/` 形态收紧属显式严格），第 5 条（`docs/decisions/adr-0002-…` 与 `docs/decisions/README.md` 仍写「三条可执行判据」+ 三域）越出写集 ⇒ 按闭环标准在本 epic 追加 **80.9**（`hitl=false`、`after=[8]`、`pr-7`），ADR 以 Amendment 追加而非改写原决策叙述。
- `Decision: 2026-11-29（80.7 开工前追加 80.10）` **`report` 档可见性缺口**：80.7 的真机承兑判据（`grep -ahE ' WARNING \[heagent\.agent\.auto_resume\] run_auto_resume '` ≥1 行）在现实现下**恒不可达** —— `scan_once()` 只把结果写进内存 `last_report`，全文件仅三处 `logger.*`（`:262` 判定器降级 / `:322` resume 公告 / `:333` resume 失败），`report` 档零日志、零落盘、零事件 ⇒ epic `Done when` 的「`report` 档在真机留下一行 `run_auto_resume` WARNING 与可续清单」未交付。按闭环标准在本 epic 追加 **80.10**（`hitl=false`、`after=[9]`、`pr-8`）：`scan_once` 收尾打一条含清单与重放起点的 WARNING（`off` 档与空清单仍零日志），并同步 `docs/frame/agent.md` 的可见性小节。80.7 的真实前置因此变为「80.10 交付后再开工」。
- `Decision: 2026-11-29（80.10 收口审查，规格修订）` **80.10 的 `resumable` 栏撤掉 `in_flight=<tool>`**：`ResumeCandidate.in_flight_tool` 是 **bool**（`tests/test_auto_resume_scan.py:120` 钉 `is False`），带在途证据的候选按 AD-80-4 fail-closed **必然**落 `skipped` 而非 `resumable`，其工具 id 已由 `reason=in_flight_tool:<call_id>` 携带（`auto_resume.py:171`）⇒ 再拼一栏只会渲染成 `in_flight=True` 的噪声。票面 description 与 plan 的 Intent 同步为不带该栏的格式，实现在 `scan_once` 里只拼 `<run_id>@<iter>` 与 `<run_id>:<reason>` 两栏。
- `Decision: 2026-11-29（80.7 承兑完成）` **真机 `report` 档承兑已达成，`Done when` 的第 4 条满足**：真机 daemon 于 14:52:20 以 `RUN_AUTO_RESUME_ENABLED=true` / `MODE=report` 启动（`ws event=started address=192.168.2.226:9201 listener=external tls=ws auth=token`），14:52:33 起一条新 run 触发 `close_stale_runs_once()` 收尾播种快照 `92217cefa3484b66adc2cb3ee0f83d90`（idle 44.1h），14:52:34 产出 `WARNING [heagent.agent.auto_resume] run_auto_resume mode=report candidates=1 resumable=[92217cefa3484b66adc2cb3ee0f83d90@2] skipped=[]`；该快照终态 `failed`、`updated_at` 保持末次真实活动时刻、`.alive` 心跳已删。承兑后 `.env` 两行已注释回默认关（实测 `effective=off`）。由此**不**需要为「容器内无法承兑」另立替代 entry：本条的人工半场由宿主实际重启 daemon 完成，agent 侧只做取证、计划与还原。
