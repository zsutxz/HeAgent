# Step 01 · 市场调研：崩溃后续跑（run 自动恢复）

- goal：`Goal-5`（`docs/Goal-5/`）
- 执行角色：`bmad-agent-analyst`（headless）；执行方式 = 一个子会话（宿主把 Step 01 契约全文并入任务正文）+ 宿主补外部取证
- 日期：2026-11-29
- 输入：`docs/Goal-5/brief.md`（原始需求冻结段）、`todo/solutions/T-20261130-7_引擎切换评估.md`、仓库现有恢复机制代码

## 证据等级约定

- **代码事实**：本步逐行读过并核过行号（宿主复核过全部关键行）。
- **外部出处**：本步亲自 `web_fetch` 取到正文（访问日期 2026-11-29），逐条带 URL。
- **推导** / **假设** / **gap**：无出处或需裁决，显式标注。
- 子会话侧工具面缺 `web_search` / `web_fetch`（宿主实测 `web_search` 报「检索请求超时」），其市场综述部分按 gap 记录；外部出处由宿主用 `web_fetch` 抓 `.md` 端点补上，下文已合并。

## 市场综述

### Q1 崩溃恢复语义的行业事实（主流框架怎么表达「崩溃后继续」）

- 持久化层按 **super-step** 落快照：checkpointer 把图状态按 super-step 存成 checkpoint，用途明列「继续会话、中断后续跑、**故障后恢复**」。（出处：`https://docs.langchain.com/oss/python/langgraph/persistence.md`，页面无显式发布日期 ⇒ 该字段记 gap；访问：2026-11-29）
- **恢复是调用方显式发起的动作**，不是框架自启动：官方表格给「Continue after an error」= `graph.invoke(None, config)`，语义是「载入最新 checkpoint 并重试未完成的工作」；文档同时明写「**Reusing a thread ID alone does not mean that execution resumes**」。（出处：`https://docs.langchain.com/oss/python/langgraph/checkpointers.md`，无显式发布日期 ⇒ gap；访问：2026-11-29）
- **重放粒度 = super-step + pending writes**：某节点在 super-step 内失败时，同一步内已成功节点的写入被存为 pending writes，「从该 super-step 恢复时**不会重跑**成功的节点」；fault-tolerance 的定义是「一个或多个节点在某 super-step 失败后，从最后成功的 step 重启」。（出处：同上）
- 托管平台侧声称「Agent Server 自动处理持久化，无需手工配置」——但那是托管服务形态，其「自动恢复」的具体触发与幂等保证**本步未取证** ⇒ gap（推导：本仓是本地进程形态，不能直接对齐托管服务的行为）。
- 本仓基线（代码事实）：
  - 主循环按**轮边界**落整份快照：`src/heagent/agent/run_lifecycle.py:256`、`:264`（两条路径各一次 `checkpoint()` 调用）。
  - 恢复入口存在但**须显式调用**：`AgentLoop.resume(run_id)`（`src/heagent/agent/loop.py:294`，`resume_stream` 在 `:308`），重建逻辑 `src/heagent/agent/resume_runtime.py::build_resume_state`。
  - 崩溃遗留的处置是「收尾为 FAILED」，不是「续跑」：`run_lifecycle.py:171` → `src/heagent/engine/container.py:295-319`（`close_stale_runs_once`，进程内只跑一次）→ `src/heagent/engine/store.py:223-289`（`close_stale_running`，判据 = `status==RUNNING` + `updated_at` 闲置超阈 + `<run_id>.alive` 心跳不新鲜；阈值 `run_stale_idle_hours` 默认 `6.0`、`ge=0`、0=禁用，见 `src/heagent/config/__init__.py:270`）。
  - 编排层**已经自动续跑**：`WorkflowRunner.from_checkpoint` 把盘上 `RUNNING` 归一为 `PENDING` 再驱动（`src/heagent/engine/workflow_runner.py:134-150`，docstring 明写「确定性的崩溃恢复语义」）。

### Q2 自动续跑的风险面

- **重放粒度决定副作用代价**（核心风险）。外部做法是「同 super-step 内已成功节点不重跑」（pending writes）；本仓快照只在**轮边界**写 ⇒ 「模型已返回 tool_calls、工具已执行、该轮快照未落」这一窗口内崩溃，恢复点只能回退到上一个轮边界，**该轮工具调用会再执行一次**。（代码事实 + 外部出处对照）
  - 对非幂等动作（`shell` 写文件、外部 API 写、`git push`）即一次真实重复副作用。（推导）
