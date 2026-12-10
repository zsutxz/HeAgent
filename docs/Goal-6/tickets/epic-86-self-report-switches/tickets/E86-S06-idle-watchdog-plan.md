---
title: "E86-S06 · 无进展看门狗 + 静默三档表成文"
ticket: 6
status: built
baseline_revision: "65e579d6"
---

# E86-S06 · 无进展看门狗 + 静默三档表成文

## Intent

**问题**：run 卡住时盘上三条信号全静默 —— `updated_at` 只在轮边界刷新、`.alive` 心跳只覆盖工具在途、
执行权锁只说明「有人在跑」。provider 调用挂死时用户只能等 `run_stale_idle_hours`（默认 6h）的陈旧兜底，
而那条判据只认「`updated_at` 陈旧」，对「进程还活着但一动不动」无能为力（快照停在 RUNNING、锁还在手上）。

**做法**：新增 `agent/idle_watchdog.py`（run 级监控任务，默认关）：阈值内没有任何进展点 ⇒ 写
`RunContext.metadata["idle_timeout_seconds"]` 并取消 run 任务；run 体的 `except asyncio.CancelledError`
用 `idle_timeout_error_from` 把「看门狗取消」与「用户取消」分流 —— 看门狗档走**既有** `on_run_failed`
收尾成 FAILED、错误文本 `idle timeout after <N>s (no progress)`，用户档照旧 `record_user_cancel`。
`docs/frame/agent.md` 补「静默三档表」把 P4 / 6h 陈旧兜底 / ledger 120s 租约三套判据的分工钉死。

## Boundaries & Constraints

**Always**

- **默认 0 = 关**：`start()` 直接返回，不建任务、不打日志、不进 `asyncio.all_tasks()`（判据直接看 `task is None`）。
- 进展点四处齐备：每轮 LLM 调用前 / 工具批次前后 / **每个流式 chunk**（流式面 provider 挂死时一个 chunk 都不产）。
- **在途工具区间不计静默**（`hold()`）：`shell` 的合法耗时可远超阈值，算成无进展就是误杀。
- 失败走**既有** `on_run_failed`（不新造收尾路径）；`finally` 先 `stop()` 再落盘（收尾比阈值慢时不自判无进展）。
- 看门狗取消**不置** `loop.user_cancel_requested` ⇒ `record_user_cancel` 自然不写 `metadata["cancelled"]`。

**Never**

- 不取代、不改写 `run_stale_idle_hours`（6h）与 ledger 120s 租约的语义（判据见 `test_stale_idle_hours_judgement_is_untouched`）。
- 不把挂死工具算进 P4 的职责面：`hold()` 期间不判超时，挂死工具的归属仍在 ledger 租约 + 6h 兜底。
- 不给 P4 加「跨 run / 跨进程」语义（它只活在一条 run 的事件循环里；进程死掉是陈旧兜底的地盘）。
- 不改 `RunStore` / `auto_resume` / `cancel_runtime` 的任何既有落点。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
| --- | --- | --- | --- |
| 挂死 provider（非流式） | 阈值 0.5s，`send` 永不返回 | 3s 内 FAILED，`error` = `idle timeout after 0.5s (no progress)`，`metadata["idle_timeout_seconds"]==0.5`，执行权锁可非阻塞获取 | 抛 `IdleTimeoutError`（不是 `CancelledError`） |
| 挂死 provider（流式） | 同上但 `stream` 一个 chunk 都不产 | 同上（`stream_run` 同一条看门狗） | 同上 |
| 长工具 | 阈值 0.5s，工具耗时 1.5s | run COMPLETED、工具结果入上下文、无 `idle_timeout_seconds` 键 | 在途区间 `hold()` 不计静默 |
| 慢速流 | 阈值 0.5s，9 段 chunk × 0.2s（总 1.8s） | 每段都刷进展 ⇒ COMPLETED，文本拼接一字不差 | — |
| 关闭档 | 阈值 0（默认） | 零任务、零 `idle watchdog` 日志行，run 逐字旧行为 | — |
| 静默期告警 | 阈值 5s，`warning_interval` 注入 0.05s | 静默期每节拍一条 WARNING（生产节拍 60s） | — |
| 旧快照 metadata 被改坏 | `idle_timeout_seconds="abc"` | 视为「没超时」⇒ 不误杀 | `idle_timeout_error_from` 吞 `TypeError/ValueError` |

## Code Map

- `src/heagent/agent/idle_watchdog.py`（新，218 行）：`IDLE_TIMEOUT_METADATA_KEY`、`IdleTimeoutError`、
  `idle_timeout_message()`（失败文本唯一构造点）、`idle_timeout_error_from()`（取消分流判据）、
  `IdleWatchdog`（`start` / `stop` / `touch` / `hold` / `_watch` / `_fire`）。
- `src/heagent/agent/run_lifecycle.py`：构造 + `start()` 在 `try` 内（取锁抛在 try 外则任务没人收）、
  四处 `touch()`、`with watchdog.hold()` 包 `_execute_tools`、取消分支分流、`finally` 先 `stop()`。
