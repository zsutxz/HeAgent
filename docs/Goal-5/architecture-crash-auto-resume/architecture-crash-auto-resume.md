# 架构 spine · 主循环崩溃后自动续跑（E80）

- goal：`Goal-5`；对应 epic：`E80`（`docs/Goal-5/tickets/epic-80-crash-auto-resume/`）
- 执行角色：`bmad-architecture`；输入 = `brief.md` 信封（R1–R8）、`step-03`（AC1–AC12）、`step-04`（PRD / E80）
- 采纳方式：E80 的 `sources:` 记本文件；本 spine 只固定「各自独立构建会不一致」的决策。

## 边界与落点

- `src/heagent/engine/container.py`（改）：`close_stale_runs_once()` 返回 `list[str]`；写 FAILED、删心跳、日志文案**零变化**。
- `src/heagent/agent/auto_resume.py`（新）：判定器纯函数 + 扫描器 + 进程内已续集合 + 常数 `AUTO_RESUME_MAX_PER_PROCESS = 1`。
- `src/heagent/agent/run_lifecycle.py`（改，仅 `:171` 一带）：接收 sweep 清单，后台 task 投递续跑，**不 await**。
- `src/heagent/pub/types.py`（改）：`ResumeCandidate` / `AutoResumeVerdict` / `AutoResumeReport`（跨模块数据唯一天桥）。
- `src/heagent/config/__init__.py` + `.env.example`（改）：两个配置键与默认值。
- 分层结论：**判定器与扫描器住 agent 层，engine 只改返回形态**；engine 不认识 resume、不出现「续跑」字样、不导入 `agent`。
- 允许依赖：`agent → engine.store`（快照/心跳）、`agent → context.session`（消息）、`agent → pub.types`；反向一律不成立。
- 判据面：`tests/test_run_store_stale_running.py`（4 处断言改 `== ["r1"]` / `== []`）+ 新增 `tests/test_auto_resume_{judge,scan,visibility}.py`。
- 文档面：`docs/frame/{config,engine,agent}.md` + `_bmad-output/open-items.md` 两条 gap。

## 决策

- **AD-80-1 三信号判定权归 engine**：续跑资格只认 sweep 返回的 run_id 清单，agent 不再重判三信号｜为什么：收尾即写 FAILED 并删心跳，事后重判 `status==running` 必假｜否掉：agent 侧重扫盘重判（要么恒不触发，要么得改 `store.py` 收尾语义）。
- **AD-80-2 判定/扫描住 agent 层**：engine 只换返回形态｜为什么：engine 不得导入 agent，而判定要用会话消息与 resume 上下文知识｜否掉：判定器进 engine（反向依赖红线）、注入回调收集器（仍读同一份 `closed`，还要在装配层造缝）。
- **AD-80-3 触发点沿用 `run_lifecycle.py:171`，后台 task 投递**：首个新 run 初始化路径拿到清单后 fire-and-forget｜为什么：不加启动 hook、不改 `cli`/`network` 装配面，且绝不阻塞当前新 run｜否掉：listener lifespan 挂扫描（超三处改面 + 拖慢启动）。
- **AD-80-4 fail-closed 补充门**：在途工具证据（assistant 带 `tool_calls` 且其后缺 role=tool 结果）默认拒续跑｜为什么：宁可漏报也不静默重放不可逆副作用｜否掉：默认放行 + ledger 兜底（覆盖率优先但会真执行工具）。
- **AD-80-5 幂等靠既有工具缓存**：沿用 `f"{run_id}:{call.id}"` 命中即返，不做工具白名单、不承诺工具级幂等｜为什么：缓存已覆盖「同 call 重放」，白名单要动 `tools/` 与逐工具标注，超预算｜否掉：工具级幂等白名单、为幂等改 `call.id` 生成。
- **AD-80-6 单一执行者只用进程内状态**：已续集合 + 投递前二次 `load` 复核｜为什么：不新增文件类型、不碰 `prune`、不碰快照兼容｜否掉：旁路 `.claim` / run 级租约文件（跨进程双跑降级为 gap）。
- **AD-80-7 可见性只走既有通道**：`run_started.details.trigger="auto"` + `RunContext.metadata["resumed_from_iteration"]` + 一条 `run_auto_resume` WARNING；失败 `error` 前缀 `auto-resume attempted:`；1 次/进程启动｜否掉：新增 `RunEventKind`、复用 `run_resumed`（绑 pause 语义）、`/api/runs` 加字段（动契约快照）。

