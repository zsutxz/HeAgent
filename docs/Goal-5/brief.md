# 崩溃后续跑：run 自动恢复（引擎评估自研补齐项）

## 原始需求（Original Request）

根据 e:\AI\HeAgent\todo\solutions\引擎切换评估.md,新开goal.

## 总结的需求（Derived Requirements）

**来源**：`todo/solutions/T-20261130-7_引擎切换评估.md` 的「结论＝两层均不换」与「自研补齐建议」第一条（主循环崩溃后自动续跑，经验值 1–2 人日）。评估文档本身不换引擎，本 goal 只做它遗留的唯一可执行缺口。
**证据文件**：`docs/Goal-5/step-01-market-research/report.md`（代码事实行号 + 外部出处 URL 均在该报告）。

### 事实（代码实测，行号见 Step 01 报告）

- F1 陈旧 RUNNING 的处置是「收尾为 FAILED」：`run_lifecycle.py:171` → `container.py:295-319` → `store.py:223-289`；判据三信号（`status==RUNNING` + `updated_at` 闲置超阈 + `<run_id>.alive` 心跳不新鲜），阈值 `RUN_STALE_IDLE_HOURS` 默认 6h（`config/__init__.py:270`，0=禁用）。
- F2 恢复能力已存在但需显式调用：`AgentLoop.resume(run_id)`（`loop.py:294`），FAILED 快照亦可恢复（`agent/resume_runtime.py`）。
- F3 run 级 resume 的唯一现成消费方是 GUI（`gui/screens/runs.py:134`）；CLI `--resume` 是会话级（`cli/console.py:351-356`）；HTTP/WS 无 run 级 resume。
- F4 编排层已自动续跑：`engine/workflow_runner.py:134-150`（盘上 RUNNING→PENDING 再驱动）。
- F5 存储层状态只有 running/completed/failed（`engine/context.py:38-50`）；`cancelled`/`timed_out` 只在 HTTP 协议层（`network/http_protocol.py:211-222`），取消终态不落盘。
- F6 事件开集含 `run_resumed`，但该 kind 的语义是「暂停后恢复」（`agent/message_ports.py:114`）；`SCHEMA_VERSION="2"`（`events/protocol.py:30`）。
- F7 跨进程文件锁默认开启（`container.py:378`），无 run 级租约/所有者标记。

### 假设（需裁决，见开放问题）

- A1 默认值取保守：自动续跑**默认关闭**。
- A2 每次进程启动最多自动续跑 1 次/run，不无限重试。
- A3 不为幂等做工具白名单，改为在事件/日志里显式标注「从哪个轮边界重放」。

### 需求陈述（可验证）

- **R1 可续判定**：仅当「快照 `status == running`」+「`updated_at` 闲置 > `RUN_STALE_IDLE_HOURS`」+「`<run_id>.alive` 不新鲜」三信号全真时允许自动续跑；缺一即按现状收尾 FAILED。验收：单测覆盖三信号组合，只有全真分支进入续跑路径。
- **R2 默认行为不回归**：开关关闭时，陈旧收尾的行为、日志文案、终态与今天逐字段一致；默认配置下无任何 run 被自动续跑。
- **R3 单一执行者**：同一 `run_id` 任一时刻最多一个执行者；续跑前必须重新载入快照二次确认（`status` 仍 running、心跳仍不新鲜），并留下可判读的「谁在续」记录。验收：并发两进程扫描同一 run 目录的用例中只有一个进入续跑，另一个跳过并记录原因。
- **R4 失败回落**：自动续跑自身失败时写 `FAILED` 终态，`error` 与日志注明「auto-resume attempted」；上限 1 次/启动，不进入重试循环。验收：注入 provider 抛错的用例断言终态 FAILED + `error` 含标记。
- **R5 副作用可见**：续跑必须从最近轮边界快照开始，并在事件或日志中显式标注重放起点（如 `resumed_from_iteration=N`），不允许静默重放。
- **R6 事件契约零破坏**：不新增 `RunEventKind`、不改 `SCHEMA_VERSION`、**不挪用 `run_resumed`**（该 kind 绑定 pause/unpause 语义）；沿用既有 `run_started` + `details` 标记（`resume: true` 已存在，另加可区分的触发来源），保证下游能判「自动续跑 vs 用户新提交」。验收：事件黄金测试 + `tests/network/test_ws_event_contract.py` 全绿。
- **R7 与显式 resume 的关系**：自动续跑只是 `resume()` 的**触发策略**，复用 `resume_runtime.build_resume_state`，不复制重建逻辑；显式 resume 优先，自动任务发现该 run 已被显式续跑时让位。
- **R8 快照兼容**：`<run_id>.json` / `<run_id>.alive` 文件格式与字段不改；新增元数据只允许进 `RunContext.metadata`（旧快照缺该键须有默认值）。验收：旧版快照夹具加载续跑通过，`RunSnapshot` 无新必填字段。
- **R9 取消/被取代不复活**（受限）：可判定「已被新 run 取代」时必须跳过；「用户取消」因当前不落盘（F5）只能先做前置裁决，实现上以旁路标记/`metadata` 为准，不新增存储层状态值。验收：取代场景断言旧 run 不被续跑；取消场景在取消态落盘结论前标为**未覆盖**。

