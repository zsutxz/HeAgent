---
ticket: 4
ref: 80.4
code: E80-S04
epic: epic-80-crash-auto-resume
risk: medium
hitl: false
covers: ["R4", "R6"]
baseline_revision: ef07249984a839d515498e7ed63d33c9f6aa44ac
status: built
---

# E80-S04 · 重放起点可见性与失败回落

## Intent

<frozen-after-approval>

`resume` 档续跑在 `run_started.details` 带 `trigger="auto"`（既有 `resume: true` 并存）、`RunContext.metadata["resumed_from_iteration"]` 落最近轮边界、并有一条 `run_auto_resume` WARNING；续跑自身失败写 FAILED 且 `error` 前缀 `auto-resume attempted:`，同进程投递次数 ≤ 1 且不重试；被新 run 取代或 `metadata["cancelled"]` 为真的 run 不续跑并留 `reason`；判定器异常按 run 级降级、记 `reason=judge_error`、不外抛、不影响当前新 run 的 `run_started`。

</frozen-after-approval>

## Boundaries & Constraints

**Always**

- 只写 3 个文件：`src/heagent/agent/auto_resume.py`、`src/heagent/agent/run_lifecycle.py`、
  `tests/test_auto_resume_visibility.py`（新）。
- 可见性只走既有通道（AD-80-7）：**不新增 `RunEventKind`、不给 `RunStatus` 加值、不改
  `SCHEMA_VERSION`、不复用 `run_resumed`**。`trigger="auto"` 是 `run_started.details` 的字段，
  事件类型不变；`resumed_from_iteration` 走 `RunContext.metadata`（既有旁路 metadata 通道）。
- 三处可见性各有**唯一**实现：写入侧 `AutoResumeScanner._mark_auto_resume`（落盘 metadata）、
  读侧 `run_lifecycle.init_or_resume`（details）与 `on_run_failed`（error 前缀）、
  公告 `_resume_all`（一次 `logger.warning`）。
- 读侧判定唯一入口 `is_auto_resume(run_context)`（真值口径：键缺失 / 假值 = 手工路径）。
- INV-7 一次上限、失败即止：`resume()` 抛错只记 `reason=resume_failed`，占位**不 discard**、
  不重试；同一 run 第二次投递必须是 `already_attempted`。
- INV-3：候选恒等于 sweep 清单；`superseded_by` 只作否决信号（`judge_auto_resume(...,
  superseded_by=...)` 的入参），**不**成为候选来源，本 entry 也不改它的写入侧。
- 架构「不打断全新 run」：判定 / 投递 / 续跑的一切异常都不得到达当前新 run 的 `run_started`。

**Never**

- 不改 `src/heagent/agent/resume_runtime.py`（不在写集）、`src/heagent/engine/*`、
  `src/heagent/cli/*`、`tests/test_architecture_contracts.py`、`docs/framework.md`、`docs/frame/*`。
- 不改已 `built` 的 `tests/test_auto_resume_{judge,scan}.py`（本 entry 未发现必要改动）。
- 不在 `_mark_auto_resume` 里用 `checkpoint()`（那会在 FAILED 快照上触发心跳删除与终态语义）；
  只 `RunStore.save()`。
- 不把 `trigger` 写进全新 run 的 `run_started`，也不在手工 `resume()` 时写。

## Plan

1. `auto_resume.py` 新增可见性常量段（`:66-89`）：`AUTO_RESUME_METADATA_KEY="auto_resume"`、
   `RESUMED_FROM_ITERATION_KEY="resumed_from_iteration"`、`AUTO_RESUME_TRIGGER="auto"`、
   `AUTO_RESUME_ERROR_PREFIX="auto-resume attempted:"`，与唯一读侧判定 `is_auto_resume()`。
2. `AutoResumeScanner._mark_auto_resume`（`:288-304`）：`load(run_id)` → 写两个 metadata 键 →
   `RunStore.save(snapshot)`。**先落盘再 `resume()`**，让 `build_resume_state` 载入时 metadata
   随 `_ResumeState.run_context` 进入续跑（因此不必改 `resume_runtime.py`）。
3. `_resume_all`（`:306`）成功分支插在 `resume()` 之前：`_mark_auto_resume` → 一条
   `run_auto_resume run_id=… resumed_from_iteration=… mode=…` WARNING → `loop.resume()`；
   两者都在既有 `try` 内 ⇒ 标记失败也归入 `reason=resume_failed`（占位保留、不重试）。
