# Step 02 · 发散构思（brainstorm-options）

- goal：`Goal-5`（崩溃后续跑：run 自动恢复）
- 执行角色：`bmad-brainstorming`（默认立场 `Creative Partner`；交互轮由宿主代理往返）
- 输入：`docs/Goal-5/brief.md`、`docs/Goal-5/step-01-market-research/report.md`
- 状态：**轮 0 已产出，等用户回答**（未注册任何自动 job）

## 轮 0

### 复合问题

- 要给崩溃后续跑定的是**哪一种自动性**：
  - **A**：在主循环**新增**一条「默认关、开启后必须能看清重放了什么」的可选策略；
  - **B**：把**编排层**已经在跑的自动续跑口径**下移**成引擎统一默认，主循环只是补齐。
- 为什么必须现在裁决：快照只在**轮边界**落盘（`src/heagent/agent/run_lifecycle.py:256`、`:264`），恢复天然是 at-least-once ⇒ 一次崩溃 = 该轮工具可能真的再执行一次（写盘、外部写、`git push`）。「默认开还是默认关」不是口味选择，而是**不可逆副作用的接受度**问题。

### 立场

- 推荐 **`Creative Partner`**。
- 理由：分歧点不是「要不要做」，而是「默认值与自动性挂哪层」，需要给带代价的候选而不是把问题原样抛回；用户常按编号回选 ⇒ 轮 1 直接给编号化方向与代价表。

### 技法批次

- **技法一：Pre-mortem（失败预演）** — 先做。假设「自动续跑上线一个月后出了事故」，倒推失败链。产出：失败场景清单（重复执行工具、双进程双跑、复活已取消 run、消费方看到第二个 `run_started`、自动续跑再失败与原始失败不可区分），每条带触发条件 + 严重度 + 现有原语能否挡住。
- **技法二：最小可行契约（Minimum Viable Contract）** — 后做。把 R1/R3/R5/R9 压成一份不超过 6 条的对外可判契约，逐条标「必须 / 可选 / 拒绝」，并给每条的验收判据影子（哪些能靠 `RUN_STALE_IDLE_HOURS` / `.alive` 心跳 / 文件锁兑现）。
- 先后理由：先发散风险面，再用契约收形态；反过来会被「默认关」这个现状值锚死。
- 二者确实不同：Pre-mortem 是风险发散（要更多坏消息），最小可行契约是形态收敛（要更少但必须成立的条款）。

### 建议先聚焦的具体分歧

1. **默认开 / 默认关**（假设 A1、开放问题 1）——决定 R2 是否「零行为变化」，也决定验收强度。
2. **自动性挂哪一层**（开放问题 6）——主循环补策略 vs 编排层口径下移；不裁这条，R7 的「复用 `build_resume_state`」边界会含糊。
3. **触发时机与时限**（开放问题 2 + gap G6/G7）——沿用 `close_stale_runs_once` 调用点改造成后台任务，还是独立维护窗；6h 闲置阈值复用还是另立（重放窗口真实规模 `待轮 1 取证`）。
4. **重放可见性强度**（R5 + R6 + gap G8）——只打日志 / 只加 `run_started.details` 标记 / 两者；生态对 at-least-once 与幂等键的成文口径 `待轮 1 取证`。
5. **「不复活已取消 / 已被取代」的落法**（R9 + gap G4）——旁路标记或 `RunContext.metadata` vs 给 `RunStatus` 加 `CANCELLED`（后者触碰快照兼容契约与 `store.py` 不变量）。
6. **单执行者只到「二次确认」还是加 run 级 claim**（R3 + gap G5）。

### 轮 1 预告

- 产出 4–6 个实质不同的方向，每条只给：形态一句话、默认值与开关、主要代价与风险、仍需的证据（缺外部出处标 `待轮 1 取证`）、与 R1–R9 的冲突点。
- 收敛口径三层（不替用户做最终裁决）：
  - 先筛**违约束即淘汰**：改 `RunEventKind` / 改 `SCHEMA_VERSION` / 新增存储状态值 / 改快照字段格式的，一律不进短名单。
  - 再按「默认值安全性 × 改动面 ≤ 三处（启动扫描 + 配置项 + 日志/事件标记）」评分。
  - 最后按**重放可见性强度**排序，取前 2–3 条呈报，其余留档。

## 轮 1（Pre-mortem 发散，2026-11-29）