### 开放问题（各带默认处置建议）

1. 默认开还是默认关？→ 默认**关**（副作用不可逆）。
2. 触发时机：进程启动即扫描，还是沿用维护窗口？→ 默认**沿用 `close_stale_runs_once` 的调用点改造**，续跑放后台任务，不阻塞主流程。
3. 次数上限与退避？→ 默认**1 次/进程启动**，不退避。
4. 工具幂等白名单/幂等键？→ 默认**不做**，以 R5 的显式标注替代。
5. 存储层加 `CANCELLED`？→ 默认**不加**（触碰快照兼容契约），改旁路标记，可行性交 Step 03。
6. 编排层是否也受同一开关约束？→ 默认**不动编排层**，口径下移另议。
7. 是否引入 run 级 claim/租约？→ 默认**先不引入**，但 R3 保留「续跑前二次确认」。

## 用户补充（User Responses）

- 2026-11-29「按推荐」（Step 02 轮 0）⇒ 方向 A + 立场 `Creative Partner` + 技法批次 Pre-mortem → 最小可行契约。
- 2026-11-29「按默认」（Step 02 轮 1 主追问）⇒ 保守一侧：省一次人工点击但必须可见；默认开关 `off`，首期 `report`。
- 原文逐条见 `progress.md` 决策日志。

## 目标与产出

### Requirements

- `R1` 默认配置下无任何 run 被自动续跑，陈旧收尾的集合 / 日志 / 终态 / `error` 文案与现状逐字一致（来源：PRD §5 P-R1）
- `R2` 只有三信号全真且快照无在途工具证据时才进入续跑路径，其余按现状写 FAILED（来源：PRD §5 P-R2）
- `R3` 续跑对象只来自本次 sweep 产出，不二次扫盘（来源：PRD §5 P-R3）
- `R4` 任一自动续跑都能从三处看到重放起点：`details.trigger="auto"`、`metadata["resumed_from_iteration"]`、一条 `run_auto_resume` WARNING（来源：PRD §5 P-R4）
- `R5` 事件与状态契约零破坏：无新 `RunEventKind`、`SCHEMA_VERSION="2"` 不变、`run_resumed` 未被挪用、`RunStatus` 仍三档、旧快照夹具可加载续跑（来源：PRD §5 P-R5）
- `R6` 被新 run 取代或带旁路取消标记的 run 不被续跑；续跑自身失败写 FAILED 且 `error` 以 `auto-resume attempted:` 开头，上限 1 次/进程启动（来源：PRD §5 P-R6）
- `R7` 同一 run 在同一进程内最多一个执行者：投递前二次 `load` 确认 + 进程内已续集合（来源：PRD §5 P-R7）
- `R8` `report` 档只产出可续清单且零执行；`off` 档不构造扫描器、不新增日志行（来源：PRD §5 P-R8）

### Requirements · E81 增量（R9–R14，2026-11-29 重切）

> 来源 = E81 epic 文件（`tickets/epic-81-auto-resume-hardening/epic-81-auto-resume-hardening.md`）的 Requirements；
> 编号映射 **信封 `R9–R14` ≡ E81 文件内 `R1–R6`**（epic 内编号是本地别名，入口只认本段编号）。