- `src/heagent/agent/stream_runtime.py`：同形接线 + `async for chunk` 内 `touch()`。
- `docs/frame/agent.md`：façade 七个 sibling → 八个（补 `idle_watchdog.py`）+ 「静默三档」表与三条边界。
- `tests/test_run_idle_watchdog.py`（新，9 例）：挂死（非流式）/ 长工具 / 默认 0 零任务 /
  静默告警节拍 / `hold()` 暂停计时 / 流式挂死 / 慢速流 chunk 计进展 / 6h 判据不变 / 消息类型守卫。

## Tasks & Acceptance

| 任务 | 验收 |
| --- | --- |
| 挂死 ⇒ FAILED 且锁已释放 | `test_hung_provider_fails_with_idle_timeout`（耗时 < 3s + `file_lock` 拿得到） |
| 长工具不误杀 | `test_long_tool_is_not_killed`（3× 阈值仍 COMPLETED） |
| 默认 0 零任务 | `test_default_off_spawns_no_task_and_logs_nothing`（`task is None` + 零日志行） |
| 6h 判据不变 | `test_stale_idle_hours_judgement_is_untouched`（`inspect.getsource(close_stale_running)` 不含 P4 字样） |
| 告警节拍 | `test_warning_cadence_during_silence` |
| `hold()` 语义 | `test_hold_suspends_the_clock` |
| 流式面同样设防 | `test_stream_entry_also_enforces_the_timeout` + `test_streaming_chunks_count_as_progress` |

## Verification

基线（改前 `65e579d6`）：`tests/test_run_idle_watchdog.py` 不存在（新文件）。

改后实测：

- `python -m pytest tests/test_run_idle_watchdog.py -q` = **9 passed**
- `python -m pytest tests/test_agent_loop.py tests/test_run_idle_watchdog.py tests/test_auto_resume_contract.py
  tests/test_auto_resume_end_to_end.py tests/test_run_status_contract.py tests/test_session_history_window.py
  tests/test_output_contract.py tests/test_completion_signal.py tests/test_run_execution_lock.py -q` = **142 passed**
- `python -m pytest tests/test_architecture_contracts.py -q` = 43 passed（新模块未反向导入 loop façade）
- `python -m ruff check src tests` / `ruff format --check` = 通过；`python -m mypy src` = `Success: no issues found in 251 source files`
- `python -m pytest tests/test_docs_links.py -q` = 5 passed；`python -m mkdocs build --strict` = exit 0 / 0 warning
- 全量回归 `python -m pytest -m "not integration and not benchmark" -q` = **6472 passed, 68 skipped, 1 xfailed**
  （首次跑出 4 红：2 条是本 entry 的契约快照漂移 ⇒ 重生成基线；另 2 条是**前置红**，与 86.6 无关，
  单列一个 `fix` 提交修掉：`engine/vcs_state.py` 的 `# nosec` 理由含 ASCII 词、
  `tests/test_skill_packages_toctou.py` 的 `os.fstat` 全局替身骗掉 pytest 捕获层）
- `grep -n "idle timeout after" src/heagent/agent/run_lifecycle.py` ≥ 1（票面 verify）：失败文本由
  `idle_watchdog.idle_timeout_message` 唯一构造 ⇒ 命中在 `src/heagent/agent/idle_watchdog.py`；
  `run_lifecycle.py` 里命中 `IDLE_TIMEOUT_METADATA_KEY` / `idle_timeout_error_from` / `watchdog` 三族
- 行数：`run_lifecycle.py` 921、`idle_watchdog.py` 218、`stream_runtime.py` 299（全部 ≤ 1000）

## Triage Log

| 注入 | 判据 | 结果 |
| --- | --- | --- |
| A `_fire` 只告警不 `cancel()` | 挂死档应红 | RED `1 failed, 8 passed` |
| B `hold()` 不暂停计时 | 长工具应红 | RED `2 failed, 7 passed` |
| C 取消分支不转 FAILED | 挂死档应红（终态停 RUNNING） | RED `1 failed, 8 passed` |
| D 流式 chunk 不刷进展 | 慢速流应红 | RED `1 failed, 8 passed` |
| E 非流式入口不起看门狗 | 挂死档应红 | RED `1 failed, 8 passed` |
| 还原 | 全绿 | `9 passed` |

**实现期两处实测修正**（写进 plan 以免下一轮重犯）：

1. 看门狗自检节拍原为 `clamp(timeout/4, 0.02, 1.0)` ⇒ 注入短告警节拍（0.05s）时**一条 WARNING 都打不出来**
   （节拍 1.0s 比告警节拍粗）。修正：节拍再取 `min(tick, warning_interval/2)`。
2. 流式 chunk 的载体是**部分 `ProviderResponse`**（`BaseProvider.stream` 的签名），不是独立的 chunk 类型；
   `ProviderResponse` 的 `usage` 是必填字段 ⇒ 夹具必须给 `TokenUsage`。

**Step 06 重切（`auto` 自动放行，已记 epic Decision）**：`write_set` 追加 `src/heagent/agent/idle_watchdog.py`
与 `src/heagent/agent/stream_runtime.py`——依据是 R5 明写「流式 chunk」是进展点（只在非流式接线等于流式面完全不设防）
与 `run_lifecycle.py` 的 1000 行硬线。