4. `run_lifecycle.init_or_resume`（`:176-181`）：resume 分支在既有 `{"resume": True, "stream":
   stream}` 上按 `is_auto_resume()` 追加 `trigger="auto"`（既有键不动、手工路径不带）。
5. `run_lifecycle.on_run_failed`（`:452-466`）：`error = str(exc)` 提成局部量，自动续跑时前置
   `auto-resume attempted: `，`checkpoint(error=…)` 与 `run_failed.details["error"]` 同源。
6. `tests/test_auto_resume_visibility.py`（9 例）：三处可见性 + 手工 resume 无 trigger + 失败前缀/
   一次上限 + 取代/取消旁路 + 判定器抛错不打断新 run + 默认关档无痕迹。

## Tasks & Acceptance

- [x] T1 常量段 + `is_auto_resume` 唯一读侧判定（`auto_resume.py:66-89`）。
- [x] T2 `_mark_auto_resume`：两条 metadata 落盘后交给 `resume()`（`:288`）。
- [x] T3 `_resume_all` 公告行 + 标记调用（`:316-326`）。
- [x] T4 `run_started.details["trigger"]="auto"` 与 `resume: True` 并存（`run_lifecycle.py:176-181`）。
- [x] T5 失败前缀唯一落点 `on_run_failed`（`:452-466`）。
- [x] T6 判据 9 例（三处可见性 / 手工无 trigger / 失败前缀与一次上限 / 取代 / 取消 / judge_error /
      默认关档）。

**Acceptance（对应 entry verify）**

- **AC1**（R4 ①）真 `AgentLoop.resume` 路径：`run_started.details["trigger"] == "auto"` 且
  `details["resume"] is True`、`"stream"` 仍在。
- **AC2**（R4 ②）续跑后快照 `metadata["resumed_from_iteration"]` == 判定给的轮边界
  （`iteration=5` 例）+ `metadata["auto_resume"] is True`。
- **AC3**（R4 ③）`caplog` 里恰一条 `run_auto_resume` WARNING，含 `run_id=` / 重放起点 / `mode=`。
- **AC4**（R6）provider 抛错使续跑失败 ⇒ 终态 FAILED、`error` 前缀、`resume()` 只调 1 次、
  占位保留、第二次投递 `already_attempted`。
- **AC5**（R6）`superseded_by` 旁路 `reason == "superseded_by:<id>"`、`cancelled` 旁路
  `reason == "cancelled"`，两者都不构造 loop（`loop_factory` 零调用）。
- **AC6**（架构）判定器抛错 ⇒ `reason=judge_error`、一条 WARNING、零执行、不外抛；当前新 run
  仍 `answer == "done"` 且其 `run_started` 照发、不带 `trigger`。
- **AC7**（INV-1）`enabled=False + mode="resume"`：无 `trigger` 键、`error` 无前缀、零
  `run_auto_resume` 日志、零占位。

## Verification

| 命令 | 期望 / 实测 |
| --- | --- |
| `.heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_visibility.py -q` | **9 passed in 2.19s** |
| `… -m pytest tests/test_auto_resume_judge.py tests/test_auto_resume_scan.py tests/test_auto_resume_visibility.py -q` | **43 passed in 3.15s** |
| `… -m pytest tests/test_agent_loop.py tests/test_architecture_contracts.py tests/test_run_status_contract.py tests/test_contract_baselines.py -q` | **107 passed in 20.32s** |
| `… -m pytest tests/test_run_store_stale_running.py tests/test_run_tree.py tests/test_run_store_prune.py tests/test_agent_delegation.py -q` | **62 passed in 36.20s** |
| `… -m pytest tests/test_session_resume.py tests/test_streaming.py tests/test_events_jsonl.py tests/test_event_lines.py tests/test_cli_events_rollout.py tests/test_http_events_rollout.py -q` | **71 passed in 5.89s** |
| `… scripts/contract_snapshot.py --check` | 五份全 `[OK]`（`__all__` 未变，公开面零漂移） |
| `… -m ruff check`（3 个改动文件） | `All checks passed!` |
| `… -m ruff format --check`（同上） | `3 files already formatted` |
| `… -m mypy src/heagent/agent/auto_resume.py src/heagent/agent/run_lifecycle.py` | `Success: no issues found in 2 source files` |