- `R9 ≡ E81-R1` 同一 run 在**任意进程**下最多一个执行者：CLI 与 GUI/daemon 同时启动时只被续跑一次，被挡下的一方留可检索 `reason`（来源：台账 A79 上半）
- `R10 ≡ E81-R2` 续跑与前台 run 真正串行：前台 run 执行期间不并发进入续跑，被挡候选回灌待下次投递（来源：台账 A79 下半，用户裁决「形态 B」）
- `R11 ≡ E81-R3` 续跑**不拥有会话文件**：入口屏蔽 `session_id` 并存，快照续跑不得整份覆写既有会话（来源：台账 A80）
- `R12 ≡ E81-R4` 取消与退出不留悬空任务：`_resume_all` 被取消时 `shield` 摘标记并留汇总行；daemon / GUI / `http-server` 退出走**有界 drain**（逐个 `cancel()` + 有界等待），单次 `heagent run` 走 **settle**（不取消、不设超时，等批次自然跑完再退出）（来源：台账 A82 / A86）
- `R13 ≡ E81-R5` 可见性与可重算：`resume` 档收尾一条汇总 WARNING；`report` 档清单可由只读入口 `heagent runs auto-resume` 重出同一份（来源：台账 A83）
- `R14 ≡ E81-R6` 顺序依赖消除：`close_stale_runs_once()` 先于 `prune_runs_once()` 求值，陈旧且超保留期的 running 快照仍进清单（来源：台账 A84）

### Requirements · E82–E83 增量（R15–R22，2026-12-01 重切）

> 来源 = E82 / E83 的 epic 文件；编号映射 **信封 `R15–R18` ≡ E82 内 `R1–R4`**、**信封 `R19–R22` ≡ E83 内
> `R1–R4`**（epic 内编号是本地别名，入口只认本段编号）。

- `R15 ≡ E82-R1` 新增 `GET /api/runs/{run_id}` 只读详情：一次 GET 读到 `status` + 终态 `answer` / `error` +
  `live` 标记；不建订阅、不占 in-flight / WS 名额、不写快照、不改 run 状态（来源：`network/http_protocol.py` 的 `RunDetailResponse`、`network/http_server/service.py` 的 `run_detail`）
- `R16 ≡ E82-R2` 进程内无记录时按盘上产物回填：先 `.heagent/runs/<id>.json`（`RunSnapshot` 校验）再退
  `<id>/rollout.jsonl`，标 `live=false`；两处都读不出回 404 `unknown_run`，**不按 prompt / 时间戳模糊匹配**；
  `run_id` 拼路径前过 `_RUN_ID_PATTERN` + `is_relative_to` 双守卫（来源：`cli/run_history.py` 的 `load_run_detail`、`network/http_server/endpoints_run.py` 的 `get_run`）
- `R17 ≡ E82-R3` run id 空间统一：ack 的 `run_id` 与 `.heagent/runs/<ack_id>.json` / `<ack_id>/rollout.jsonl`
  是同一个 id（`create_run_context(run_id=…)` 可钉 id + `new_loop(run_id=publisher.run_id)`），不传则仍生成
  uuid4、CLI / GUI / 子 Agent 行为逐字不变（来源：`engine/container.py`、`cli/http_console.py`、`network/http_server/records.py`）
- `R18 ≡ E82-R4` 契约与文档同批：三份契约基线（`route_count` 28→29）、`test_endpoint_security` 的
  `_HTTP_CASES` 与 `DELETE` boundary 探针、api-console PRESETS 21→22 与计数、README / `docs/frame/network.md` /
  `docs/frame/call-chains.md` / `docs/framework.md` §五 A35 行 / `docs/errors.md` 的 `unknown_run` 行（来源：本轮工作树 diff + 158 passed / 5 skipped）
- `R19 ≡ E83-R1` 单次入口收尾序只有一处真源 `run_lifecycle.settle_after_close`（`close(drain_auto_resume=False)` → announce →
  settle → 打断兜底），入口层不再有两步 `try/finally`（来源：`agent/run_lifecycle.py`、`cli/interactive.py`、提交 `b5f0066a` / `b214d2ab`）
- `R20 ≡ E83-R2` 四条失败路径显性化：close 抛错仍 settle（settle 成功才上抛 close 原异常）、announce 抛错只记
  WARNING 不拦收尾、裸 `KeyboardInterrupt` / `SystemExit` 与 settle 被打断各自兜底有界 drain 后原样上抛、
  已有异常在途时主因归属不动（来源：提交 `b5f0066a` / `fc6ac862`、`run_lifecycle.py` 的 `settle_after_close`）
- `R21 ≡ E83-R3` `settle_auto_resume_tasks()` 追新批次（每轮 `asyncio.wait` 后重取快照，续跑自身派生的新批次
  也被等到）；`EmbeddedHttpService.close()` 早退按 `drain_auto_resume` 旗标决定是否补收（来源：提交 `0b084d63`、`run_lifecycle.py`、`cli/http.py`）