## 接口形状

- `EngineContainer.close_stale_runs_once(self) -> list[str]`：返回**本次**收尾的 `run_id`（发现序、去重、不含历史已 FAILED）；`_runs_stale_closed` 单闸仍在容器内 ⇒ 第二次调用/另一进程返回 `[]`；其余行为不变。
- `agent/auto_resume.py::judge_auto_resume(snapshot: RunSnapshot, messages: Sequence[Message], *, superseded_by: str | None) -> AutoResumeVerdict`：纯函数、无 I/O、不读时钟；输出 `resumable` / `reason` / `resumed_from_iteration` / `in_flight_tool`。
- `agent/auto_resume.py::AutoResumeScanner(config, container, loop_factory)`：`scan_once(candidate_ids) -> AutoResumeReport`（`report` 档唯一入口）；`submit(candidate_ids) -> asyncio.Task | None`（`resume` 档唯一入口）。
- 投递点：`run_lifecycle.py::_schedule_auto_resume(candidates, *, mode) -> asyncio.Task | None`；`effective_mode == "off"` 时不构造 scanner、直接返 `None`。
- 幂等语义：同一 `run_id` 本进程最多投递一次（**先 `add` 占位再投递**，投递失败也保留）；`scan_once` 可重复调用，同一 `run_id` 结果幂等。
- 并发语义：扫描与投递在单个后台 task 内串行；容器级持有 task 引用防 GC；不阻塞初始化路径的当前调度步。
- 配置（`config/__init__.py::Settings`）：`run_auto_resume_enabled: bool = False`（`RUN_AUTO_RESUME_ENABLED`）、`run_auto_resume_mode: Literal["off","report","resume"] = "off"`（`RUN_AUTO_RESUME_MODE`）；`enabled=False` 时 `mode` 一律按 `off` 处理；上限写常数不设键。

## 不变量

- **INV-1 关档逐字等价**：绝不允许 `enabled=False` / `mode=off` 时改动收尾集合、日志行、终态与 `error` 文案，否则旧行为基线失效 ⇒ `tests/test_run_store_stale_running.py` 现有 4 处断言 + 一例「关档零 `run_auto_resume` 日志、零 scanner 构造」。
- **INV-2 依赖方向**：绝不允许 `engine/` 出现 `heagent.agent` 导入或 resume 语义，否则架构契约红 ⇒ `tests/test_architecture_contracts.py` + 逐文件文本守卫用例。
- **INV-3 只吃 sweep 产出**：绝不允许续跑对象来自二次扫盘或「重新发现 RUNNING」，否则收尾后必空集、或复活已 FAILED 的 run ⇒ 单测：「sweep 后盘面无 RUNNING」仍能取到候选，且候选集 == 返回值。
- **INV-4 在途证据默认拒**：绝不允许带未配对 `tool_calls` 的 run 默认进入续跑，否则同一 call 双执行 ⇒ 两例单测（无结果→拒 / 有结果→放）+ `reason` 逐条断言。
- **INV-5 契约零破坏**：绝不允许新增 `RunEventKind`、给 `RunStatus` 加值、改 `SCHEMA_VERSION`、复用 `run_resumed`、给快照加必填字段 ⇒ 事件黄金测试 + `tests/network/test_ws_event_contract.py` + 枚举成员集合断言 + 旧快照夹具加载续跑。
- **INV-6 进程内单执行者**：绝不允许同一 `run_id` 在本进程被投递两次，否则双跑写同一快照 ⇒ 两扫描器用例断言一侧 `executed == [id]`、另一侧 `skipped reason=already_attempted`。
- **INV-7 一次上限、失败即止**：绝不允许失败后重试或超 1 次/进程启动，否则崩溃 run 变成无限重放 ⇒ provider 抛错用例断言投递次数 `== 1` + 终态 FAILED + `error` 前缀。

