# Agent 核心（`agent/`）

> 状态：实现细节参考，自 [`framework.md`](../framework.md) **4.2** 迁出（2026-11-24 整理；编号不变，
> 其它文档里「4.2」的引用即指本页）。架构视角（项目定位 / 数据流 / 模块 DAG / 各模块职责与边界）见
> [`framework.md`](../framework.md)，安全立场（canonical）见 [§4.18](../framework.md#418-安全口径canonical)，
> 扩展页总索引见 [`frame/README.md`](README.md)。

## 4.2 Agent 核心 (`agent/`)

### loop.py — 主循环（façade）

> **Phase 2 façade 化（2026-09-21）**：`AgentLoop` 保留依赖注入装配、公共入口与同名委托；循环策略拆为 sibling 模块——`run_lifecycle.py`（状态数据类 `AgentState`/`_RunInit`/`_ResumeState` + 初始化分叉 + 非流式循环体 + 终结/检查点）、`stream_runtime.py`（流式循环体）、`resume_runtime.py`（快照重建续跑状态）、`context_runtime.py`（迭代控制/消息追加/压缩/窗口重置）、`message_ports.py`（steering/follow-up 注入 + 协作式暂停）。下表方法在 façade 上保留同名委托，实现位于对应策略模块；`AgentLoop` 与状态类的导入路径不变（策略模块运行期不反向导入 loop，仅 TYPE_CHECKING）。

| 组件 | 说明 |
|------|------|
| `AgentState` | 单次运行的可变状态（消息列表、迭代计数、结果） |
| `AgentLoop` | 核心编排器，循环调用 Provider → 执行 Tool → 直到获得文本回答 |
| `run(prompt)` | 入口方法，构建初始消息后进入循环 |
| `run_stream(prompt)` | 流式入口，逐步 yield `StreamEvent`（`text`/`tool_call`/`tool_result`/`done`）；`tool_call` 在执行前发出并带 `tool_target`（作用对象摘要），`tool_result` 带 `tool_name`/`tool_error`；命中 `tool_calls` 时回退 `send()` 重取该轮调用 |
| `resume(run_id)` | 从 `RunStore` 加载快照续跑（P3）：COMPLETED 直接返回 `final_answer`，否则用 `metadata['progress_summary']` 重建窗口续跑，同 `run_id` 跨多段 context window；内部经 `_resume` 注入 `run()` 的初始化分支 |
| `resume_stream(run_id)` | `resume` 的流式版（P5-5）：COMPLETED 产出单个携带缓存答案的 `done` 事件；否则同上重建窗口后经 `_resume` 注入 `run_stream()` 流式续跑 |
| `pause()` / `unpause()` / `is_paused` | 协作式暂停/恢复当前循环（`asyncio.Event` 实现）：`pause()` 后循环在下一轮边界挂起（进行中的 LLM 调用跑完），`unpause()` 从挂起点原地继续；`is_paused` 反映请求态。每次 run 结束（完成/失败/取消）在 `_persist_and_cache` 自动复位，不泄漏到下一次 run |
| `_build_system()` | 构建系统提示词（含人格/上下文/技能/记忆注入，见下方注入顺序） |
| `_call_provider()` | 通过 Middleware 链调用 Provider，含 Token 估算对比 |
| `_execute_tools()` | `asyncio.gather()` 并行执行所有 tool_calls |
| `_execute_one()` | `ExecutionLedger.acquire()` 幂等/租约（key=`run_id:call.id`；COMPLETED 短路返回缓存，但**命中仍复核 policy**——若已收紧为 `BLOCKED` 则 bypass 缓存走正常链路，防策略变更后泄漏旧结果；lease-active 即 RUNNING 未过期则跳过执行、返回 `is_error` skip 提示防并发/重入）→ **在途期间后台续租**（`_renew_ledger_lease`，工具可跑数分钟，固定租约会让记录被 prune 误判为孤儿删除）→ `PolicyEngine.evaluate()` → `ToolExecutor` 分发（内部 `SafetyGuard.check()`）→ handler → `ledger.complete()`/`fail()` 回写（**回写失败只记 warning，不改写工具结果**；成功路径带 `recreate_if_missing=True`，记录被清则**重建为 COMPLETED** 以保住幂等缓存）；防 window_reset 后模型重发相同 `tool_call.id`（P4，见 4.12） |
| `last_usage` | 最近一次 `run()` 的累计 `TokenUsage` |
| `last_iteration` | 最近一次 `run()`/`run_stream()` 的迭代次数 |
| `last_run_context` | 最近一次 `run()` 的 `RunContext`（run_id / 迭代 / 审批·沙箱授权元数据） |
| `active_tool` | **在途**工具批次摘要（如 `file_read → src/a.py`；多调用带 `(+N)`），由 `activity_label` 拼接：批次执行期间非空、结束或取消即清空，run 开始（含 `resume`）即重置——状态栏 `🔧 …` 段据此显示「卡在哪个工具」 |
| `tool_activity` | 本次 run 的**调用尝试**活动标签（每次调用一条，run 开始即重置，`resume` 路径同样重置）——执行前登记，被阻止 / 命中 ledger 缓存的调用同样留痕；单次模式跑完由 `cli.display.show_tool_activity` 回显 |

**`AgentLoop.__init__()` 参数：**

| 参数 | 类型 | 说明 |
|------|------|------|
| `provider` | `BaseProvider` | LLM 提供者（必需） |
| `registry` | `ToolRegistry` | 工具注册中心（默认全局单例） |
| `guard` | `SafetyGuard` | 安全防护（默认黑名单模式） |
| `middlewares` | `list[MiddlewareFn]` | 中间件链 |
| `max_iterations` | `int` | 最大迭代次数 |
| `skills` | `SkillStore` | 技能存储（激活技能工具） |
| `facts` | `FactStore` | 事实记忆（激活记忆工具） |
| `profile` | `ProfileStore` | 用户画像（激活画像工具） |
| `session` | `SessionStore` | 会话持久化 |
| `compressor` | `ContextCompressor` | 上下文压缩器（原位摘要，见 4.5） |
| `window_reset` | `WindowResetConfig` | 上下文窗口重置配置（token≥阈值清窗重建 + resume，与 `compressor` **互斥**，见 4.5；P3） |
| `context_dir` | `str` | 上下文文件扫描目录 |
| `soul` | `SoulStore` | 人格加载器 |
| `cron_store` | `JobStore` | Cron 任务存储（激活 Cron 工具） |
| `engine` | `EngineContainer` | 运行时治理容器（policy/executor/store/ledger/events），默认 `EngineContainer.default()`，见 4.12 |
| `run_context` | `RunContext` | 预置的单次运行上下文（一次性，用后清空） |

**系统提示词注入顺序（`_build_system()`）：**

```
1. <identity>        — SOUL.md 人格（最顶层，insert(0) 插到最前）
2. 用户 system 字符串
3. <project-context> — 上下文文件（CONTEXT.md > AGENTS.md > CLAUDE.md）
4. <memory>          — 事实记忆
5. <memory-nudge>    — 记忆保存提醒
6. <profile>         — 用户画像
7. <shell-workspace> — 本 run 的 shell 沙箱工作目录（E40-D2；仅真正生效时注入）
8. <skills>          — 自动匹配的技能
```

稳定前缀原则（2026-10-29）：1-6 是跨 run 稳定块，7-8 是 per-run（沙箱路径）/ per-prompt（技能匹配）
易变块。自动前缀缓存（deepseek/openai 等）按字节匹配、从第一个分叉字节起失效，易变块必须整体排在
稳定块之后，否则排在其后的 memory 等稳定内容每次新 run 都吃全价输入。

### auto_resume.py — 崩溃后自动续跑（E80，默认关）

> 判定器与扫描器住 `agent/`，`engine/` 只把 `close_stale_runs_once()` 的返回形态改成清单
> （`list[str]`）——`engine ↛ agent` 红线由「判定逻辑在 agent、引擎只报事实」守住（AD-80-2）。
>
> 本模块**不属于** `loop.py` 的 façade sibling 策略模块（framework §三 枚举的
> `run_lifecycle` / `stream_runtime` / `resume_runtime` / `context_runtime` / `message_ports` 那五个），
> 而是挂在 run 生命周期旁的独立模块：它不被 `AgentLoop` 委托调用，只被 `run_lifecycle` 在收尾链上后台投递。

| 组件 | 说明 |
|------|------|
| `effective_mode(config)` | 派生**生效档位**：`run_auto_resume_enabled=False` 时恒 `off`（配置里的 `mode` 被忽略），否则取 `run_auto_resume_mode`（`off`/`report`/`resume`）。`off` 档**不构造扫描器、不新增日志行** |
| `judge_auto_resume(snapshot, messages, *, superseded_by)` | 纯函数（无 I/O、不读时钟）：三信号（`status==RUNNING` / `updated_at` 闲置超 `run_stale_idle_hours` / 心跳不新鲜）由 sweep 判定、**本函数刻意不重判**（拿到快照时它已被改写成 FAILED），只补 `COMPLETED` 幂等半边与「已发 `tool_calls` 但缺对应结果」的在途证据，输出 `AutoResumeVerdict`（`resumable` / `reason` / `resumed_from_iteration` / `in_flight_tool`） |
| `AutoResumeScanner` | 两入口：`scan_once`（`report` 档唯一入口，只产 `AutoResumeReport`、零执行，末尾一条 `mode=report` 清单 WARNING）与 `submit`（`resume` 档唯一入口，单 task 内串行 判定 → 占位 → `AgentLoop.resume(run_id)`） |
| `clone_loop_for_resume(loop)` | 续跑用 loop 克隆（`delegation_depth` / `subagent_announcer` 一并带过），不污染当前新 run 的 loop。**两处刻意不随迁**：`engine` 走**浅投影**（`approval_handler=None` ⇒ `APPROVAL_REQUIRED` 落既有阻断路径，后台续跑不抢终端 stdin，也不会替已崩溃的 run 拿到前台用户的 `y`）、`session=None`（续跑**不拥有**会话文件：入口 `mask_session_id_on_resume` 已屏蔽续跑时的 `session_id`，本克隆不共享 `session` 是第二道；续跑内容见 run 快照与事件流）。`steering_callback` / `follow_up_callback` 同样不搬（后台拿不到用户输入） |
| 常数 | `AUTO_RESUME_MAX_PER_PROCESS = 1`（每进程启动上限，**写死、不设配置键**：安全护栏而非运维旋钮）、`AUTO_RESUME_METADATA_KEY = "auto_resume"`、`RESUMED_FROM_ITERATION_KEY = "resumed_from_iteration"`、`AUTO_RESUME_ERROR_PREFIX = "auto-resume attempted:"` |

**触发链（唯一入口）**：本进程首个新 run 启动时 `run_lifecycle.py:240-242` 先 `await close_stale_runs_once()` 拿收尾清单，
非空才 `_schedule_auto_resume(...)` **后台投递**（不 await、恒不抛，异常只记一条 warning，不影响本 run 的 `run_started`）。
候选集**恒等于** sweep 返回值，不二次扫盘——收尾当场已写 FAILED 并删心跳，事后重判必假（AD-80-1）。

**`resume` 档三处可见性**（R4；任一自动续跑都可事后从盘上/日志对账）：

1. `run_started.details.trigger="auto"`（与既有 `resume: true` **并存**，`run_resumed` 未挪用）；
2. `RunContext.metadata["resumed_from_iteration"]`（最近轮边界）；
3. 一条 `WARNING [heagent.agent.auto_resume] run_auto_resume …`，三条落点：判定器降级（`reason=judge_error`）、
   续跑公告（带 `resumed_from_iteration` 与生效 `mode`）、续跑失败（`reason=resume_failed`）。

**续跑内容的落点**（R3 形态②，E81-S08）：续跑**不写**会话文件 —— 入口 `AgentLoop.run()` / `run_stream()`
经 `run_lifecycle.mask_session_id_on_resume()` 屏蔽「续跑 + `session_id`」并存（留一条 WARNING），
`persist_and_cache` 因此在续跑路径永远拿不到 `session_id`；克隆再用 `session=None` 作第二道。
要回看一次续跑跑了什么，看 **run 快照**（`/api/runs/<id>`：`prompt` / `messages` / `final_answer` / `metadata`）
与**事件流**，会话文件里没有续跑段。

**`report` 档一条清单日志**（R8）：该档只列不跑，上面三处一处也走不到（不写事件、不 `resume`），
故唯一取证出口是 `scan_once` 末尾一条清单 WARNING ——

```
run_auto_resume mode=report candidates=<n> resumable=[<run_id>@<resumed_from_iteration>] skipped=[<run_id>:<reason>]
```

两条边界刻意如此：**空清单不产日志**（sweep 无收尾是稳态，记了只会淹掉真信号）；**本行的 `mode=` 取 `scanner.mode`**
——`run_lifecycle._schedule_auto_resume` 的分派与日志都按 `scanner.mode`（配置侧），形参 `mode` 只服务「`off` 档不碰
`loop` 任何属性」那次早退（`scan_once` 自身不校验档位，所以**别**绕开该调用点直接构造 `resume` 档 scanner 去调它）；**在途证据不进 `resumable` 栏**（带在途工具证据的候选按 AD-80-4
fail-closed 判定即拒），其工具 id 随 `skipped` 栏的 `reason`（`in_flight_tool:<call_id>`）一起出现，一处落点即可反查（上面枚举里的
`<tool>` 指的就是这个 `call.id`）。
`reason` 取值复用下面的拒绝面枚举，不新造词。判定器降级（`reason=judge_error`）是**逐 run** 的行，与这条汇总行并存
——「恰一条」只约束汇总行本身（`report` 档不跑 `resume`，故不会有公告/失败行）。两类行字段面不同：**汇总行**只含
`mode` / `candidates` / `run_id@iteration` / `run_id:reason`（无 prompt、无工具入参）；**逐 run 行**另带 `error=`，
其值是 `_exc_brief()` 压过的「类型 + 截断到 200 字符的消息」（异常原文可能夹快照字段或模型输出片段，不整段落盘）。真机承兑口径：
`grep -ahE ' WARNING \[heagent\.agent\.auto_resume\] run_auto_resume ' logs/*.log`。

`metadata["auto_resume"]` 是**在途信标**，终态 checkpoint 前由 `run_lifecycle._clear_auto_resume_mark()` 摘除
（只摘信标、**保留** `resumed_from_iteration`）：不摘的话，自动续跑失败后人工再 `resume()` 同一 run 会被误标成
`trigger="auto"` 并吃到 `auto-resume attempted:` 前缀，而那正是最可能的运维动作。

**取消路径不摘（已知残留）**：`CancelledError` / `GeneratorExit` 从 `run()` / `run_stream()` 直接传出，
不经 `finish_run`（正常完成）也不经 `on_run_failed`（失败）⇒ 两处摘除都不执行，而 `_mark_auto_resume`
在续跑之前就把 `metadata["auto_resume"]=True` 随快照落盘 ⇒ 被取消的自动续跑 run 盘上**留着**该标记，
事后人工 `resume()` 它仍会被标成 `trigger="auto"` 并吃 `auto-resume attempted:` 前缀。同进程由
`AUTO_RESUME_MAX_PER_PROCESS` / 已续集合挡住重复，跨进程重新标记属既有边界。裁定见 E80-S04 收口
（`story-e80-s04-visibility-fallback-plan.md` 的 Implementation Notes）。**同族面**（进程退出 / 容器关闭时
后台任务被回收、无 shutdown 钩子也无超时）与修法约束（取消中再 `await` 会二次取消，需 `shield`）登记为 A82。

**拒绝面（`reason` 枚举）**：`in_flight_tool:<tool>` / `cancelled` / `superseded_by:<run_id>` / `already_completed` /
`already_attempted`（本进程已占位，R7 单一执行者）/ `max_per_process` / `snapshot_missing` / `judge_error` /
`resume_failed` / `cancelled_by_shutdown`（批次被取消或关停打断时「当前那一条」的 skip 原因，E81-S03）/
`cross_process_claimed`（另一进程正占着这条 run 的续跑锁，E81-S06）/
`workspace_busy`（**整批**被 workspace 闸门挡下：同 workspace 上已有前台 run 在跑，E81-S07 形态 B）/
`not_closed`（快照仍 RUNNING，sweep 尚未收尾）/ `already_resumed`（盘上留着自动续跑标记或重放起点）——
后两项只由 judge_closed_auto_resume（已收尾快照重算，E81-S04）产出，`workspace_busy` 只由
`AutoResumeScanner._resume_all` 产出（不经判定器）。**本枚举有跨产物判据**（`tests/test_auto_resume_contract.py` 的
`test_documented_reject_reasons_match_the_code`：本清单与 `REASON_*` 常量逐项相等）——改代码常量或改这张清单
必须同批改另一处，否则守卫转红。取消态口径是**真值即拒、缺失/假值即放行**（`metadata["cancelled"]` 只读不写；反着读会让「有在途证据」
与「用户已取消」两类判据恒不触发）。续跑自身失败写 FAILED 且 `error` 前缀 `auto-resume attempted:`
（唯一落点 `run_lifecycle.py:473`，**默认关时逐字不变**），同进程不重试。

**投递点与 workspace 闸门**（E81-S07 形态 B，A79 下半）：`mode=resume` 时 `init_new_run` 的 sweep 结果
**只挂起**（`loop._pending_auto_resume`），投递点在 run 终结侧 —— `execute_run` / `stream_run` 的 `finally`，
顺序固定 **落盘 → 释放 workspace 锁 → 投递**（换序会让批次撞上自己人的锁 ⇒ 永远 `workspace_busy`）。
workspace 闸门 = 一把按 workspace 推导的锁 `auto_resume.workspace_lock_path()`（`.heagent/workspace-<sha256(root)[:16]>.lock`，
唯一推导点、缺省 workspace = cwd）：前台 run **非阻塞**持有（拿不到照常跑，绝不排队），续跑批次
**非阻塞**尝试（拿不到整批记 `workspace_busy` 并跳过，**并把候选回灌**到挂起清单等下一次 run 终结再投 ——
不回灌就等于「永远不续」）。**互斥是单向的**：批次不会撞进正在跑的前台 run，但前台 run 可以在批次
持锁时照常开跑（用户不被拖慢是规格明文），二者并发改同一 workspace 的那一半由「延后投递」缩小、
不消除。`report` 档仍在 sweep 当场扫（只列不跑、不取锁），`off` 档不挂起不取锁 ⇒ 两档零行为变化。
锁根按 cwd 锚定 ⇒ **同机不同 cwd** 的两个入口算出两把文件（闸门对它们不生效），该边界见 `workspace_lock_path` 的 docstring。

**已知缺口**（不在本模块修，登记在 `_bmad-output/open-items.md`）：跨进程双跑无 claim、同进程与前台 run 共用
workspace 无互斥（A79 —— E81-S06 的按 run 跨进程 claim + E81-S07 形态 B 的延后投递与 workspace 闸门已闭合，
台账改写归 E81-S09）；`resume` 与 `session_id` 并存时会整份覆盖会话（A80 —— E81-S08 已在入口屏蔽该组合，
覆盖在续跑路径结构上不可达，续跑不写会话、内容见快照 + 事件流；台账改写归 E81-S09）；两个旁路标记
`superseded_by` 与 `cancelled` 都只有读侧没有写侧
（A81）；取消/退出路径的标记残留与无 shutdown 取消（A82）；`resume` 档跳过原因零日志、`report` 档清单不可
重算（A83）；`sweep` 与 `prune_runs` 的顺序依赖，陈旧 running 可能先被保留期删掉（A84）。

### middleware.py — 中间件管道

```python
# 类型定义
MiddlewareFn = Callable[[Request, NextFn], Any]

# 组合函数：递归构建中间件链
compose(middlewares, handler) -> NextFn

# 工厂函数：创建重试中间件
make_retry_middleware(max_attempts, base_delay, max_delay) -> MiddlewareFn
```

每个中间件接收 `(Request, NextFn)`，可拦截、修改或短路请求/响应。

### sub.py — 子 Agent

| 组件 | 说明 |
|------|------|
| `SubAgent` | 隔离的 Agent 实例，独立的 Loop + Context；经 `parent_run_id` 继承父 `engine`；可带 `role`（`RoleSpec`：system/allowed_tools/blocked_tools）/`system`/`allowed_tools` 角色化（P1） |
| `SubAgentResult` | 子任务结果（task, output, success, iterations, **run_id**：子 agent 自身 run_id，P5-3 供结构化结果与树形聚合） |
| `run_parallel()` | `asyncio.gather()` 并行运行多个子 Agent |
| `build_subagent_delegates()` | `agent/delegation.py`：为 tools 层组装单任务/并行委派回调（`DelegateOne`/`DelegateMany`），把 `SubAgentResult` 映射为工具层 `SubTaskOutcome`；`AgentLoop._runtime_scope` 每次 run 绑定、退出解绑；`depth` 入参 +1 写入子 Agent（递归深度闸门输入） |

子 Agent 默认带 `ContextCompressor`（短任务走原位压缩），可经 `window_reset` 参数启用跨窗口续跑（长任务场景，P5-2 已交付）。角色化时由父 `engine` 经 `dataclasses.replace` 换角色专属 `PolicyEngine`（allowed_tools/blocked_tools），其余运行时服务（store/ledger/events）复用。