- `R22 ≡ E83-R4` Goal-5 侧记账补齐：`progress.md` 一条 2026-12-01 记录（四提交短 sha + 现行收尾序 + 旧条为
  历史留痕不改写）、81.5 / 81.10 的 plan 与 E81 `-review.md`、Step 08 报告各补指针；判据面实测入账（来源：`progress.md` 原记的 `try/finally` 与代码不同形；三文件 50 passed）


### Constraints

- 架构红线：`engine` 不得反向依赖 `agent`，跨模块数据走 `pub/types.py` 模型；判据 `tests/test_architecture_contracts.py`。
- 五不动（M4）：不新增 `RunEventKind`、不改 `SCHEMA_VERSION`、不复用 `run_resumed`、不给 `RunStatus` 加值、不给快照加必填字段（新元数据只进 `RunContext.metadata`）。
- 默认关：`RUN_AUTO_RESUME_ENABLED=false` + `RUN_AUTO_RESUME_MODE=off|report|resume`（默认 `off`，首期 `report`）；1 次上限写常数、不设配置键。
- 改动面 ≤3 处：配置面（config + `.env.example`）、sweep 返回形态（`close_stale_runs_once` → `list[str]`，同步 `tests/test_run_store_stale_running.py` 4 处断言）、agent 层判定器与扫描器；不碰 HTTP/WS 暴露面与编排层。
- 触发点措辞与文档同步：沿用 `src/heagent/agent/run_lifecycle.py:171`（= 本进程**首个新 run 启动**时求值，非「进程启动即扫」）；同步 `docs/frame/config.md`、`docs/frame/engine.md`、`_bmad-output/open-items.md` 两条 gap。

### Done when

- 默认配置下 `tests/test_run_store_stale_running.py` 全绿，且无任何 run 被续跑。
- 三信号组合表 + 在途证据两例由单测覆盖，只有全真且无在途证据的分支进入续跑路径。
- 事件黄金测试 + `tests/network/test_ws_event_contract.py` 全绿，旧快照夹具加载续跑通过。
- `report` 档在真机留下一行 `run_auto_resume` WARNING 与可续清单，run 终态仍 FAILED。
- `resume` 档续跑 run 的事件可见 `trigger="auto"` 与 `resumed_from_iteration`；失败例 `error` 前缀正确；两条 gap 已进 `open-items.md`。

### Done when · E81 增量（2026-11-29 重切）

- 两真进程并发：同一可续 run 只被续跑一次，另一方留 `reason`；`off` 档两进程行为与今天逐字一致（判据 `tests/test_auto_resume_claim.py`）。
- 前台 run 与续跑真正串行：闸门忙落 `workspace_busy` 且候选回灌、下一次投递真续（判据 `tests/test_auto_resume_workspace.py` + `tests/test_auto_resume_end_to_end.py` 的 E 例）。
- 取消与退出：`_resume_all` 被取消后快照无 `auto_resume` 键、`error` 不带自动前缀；CLI/HTTP/GUI 三个退出入口均有界 drain（判据 `tests/test_auto_resume_{cancel,drain,single_entry}.py` + `tests/test_gui_auto_resume_drain.py`）。
- 只读重算与可见性：`heagent runs auto-resume` 在真实快照上零写盘重出清单；`resume` 档一次判定恰一条汇总 WARNING（判据 `tests/cli/test_runs_cmd.py` + `tests/test_auto_resume_scan.py`）。
- 台账 A79/A80/A82/A83/A84 从活动表迁入 §三闭合历史、活动项四处计数同步（判据 `tests/test_deferred_{id_registry,ledger}.py`）。

### Done when · E82–E83 增量

- 详情端点三态可判（进程内 running / 进程内终态 / 盘上回填）+ 两处都无回 404，路径穿越与非法 id 各有一例
  （判据 `tests/network/test_run_detail_endpoint.py`）。
- 提交一条 run 后 ack 的 `run_id` 能直接读到 `.heagent/runs/<ack_id>.json`，进程重启后同一条 `GET` 仍能读到
  终态（同一文件 + `tests/network/test_endpoint_security.py` 的路由集合严格相等）。
- 契约基线三份 `scripts/contract_snapshot.py --check` 全 OK（`route_count` = 29），
  `pytest tests/network/test_run_detail_endpoint.py tests/network/test_endpoint_security.py tests/test_web_api_console.py -q`
  全绿（实测 158 passed / 5 skipped）。