- **事件会重复一次「开始」**。resume 路径发的是 `run_started`（带 `details={"resume": True, "stream": …}`，`run_lifecycle.py:130`），而 `run_resumed` 这个 kind 在代码里只用于「暂停后恢复」（`src/heagent/agent/message_ports.py:114`，注释与 `loop.py:352` docstring 同口径）⇒ 自动续跑会让同一 `run_id` 出现**第二个 `run_started`**；消费方若按「一个 run 一次开头」渲染就会重复。（代码事实）
- **取消态不落盘 ⇒ 会复活用户已取消的 run**。存储层 `RunStatus` 只有 `running / completed / failed`（`src/heagent/engine/context.py:38-48`，终态集 `_TERMINAL_STATUSES` 在 `:50`）；`cancelled` / `timed_out` 只存在于 HTTP 协议层（`src/heagent/network/http_protocol.py:211-222`），且取消终态写在 **HTTP 服务内存**的 run 记录里 ⇒ 进程重启后盘上**无法区分「用户取消」与「崩溃」**。（代码事实）
- **多进程竞争同一 run：写不会撕裂，但会双跑**。默认装配已开跨进程文件锁（`container.py:378` `enable_file_locks=True`，`store.py:103-104` / `:158` 原子写），但**没有 run 级租约/所有者标记**（`store.py` 无 claim 概念）⇒ 两个进程各自扫描、各自判「已死」、各自续跑同一 `run_id`，结构上可能。（代码事实 + 推导）
- **失败回落面**：陈旧收尾刻意只写 `FAILED`（`store.py:251-258` 四条不变量第 1 条：写别值会让 `RunSnapshot` 校验失败、该 run 在 `runtime_stats` 里整条消失）。好消息是 FAILED 快照本就可 `resume()`，自动续跑**不需要新增状态值**；坏消息是「自动续跑又失败」与「原失败」在盘上不可区分（除非把标记写进 `error`）。（代码事实）
- 生态侧对重放去重 / 幂等键 / at-least-once 的成文口径：本步未取到一手出处 ⇒ gap。

### Q3 「自动续跑 vs 显式 resume」的取舍与默认值

- 外部一手证据只支持一条结论：**框架层把恢复做成显式动作**（`invoke(None, config)`），自动性被放在托管服务层（Agent Server，未取证）。（出处：`checkpointers.md` / `persistence.md`，访问 2026-11-29）
- 本仓现状本身就是一组取舍证据（代码事实）：
  - 主循环默认 = **不续跑、收尾 FAILED**（`run_lifecycle.py:171` + `container.py:295-319`）。
  - run 级显式恢复的唯一现成消费方是 GUI：`src/heagent/gui/screens/runs.py:134` `await app.agent_loop.resume(run_id)`。
  - CLI 的 `--resume` 是**会话级**（`src/heagent/cli/console.py:351-356`，交互模式下复用 session id），**不是** run 级；HTTP/WS 侧未发现 run 级 resume 端点 ⇒ 远程消费者今天「只能看、不能续」。
  - 编排层默认 = **自动续跑**（`workflow_runner.py:134-150`）。
  - ⇒ 同一仓并存两种默认值：**主循环保守、编排激进**；本 goal 的产品问题实质是「要不要把编排层的口径下移到主循环，以及默认开还是关」。
- 可用于收敛的现成原语（不是新造机制）：`RUN_STALE_IDLE_HOURS`（阈值 + 0=禁用）、`<run_id>.alive` 心跳新鲜度、`run_retention_days` 回收。

## 决策驱动因素

1. **这是评估文档里唯一「未立项且可执行」的缺口**：`todo/solutions/T-20261130-7_引擎切换评估.md` 的「自研补齐建议」第一条即「主循环崩溃后自动续跑」（经验值 1–2 人日），其余对照项明确「不建议动」。
2. **机制件齐、缺的是策略件**：快照、显式 `resume()`、心跳三件已在，工作量集中在「何时判可续 / 谁有权续 / 默认开还是关 / 重放如何可见」，而非重写恢复逻辑 ⇒ 改动面可压到「启动扫描 + 配置项 + 日志/事件标记」三点。
3. **不可让的约束一：事件契约**。`KNOWN_KINDS` 是开集、`SCHEMA_VERSION="2"`（`src/heagent/events/protocol.py:28-31`）不许改；`run_resumed` 已有但语义绑定 pause/unpause ⇒ **自动续跑不得挪用该 kind**，只能在既有 `run_started` 的 `details` 上加可区分标记。
4. **不可让的约束二：快照与状态兼容**。`RunStatus` 三档、陈旧收尾只许写 FAILED、`<run_id>.json` / `.alive` 格式不漂移 ⇒ 自动续跑**不许**用「新增 suspended/cancelled 状态」实现。
5. **不可让的约束三：副作用安全**。轮边界快照 ⇒ 恢复语义天然 at-least-once；默认值必须偏保守（默认关，或默认只续「无在途工具证据」的 run），否则一次崩溃就是一次重复写盘或重复外部调用。
6. **口径一致性成本**：编排层已有自动续跑在先，主循环长期缺它，会把「同仓两种崩溃语义」固化进用户预期与文档。