> 前提已定：复合问题取 **A**（主循环新增默认关的可选策略，不动编排层）；技法 = Pre-mortem。
> 生命周期六条失败链：① 整轮工具重放（非幂等副作用）② 双进程同 run 双跑 ③ 复活已取消 run ④ 消费方看到第二个 `run_started` ⑤ 续跑再失败与原始失败不可区分 ⑥ 启动期阻塞/抢会话。

### D1 · 收尾内部分支

- 形态：在 `engine/container.py:295-319` 扫到三信号全真时，若开关开且无取消标记，不写 FAILED 而投递到后台续跑队列（动作经装配层注入——engine 不得导入 agent）。
- 默认值与开关：默认关；候选 `RUN_AUTO_RESUME_ENABLED=false` + `RUN_AUTO_RESUME_MAX_PER_START=1`。
- Pre-mortem 覆盖：⑤（`error` 带 auto-resume 标记）、⑥（后台任务不挡首请求）；①②③④ 仅标注不消除。
- 代价与风险：改动面 3 处，但**必须新增注入缝**（违反 `engine → agent` 依赖方向，判据 `tests/test_architecture_contracts.py`）。
- 仍需证据：`FORBIDDEN_RUNTIME_IMPORTS` 是否允许该缝；`close_stale_runs_once` 是否只有 `run_lifecycle.py:171` 一个调用点。

### D2 · 收尾后二段扫（复用现成返回值）

- 形态：`close_stale_runs_once` 已返回 `list[str]`，`run_lifecycle.py:171` 现在丢弃它；改为交给新扫描器，按开关与标记逐个 `resume()`。判定层 = agent，engine 不改。
- 默认值与开关：默认关；键名同 D1；关时扫描器不构造，收尾行为逐字段不变（R2 天然满足）。
- Pre-mortem 覆盖：① （`metadata` 标 `resumed_from_iteration`，只可见不消除）、④（沿用 `run_started` 的 `details.resume`，加 `trigger=auto`）、⑤（再写 `error` 标记）、⑥（后台任务）；②③ 靠 D6 与取消标记。
- 代价与风险：改动面 3 处（调用方 + config + 标记），误判面 = 6h 闲置这一条，运维面新增一类日志行。
- 仍需证据：消费返回值是否破坏「只去重一次」语义；`_runs_stale_closed` 单次闸对「每启动只续 1 次」是否已够。

### D3 · 在途工具证据门（正交判据）

- 形态：续跑前看快照 `messages` 是否存在「已发 tool_calls 但缺对应结果」；有则只写 FAILED + `auto_resume_skipped: inflight_tool`。
- 默认值与开关：跟随主开关，不单独设键（内部常数）。
- Pre-mortem 覆盖：直接压 **①**（唯一非幂等副作用真源）；对⑤ 有间接帮助；其余不覆盖。
- 代价与风险：判据误判两侧不对称（保守 = 大量 run 永不续；乐观 = 复现①），需与 `agent/tool_execution.py:89` 心跳/在途清空时机对齐。
- 仍需证据：`pub/types.py` 里 tool_calls 与工具结果在 messages 的配对字段形态（待读）。

### D4 · 独立短阈值（重启即续）

- 形态：新增 `RUN_AUTO_RESUME_MIN_IDLE_SECONDS`（如 300），判死不再依赖 6h，仍要求快照 RUNNING + 心跳不新鲜。
- 默认值与开关：默认关；新键仅在主开关开时有意义。
- Pre-mortem 覆盖：**恶化 ②**（短阈值下另一进程在跑的 run 心跳可能刚好过期）；不处理 ⑥。
- 代价与风险：判死证据变弱——跨进程唯一可靠信号是锁与心跳，跨容器/跨主机都不保证。
- 仍需证据：`store.heartbeat` 刷新周期与 6h 阈值的真实关系（gap G7）。

### D5 · 只报不跑（执行强度中间档）

- 形态：与 D2 同一扫描器两档 `report|resume`；report 档只把「可续清单 + 重放起点」写日志与 `metadata`，零执行。
- 默认值与开关：`RUN_AUTO_RESUME_MODE=off|report|resume`，默认 `off`；report 是「默认非 off」唯一站得住的候选。
- Pre-mortem 覆盖：①②③⑤ 全不发生，④⑥ 不存在；代价是原始缺口只解一半（仍要人工点一下）。
- 代价与风险：改动面与 D2 相同、不增面；价值依赖「清单真被看到」。
- 仍需证据：可续清单有无现成展示面（`/api/runs` 字段或 `runtime_stats`）待取证。

