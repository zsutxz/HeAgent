# 运行时引擎（`engine/`）

> [返回架构与模块索引](README.md#七模块索引)

## 4.12 运行时引擎 (`engine/`)

`EngineContainer`（DI 容器）注入 `AgentLoop`，工具执行走**策略门控**：`PolicyEngine` 裁决 → `ToolExecutor` 分发 → `SafetyGuard` 检查。子代理复用父运行的容器或派生角色容器，通过 `parent_run_id` 关联父运行。

**运行身份与恢复（E95-S01）**

- `EngineContainer.create_run_context` 每次生成独立的 `run_id`，HTTP 可指定合法 ID。`session_id` 只关联会话。`run_id` 和 `parent_run_id` 创建后不可改写。新运行初态为 `running`。
- `source` 优先取显式来源。创建时未传来源可从 `metadata.kind` 识别 `cron` 和 `subagent`，其余缺省来源及缺字段的旧快照读作 `unknown`。来源只用于描述。工作区按参数、容器、策略、当前目录依次解析。旧 Cron 在容器未配置根时传入的空串按省略处理。
- 容器及其派生角色容器共享进程内弱引用登记表。创建、注入及恢复时，指定的父级必须已登记、处于 `running` 且与本次 ID 不同。主循环在执行工具前拒绝无效的 `run_id`、空白 `workspace_root` 或无效的 `parent_run_id`，错误指出字段。
- 普通创建和预置注入不能替换同 ID 的其他对象。恢复时，只有持有该运行的执行锁，且 `parent_run_id`、`workspace_root`、`state_root`、`session_id` 和 `started_at` 全部与原登记吻合，快照对象才能在发布启动事件前接替原对象。取锁失败或登记被拒时保留原登记。
- 新建或恢复登记成功后，初始化异常或取消会立即注销本次对象。新建从调度启动维护和获取执行锁起就受此保护。异常注销和正常 `close_run` 都只移除仍指向该对象的登记，即使快照仍为 `running`，已注销的运行也不能再作父级。异常注销不清理沙箱资源。历史运行树仍可展示孤儿记录，单独恢复子运行需要其父级仍在同一容器体系内运行。

| 模块 | 说明 |
|------|------|
| `container.py` | `EngineContainer` — DI 容器，`default(workspace_root=)` 装配全部服务；`create_run_context` 含 FR-1 沙箱会话目录解析（根锚定 workspace_root 回退链，开关开启时写 `metadata["sandbox_workspace"]`、关闭时清除预含键，失败显性抛异常） |
| `context.py` | `RunContext`（run_id/session_id/parent_run_id/source/workspace_root/**state_root**/iteration/metadata）、`RunStatus`；`workspace_root` = 围栏基线，`state_root` = 运行产物落盘根（`None` 回退前者，worktree 隔离时钉容器根）；终态唯一写入口 `RunContext.mark_terminal`（C2：RUNNING→COMPLETED/FAILED 合法、终态再写显性失败；`touch` 是裸 setter 仅供迭代期刷新。取消路径不写终态——status 保持 RUNNING 可 resume） |
| `approval.py` | `ApprovalHandler` 协议 + `ApprovalDecision`/`ApprovalRequest` + `ConsoleApprovalHandler`/`DenyAllApprovalHandler` — 交互式审批闭环 |
| `tasks.py` | 后台任务进度注册表（四态 + 百分比单调 + TTL/条数淘汰；生产者侧 `TaskScope`，查询侧经入口层注入 `GET /api/tasks`） |
| `hooks.py` | `HookConfig`/`HookManager` — 用户可配置事件钩子（PreToolUse/PostToolUse/SessionStart/SessionEnd）；PostToolUse 的**非空 stdout 进对话上下文**（以工具结果附注形态追加，单条 ≤2000 / 单次调用累计 ≤4000 字符，超限显式截断标记；注入点在 ledger 记账之后 ⇒ 幂等缓存只存原始工具输出） |
| `policy.py` | `PolicyEngine` — 准入 allowlist/blocklist、MCP 门控、工作区路径围栏、审批/沙箱裁决 |
| `executor.py` | `ToolExecutor` — 按 verdict 分发；内部串行 `SafetyGuard.check()`；sandbox 路径默认 Passthrough，可注入后端；FR-1 会话目录经 `bind_sandbox_workspace` 送达；FR-2 后端强度档位经 `_runner_tier()` 查询并随 emit 事件 `sandbox_tier` 可观测（机制见 `docs/guides/sandbox.md`；拆分见 §4.4 的 `tools/sandbox/` 说明） |
| `store.py` | `RunStore` — 项目声明区 `<项目>/.heagent/runs/` 运行快照（async I/O + 原子写），`build_run_tree()` 按 `parent_run_id` 聚合；`prune(retention_days=)` 按 mtime 轻量回收过期快照 + 配套 `.lock` + `<run_id>/` 产物目录（不 load Pydantic；盘上名字不合 `RUN_ID_PATTERN` 的条目一律 debug 跳过、不猜路径），显式删除面 `delete(run_id)` 与回收入口都先过同一 pattern（不合形状即 `ValueError`、盘面不动——A88），由 `prune_runs_once()` 在全新 run 启动时触发一次；`execution_lock_path(run_id)` 给**执行权锁** `<run_id>.run.lock` 的落点（agent 侧持有，标记「谁正在执行这条 run」）。回收一律经 `persist.retire_lock` **先非阻塞拿锁再删**：拿到（= 确实没人在跑）才动记录 / 产物目录 / 锁本体，拿不到就整条留下等下一轮——持锁删锁会让「持有者锁旧 inode + 下一个执行者建新文件」同时成立，互斥在最糟的时刻失效；记录已不在、只剩一把过期执行权锁时由 `prune` 的**无主执行权锁**那遍按同一把锁回收（`.json.lock` 那类无主短锁另有一遍，不进执行权锁）；`rmtree` 中途失败留下的无主产物目录由**目录自身驱动**的一遍回收（记录驱动的候选在记录删掉之后再也看不到它）；`ledger.prune` 同一口径（持锁回收记录 + 配套锁），并补一遍 `reap_dangling_locks` 收拾「记录已没、锁还在」的残余。`heartbeat(run_id)` 写 `<run_id>.alive`（工具在途续租顺带调用，40s 一次），`close_stale_running()` 以「快照 `updated_at` 超 `RUN_STALE_IDLE_HOURS` **且** 心跳不新鲜」为收尾判据，且 load→判定→save 全程持**执行权锁**（非阻塞，拿不到即跳过：锁被占就是「有人在跑它」，比两条时间信号更强） |
| `ledger.py` | `ExecutionLedger` — `<data_root>/ledger/` 幂等与租约（async I/O），防 window_reset 重发 + 防并发/重入；`heartbeat()` 由在途续租原语 `renew_lease_while_active`（本模块单源；`agent/tool_execution._renew_ledger_lease` 是其工具在途缝包装）与 `LedgerAudit`（audit-only 记账，`ToolExecutor.execute(audit=...)` 的可选审计面，幂等去重禁用）调用，使「过期 RUNNING = 孤儿」成为 prune 的可靠判据 |
| `observability.py` | `EventBus`/`EngineEvent`/`LoggingObserver` — 运行时事件发布；`LoggingObserver` 经 `safe_logging.safe_log` 落日志（日志故障不改写调用方），并对 `target`/`details` 做启发式脱敏（`redact_secrets`/`redact_mapping`）；`EventBus.emit` 的观察者兜底同样走 `safe_log` |
| `vcs_state.py` | `collect_vcs_state(root, *, base_head=None, timeout_seconds=120.0)` — run 收尾的**只读** git 事实采集：`commits`（`base_head..HEAD`，`"<sha>\t<subject>"` 时间序）/ `dirty_files`（`status --porcelain` 行数）/ `base_head`；非 git 先判 `<root>/.git` 存在性 ⇒ **0 次 spawn** 且不打 WARNING，超时 / 无 git / 非零退出 ⇒ 空值 + WARNING `vcs_state event=collect_failed`（`reason` = `timeout` / `no_git` / `error`，收尾不阻断）；`dirty_files` 三态 `None`=未采集 / `0`=采集成功且干净；`timeout_seconds <= 0` 抛 `ValueError` |
| 其余七个模块 | `checkpoint.py` / `state_machine.py` / `story_batch.py` / `workflow_resource.py` / `workflow_runner.py` / `workflow_events.py` / `workflow_transition.py`——职责见 4.13 与对应模块页（本表不重复，避免两处漂移） |

**已完成：**

- **策略门控链**：`PolicyEngine.evaluate()` 起步的固定执行链（完整定义见 framework §4.12），串行执行，职责分离
- **角色化 + checkpoint-resume**：supervisor 委派角色化 `SubAgent`，结构化结果写 `metadata['completed_steps']`；`window_reset` 清窗重建 + `resume`/`resume_stream` 跨窗口续跑；`build_run_tree()` 树形聚合；Schema 级工具隐藏
- **持久化健壮性**：store/ledger 全部 async I/O + 原子写 + 损坏 JSON 容错；可选跨进程文件锁（`EngineContainer(enable_file_locks=True)`）
- **日志卫生**：`pub/safe_logging` 两层防线——插桩/best-effort 路径逐调用点 `safe_log`；入口层（CLI/GUI）配置 logging 时调 `install_logging_fault_guard()`，把 `logging.Handler.handle` 包一层（失败仍走 stdlib `handleError` 诊断，但不向业务传播），故运行栈任意 `logger.*` 不再中断 run。同时 `LoggingObserver` 对 `target`/`details` 按凭证形态掩码——日志行不再出现 `API_KEY=…`/`sk-…` 原文。**残留**：宿主在守卫安装前打日志、或自行还原 `Handler.handle`（`safe_logging.ORIGINAL_HANDLER_HANDLE`）时不在此保证内。**行格式**：`LOG_FORMAT=json` 时三个装配点（CLI stderr+文件 / GUI 文件 / HTTP 复用 CLI）共用 `pub/log_config.make_formatter` 的 `JsonFormatter`——单行 JSON，`extra=` 注入落 `context`、异常落 `exc_info`；默认 `text` 与历史输出逐字一致（`runtime_stats` 采集器解析两种格式：text 按行正则、json 按 `timestamp`/`logger`/`message`；text 行形状仍不得漂移） |

**全新 run 启动时的三段维护顺序**（A84 / E81-S01）：`init_new_run`（`agent/run_lifecycle.py`）把
`prune_ledger_once` → `close_stale_runs_once` → `prune_runs_once` 整体投到**后台任务**（T-20261130-6 方案 A），
首响路径不再 await；**顺序在后台任务内部原样写死，陈旧收尾必须早于 run prune**（完整论证单源
`EngineContainer.close_stale_runs_once` docstring）。三者的去重门各自独立（`_ledger_gate` / `_runs_stale_closed`
/ `_runs_gate`），互不阻塞；`close_stale_running` 侧另有 **mtime 粗筛**（`now` 注入时禁用，机制见
`RunStore.close_stale_running` docstring：mtime 在空闲窗口内的快照免 load）。**顺序由后台任务写死，不靠门之间
互相兜底**。判据
`tests/test_run_store_stale_running.py::TestCloseStaleRunsOnce::test_sweep_before_prune_keeps_the_snapshot_alive`
（把两行换回旧序即转红）与 `drain_startup_maintenance()`（测试衔接面：先等后台维护跑完再断言）。

**已知限制：**

- **同仓两种崩溃语义并存（E80 明写）**：① 主循环（本页 `RunStore` + `container.close_stale_runs_once()`）在**本进程首个
  新 run 启动时**把陈旧 `running` 快照收尾为 FAILED，并可经 `agent/auto_resume.py`（4.2）按 `RUN_AUTO_RESUME_MODE`
  可选续跑——`resume` 档真续跑、`report` 档只列清单，默认 `off` 时与历史行为逐字一致；② 工作流编排
  （`workflow_runner.from_checkpoint`：盘上见到 RUNNING 即「进程死在步骤中段」⇒ 归一化为 PENDING 后重新驱动该步）
  **保持现状、不做自动续跑**。两条语义刻意不统一：主循环的恢复对象是「消息级快照 + 轮边界」，编排层的恢复对象是
  「步骤状态机 checkpoint」，合并会同时放宽两侧不变量。
- **`close_stale_runs_once()` 返回本次收尾清单**（`list[str]`，按 `list_runs` 遍历序即 run_id 升序、去重、不含先前已
  FAILED 的快照）：收尾当场就写 FAILED 并删心跳，事后无法再从盘上重判「本次扫到了谁」——需要按 id 决定后续处置的
  调用方（自动续跑）只能在此拿。短路（同进程二次调用 / `run_stale_idle_hours <= 0`）与故障分支一律返回 `[]`，
  单条快照的写 FAILED / 回填时钟 / 删心跳 / 逐条 WARNING 与汇总 INFO 文案**未变**。
- **Sandbox 后端**：`execute_in_sandbox()` 默认 Passthrough 透传；`FirejailBackend` 仅隔离 shell 子进程、非完美边界（机制见 `docs/guides/sandbox.md`）
- **安全边界**：SafetyGuard / PolicyEngine / sandbox 三层的边界地位见 §4.18。
- **陈旧 run 收尾只看两条信号**：快照 `updated_at`（轮边界刷新）+ 工具在途心跳（`<run_id>.alive`）。
  因此「单轮 provider 调用」或「用户 `pause()` 暂停」超过 `RUN_STALE_IDLE_HOURS`（默认 6h）时，
  别的进程仍可能把它短暂标成 `FAILED`——下一次 `checkpoint` 会整份覆写回 `running` / `completed`，
  属误标而非误杀（进程不受影响），且 `resume` 照常可用。