## 证据缺口

| ID | 缺什么 | 为什么重要 | 建议由谁补 |
| --- | --- | --- | --- |
| G1 | 外部文档的**发布日期**（`persistence.md` / `checkpointers.md` 页面均无显式日期）；LangGraph「Agent Server 自动恢复」的触发与幂等保证 | Q3 的「生态默认值」结论目前只到「框架层显式、托管层未验证」 | 宿主已抓到正文，日期缺口保留；托管层行为不再追（本仓是本地进程形态） |
| G2 | 生态里「默认自动还是默认失败收尾、开关如何收敛」的成文口径 | 决定 R2 默认值是否站得住 | Step 02（可再抓 1–2 个 URL）；取不到就按本仓现状自定并标「无外部依据」 |
| G3 | ~~resume 路径是否发 `run_resumed`~~ **已闭合**：resume 发 `run_started`（`run_lifecycle.py:130`），`run_resumed` 只用于 pause/unpause（`message_ports.py:114`） | 决定 R6 的落法（不得挪用 kind） | 已由本步实测闭合 |
| G4 | 用户取消态是否可判定（存储层无 CANCELLED；HTTP 层只在内存） | 决定 R9「取消不被复活」能覆盖到哪一侧 | Step 03 判可行形态（旁路标记 vs 改枚举，后者触碰兼容契约） |
| G5 | ~~`enable_file_locks` 默认值~~ **已闭合**：`EngineContainer.default` 默认 `True`（`container.py:378`）；但无 run 级租约 | 决定 R3 是否必须引入 claim | Step 03 |
| G6 | `close_stale_runs_once` 在 HTTP/WS 长驻进程下的实际调用形态（每进程一次 vs 每 run 一次）与触发时机 | 决定自动续跑挂在哪（启动扫描 or 维护窗）与竞态窗口 | Step 03（读 `container.py:295-319` + HTTP 服务启动路径） |
| G7 | 重放窗口的真实规模（单轮工具耗时分布 vs 默认 6h 阈值） | 关系「是否允许续跑一个闲置但心跳新鲜的 run」 | Step 03 定口径 / Step 05 定指标 |
| G8 | 重放去重、幂等键、at-least-once 语义的生态成文口径 | R5「副作用可见」的验收强度 | Step 02；取不到记 gap |

## 需求总结

> 本节正文已写入 `docs/Goal-5/brief.md` 的「总结的需求（Derived Requirements）」段。

**事实（代码实测）**

- F1 陈旧 RUNNING 的处置是「收尾为 FAILED」：`run_lifecycle.py:171` → `container.py:295-319` → `store.py:223-289`；判据三信号（`status==RUNNING` + `updated_at` 闲置超阈 + 心跳不新鲜），阈值 `RUN_STALE_IDLE_HOURS` 默认 6h（`config/__init__.py:270`）。
- F2 恢复能力已存在但需显式调用：`AgentLoop.resume(run_id)`（`loop.py:294`），FAILED 快照亦可恢复（`resume_runtime.py`）。
- F3 run 级 resume 的唯一现成消费方是 GUI（`gui/screens/runs.py:134`）；CLI `--resume` 是会话级（`cli/console.py:351-356`）。
- F4 编排层已自动续跑：`workflow_runner.py:134-150`（RUNNING→PENDING）。
- F5 存储层状态只有 running/completed/failed（`engine/context.py:38-50`）；`cancelled`/`timed_out` 只在 HTTP 协议层（`network/http_protocol.py:211-222`），取消终态不落盘。
- F6 事件开集含 `run_resumed`，但该 kind 的语义是「暂停后恢复」（`agent/message_ports.py:114`）；`SCHEMA_VERSION="2"`（`events/protocol.py:30`）。
- F7 跨进程文件锁默认开启（`container.py:378`），无 run 级租约/所有者标记。