- `grep -rn 'settle_after_close' docs/` 命中的每一处都与 `agent/run_lifecycle.py` 同形；
  `progress.md` 有一条 2026-12-01 记录点名四个短 sha 与现行收尾序，且旧 `try/finally` 条被标为历史留痕。
- `pytest tests/test_auto_resume_single_entry.py tests/test_cli_http_lifecycle.py tests/test_auto_resume_drain.py -q`
  = 50 passed（实测），`test_auto_resume_single_entry.py` 仍 14 例；`mkdocs build --strict` 0 warning。


### Boundaries

- 不做无人介入的全自动恢复；不做 run 级**租约**（租约 / 续租 / 过期回收都不做），跨进程互斥只做按 run 的 flock
  文件（`R9`），续跑与前台 run 的串行按 `R10`。
- 不改编排层崩溃语义，不统一两条崩溃路径。
- 不做工具级幂等白名单，不新增 `RunStatus.CANCELLED`，不改快照文件格式与 `SCHEMA_VERSION`。
- 不给 `/api/runs` 增可续字段（只读重算走 CLI `heagent runs auto-resume`，`R13`）；续跑的会话语义已由 `R11`
  定稿（续跑不拥有会话文件 + 入口 fail-closed 屏蔽），不再列为待修缺陷。

- E82：详情端点只读（不建订阅、不占名额、不改 run 状态）；响应不含 prompt 原文、工具输出原文与绝对路径
  （字段封闭在 `RunDetailResponse` 五键，`extra="forbid"`）；不动 WS 帧与命令集（`WsFrameType` / `WsCommand`
  逐字不变），详情只走 HTTP `GET`。
- E83：不重开已放行的 E81、不改其 Requirements 与 entry 状态（81.1–81.11 全 `done` 不回退）；生产代码零改动，
  本 epic 只补记账与判据复核，发现新缺口另立 epic / entry。


### Notes

- `Decision: 2026-11-29` 切片只出 1 个 epic（E80）：范围是「单条策略 + 可见性」，非目标已逐条把多进程、幂等白名单、会话覆盖排除。
- `Decision: 2026-11-29` 首期只做 `report` 档：默认关 + 只报不跑是唯一零副作用形态，`resume` 需用户二次显式切换。
- `Decision: 2026-11-29` 返回值拓宽为 `list[str]`（O1-A），否掉「注入回调」：后者要在装配层造缝且仍读同一份 `closed` 集合。
- `Decision: 2026-11-29` 两条 gap（多进程双跑 / resume 覆盖 session）不立项，只进 `open-items.md`。
- `Decision: 2026-11-29` 否掉 `/api/runs` 增字段（O2-B）：动 HTTP/WS 契约快照，超「三处改动」预算，记后续增强。
- `Decision: 2026-11-29` epic 内 story 顺序：S2（返回形态，判据面最硬）与 S1（配置面）并行首批，S3→S4→S5 后置，S6 串行收口。
- `Decision: 2026-11-29`（**只读 `/loop review` 发现 M1 的处置 = 信封重切**）E81 追加后本信封未重切，导致 Requirements 只有
  E80 的 `R1–R8`、Boundaries 仍写「不做跨进程 claim / 不修 resume 会话覆盖」，与已交付的 E81-S06 / S08 相反 ⇒ 本轮按 Step 04
  重切：新增 `Requirements · E81 增量（R9–R14）` 与 `Done when · E81 增量`，两条冲突 Boundary **按新事实重写**
  （跨进程互斥改为「只做按 run 的 flock、不做租约」；会话覆盖改为「`R11` 定稿、不再列为待修缺陷」）。
  **E81 epic 文件内的 `R1–R6` 与 entry `covers` 逐字未动**（换编号会牵动整张票面且无收益），编号映射只写在信封本段；
  `tickets.toml` 的唯一改动是 81.5 的 `verify` 路径回写（见下方 L1 处置，属 Step 06 重切）。