### D6 · run 级 claim（旁路文件，不碰快照）

- 形态：续跑前以 `O_EXCL` 建 `<run_id>.claim`（`RunStore.list_runs` 只 glob `*.json`，`store.py:179` ⇒ 不会被误读成 run）；拿不到即跳过并记原因。
- 默认值与开关：跟随主开关；claim 过期回收需挂进 `RunStore.prune`（现 `prune` 只覆盖 `*.json` / `*.json.lock` / 产物目录 / 无主锁，`store.py:294-307`）。
- Pre-mortem 覆盖：② 全解；为⑤ 提供「谁在续」记录；③ 不在本条（需独立取消标记）。
- 代价与风险：新增文件类型进 `.heagent/runs/`，与 R8「新增元数据只进 `metadata`」的边界需裁定；prune 需补覆盖。
- 仍需证据：`prune` 的扩展口径与过期判定（mtime vs 内容）待 Step 03 定。

### 淘汰与保留

- **直接淘汰**（都违反不可让约束，而它们恰恰最诱人）：
  - 新增 `RunEventKind`（如 `run_auto_resumed`）——语义最清晰，但撞 events 开集与 `SCHEMA_VERSION="2"`（`events/protocol.py:28-31`）。
  - 挪用 `run_resumed`——kind 已存在、零新增，但它绑定 pause/unpause（`message_ports.py:114`），挪用等于偷改语义。
  - 新增 `RunStatus.SUSPENDED` / `CANCELLED`——R9 可一步到位，但 `RunStatus` 三档 + `store.py` 不变量第 1 条（只许写 FAILED）⇒ 写别值会让快照校验失败、run 在 stats 里整条消失。
  - 快照加 `resume_count` / `last_resume_at` 必填字段——重放次数天然可见，但违反 R8，旧快照加载即失败（只许进 `RunContext.metadata` 且带默认）。
- **排序**（默认值安全性 × 改动面 ≤ 3 × 重放可见性）：`D2 > D3 > D5 > D6 > D1 > D4`。
  - D2 第一：返回值已现成、开关关时零行为变化、改动面最小。
  - D3 第二：唯一正面压住「非幂等重放」的判据，与 D2 正交可叠加。
  - D5 第三：零执行风险，可作 D2 的 mode 档而不增改动面。
  - D4 末位：判死证据变弱，与失败链② 正面冲突。

### 主追问（待用户回答）

- 到了运维面，你判断「自动续跑成功了」的标准是「崩溃后完全不需要人介入」，还是「能省一次人工点击、但必须让我看见它续了什么、从哪个轮边界重放」？

### 轮 2 预告（已被下面的「收敛轮」直接执行）

- 用 **D2 + D3**（D5 作 mode 档、D6 的 claim 条款视并发证据酌情并入）收敛成 ≤6 条最小可行契约，逐条标「必须 / 可选 / 拒绝」，附风险与仍需证据。

## 收敛轮（最小可行契约，2026-11-29）

> 触发口径：用户回「按默认」= 不再开新一轮发散，走默认处置 ⇒ 直接收敛。技法 = 最小可行契约。

### 排序短名单

- **S1 · D2+D3+D5 合成（入选）**
  - 组成：D2 收尾后二段扫 ＋ D3 在途工具证据门 ＋ D5 的 `mode` 档。
  - 形态：`close_stale_runs_once` 的收尾结果交给 agent 层扫描器，三信号全真且**无在途工具证据**才投递后台 `resume()`；`report`/`resume` 两档共用同一扫描器。
  - 默认值与开关：`RUN_AUTO_RESUME_ENABLED=false` ＋ `RUN_AUTO_RESUME_MODE=off|report|resume`（默认 `off`；开启后首期走 `report`，`resume` 需二次显式切换）。
  - 风险：**轮 1 的前提不成立**——`container.py:295` 的签名是 `-> int`、末尾 `return len(closed)`，id 已丢，「复用现成返回值」必须先改返回形态（宿主已复核）。
  - 仍需证据：Step 03 定返回值拓宽面与既有断言改法；生态 at-least-once / 幂等键成文口径 `待取证`。