## 失败处理

- **续跑本身失败**（`resume()` 抛错 / run 落 FAILED）：fail-loud —— 终态 FAILED、`error` 前缀 `auto-resume attempted: <原因>`、一条 WARNING；占位保留、不重试。
- **判定器异常**：降级 —— 单 run 级捕获，记 `run_auto_resume reason=judge_error run_id=…`，该 run 保持 sweep 写的 FAILED 并跳过，继续下一条；**绝不外抛**。
- **日志失败**（handler/格式化抛错）：降级 —— 唯一允许的具名静默点（注释写明「日志失败不改变决策与终态」）。
- **后台 task 取消**（进程退出 / 容器 `close()`）：`CancelledError` 向上传播、不写额外终态；在途 run 保持 sweep 写的 FAILED；未 `await` 的调用方不受影响。
- **不打断全新 run**：投递点拿到清单后立即返回；上述四类处置一律不得阻止/延迟当前新 run 初始化、不得吞掉其 `run_started`（判据：注入判定器抛错的用例断言新 run 仍正常 started）。

## 刻意留开（deliberate deferrals）

- 跨进程单一执行者（run 级 claim / 租约）：不固定，只登记 gap，留给未来 epic。
- `resume` 的 `session.save(base=None)` 整份覆盖与工具事务截断：不修，只进 `_bmad-output/open-items.md`，另立票。
- 取消终态的落盘形态（`RunStatus.CANCELLED` vs 旁路标记格式）：只要求「能判就读到、判不到跳过」，存储形态留 Step 06 建票。
- `report` 档可续清单是否上暴露面（`/api/runs` 字段 / 通知流）：留待前端消费需求出现时另议。
- 在途证据门的命中率实测（默认拒 vs 放行 + ledger 兜底）与放宽条件：留 Step 06 决定是否加观测票。

## 验证路径

- AC1 → `tests/test_run_store_stale_running.py`（4 处断言改写 + 关档零新增日志例）。
- AC2 → `tests/test_auto_resume_judge.py` 判定组合表（sweep 清单为唯一真值来源）。
- AC3 → `tests/test_auto_resume_scan.py::test_candidates_only_from_sweep_output`。
- AC4 → 同文件 `test_in_flight_tool_evidence_blocks` / `_allows`（两例 + `reason` 断言）。
- AC5 → `tests/test_auto_resume_visibility.py`（`details.trigger == "auto"` + `metadata["resumed_from_iteration"]` + `caplog` 一条 WARNING）。
- AC6 → 事件黄金测试 + `tests/network/test_ws_event_contract.py` + 枚举成员集合断言 + 旧快照夹具加载续跑。
- AC7 → `test_superseded_run_not_resumed` / `test_cancel_marked_run_not_resumed`（取代＝同工作区已有更新 run；取消＝`metadata` 旁路标记）。
- AC8 → `test_resume_failure_writes_failed_with_prefix`（provider 抛错，断言投递次数 1）。
- AC9 → `test_two_scanners_one_executor`（单进程两个扫描器实例）。
- AC10 → 部分可测：既有幂等缓存用例覆盖「命中不重跑」；「记录已丢后真重跑」跨进程分支**无法测** ⇒ 文档 + 日志 + gap。
- AC11 → **无法测**（文档 + `open-items.md` + review 通读）。
- AC12 → `test_report_mode_lists_and_never_executes` / `test_off_mode_builds_no_scanner`。
- 只能靠真机：`report` 档在真机留下一行 `run_auto_resume` WARNING + 可续清单且 run 终态仍 FAILED。