- `Decision: 2026-11-29`（**review 其余发现的处置**）L2 两份 plan 的 `baseline_revision` 补全为 40 位；L3 Step 08 报告的
  E81 轮三节由 `###` 提为 `##` 并加轮次后缀；L4 `E81-S09-plan.md` 补「由 epic 三审统一覆盖」的审查口径（不补造计数）；
  L5 `epic-overview.md` 的 `docs/frame.md` 订正为 `docs/framework.md` §五。**L1 走 Step 06 重切回写票面**（用户裁决
  「3 4」第二轮）：81.5 的 `verify` 路径 `tests/cli/test_http_embed.py` → `tests/test_cli_http_lifecycle.py`（该文件即
  真实覆盖 `EmbeddedHttpService` 生命周期的那份，已在 `write_set` 里），语义与三条编号判据逐字不变，属**路径笔误订正**
  而非放宽判据；`Decision` 同步记进 E81 epic 的 Notes。

- `Decision: 2026-11-30`（**用户裁决「2」**）**信封 `R12` 措辞订正**：原文「CLI/HTTP/GUI 退出均有界 drain」把两类收尾混成
  一句，而单次 `heagent run` 走的是 `settle`（不取消、不设超时，A86）⇒ 改为「daemon / GUI / `http-server` 走有界 drain；
  单次 `heagent run` 走 settle」，来源补 A86。**口径未变**（R12 的目标一直是「退出不留悬空任务」），E81 epic 的 `R4` 原文与
  `tickets.toml` 逐字未动。

- `Decision: 2026-12-01`（**用户裁决，原话「并入goal5」**）工作树里**未提交**的「单 run 只读详情端点 + run id
  空间统一」并入 Goal-5，按 Step 04 重切追加 **E82**（`covers` = R15–R18，epic 本地 R1–R4）。理由：它补的正是
  断线恢复这条链上 E80/E81 未覆盖的读侧面（服务端重启后按 ack 的 id 取不到盘），且改动已实测通过
  （`pytest tests/network/test_run_detail_endpoint.py tests/network/test_endpoint_security.py
  tests/test_web_api_console.py -q` = 158 passed / 5 skipped）；不另开 goal 是为了让「崩溃后续跑 + 断线恢复」
  共用同一份信封与同一套验收基线。
- `Decision: 2026-12-01`（**用户裁决，原话「新开」**）四个已提交但 goal 侧零记账的 `fix(e81)` 提交
  （`b5f0066a` / `b214d2ab` / `fc6ac862` / `0b084d63`）**新开 epic E83** 承接补记与判据重整
  （`covers` = R19–R22，epic 本地 R1–R4）。它们改的是 E81 已放行后发现的收尾链缺陷（形态已从 `try/finally`
  收敛成 `settle_after_close`），重开 E81 会推翻其已闭合的 entry、把「已 `done` 的 epic 再打开」写进票树；
  而记账缺口（`progress.md` 仍是旧形态、四份规划产物无记载）必须有一个可追踪的落点 ⇒ 用新 epic 记「补记 +
  判据重整」，Boundaries 明确生产代码零改动。

- `Decision: 2026-12-01`（E83 三审落改，`auto` 模式自动放行 Step 04 重切）**信封 `R19` 的参数名由缩写
  `close(drain=False)` 订正为真实形参 `close(drain_auto_resume=False)`**：口径未变（同一形参、同一语义），
  依据 = `src/heagent/cli/interactive.py:330` 的调用点与 `src/heagent/cli/http.py` 的签名；缩写会让照抄信封的
  实现者写错关键字参数。同批不重切 `R20`–`R22`（逐条核对无事实偏差）。


## 延期项（只收出 goal 三类：外部前置 / 待用户裁决 / 真实联调与证据缺口）

- 2026-11-29 · **类别 = 外部前置** · 来源 = E81-S10（原真机 `hitl` 承兑，重切为机器承兑）· **真机双入口承兑未执行**：
  需宿主写 `.env`（`RUN_AUTO_RESUME_ENABLED=true` + `RUN_AUTO_RESUME_MODE=resume`）、重启 daemon，并以 daemon 的
  HTTP/WS 提交 + `heagent gui` 两个长生命周期入口同时撞出「两个进程都读到同一 RUNNING」的窗口，观察
  「恰一条 `resumed_from_iteration=` 公告 + 另一进程一条 `cross_process_claimed` / `workspace_busy`」。
  判据 = `grep -ahE ' WARNING \[heagent\.agent\.auto_resume\] run_auto_resume ' logs/*.log`（精确模式，避免工具回显自增）。
  阻塞点：agent 不能重启宿主 daemon，也不能保证两入口的人工时序。机器侧等价覆盖见
  `tests/test_auto_resume_end_to_end.py`（单进程真链路 + 双真进程唯一性 + 两档零执行）。
