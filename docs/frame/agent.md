# Agent 核心（`agent/`）

> 状态：实现细节参考，自 [`framework.md`](../framework.md) **4.2** 迁出（编号不变，
> 其它文档里「4.2」的引用即指本页）。架构视角（项目定位 / 数据流 / 模块 DAG / 各模块职责与边界）见
> [`framework.md`](../framework.md)，安全立场（canonical）见 [§4.18](../framework.md#418-安全口径canonical)，
> 扩展页总索引见 [`frame/README.md`](README.md)。

## 4.2 Agent 核心 (`agent/`)

### loop.py — 主循环（façade）

> **façade 结构**：`AgentLoop` 保留装配、公共入口与同名委托；策略拆为八个 sibling 模块——`run_lifecycle.py`（状态类 `AgentState`/`_RunInit`/`_ResumeState` + 初始化分叉 + 非流式循环体 + 自动续跑投递/收尾）、`run_persist.py`（终结与 run 快照持久化：`finish_run`/`on_run_failed`/`persist_and_cache`/`checkpoint`/`start_run_record`；更低一层，被 `run_lifecycle` re-export 以保持 `run_lifecycle.<name>` 调用面）、`stream_runtime.py`（流式循环体）、`resume_runtime.py`（快照重建续跑状态）、`cancel_runtime.py`（用户取消 → 快照 `metadata["cancelled"]` 的唯一写侧）、`idle_watchdog.py`（run 级无进展看门狗，默认关）、`context_runtime.py`（迭代控制/消息追加/压缩/窗口重置）、`message_ports.py`（steering/follow-up 注入 + 协作式暂停）。下表方法 façade 同名委托，实现居对应模块；导入路径不变（策略模块运行期不反向导入 loop，仅 TYPE_CHECKING）。

| 组件 | 说明 |
|------|------|
| `AgentState` | 单次运行的可变状态（消息列表、迭代计数、结果） |
| `AgentLoop` | 核心编排器，循环调用 Provider → 执行 Tool → 直到获得文本回答 |
| `run(prompt)` | 入口方法，构建初始消息后进入循环 |
| `run_stream(prompt)` | 流式入口，逐步 yield `StreamEvent`（`text`/`tool_call`/`tool_result`/`done`）；`tool_call` 执行前发出、带 `tool_target`（作用对象摘要），`tool_result` 带 `tool_name`/`tool_error`；命中 `tool_calls` 回退 `send()` 重取该轮调用 |
| `resume(run_id)` | 从 `RunStore` 加载快照续跑（P3）：COMPLETED 直接返回 `final_answer`，否则用 `metadata['progress_summary']` 重建窗口、同 `run_id` 跨多段 context window；经 `_resume` 注入 `run()` 初始化分支。**另一执行者正持有这条 run 时抛 `AgentResumeError`**（执行权锁，见下） |
| `resume_stream(run_id)` | `resume` 流式版（P5-5）：COMPLETED 产出单个带缓存答案的 `done` 事件；否则同上重建窗口后经 `_resume` 注入 `run_stream()` 流式续跑 |
| `pause()` / `unpause()` / `is_paused` | 协作式暂停/恢复（`asyncio.Event`）：`pause()` 后循环在下一轮边界挂起（进行中 LLM 调用跑完），`unpause()` 原地继续；`is_paused` 反映请求态。每次 run 结束（完成/失败/取消）在 `_persist_and_cache` 自动复位，不泄漏到下一次 run |
| `_build_system()` | 构建系统提示词（含人格/上下文/技能/记忆注入，见下方注入顺序） |
| `_call_provider()` | 通过 Middleware 链调用 Provider，含 Token 估算对比 |
| `_execute_tools()` | `asyncio.gather()` 并行执行所有 tool_calls |
| `_execute_one()` | `ExecutionLedger.acquire()` 幂等/租约（key=`run_id:call.id`；COMPLETED 短路返回缓存但**命中仍复核 policy**，已收紧为 `BLOCKED` 则 bypass 缓存走正常链路、防策略变更后泄漏旧结果；lease-active 未过期则跳过执行、返回 `is_error` skip 提示防并发/重入）→ 在途后台续租 `_renew_ledger_lease`（工具可跑数分钟，固定租约会被 prune 误判孤儿删除）→ `PolicyEngine.evaluate()` → `ToolExecutor`（内部 `SafetyGuard.check()`）→ handler → `ledger.complete()`/`fail()` 回写（失败只记 warning、不改写工具结果；成功带 `recreate_if_missing=True`，记录被清则重建为 COMPLETED 保幂等缓存）；防 window_reset 后重发相同 `tool_call.id`（P4，见 4.12） |
| `last_usage` | 最近一次 `run()` 的累计 `TokenUsage` |
| `last_iteration` | 最近一次 `run()`/`run_stream()` 的迭代次数 |
| `last_run_context` | 最近一次 `run()` 的 `RunContext`（run_id / 迭代 / 审批·沙箱授权元数据） |
| `active_tool` | **在途**工具批次摘要（如 `file_read → src/a.py`，多调用带 `(+N)`），`activity_label` 拼接：批次执行期间非空、结束或取消即清空，run 开始（含 `resume`）即重置——状态栏 `🔧 …` 段据此显示「卡在哪个工具」 |
| `tool_activity` | 本次 run 的**调用尝试**活动标签（每次调用一条，run 开始即重置，`resume` 同样重置）——执行前登记，被阻止/命中 ledger 缓存同样留痕；单次模式跑完由 `cli.display.show_tool_activity` 回显 |

**执行权锁（同一 `run_id` 只能有一个执行者，2026-12-06 修审查 H1）**：每次执行（`run()` / `run_stream()` / `resume()` / `resume_stream()`，含后台自动续跑）都**非阻塞**取一把按 run 的锁 `<项目>/.heagent/runs/<run_id>.run.lock`（落点由 `RunStore.execution_lock_path` 给、持有期 = 整次执行），由循环体的 `finally` 在**终态落盘之后**释放；`resume()` / `resume_stream()` 的锁在 façade 层（`resume_runtime.locked_resume_state`）就取，**先持锁再读快照**，随后经 `_ResumeState.execution_lock_held` 通知 `init_or_resume` 不要二次取锁（同一进程再 open 同一个锁文件会自己挡住自己），释放点仍是整次 `run()` 结束后。它是「这条 run 现在有没有人在跑」在 **`resume` 面**的唯一盘面信号（陈旧收尾与自动续跑的**候选**判定仍按 mtime / 心跳 / 快照元数据，见下方「跨进程唯一执行者」与 `frame/engine.md` 的 `store.py` 行）：`updated_at` 只在轮边界刷新、`.alive` 心跳只覆盖工具在途，两者都答不了「另一进程正在跑同一个 `run_id` 吗」——而这正是人工 resume 撞在途 run 的形状（两个执行者各自 checkpoint、互相覆写同一份快照，不需要时序巧合）。两条口径**方向相反、故意的**：`resume()` 拿不到锁 ⇒ `AgentResumeError` **fail-closed**，且闸门在写任何盘上数据（含 `run_started` 后的首个检查点）**之前**（续跑的正当理由就是「这条 run 已经没人跑了」，拿不到锁正是反证）；全新 run 拿不到锁 ⇒ 一条 WARNING 后**照常跑**（`run_id` 本次新铸、没有第二个执行者能持有它，前台 run 绝不为一把 advisory 锁让路）。崩溃时 advisory 锁随进程退出自动释放 ⇒ 死 run 没有持有者，人工恢复照旧可做（用 `updated_at` 判活会把 6 小时内的手工崩溃恢复一并拒掉，故不取那条路）。自动续跑的善后（`auto_resume._record_failed_before_start`：补 `error` 前缀 + 摘标记）**持锁覆盖整段读改写**——不是「探一下就放」，那会在探测与写盘之间留一个窗口，让对方刚好在那个窗口取的 checkpoint 被旧快照整份覆写；别人持有就一个字都不写（那条快照归在途的 run，往上写 `error` 只会让一条正跑着的 RUNNING 快照看起来「失败过」），已在别处跑完（`COMPLETED`）的快照同样跳过。**标记写入同理**（`auto_resume._mark_auto_resume`，2026-12-08 审查 L5）：`load → 写 metadata → save` 整段持同一把执行权锁，拿不到就一个字都不写并返回 `False` —— 否则它与人工续跑者刚落的 init checkpoint 是同一份快照的两次读改写，后写的赢。同一条口径的对外表现：`resume()` 因执行权锁被拒时，自动续跑把该 run 记成 `cross_process_claimed`（并发现实，与占位锁被拒同族）而**不是** `resume_failed`（失败面）；`_mark_auto_resume` 拿不到锁走同一个 reason、同一条逐 run WARNING。判据 `tests/test_run_execution_lock.py`。

**输出契约（E86 R2，`output_tag`，默认关）**：收尾前 `run_lifecycle.enforce_output_contract` 取最后一条 assistant
文本里 `<tag>…</tag>` 的 JSON（纯函数住 `agent/output_contract.py`：取**最后**一段、剥 ```json 围栏、坏输入返 `None`
不抛），按**内置固定 schema**（`{tag: str, payload: object}`，`payload.declared_paths` 必须是字符串列表）校验；
不合规则在**同一个 run 内**追加一条 user 纠正消息（带逐条问题）重问，预算 `output_max_retries`（0=不重问）。
三条边界：① 重问**不推进 `iteration`**（格式返工不是新思路，否则迭代预算被格式问题偷走）；② 耗尽 ⇒
`structured_output=None` + WARNING，run **照常 COMPLETED**（「模型没按格式答」不是 run 失败）；③ 结果经
`run_persist._record_vcs_facts` 的收尾 `load → save` 落 `RunSnapshot.structured_output`，与 VCS 事实**互不牵连**
（非 git 项目照样落盘）；④ `run` / `run_stream` 两个入口都调同一个函数。消费方 = `scripts/verify_world.py ledger --run`
的声明写集（无值 ⇒ `UNVERIFIABLE`）。判据 `tests/test_output_contract.py`、`tests/test_verify_world.py`。

**完成标记短路（E86 R4，`completion_signal`，默认关）**：每轮「assistant 回复已落上下文 + 已 checkpoint」之后问一次
`marker_short_circuits`——只看最后一条 assistant 文本的**结尾 200 字符**（`detect_marker`；中段提及不算，如「等拿到
DONE 再跑」）。命中 ⇒ 写 `RunContext.metadata["completion_signal"]`（审计痕迹）、置 `shortcut` 跳出内层与外层，
**工具与 follow-up 都不再跑**，直接走既有 `finish_run`（不新造收尾路径）；命中那轮请求的工具由
`record_skipped_tool_calls` 补一条 `role=tool`「not executed: completion signal observed」占位——不补就会在转录里
留下无配对 `tool_call`，同会话的后续 run 会被 provider 拒收、`auto_resume._in_flight_tool_id` 也会误判在途。
默认空 ⇒ 一次都不扫描（连 `output_contract` 都不 import）。**能力储备**：不接线到默认 prompt 面（不给模型提示存在
这个标记），要用的用户自己在 prompt 里要求以该标记收尾。判据 `tests/test_completion_signal.py`。

**静默三档（E86 R5，`agent/idle_watchdog.py`）**：run 卡住时三条判据**各管一段、互不取代**，别混用也别拿一条替代另一条。

| 判据 | 触发条件 | 落地形态 | 默认 |
|------|----------|----------|------|
| **P4 无进展看门狗**（`run_idle_timeout_seconds`） | run **内**超过 N 秒没有任何进展点（每轮 LLM 调用前 / assistant 回复后 / 工具批次前后 / **每个流式 chunk**） | 看门狗取消 run 任务 → 走既有 `on_run_failed` 收尾成 `FAILED`，错误文本 `idle timeout after <N>s (no progress)`，`metadata["idle_timeout_seconds"]=N` 留审计痕迹 | **0 = 关**（不建任务、零日志、零开销） |
| **陈旧 RUNNING 收尾**（`run_stale_idle_hours`） | 盘上快照 `updated_at` 超 6h 且无 `.alive` 心跳（**进程已死 / 卡在无 await 的同步段**） | `RunStore.close_stale_running` 写 `FAILED`（不推 `updated_at`），供 sweep / `doctor` / prune 触发 | 6.0（常开） |
| **ledger 在途租约**（120s，`tool_execution._renew_ledger_lease`） | 工具在途期间续租，逾期即视为孤儿 | `prune` 回收那条在途工具记录（否则永久「在途」挡住重试） | 常开 |

三条边界：① P4 **在途工具区间不计静默**（`IdleWatchdog.hold()`）——`shell` 的合法耗时可远超阈值，算成无进展就是误杀；代价是**挂死的工具**不归 P4 管，归 ledger 租约与 6h 兜底；② P4 的取消**不置** `user_cancel_requested` ⇒ 不会误写 `metadata["cancelled"]`（用户取消档照旧），而 `resume` 档依赖「这条 run 没有取消痕迹」，故两者必须分开；③ P4 只改 run 的**终态与错误文本**，不改 `updated_at` / 心跳 / 租约的语义，也不让 6h 判据变松或变紧。判据 `tests/test_run_idle_watchdog.py`。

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

**会话历史的注入窗口**（`SESSION_HISTORY_MAX_TOKENS`，默认 32000，`0`=不限）：`init_new_run` 恢复会话历史后按
token 预算只保留**最近**若干条进 `state.messages`（`context/history_window.fit_history_window`，切点落在工具事务
边界上，窗口首条不会是孤立 `TOOL`）；被裁前缀记进 `AgentState.history_prefix`，收尾 `persist_and_cache` 经
`_session_messages_for_save` 拼回再 `save(base=…)` ⇒ **会话文件不因预算变短**。与另两层分工：压缩器按本 run 实际
用量折叠运行中的上下文、`window_reset` 达阈值清窗重建，本窗口只管**起步前注入多少历史**（T-20261208-1 待定①）。裁过就发一条 `history_window_trimmed` 事件（`before`/`after`/`budget`，排在 `run_started` 之后；没裁一条都不发）。
判据 `tests/test_session_history_window.py`。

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

稳定前缀原则：1-6 是跨 run 稳定块，7-8 是 per-run（沙箱路径）/ per-prompt（技能匹配）易变块；自动前缀缓存按字节匹配、从第一个分叉字节起失效，易变块必须整体排在稳定块之后，否则排在其后的 memory 等稳定内容每次新 run 都吃全价输入。

### auto_resume.py — 崩溃后自动续跑（默认关）

> 判定器与扫描器住 `agent/`，`engine/` 只把 `close_stale_runs_once()` 的返回形态改成清单（`list[str]`）——`engine ↛ agent` 红线由「判定逻辑在 agent、引擎只报事实」守住。
> 本模块**不属于** `loop.py` 的 façade sibling 策略模块（framework §三 枚举的那六个），而是挂在 run 生命周期旁的独立模块：不被 `AgentLoop` 委托调用，只被 `run_lifecycle` 在收尾链上后台投递。

| 组件 | 说明 |
|------|------|
| `effective_mode(config)` | 派生**生效档位**：`run_auto_resume_enabled=False` 时恒 `off`（配置里的 `mode` 被忽略），否则取 `run_auto_resume_mode`（`off`/`report`/`resume`）。`off` 档**不构造扫描器、不新增日志行** |
| `judge_auto_resume(snapshot, messages, *, superseded_by)` | 纯函数（无 I/O、不读时钟）：三信号（`status==RUNNING`/闲置超 `run_stale_idle_hours`/心跳不新鲜）由 sweep 判定、**本函数刻意不重判**（拿到快照时已改写成 FAILED），只补 `COMPLETED` 幂等半边与「已发 `tool_calls` 但缺对应结果」的在途证据，输出 `AutoResumeVerdict`（`resumable`/`reason`/`resumed_from_iteration`/`in_flight_tool`） |
| `AutoResumeScanner` | 两入口：`scan_once`（`report` 档唯一入口，只产 `AutoResumeReport`、零执行，末尾一条 `mode=report` 清单 WARNING）与 `submit`（`resume` 档唯一入口，单 task 内串行 判定 → 占位 → `AgentLoop.resume(run_id)`） |
| `clone_loop_for_resume(loop)` | 续跑用 loop 克隆（`delegation_depth`/`subagent_announcer` 一并带过），不污染当前新 run 的 loop。**两处刻意不随迁**：`engine` 走**浅投影**（`approval_handler=None` ⇒ `APPROVAL_REQUIRED` 落既有阻断路径，后台续跑不抢终端 stdin、不替已崩溃的 run 拿前台用户的 `y`）；`session=None`（续跑**不拥有**会话文件：入口 `mask_session_id_on_resume` 已屏蔽续跑时的 `session_id`，本克隆不共享 `session` 是第二道）。`steering_callback`/`follow_up_callback` 同样不搬（后台拿不到用户输入） |
| 常数 | `AUTO_RESUME_MAX_PER_PROCESS = 1`（每进程启动上限，**写死、不设配置键**：安全护栏而非运维旋钮；**只按「真开跑」的 `_RESUMED_RUN_IDS` 计数**，被 `cross_process_claimed` / 锁内 `already_resumed` 等挡下的占位不烧额度）、`AUTO_RESUME_METADATA_KEY = "auto_resume"`、`RESUMED_FROM_ITERATION_KEY = "resumed_from_iteration"`、`AUTO_RESUME_ERROR_PREFIX = "auto-resume attempted:"`、`AUTO_RESUME_LOCK_TIMEOUT = 5.0`（抢锁超时，秒） |

**触发链（唯一入口）**：本进程首个新 run 启动时 `run_lifecycle.init_new_run` 先 `await close_stale_runs_once()` 拿收尾清单（必须先于 `prune_runs_once()`：prune 只按 mtime 判过期，先 prune 会让陈旧快照既拿不到 FAILED 也进不了清单；顺序机制见 `docs/frame/engine.md` 的「全新 run 启动时的三段维护顺序」）。候选集**恒等于** sweep 返回值，不二次扫盘——收尾当场已写 FAILED 并删心跳，事后重判必假。
`report` 档当场 `_schedule_auto_resume(...)` **后台投递**（不 await、恒不抛，异常只记一条 warning，不影响本 run 的 `run_started`）；`resume` 档只挂起，投递点见下面「投递点与 workspace 闸门」。

**`resume` 档三处可见性**（任一自动续跑都可事后从盘上/日志对账）：① `run_started.details.trigger="auto"`（与既有 `resume: true` **并存**，`run_resumed` 未挪用）；② `RunContext.metadata["resumed_from_iteration"]`（最近轮边界）；③ 一条 `WARNING [heagent.agent.auto_resume] run_auto_resume …`，三条落点：判定器降级（`reason=judge_error`）、续跑公告（带 `resumed_from_iteration` 与生效 `mode`）、续跑失败（`reason=resume_failed`）。
**续跑内容的落点**：续跑**不写**会话文件——入口 `AgentLoop.run()`/`run_stream()` 经 `run_lifecycle.mask_session_id_on_resume()` 屏蔽「续跑 + `session_id`」并存（留一条 WARNING），`persist_and_cache` 因此在续跑路径永远拿不到 `session_id`，克隆再以 `session=None` 作第二道。要回看一次续跑跑了什么，看 **run 快照**（`/api/runs/<id>`：`prompt`/`messages`/`final_answer`/`metadata`）与**事件流**，会话文件里没有续跑段。快照里的 `messages` 是**注入窗口内**的消息：被 `SESSION_HISTORY_MAX_TOKENS` 裁掉的更早历史只留在会话文件里，续跑不会带回（与「续跑不拥有会话文件」同源）。

**`run_auto_resume` 日志契约**：`report` 档只列不跑，上面三处一处也走不到（不写事件、不 `resume`），唯一取证出口是 `scan_once` 末尾一条清单 WARNING——

```
run_auto_resume mode=report candidates=<n> resumable=[<run_id>@<resumed_from_iteration>] skipped=[<run_id>:<reason>]
```

`resume` 档收尾汇总行与之**同形同字段**，只把 `resumable=[…]` 换成 `executed=[…]`（该档可续条目早已被逐 run 公告过，这里要报的是「最终到底续了哪几条」）——

```
run_auto_resume mode=resume candidates=<n> executed=[<run_id>@<iter> …] skipped=[<run_id>:<reason> …]
```

两类行字段面不同：**汇总行**只含 `mode`/`candidates`/`run_id@iteration`/`run_id:reason`（无 prompt、无工具入参）；**逐 run 行**（判定器降级 `judge_error`、公告、失败）另带 `error=`，值是 `_exc_brief()` 压过的「类型 + 截断到 200 字符的消息」（异常原文可能夹快照字段或模型输出片段，不整段落盘）；「恰一条」只约束汇总行，判定器降级是逐 run 行、与之并存（`report` 档不跑 `resume`，不会有公告/失败行）。`reason` 取值复用下面的拒绝面枚举，不新造词。
**在途证据不进 `resumable` 栏**（fail-closed 判定即拒），工具 id 随 `skipped` 栏的 `reason`（`in_flight_tool:<call_id>`）一起出现，拒绝面枚举里的 `<tool>` 指的就是这个 `call.id`；本行的 `mode=` 取 `scanner.mode`（`run_lifecycle._schedule_auto_resume` 的分派与日志都按它，形参 `mode` 只服务「`off` 档不碰 `loop` 任何属性」那次早退，**别**绕开该调用点直接构造 `resume` 档 scanner 去调它）。
**空清单不产日志**（sweep 无收尾是稳态，记了只会淹掉真信号；`submit` 在空清单已返 `None`）；被 `in_flight_tool`/`cancelled`/`superseded_by`/`already_completed`/`already_attempted`/`max_per_process` 挡下的候选没有逐 run 日志（`report.skipped` 只活在内存 `last_report` 里），本汇总行是它们唯一的日志落点；取消批次另有一条同形行带 `cancelled=true`（见「取消路径摘标记」）。
**判别两类 `run_auto_resume` 行只看 `candidates=`**：逐 run 公告行（`run_id=… resumed_from_iteration=… mode=…`）与失败行从不带它 ⇒ 真机承兑按行内是否含 `candidates=` 分流，别把汇总行读成第二次续跑。真机承兑口径：`grep -ahE ' WARNING \[heagent\.agent\.auto_resume\] run_auto_resume ' logs/*.log`。

`metadata["auto_resume"]` 是**在途信标**，终态 checkpoint 前由 `run_persist._clear_auto_resume_mark()` 摘除（只摘信标、**保留** `resumed_from_iteration`）。
不摘的话，自动续跑失败后人工再 `resume()` 同一 run 会被误标成 `trigger="auto"` 并吃到 `auto-resume attempted:` 前缀，而那正是最可能的运维动作。

**取消路径摘标记**：`CancelledError` 不经 `finish_run`（正常完成）也不经 `on_run_failed`（失败）⇒ 那两处的 `_clear_auto_resume_mark()` 都不执行，而 `_mark_auto_resume` 在续跑**之前**就把 `metadata["auto_resume"]=True` 随快照落盘。故 `_resume_all` 的 `except asyncio.CancelledError` 分支在 `raise` 之前做三件事：① 发一条同形汇总行（`cancelled=true`，当前那条记 `skipped=[<run_id>:cancelled_by_shutdown]`）；② `await asyncio.shield(self._clear_auto_resume_mark(run_id))` 摘标记；③ 原样上抛取消信号。
**必须 shield**——取消中的任务直接 `await` 会立刻被二次取消、清理跑不完；日志不 `await`，故汇总行放在 shield **之前**，二次取消也至少留一行。取消**不写终态、不加** `auto-resume attempted:` 前缀（取消不是失败，终态保持 sweep 写的 `FAILED`）。
覆盖面限定在「标记已落盘 → `resume()` 未返回」这一窗口：取消落在更早的 `_judge_into`/`_claim`/抢锁上时盘上没有本进程写的标记，无善后可做，也**不**记 `cancelled_by_shutdown`（该 reason 的语义是「标记已落盘、续跑被打断」，套在未落标记的候选上只会误导事后 triage）。
判据 `tests/test_auto_resume_cancel.py`（三例：取消后快照无该键且 `status` 仍 `failed` / 清理期二次取消仍抛原始 `CancelledError` / 未标记的 run 被取消零写盘）。

**拒绝面（`reason` 枚举）**：`in_flight_tool:<tool>` / `cancelled` / `superseded_by:<run_id>` / `already_completed` /
`already_attempted`（本进程已占位）/ `max_per_process` / `snapshot_missing` / `judge_error` /
`resume_failed` / `cancelled_by_shutdown`（批次被取消或关停打断时「当前那一条」的 skip 原因）/
`cross_process_claimed`（另一进程正占着这条 run 的续跑锁，**或**另一执行者正持有它的执行权锁——两种都是「这条 run 已有人管」，不是失败）/
`workspace_busy`（**整批**被 workspace 闸门挡下：同 workspace 上已有前台 run 在跑）/
`not_closed`（快照仍 RUNNING，sweep 尚未收尾）/ `already_resumed`（盘上留着自动续跑标记或重放起点）——
后两项只由 judge_closed_auto_resume（已收尾快照重算）产出，`workspace_busy` 只由
`AutoResumeScanner._resume_all` 产出（不经判定器）。**本枚举有跨产物判据**（`tests/test_auto_resume_contract.py` 的 `test_documented_reject_reasons_match_the_code`：本清单与 `REASON_*` 常量逐项相等）——改代码常量或改这张清单必须同批改另一处，否则守卫转红。取消态口径是**真值即拒、缺失/假值即放行**（`metadata["cancelled"]` 的写入侧见下方「取消面」段：只有用户发起的取消才写；反着读会让「有在途证据」与「用户已取消」两类判据恒不触发）。
续跑自身失败写 FAILED 且 `error` 前缀 `auto-resume attempted:`（唯一落点 `run_persist.on_run_failed`（`run_lifecycle` re-export），**默认关时逐字不变**），同进程不重试。

**取消面：用户取消 ⇒ 快照 `metadata["cancelled"]`（A81，2026-12-08 用户裁定）**

为什么需要一次显式写盘：`CancelledError` 是 `BaseException`，**不进** `on_run_failed`；`finally` 的 `persist_and_cache` 只存会话、**不存 run 快照** ⇒ 用户取消后快照停在 `RUNNING` 且没有任何取消痕迹；`close_stale_running` 在 6 小时后把它收尾成 `FAILED`，自动续跑据此判它可续 —— **用户明确取消过的 run 会被续起来**。

- **两种取消形态**：`asyncio.CancelledError`（协作取消：双 Esc / `DELETE` / GUI 停止 / CLI 首次 Ctrl+C / drain）与 `KeyboardInterrupt`（同步直冒的中断，如二次 Ctrl+C 或非 `asyncio.Runner` 宿主）。两条运行时的两个分支都调 `record_user_cancel`，`KeyboardInterrupt` 分支先补置意图（KI 只可能是用户动作；SIGTERM / 关停不走它）。
- **写入侧**：`agent/cancel_runtime.py::record_user_cancel`（主循环 `execute_run` / `stream_run` 的取消分支，走已持有执行权锁下的 `RunStore.checkpoint`）与 `agent/cancel_runtime.py::record_init_cancel`（初始化段 `init_or_resume` / `init_new_run` 在快照已落盘——新 run 由 `start_run_record` 写出、续跑为旧快照——之后、进入主循环 `try` 之前被打断，关锁前仅对盘上**已有**快照回写 `metadata["cancelled"]=True`，快照未写出时不凭空建档）。两处均按 best-effort 处理（取消态再 await 可能立刻收到第二次 `CancelledError`，吞掉并记 WARNING，取消语义仍由 `raise` 保留）。
- **意图来源**（`AgentLoop.mark_user_cancelled()`：取消**之前**置位，`run()` / `run_stream()` 入口复位）：HTTP/WS 的 `DELETE /api/runs/<id>` 与 `cancel_run` —— `HttpRunService.cancel_run` 先调 `record.on_user_cancel()`（由 `HttpAgentHandler.__call__` 经 `RunEventPublisher.set_user_cancel_hook` 注入 `loop.mark_user_cancelled`，传输层只存无参回调、不认识 `AgentLoop`）再 `task.cancel()`；GUI `AgentBridge.cancel()`；CLI 交互的双 Esc 与 Ctrl+C 补取消（非 tty 路径也经 `asyncio.shield(run_task)` 避免 asyncio 先连带取消子任务而跳过 `finally` 置意图）；单次入口 `heagent run`（`_run_single` 经 `cancel_runtime.await_in_foreground` 用 `asyncio.shield` 接住 `asyncio.Runner` 首次 Ctrl+C 对主任务的取消，先置意图再取消并回收子任务、原样上抛）。
- **刻意不写**：服务关停 / `drain_auto_resume_tasks` / 看门狗超时（`idle` / `tool` / `hard`）。那些 run 的续跑兜底仍是 sweep + `already_resumed` —— 不做成「任何取消都永不再续」。
- 判据：`tests/test_user_cancel_marker.py`（流式 / 非流式两条入口 × 有意图 / 无意图对照 + `record_user_cancel` 未置位零写盘 + GUI / CLI / `await_in_foreground` / `_run_single` 接线的 AST 判据 + 初始化段取消 / KI / 续跑 init / 快照未写出边界 + 单次入口 `_run_single` 外层取消与内层自取消对照）；`tests/test_cli_run_prompt.py`（tty 与非 tty 两条路径在流任务收到取消那一刻意图已置位）；`tests/network/test_http_run_service.py::TestCancellationHonesty::test_cancel_run_notifies_the_runtime_before_cancelling`（钩子在 `cancel()` **之前**被调，顺序即判据）。

**投递点与 workspace 闸门**：`mode=resume` 时 `init_new_run` 的 sweep 结果**只挂起**（`loop._pending_auto_resume`），投递点在 run 终结侧——`execute_run`/`stream_run` 的 `finally`，顺序固定**落盘 → 释放 workspace 锁 → 投递**（换序会让批次撞上自己人的锁 ⇒ 永远 `workspace_busy`）。
workspace 闸门 = 一把按 workspace 推导的锁 `auto_resume.workspace_lock_path()`（`<data_root>/workspace-<sha256(root)[:16]>.lock`，唯一推导点、缺省 workspace = cwd）：前台 run **非阻塞**持有（拿不到照常跑、绝不排队——用户不被拖慢是规格明文），续跑批次**非阻塞**尝试（拿不到整批记 `workspace_busy` 并跳过，**并把候选回灌**到挂起清单等下一次 run 终结再投——不回灌就等于「永远不续」）。
**互斥是单向的**：批次不会撞进正在跑的前台 run，但前台 run 可在批次持锁时照常开跑，二者并发改同一 workspace 的那一半由「延后投递」缩小、不消除。`report` 档仍在 sweep 当场扫（只列不跑、不取锁），`off` 档不挂起不取锁 ⇒ 两档零行为变化。
锁根 = 工作区的运行态数据根（`auto_resume._lock_dir(root)`）：锁文件是 workspace 根的纯函数，共享同一数据根的入口无论从哪个 cwd 启动都算到同一把锁，项目树里不留锁文件（`RunStore` 的执行权锁不同，随 runs 落项目声明区 `<项目>/.heagent/runs/`）。跨机器的两个进程不共享此锁，边界见 `workspace_lock_path` 的 docstring。

**跨进程唯一执行者**：`_ATTEMPTED_RUN_IDS` 与 `AUTO_RESUME_MAX_PER_PROCESS` 只在**本进程**内生效（CLI + GUI/daemon 同时启动会各自扫到同一个可续 run、各续一次），故「二次判定 → 写标记 → `resume()`」整段再套一把跨进程锁：`auto_resume._claim_lock_path(run_id, workspace_root)` = **按 run 一文件** `<数据根>/auto_resume-<run_id>.lock`（数据根按**工作区根**推导，缺省 = 进程 cwd，与闸门锁同一个 `_lock_dir`）。**必须传工作区根**：占位锁与它保护的快照（现落项目声明区 `<项目>/.heagent/runs/<run_id>.json`）同由工作区根推导，从子目录启动的进程（cwd ≠ 根）若退回 cwd 就会落进另一个数据根、按 run 的互斥对它失效。粒度按 run 而非整批：临界区含分钟级的 `resume()`，整批一把锁会让一条慢续跑把别的 run 一起挡在门外。
锁是 `pub.persist.file_lock` 的 advisory 锁 ⇒ 随进程退出自动释放、crash 不留死锁；锁文件**刻意不删**（与 `file_lock`/`goal_mutex` 同款 unlink 竞态论证）。抢不到（`AUTO_RESUME_LOCK_TIMEOUT = 5.0` 秒）即落 `cross_process_claimed`（一条 WARNING + 该 run 进 `skipped`），**不排队**——被挡方是后台任务，下一批 sweep 自然再扫到同一条。
**锁内必须用 `judge_closed_auto_resume` 二次确认，不能用 `judge_auto_resume`**：后者靠「不在 sweep 清单里」承载三信号、不读盘上痕迹，拿它做二次确认会漏判「另一进程刚写完标记」⇒ 同一 run 被续两遍；锁内只有盘面可依，正好是前者的口径（`already_resumed`/`not_closed`/`in_flight_tool` 都由快照自己证明）。进程内那两件（占位集合 + 每进程上限）**保留**，文件锁不是它们的替代品。

**只读重算入口**：`heagent runs auto-resume [--runs-dir <dir>] [--limit N] [--json]` 直接读 `<runs-dir>/<run_id>.json`、用 `judge_closed_auto_resume` 对**已收尾**快照重跑判据，产出与 `report` 档同形的清单（`run_id` + 重放起点 + `reason`）。`report` 档那条清单只在本进程「首个新 run 启动」的一刻求值一次、轮转或漏盯即拿不回，本命令是它的可重复出口。
**零写盘 / 零执行 / 零事件、不构造 `AgentLoop`/`EngineContainer`/`AutoResumeScanner`、不走日志系统**（诊断一律 stderr）；同一目录连跑两次输出逐字相同、快照的 `sha256` 与 `mtime` 前后不变；退出码 `0` = 正常产出（含 0 候选）、`2` = 参数或 runs 目录不可用。
`not_closed` 与 `already_resumed` 两个 `reason` 只由这条路径（与上面的锁内二次确认）产出。实现 `cli/runs_cmd.py`，子模块表见 `docs/frame/cli.md`。

**退出 drain**：后台续跑任务由容器级集合 `run_lifecycle._AUTO_RESUME_TASKS` 持有、随进程存活；不 drain，进程正常退出会把任务硬杀在 `resume()` 中途，留下两种盘面之一——标记已写但 `resume()` 没进（快照仍 `FAILED`），或已进 `run()`（快照停在 `RUNNING`）。下一进程**不会**重放同一 run：`store.close_stale_running` 只收 `RUNNING` 快照、`FAILED` 的不进 sweep 清单，进了清单的那一形态也被盘上 `auto_resume`/`resumed_from_iteration` 判成 `already_resumed`。
唯一真源 = `run_lifecycle.drain_auto_resume_tasks(timeout=5.0)`：逐个 `cancel()` → `asyncio.wait(…, timeout)` → 返回未完成数（>0 记一条 WARNING，不静默），集合为空立即返回 0（幂等）。**三个入口**各自 await 它（都在关停链的 `finally` 里：listen 关停任一步抛错也不许把 drain 跳过）：

| 入口 | 位置 | 覆盖的退出方式 |
|------|------|----------------|
| `_serve_web` 的 `finally` | `cli/http.py` | `http-server` 前台服务的 Ctrl+C 关停 |
| `EmbeddedHttpService.close()` | `cli/http.py` | CLI 内嵌网页入口的生命周期收尾（幂等、全程有界）；默认 drain，单次入口传 `drain_auto_resume=False` 把收尾显式交给 `settle`（见下） |
| `action_quit` + `on_unmount` | `gui/app.py` | `ctrl+q` 主路径 + 不走 `action_quit` 的退出（`app.exit()`、`run_test()` 收尾） |

前两个入口共用 `cli/http.py::_drain_auto_resume_tasks`；GUI 那份同形包装是**刻意重复**（抽公共要么让 `gui`/`cli` 两个入口层横向依赖，要么把关停语义下沉进 `agent` 层），两份日志文案刻意分叉 ⇒ grep 判据写 `auto-resume drain .* failed`；有界预算不另设，两处读同一个默认值。fail-safe 口径一致：取消原样传播、其余异常只记 WARNING 不外抛（关停期抛给调用方等于把「正常退出」变成「退出报错」）。
幂等：`action_quit` 已 drain 过时集合为空，`on_unmount` 那次立即返回 0（不建协程、不 await、不打日志）。drain 只保证「退出时不留 pending 任务 + 不产生第二次执行」，被中断的续跑快照**仍是 `RUNNING`**（取消分支只 `raise`，写终态在 sweep 侧）。
**覆盖不到的退出方式**：`SIGKILL`/外部硬杀/driver 崩溃/事件循环本身被 `loop.close()`——这些路径上 Python 拿不到任何回调，快照只能留给下一进程的 sweep，这正是退出 drain 与跨进程 claim 互补而非互替的原因。GUI 的前台 run 与手动续跑**不进** `_AUTO_RESUME_TASKS` ⇒ 退出时不被 drain（A85，见下）。

**短命入口的 settle**（A86）：单次 `heagent run` 是**会退出**的进程，而投递点就在它自己那次 run 的 `finally`——走上面的 `drain`（先 `cancel()`）等于把刚起步的批次整批作废。故另有一条 `run_lifecycle.settle_auto_resume_tasks()`：**不取消、不设超时**，只 `asyncio.wait` 到批次自然跑完并把引用从容器级集合摘掉（异常一律由 task 的 done callback 记，不向调用方抛）。
调用点 = `cli/interactive.py::_run_single` 的 `finally`，收尾序在 `run_lifecycle.settle_after_close`：报告面两步各自兜（WARNING）之后，`close(drain_auto_resume=False)` → 在途提示（`announce` 回调，为 0 不打）→ `settle` → 打断兜底。**顺序是先关服务、再 settle**：settle 可达分钟级，先关即 settle 窗口不再受理新 run/WS（listener 多开一分钟就多一分钟「提交进来 → 进程退出被连坐杀掉」的窗口）；且 **drain 与 settle 互斥**（`drain`=取消、`settle`=等待），`close()` 必须传 `drain_auto_resume=False`（该形参默认 `True`，只有单次入口传 `False`）把收尾责任**显式移交**给 settle，照默认会把 settle 正要等的批次原封作废。`close()` 之后再被 `async with` 收尾调一次走 `_closed` 早退，仅当本次仍要求 drain（默认）且集合有残滞（首调 `False` 且兜底又被打断）时补收；传 `False` 尊重责任契约不补收，否则纯 no-op。
close 抛 `Exception` 记账后照常 `settle`（settle 成功才上抛原异常；双抛先落 ERROR 再上抛 settle 的）；裸 `KeyboardInterrupt`/`SystemExit` 兜底有界 drain 后立即上抛；`settle` 被打断（如二次 Ctrl+C）也兜底有界 drain 再上抛；settle 逐轮追新——等待期间再投递的批次同样等到，不作废；announce 抛错只记 WARNING；run 自身失败待传播时 close 失败只落 ERROR（主因归属不动）。
**为什么不设预算**：单次入口前台、有人值守，等多久与它自己那次 run 同一量级。**不改长生命周期入口**：daemon/GUI/`http-server` 的 drain 语义不变（见上表）——它们的批次可能已跑了很久，「进程要走」时取消是对的选择。判据 `tests/test_auto_resume_drain.py`、`tests/test_auto_resume_single_entry.py`、`tests/test_cli_http_lifecycle.py`。

**边界与设计取舍**（台账在 `_bmad-output/open-items.md`，括号内编号即台账条目）：
- **互斥单向**与**锁根 cwd 锚定**：两条都写明**不消除**（A79，展开见上面闸门段）。
- **取消过的那条 run 此后不再自动续**：取消分支摘 `auto_resume` 标记但**保留** `resumed_from_iteration`（对事后人工 `resume()` 是有效线索）⇒ 该 run 之后按盘面判成 `already_resumed`，这是不重试的有意后果，恢复手段只有人工 `heagent resume <run_id>`。
- **GUI 的前台 run 与手动续跑不进 drain**（A85，设计如此）：`bridge.cancel()` 只取消不 `await` ⇒ 后果与崩溃同形，由下一进程 sweep + 跨进程 claim 兜底；纳入退出等待会让 `ctrl+q` 最长等一个 run 的时长，属产品取舍而非缺陷。
- **两个旁路标记 `superseded_by`/`cancelled` 只有读侧没有写侧**（A81，`frozen`：裁定「写入侧不做」）。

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
| `SELF_CHECK_BEFORE_ACT` | 「先验证再动手」前置（`agent/sub.py` 模块常量）：无论走 `system` / `role.system` / 空白哪条分支，都**追加**到调用方系统提示词末尾、不裁剪调用方原文；依据 arXiv 2611.33893（并行子代理仅 +1–5pp 通过率却最高 3.8x 成本，一句自检即回收大部分收益） |
| `SubAgentResult` | 子任务结果（task, output, success, iterations, **run_id**：子 agent 自身 run_id，P5-3 供结构化结果与树形聚合） |
| `run_parallel()` | `asyncio.gather()` 并行运行多个子 Agent |
| `build_subagent_delegates()` | `agent/delegation.py`：为 tools 层组装单任务/并行委派回调（`DelegateOne`/`DelegateMany`），把 `SubAgentResult` 映射为工具层 `SubTaskOutcome`；`AgentLoop._runtime_scope` 每次 run 绑定、退出解绑；`depth` 入参 +1 写入子 Agent（递归深度闸门输入） |

子 Agent 默认带 `ContextCompressor`（短任务走原位压缩），可经 `window_reset` 参数启用跨窗口续跑（长任务场景，P5-2）。角色化时由父 `engine` 经 `dataclasses.replace` 换角色专属 `PolicyEngine`（allowed_tools/blocked_tools），其余运行时服务（store/ledger/events）复用。