**假设（无外部依据，需裁决，见开放问题）**

- A1 默认值取保守：自动续跑**默认关闭**。
- A2 每次进程启动最多自动续跑 1 次/run，不无限重试。
- A3 不为幂等做工具白名单，改为在事件/日志里显式标注「从哪个轮边界重放」。

**需求陈述（可验证）**

- **R1 可续判定**：仅当「快照 `status == running`」+「`updated_at` 闲置 > `RUN_STALE_IDLE_HOURS`」+「`<run_id>.alive` 不新鲜」三信号全真时允许自动续跑；缺一即按现状收尾 FAILED。验收：单测覆盖三信号组合，只有全真分支进入续跑路径。
- **R2 默认行为不回归**：开关关闭时，陈旧收尾的行为、日志文案、终态与今天逐字段一致（既有陈旧收尾用例全绿）；默认配置下无任何 run 被自动续跑。
- **R3 单一执行者**：同一 `run_id` 任一时刻最多一个执行者；续跑前必须重新载入快照二次确认（`status` 仍 running、心跳仍不新鲜），并留下可判读的「谁在续」记录。验收：并发两进程扫描同一 run 目录的用例中只有一个进入续跑，另一个跳过并记录原因。
- **R4 失败回落**：自动续跑自身失败时写 `FAILED` 终态，`error` 与日志注明「auto-resume attempted」；不进入重试循环（上限 1 次/启动）。验收：注入 provider 抛错的用例断言终态 FAILED + `error` 含标记。
- **R5 副作用可见**：续跑必须从最近轮边界快照开始，并在事件或日志中显式标注重放起点（如 `resumed_from_iteration=N`），不允许静默重放。
- **R6 事件契约零破坏**：不新增 `RunEventKind`、不改 `SCHEMA_VERSION`、**不挪用 `run_resumed`**（该 kind 绑定 pause/unpause 语义）；自动续跑沿用既有 `run_started` + `details` 标记（`resume: true` 既已存在，另加可区分的触发来源），保证下游能判「这是自动续跑而非用户新提交」。验收：事件黄金测试 + `tests/network/test_ws_event_contract.py` 全绿。
- **R7 与显式 resume 的关系**：自动续跑只是 `resume()` 的**触发策略**，不复制重建逻辑（复用 `resume_runtime.build_resume_state`）；显式 resume 优先，自动任务发现该 run 已被显式续跑时让位。
- **R8 快照兼容**：`<run_id>.json` / `<run_id>.alive` 文件格式与字段不改；新增元数据只允许进 `RunContext.metadata`（旧快照缺该键须有默认值）。验收：旧版快照夹具加载续跑通过，`RunSnapshot` 无新必填字段。
- **R9 取消/被取代不复活**（受限需求）：可判定「已被新 run 取代」时必须跳过；「用户取消」因当前不落盘（F5）只能先做前置裁决，实现上以旁路标记/`metadata` 为准，不新增存储层状态值。验收：取代场景断言旧 run 不被续跑；取消场景在 G4 结论前标为**未覆盖**。

**开放问题（各给默认处置建议）**

1. 自动续跑默认开还是默认关？→ 默认**关**（副作用不可逆；开启后每次崩溃都会真实重放一轮工具）。
2. 触发时机：进程启动即扫描，还是沿用「首个 run 启动时维护」窗口再后台续跑？→ 默认**沿用 `close_stale_runs_once` 的调用点改造**，续跑放后台任务，不阻塞主流程响应。
3. 次数上限与退避？→ 默认**1 次/进程启动**，不做指数退避。
4. 是否给工具加幂等白名单/幂等键？→ 默认**不做**（跨工具语义成本高），以 R5 的显式标注替代。
5. 是否给存储层 `RunStatus` 加 `CANCELLED`？→ 默认**不加**（触碰快照兼容契约与 `store.py` 不变量），改用旁路标记，可行性交 Step 03。
6. 编排层 `from_checkpoint` 是否也受同一开关约束？→ 默认**不动编排层**，本 goal 只覆盖主循环；口径下移作为后续独立议题。
7. 是否引入 run 级 claim/租约？→ 默认**先不引入**（单进程常驻是主流形态，且已有文件锁），但 R3 必须保留「续跑前二次确认」，并在 G6/G7 结论出来后复核。