**注入反证（实跑；复原后两文件 sha256 与注入前逐字节相同 = `fbea3985…` / `4ebe020f…`）**

| 注入 | 期望 | 实测 |
| --- | --- | --- |
| A 删掉 `trigger` 写入块 | 可见性①红 | `1 failed, 8 passed` |
| B `trigger` 无条件写（不判 `is_auto_resume`） | 手工 resume 例红 | `1 failed, 8 passed` |
| C 不调 `_mark_auto_resume`（不写 metadata） | ①②+失败前缀红 | `3 failed, 6 passed` |
| D `on_run_failed` 去掉前缀 | 失败前缀例红 | `1 failed, 8 passed` |
| E `_claim` 不 `add` 占位 | 「第二次投递 already_attempted」红 | `1 failed, 8 passed` |
| F 公告降级为 `logger.debug` | 可见性③红 | `1 failed, 8 passed` |
| 全部复原 | 9 passed | `9 passed`，sha256 与注入前一致 |

> **三审复核（2026-11-29，E80 收口）**：本表「9 passed」是当时快照；三审现场重跑为 **12 passed**
> （s10 之后又加 3 例，现共 15 例）。历史表不再改写，以复核值为准 —— 见
> `epic-80-crash-auto-resume-review.md` 的「落改清单 L8」。

## Implementation Notes

**实现要点（为什么这么写）**

- **标记落盘再 resume，而不是改 `build_resume_state`**：`resume_runtime.build_resume_state` 载入的是
  **磁盘**快照，其 `context` 被原样当作 `_ResumeState.run_context` 交给 `init_or_resume` 与
  `on_run_failed` ⇒ metadata 随行即三处可见性同时成立。这条路径让 80.4 无需碰
  `resume_runtime.py`（不在写集），也让「自动续跑」这个事实跟着**快照**走，而不是跟着进程配置走。
- **用 `RunStore.save()` 而非 `checkpoint()`**：`checkpoint()` 在非 RUNNING 状态会顺带删心跳并承担
  终态语义；这里只是给一份已收尾快照补两行旁路标记，语义上是「改写旁路字段」，`save()` 是正确粒度。
- **`is_auto_resume` 是唯一读侧判定**：三处可见性若各自写 `metadata.get(...)`，注入「无条件写
  trigger」这类错误只能被其中一处抓到；集中到一处后，B/F 两种注入各自都能被独立用例抓住。
- **前缀判据不看配置档位**：`on_run_failed` 只看快照 metadata 标记。续跑可能跨配置变更（进程内改了
  `.env` 后重启、或退出时正好关档），按档位判会让「明明续跑过却查不到前缀」。
- **标记失败也归 `resume_failed`**：把 `_mark_auto_resume` 放进既有 `try` 里，避免新增一条 reason
  常量与一段重复的 except 体；语义上「可见性写不进盘 ⇒ 这次续跑不成立」也说得通（占位保留、不重试）。

**Decision（本 entry 就地裁定，需宿主确认）**

- **`superseded_by` 的写入侧仍留在 Step 06 之后的批次**（s03 接线点清单第 5 条）。理由两条：
  ① 真算需要 `run_store.list_runs()` + 逐份 `load`（`RunStore` 没有轻量「只读 context」入口，
  `_read_tree_nodes` 是私有），把 O(N) 全量快照读塞进 `_judge_into` 的每条候选路径上，代价与
  「只补一个否决信号」的收益不成正比；② 语义上「同 `workspace_root` 下存在 `started_at` 更晚的
  run」几乎**恒真**（触发扫描的当前新 run 自己就更新），照此实现会让 R4/R6 的续跑面恒不触发、
  静默废掉整个功能。故本 entry 保留只读口径（`_superseded_by` 读 `metadata["superseded_by"]`），
  判据用 metadata 造场景；写入侧若要做，必须同时定义「什么样的新 run 才算取代」（例如「更晚且
  仍在 RUNNING 的同 workspace run」），属独立裁定，不在本 entry 偷偷落。

**越界事项：无**

- 未触碰 `resume_runtime.py` / `engine/*` / `cli/*` / 契约基线 / 派生文档；`__all__` 未变 ⇒
  `public_exports.json` 零漂移（新常量与 `is_auto_resume` 按模块内公开名使用，未进 `__all__`）。