- **S2 · D5 report 档（入选，作 S1 的门面与回滚档）**
  - 形态：同一扫描器 `mode=report` 只产出「可续清单 + 重放起点 + 在途证据标注」，零执行。
  - 默认值与开关：随 S1 的 `mode`；开关开启后唯一零副作用档，也是「必须能看见」的最低兑现形态。
  - 风险：价值取决于清单真被看到，展示面未取证；原始缺口只解一半。
  - 仍需证据：可续清单的消费面（`/api/runs` 字段 vs 仅日志）`待取证`。
- **D1 不入短名单**：需要在 engine→agent 之间开新注入缝，正面撞 `FORBIDDEN_RUNTIME_IMPORTS`（判据 `tests/test_architecture_contracts.py`），收益已被 D2 完全覆盖。
- **D4 不入短名单**：短阈值令判死证据变弱、正面恶化失败链②（另一进程在跑的 run 心跳可能刚好过期），判死仍只能靠 `.alive` 与文件锁。

### 最小可行契约（M1–M6）

- `M1 必须` —— 开关关（默认）时，收尾集合、日志、终态、错误文案与今天逐字一致，且无任何 run 被续跑｜判据影子：`tests/test_run_store_stale_running.py:283-352`（含 `close_stale_runs_once() == 1 / == 0` 与「只调一次」三例）。
- `M2 必须` —— 可续判定在**收尾点一次求值**：三信号全真（`status==RUNNING` / `updated_at` 闲置 > `RUN_STALE_IDLE_HOURS` / `.alive` 不新鲜）**且**快照无「已发 `tool_calls` 无对应结果」证据；续跑对象只能是本次 sweep 的产出，**不得二次扫盘**（收尾已写 FAILED 并删心跳，重扫找不到 RUNNING）｜判据影子：三信号组合表 ＋ 在途证据两例（`pub/types.py:85-93`）。
- `M3 必须` —— 重放起点可见三件：`run_started.details.trigger="auto"`（沿用既有 `resume: true`，`run_lifecycle.py:130`）、`RunContext.metadata["resumed_from_iteration"]`（取 `resume_runtime.py:47-52` 的 `snapshot.context.iteration`）、一条 `run_auto_resume` WARNING 日志｜判据影子：事件断言 ＋ 日志断言。
- `M4 拒绝` —— 契约面五不动：拒绝新增 `RunEventKind`、拒绝改 `SCHEMA_VERSION="2"`（`events/protocol.py:30`）、拒绝复用 `run_resumed`（`agent/message_ports.py:114` 绑 pause/unpause）、拒绝给 `RunStatus` 加值、拒绝给快照加必填字段（只许进 `metadata`）｜判据影子：`tests/network/test_ws_event_contract.py` ＋ 事件黄金测试 ＋ 旧快照夹具加载。
- `M5 必须` —— 不复活 ＋ 失败回落：`metadata` 旁路标记或已被新 run 取代即跳过；续跑自身失败走既有失败路径写 FAILED 并在 `error` 前置 `auto-resume attempted:`；上限 **1 次/进程启动**，写成常数不做配置键｜判据影子：取代用例 ＋ provider 注入抛错用例。
- `M6 必须` —— 单一执行者：投递前重新 `load` 快照二次确认（仍非 COMPLETED、心跳仍不新鲜、未被标记），在 `_runs_stale_closed` 之后再加一道「本进程已续集合」；**本 goal 不引入 run 级 claim/租约**（`store.py` 无 claim 概念，跨进程互斥已有 `container.py:378` 的 `enable_file_locks=True`）｜判据影子：单进程内两扫描器用例；旁路 `.claim` 记为**可选**（仅当 R3 并发验收保留时才升为必须）。

### 默认口径表（7 条开放问题的最终处置）

| # | 问题 | 默认处置 | 依据 | 需 Step 05 落定 |
| --- | --- | --- | --- | --- |
| 1 | 默认开关 | `RUN_AUTO_RESUME_ENABLED=false`、`MODE=off`；开启后首期 `report` | 副作用不可逆；用户「按默认」= R2 零行为变化 | 是（配置键 + `.env.example` + `docs/frame/config.md`） |
| 2 | 触发时机 | 沿用 `run_lifecycle.py:170-171` 调用点（= 本进程**首个新 run 启动**，非进程启动），续跑投后台 | 改动面最小；`_runs_stale_closed` 已有单闸；宿主 grep 确认 src 内仅此一处调用点 | 是（措辞必须写「首个 run 启动」） |
| 3 | 上限/退避 | 1 次/进程启动、不退避，写常数 | brief A2；不给配置面添键 | 是（常数 + 文档） |
| 4 | 幂等白名单 | 不做，以 M3 标注替代 | brief A3；跨工具语义成本高 | 是（文档写明「不提供工具级幂等」） |
| 5 | 存储层 `CANCELLED` | 不加，用 `metadata` 旁路标记 | `store.py:223-289` 四条不变量第 1 条（写别值会让快照校验失败、run 在 stats 里消失） | 是（并声明取消态未覆盖） |
| 6 | 编排层 | 不动 `engine/workflow_runner.py:134-150` | 用户轮 0 裁 A | 是（写清「同仓两种崩溃语义」现状） |
| 7 | run 级 claim | 不引入，只做二次确认 + 进程内单闸 | brief F7 已有跨进程文件锁；保守一侧 | 是（+ R3 降级需裁决） |

### 仍需证据（交 Step 03 核实）

- `container.py:295-319` 返回 `int`（末尾 `return len(closed)`）⇒ D2 的「返回值已是 `list[str]`」不成立；Step 03 必须定拓宽形态与 `tests/test_run_store_stale_running.py:292/294/304/333` 的 `== 1 / == 0` 断言改法。
- 收尾会写 FAILED 并删心跳（`store.py:223-289` 内 `mark_terminal` + `_remove_heartbeat`）⇒ 二段扫不能靠重扫盘上 RUNNING 找对象，必须吃 sweep 返回值（与 M2 一致）。
- `resume()` 落盘走 `persist_and_cache`（`run_lifecycle.py:329-350`）会 `session.save(..., base=state.session_base)`；Step 03 核 resume 是否重复追加会话历史。
- 在途工具证据：assistant 消息之后、工具结果之前各有一次 `checkpoint`；Step 03 核该窗口的 messages 形态与配对判据误判率（保守 = 大量 run 永不续）。
- G6 复核：生产路径是否另有启动期维护调用（`http_server` 侧），以及长驻进程「首个 run 才扫」对首启风险的影响。
- G4：HTTP 内存 run 记录是否有任何落盘点（无则 R9 取消侧只能记未覆盖进 `open-items.md`）。
- 外部：生态 at-least-once / 幂等键成文口径 `待取证`；LangGraph 托管层「自动恢复」的触发与幂等保证 `待取证`。

### 交叉裁决点

1. **R3 多进程并发验收 vs 不引入 claim**：二选一 —— 降级为「单进程内唯一，多进程双跑记 `open-items.md`」，或允许最小 `.claim`（旁路文件、不进快照，但 `prune` 需补覆盖，`store.py:294-310`）。
2. **D3 证据门默认「拒放行」的代价**：工具执行期崩溃恰是最典型窗口，默认拒 ⇒ 命中率可能极低；是否改为「Step 03 先量占比再定默认」。
3. **`report` 档「必须能看见」的兑现场所**：`/api/runs` 字段 vs 仅日志 —— 前者动 HTTP/WS 暴露面，超出「三处改动」预算，需 Step 05 或用户拍板。

## 用户输入

- 轮 0 呈报后的答复（逐字）：「按推荐」
  - 采纳立场 `Creative Partner`；采纳技法批次 **Pre-mortem → 最小可行契约**。
  - 复合问题按推荐口径取 **A**：主循环**新增**「默认关、可开、重放可见」的可选策略；**不动编排层**（`engine/workflow_runner.py::from_checkpoint` 保持现状）。依据 = `brief.md` 假设 A1 与开放问题 1 / 6 的默认处置。

- 轮 1 主追问的答复（逐字）：「按默认」⇒ 取**保守一侧**（`brief.md` 假设 A1 与开放问题 2/3 的默认处置）：目标是「省一次人工点击，但必须能看见它续了什么、从哪个轮边界重放」，**不是**「崩溃后完全无人介入」。
- 由「按默认」推出的连带处置：不再开新一轮发散，直接进收敛轮；默认开关 = `off`（首期 `report`）。

## 待回答的问题

- 无（发散轮已收敛；剩余三项属 Step 05 架构裁决或 Step 03 取证，见「收敛轮 / 交叉裁决点」，宿主会带默认处置继续）。