- 派生文档（`docs/frame/agent.md` 可见性三处、`docs/frame/engine.md` 快照 metadata 新增两键、
  `_bmad-output/open-items.md`）与规模统计交宿主批末 / 80.5 / 80.6 统一处理。

## 收口审查（entry 级，2026-11-29）

只读审读子会话按 R1（9 个硬点）+ R2（注入配方）复查。**结论 = 有条件通过**，两项 Medium 当轮落改 + 一项 Decision 记账，其余为记录项。

**R1 通过项（实证）**：三处可见性各就其位（`trigger` 唯一写入点在 resume 分支、手工 `resume()` 不带、值 = 崩溃快照的 iteration、WARNING 恰一条带 run_id/起点/档位）；失败前缀只在自动路径加且 FAILED 真落盘；`resume` 调用次数 1、占位保留；关档零痕迹；旁路两例各留 reason；INV-5 零破坏（事件种类/`RunStatus`/`SCHEMA_VERSION`/`run_superseded` 全未动，`contract_snapshot --check` 五份 `[OK]`）。

**当轮落改 1（Medium）· 标记的持久污染**：`metadata["auto_resume"]=True` 原本留在盘上快照里、无清理点，自动续跑失败后**人工** `resume()` 同一个 run 会被误标 `trigger="auto"` 并吃到 `auto-resume attempted:` 前缀（最可能的运维动作正好落在窗口里；审查已实测复现）。
- 修法：`run_lifecycle._clear_auto_resume_mark()` 在 `finish_run` 与 `on_run_failed` 的终态 `checkpoint` **之前**摘掉标记，`resumed_from_iteration` 保留（它是 R4 的证据）。
- 判据：改 `test_resumed_from_iteration_lands_in_metadata`（断言标记已被摘）+ 新增 `test_auto_attempt_failure_does_not_poison_a_later_manual_resume`、`test_manual_resume_failure_has_no_prefix`。

**当轮落改 2（Medium）· `save` vs `checkpoint` 无判据**：审查实测把 `save(snapshot)` 换成 `checkpoint(...)` 后 9 例全绿 —— 而 `checkpoint` 会以 `error=None` 覆写 sweep 写的 `interrupted: stale running snapshot …` 并删心跳。
- 修法：新增 `test_marking_keeps_the_sweep_snapshot_evidence`（写标记前后 `model_dump()` 逐键比对：只多两条 metadata，`error` 仍 `interrupted:`，`updated_at` 未变，心跳仍不存在）。

**当轮落改 3（Decision，不改代码）· `superseded_by` 写入侧**：审查独立复核执行序（`close_stale_runs_once` → 后台 task → `start_run_record`）后确认「按时间推断的取代定义在触发时刻恒真」，与子会话结论一致 ⇒ R6「被新 run 取代」半边标**未覆盖**。已写进 epic Notes 的 `Decision: 2026-11-29（80.4 收口）`，A 号与台账四处计数归 **80.6**。

**R2 注入反证表（宿主实跑，复原后两文件 sha256 逐字节相同）**

| 注入 | 期望 | 实测 |
| --- | --- | --- |
| `_mark_auto_resume` 的 `save` → `checkpoint` | 快照证据例红 | `1 failed, 11 passed` |
| 终态不摘标记 | 人工续跑污染例红 | `1 failed, 11 passed` |
| `error` 前缀无条件加 | 无前缀例红（2 例） | `2 failed, 10 passed` |
| 全部复原 | 12 passed | `12 passed` |

**记录项（不阻断，去向已定）**

- 取消路径（`CancelledError`）不经 `on_run_failed`/`finish_run` ⇒ 标记会留到下次 sweep；`_ATTEMPTED_RUN_IDS` 同进程挡住重复，跨进程重新标记属既有边界 ⇒ **80.5 契约判据批**记录。
- 失败路径会出两行同前缀 WARNING（公告 + `reason=resume_failed`），按 `grep -c run_auto_resume` 统计会把失败那次算进去：文案区分属**80.6 文档面**。
- `_mark_auto_resume` 二次 `load` 只写标记、不复核 `status`（与「显式 resume 优先」的 brief R7 有缝）⇒ **80.5** 决定是否加一行守卫。
- 「续跑失败/标记失败时新 run 不受影响」目前只有结构保证（`_schedule_auto_resume` 恒不 await + done-callback 兜异常），端到端用例缺口 ⇒ 归 **80.5**（契约判据批顺带补一例）。
