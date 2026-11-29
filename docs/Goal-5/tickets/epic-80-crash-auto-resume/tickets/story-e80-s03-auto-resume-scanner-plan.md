---
ticket: 3
ref: 80.3
code: E80-S03
epic: epic-80-crash-auto-resume
risk: high
hitl: false
covers: ["R2", "R3", "R7", "R8"]
baseline_revision: 19046781dfa9e35ea5c44c1d7ae8e5a9602fa94e
status: built
---

# E80-S03 · 可续判定器 + 扫描器 + 后台投递接线

## Intent

<frozen-after-approval>

新增 `src/heagent/agent/auto_resume.py`：纯函数 `judge_auto_resume(snapshot, messages, *, superseded_by)`（无 I/O、不读时钟，输出 `resumable` / `reason` / `resumed_from_iteration` / `in_flight_tool`）与 `AutoResumeScanner(config, container, loop_factory)`（`scan_once` = report 档唯一入口、`submit` = resume 档唯一入口）；跨模块模型 `ResumeCandidate` / `AutoResumeVerdict` / `AutoResumeReport` 住 `pub/types.py`。`run_lifecycle.py:171` 一带改为拿到 sweep 清单后经 `_schedule_auto_resume(...)` 后台投递、不 await；`effective_mode == "off"` 时直接返 `None` 且不构造 scanner；候选集恒等于 sweep 返回值，不二次扫盘。

</frozen-after-approval>

## Boundaries & Constraints

**Always**

- 只写 7 个文件：`src/heagent/pub/types.py`、`src/heagent/agent/auto_resume.py`（新）、
  `src/heagent/agent/run_lifecycle.py`、`tests/conftest.py`、`tests/test_auto_resume_judge.py`（新）、
  `tests/test_auto_resume_scan.py`（新）、`tests/fixtures/contract_baselines/public_exports.json`。
- 续跑资格只认 sweep 清单（AD-80-1）：判定器**不**检查 `status==RUNNING` / 闲置时长 / 心跳，
  扫描器**不**二次扫盘、不重新发现 RUNNING。唯一读取的状态是 `COMPLETED`（拒，幂等另一半）。
- `effective_mode` 是归一化的**唯一**求值点（`enabled=False + mode="resume"` ⇒ `off`）；不把它
  加回 `Settings`（80.2 的 Never，避免两处判定漂移）。
- 上限常数名锁定 `AUTO_RESUME_MAX_PER_PROCESS = 1`（`docs/frame/config.md:96` 与
  `config/__init__.py:280` 已前向引用），**不设配置键**。
- 幂等：`_claim` 先 `add` 占位再投递（投递失败也保留）；`run_id` 命中优先于上限判定。
- 投递点恒不 await、恒不抛：装配/投递失败降级为「本批不续跑」，绝不打断当前新 run 的
  `run_started`。
- `off` 档零痕迹（INV-1）：不构造 scanner、不打一行日志、不读 `loop` 的运行态属性（messages /
  `loop._runtime` 都不读 —— 判据用的是「任何属性访问即 AssertionError」的 loop 替身 + 构造计数）。
- 可见性只走既有通道（AD-80-7）：不新增 `RunEventKind`、不改 `RunStatus`、不复用
  `run_resumed`；`trigger="auto"` / `resumed_from_iteration` / WARNING 属 80.4。

**Never**

- 不改 `tests/test_architecture_contracts.py`、`docs/framework.md`、`src/heagent/engine/*`、
  `src/heagent/cli/*`、`docs/frame/*`（派生文档与并行 lane 互撞点，宿主批末统一处理）。
- `engine/` 不出现 `agent` 导入、不出现 resume / 续跑语义（AD-80-2 / INV-2）。
- 不做跨进程 claim、不新增文件类型、不碰 `prune`、不改快照格式 / `SCHEMA_VERSION`。
- 不给 `RunStatus` 加值、不给快照加必填字段、不给 `/api/runs` 加字段（INV-5）。

## Plan

1. `pub/types.py` 末尾新增三模型（`:308` / `:322` / `:331`）：`AutoResumeVerdict`（`resumable` /
   `reason` / `resumed_from_iteration` / `in_flight_tool`）、`ResumeCandidate`（`run_id` + 重放起点 +
   `in_flight_tool` + `reason`）、`AutoResumeReport`（`candidate_ids` / `resumable` / `skipped` /
   `executed`）。三栏语义写进 docstring，避免「`resumable` 是 `skipped` 子集」的误读。
2. `auto_resume.py` 骨架：常数 `AUTO_RESUME_MAX_PER_PROCESS = 1`（`:43`）+ 理由常量 + 档位元组 +
   `effective_mode`（`:79`）+ `_in_flight_tool_id`（`:97`）+ `judge_auto_resume`（`:115`）+
   `_superseded_by`（`:158`）。先跑 judge 判据。
3. `AutoResumeScanner`（`:171`）：`scan_once`（`:196`，report 档唯一入口、零执行）与 `submit`
   （`:209`，resume 档唯一入口、同步占位 + 单个后台 task）共用 `_judge_into`（`:222`）；`_claim`
   （`:249`）实现幂等与上限；`_resume_all`（`:258`）串行 判定 → 占位 → `resume()`。
4. `clone_loop_for_resume`（`:289`）：为续跑装配独立 `AgentLoop`（复用 provider / engine / 记忆 /
   会话 / 上下文管理策略），`AgentLoop` 在函数内延迟导入（`loop.py → run_lifecycle → auto_resume`
   已成链，模块级反向导入即环）。
5. `run_lifecycle.py` 接线：import（`:20`）、容器级 task 引用（`:35`）、`_on_auto_resume_done`
   （`:38`）、`_schedule_auto_resume`（`:48`）、`init_new_run` 里第 171 行改 `closed = await
   loop.engine.close_stale_runs_once()`（现 `:214`）+ `if closed: _schedule_auto_resume(...)`
   （现 `:216`）。
6. `tests/conftest.py` 加 autouse fixture 逐例重置模块级「已续集合」（`:248`）：它是进程级状态，
   不清会让「另一条用例续跑过同一 id」变成假失败。
7. 两个判据文件落 32 例（judge 18 + scan 14），跑通后重生成 `public_exports.json` 基线。

## Tasks & Acceptance

- [x] T1 `pub/types.py` 三模型落地（`:308/:322/:331`）。
- [x] T2 `judge_auto_resume` 纯函数 + 四否决（在途工具 → 取消 → 取代 → 已完成），在途工具带
      `call.id`、取代带取代者 `run_id`。
- [x] T3 `effective_mode` 归一化（`enabled=False` ⇒ `off`；怪值 / 缺键 ⇒ `off`）。
- [x] T4 `AutoResumeScanner.scan_once` 只列不跑（`loop_factory` 零调用）、`submit` 单 task 串行。
- [x] T5 `_claim`：先 `add` 再投递、`run_id` 命中优先于上限；`AUTO_RESUME_MAX_PER_PROCESS = 1`。
- [x] T6 `run_lifecycle.py` 拿清单 → 后台投递（不 await、不外抛、`off` 零痕迹）。
- [x] T7 `clone_loop_for_resume` 延迟导入 + 上下文管理策略随迁。
- [x] T8 `tests/conftest.py` 逐例重置已续集合。
- [x] T9 `public_exports.json` 重生成 + `--check` 五份全 `[OK]`。

**Acceptance（对应 entry verify）**

- **AC1**（R2）三信号组合表：无在途 / 无取消 / 无取代 ⇒ `resumable is True` 且
  `resumed_from_iteration == snapshot.context.iteration`；三否决各有专例；判定器不重判 RUNNING。
- **AC2**（R2 / AD-80-4）在途证据两例：缺结果 ⇒ 拒 + `in_flight_tool True` + `reason` 带 `call.id`；
  有结果 ⇒ 放行；且「结果先于调用」不算配对。
- **AC3**（R3 / INV-3）真 sweep 收尾 2 条后盘上无 RUNNING，`scan_once` 仍取到候选且
  `candidate_ids == 清单`。
- **AC4**（R8）`report` 档只产出 `AutoResumeReport` 且 `loop_factory` 零调用；`submit` 在
  `report` 档返 `None`。
- **AC5**（R8 / INV-1）`off` 档与 `enabled=False + mode="resume"` 两种组合：返 `None`、构造计数
  为 0、零 `run_auto_resume` 日志；真实 `AgentLoop.run` 走到「有清单」分支也照常跑完。
- **AC6**（R7 / INV-6）两扫描器并发同一候选：一侧 `executed == [id]`、另一侧
  `skipped == [already_attempted]`，`resume()` 只调 1 次；上限判据 `AUTO_RESUME_MAX_PER_PROCESS == 1`
  与「第二条候选 `max_per_process`」各一例。
- **AC7** 幂等：`scan_once` 两次结果相同；在途证据候选被占位前判掉（不烧本进程额度）。

## Verification

| 命令 | 期望 / 实测 |
| --- | --- |
| `.heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_judge.py tests/test_auto_resume_scan.py -q` | **32 passed in 2.79s**（judge 18 + scan 14） |
| `... -m pytest tests/test_architecture_contracts.py tests/test_contract_baselines.py tests/test_run_store_stale_running.py tests/test_agent_loop.py tests/test_types.py -q` | **138 passed in 20.48s** |
| `... -m pytest tests/test_agent_loop.py tests/test_architecture_contracts.py tests/test_run_status_contract.py tests/test_run_tree.py tests/test_run_store_prune.py -q` | **132 passed in 35.20s** |
| `... -m pytest tests/test_types.py tests/test_deferred_imports.py tests/test_housekeeping.py -q` | **51 passed, 1 deselected** |
| `... scripts/contract_snapshot.py --check` | 五份全 `[OK]`（exit 0） |
| `... scripts/contract_snapshot.py --write --only public` → `--check --only public` | `[WRITE] public (17325 bytes)` → `[OK] public` |
| `... -m ruff check`（6 个改动文件） | `All checks passed!` |
| `... -m ruff format --check`（同 6 个文件） | `6 files already formatted` |
| `... -m mypy src/heagent/agent/auto_resume.py src/heagent/agent/run_lifecycle.py src/heagent/pub/types.py` | `Success: no issues found in 3 source files` |
| `grep -rn "agent" src/heagent/engine/*.py`（续跑语义自查） | 无新增 `heagent.agent` 导入、无 auto_resume 字样（`agent/` 侧改动全在写集内） |

**注入反证（宿主已实跑，复原后 `sha256` 逐字节相同 = `f64677c95b6a`）**

| 注入 | 期望 | 实测 |
| --- | --- | --- |
| `effective_mode` 删掉 `enabled` 判定 | 归一化两例红 | `2 failed, 30 passed` |
| `_claim` 把「上限」判在「已续」之前 | 并发单执行者例红（reason 变 `max_per_process`） | `1 failed, 31 passed` |
| `judge_auto_resume` 去掉在途证据门 | 在途证据三例红 | `3 failed, 29 passed` |
| 全部复原后 | 32 passed | `32 passed`，`sha256` 与注入前一致 |

> **三审复核（2026-11-29，E80 收口）**：本表「32 passed」是当时快照；三审现场重跑为 **34 passed**
> （judge 19 + scan 15，s05/s10 之后各加过用例）。历史表不再改写，以复核值为准 —— 见
> `epic-80-crash-auto-resume-review.md` 的「落改清单 L8」。

## Implementation Notes

**实现要点（为什么这么写）**

- **判定器只补 sweep 拿不到的信号**：sweep 收尾当场已写 FAILED + 删心跳，事后重判三信号必假
  （AD-80-1）⇒ 判定器只回答「这份**已收尾**快照还有没有别的理由不该续」。唯一读的状态是
  `COMPLETED`（续跑只会拿到缓存答案），刻意不读 `RUNNING`——有专例 `test_running_status_is_not_rejudged`
  钉这条（把判定权搬回 agent 层会立刻变红）。
- **在途证据排最前**：`reason` 的否决顺序按「误放的代价」排，`in_flight_tool` 会真重放不可逆
  副作用，故它压过取消/取代。配对只看**其后**的 `role=tool`（`_in_flight_tool_id` 用保序集合，
  先到结果后发调用不算配对，有专例）。
- **`report` 与 `resume` 两入口共用 `_judge_into`**：判定/落栏只有一处实现，`report` 档与 `resume`
  档不可能对同一快照给出不同判定（这正是「档位只是执行与否」的语义）。
- **`submit` 是同步方法**：占位（`_ATTEMPTED_RUN_IDS.add`）与 `create_task` 之间没有 await ⇒
  两扫描器并发时「谁先占位」是事件循环里的原子段，不需要锁（AD-80-6 的「只用进程内状态」）。
  单执行者状态住**模块级**而非扫描器实例：`run_id` 的唯一执行者是**进程**，两个实例可能来自
  两套刻意隔离的装配（CLI 主引擎 + 内嵌网页 handler）。
- **`run_id` 命中优先于上限**：先判「已续过」再判「本进程额度用完」，否则并发第二个实例会拿到
  `max_per_process`，运维看不出「其实是同一个 run 被抢了两次」。
- **判定在占位之前**：把额度（1 次/进程）花在「判完才发现不续」的候选上是纯浪费 ——
  实测 `test_in_flight_tool_candidate_does_not_burn_the_budget` 钉住「不可续候选不烧额度」。
- **`clone_loop_for_resume` 必须新建 loop**：投递点就在 `init_new_run`（当前新 run 正跑在同一个
  loop 上），复用它会让 messages / `active_tool` / 暂停态互相踩。上下文管理策略（`compressor` 或
  `window_reset.config`）随迁，否则续跑段一长就爆上下文。
- **`_schedule_auto_resume` 三处 fail-soft**：`off`/空清单短路（不碰 loop）、装配包 `try`
  （构造/投递失败只记一条 WARNING）、task 用模块级 set 持有并在 `_on_auto_resume_done` 里摘引用
  并取回异常（否则后台任务会静默炸在无人处或被 GC 提前回收）。

**Decision（本 entry 就地裁定，需宿主确认）**

- **取消态「缺失」的归属**：entry 判据 ③ 的文字是「缺失/假值 ⇒ 视为判不到、按不可续处理」，
  与同一份判据的 ① 「无取消标记 ⇒ `resumable is True`」**字面冲突**（若缺失即拒，本功能恒不
  触发、R2 直接死掉）。本 entry 的裁定 = ①优先：**键缺失或假值 = 无取消标记 ⇒ 放行**；
  「判不到就拒」只施加于**有真值但解释不了**的怪值（`"false"` / `"no"` / `1` / `["x"]` 等一律按
  真值口径落「判到取消」侧，fail-closed）。两侧都有专例（
  `test_missing_or_falsy_cancel_marker_means_no_marker` / `test_unexplainable_truthy_cancel_value_fails_closed`）。
  若宿主裁定相反，改动点是 `judge_auto_resume` 里那两行 + 两条用例，其余不动。

**留给 80.4 的接线点清单（函数名 + 当前行号）**

1. `trigger="auto"`：`src/heagent/agent/run_lifecycle.py:168` 的
   `resume_details: dict[str, Any] = {"resume": True, "stream": stream}` —— 80.4 在此加
   `"trigger": "auto"`；「本次是不是自动续跑」需要一个通道（推荐在 `_ResumeState` 加字段，或由
   `build_resume_state` 从 `metadata` 读），本 entry 未加。
2. `metadata["resumed_from_iteration"]`：落点 `src/heagent/agent/resume_runtime.py::build_resume_state`
   （那里已在 `snapshot.context.touch(status=RUNNING)` 重建上下文）；值可直接用
   `AutoResumeReport.resumable[i].resumed_from_iteration`，也可在 `build_resume_state` 里写
   `snapshot.context.metadata["resumed_from_iteration"] = snapshot.context.iteration`。该文件不在本
   entry 写集 ⇒ 属 80.4。
3. 一条 `run_auto_resume` WARNING：落点 `src/heagent/agent/auto_resume.py:258` `_resume_all` 的成功
   分支（`report.executed.append(run_id)` 之前），参数取 `run_id` / `verdict.resumed_from_iteration` /
   `mode`。本 entry 在该函数里只有失败侧的
   `reason=judge_error` / `reason=resume_failed` 两条 WARNING（属「失败处理」而非可见性公告）。
4. 失败前缀 `auto-resume attempted:`：落点同 `_resume_all` 的 `except Exception` 分支（`:271` 一带，
   现只记 `reason=resume_failed`）；终态由既有 `on_run_failed` 写，80.4 补 `error` 前缀。
5. `superseded_by` 的**写入侧**（同工作区已有更新 run）：本 entry 的 `_superseded_by`（`:158`）只读
   `RunContext.metadata["superseded_by"]`。80.4 若要真算，落点在 `scan_once` 之前（`run_store.list_runs`
   + 同 `workspace_root` 比 `started_at`），但必须守 INV-3：它只是**否决信号**，不得成为候选来源。
6. `_bmad-output/open-items.md` 两条 gap（跨进程双跑、`resume` 的 `session.save(base=None)`）与
   `docs/frame/{config,engine,agent}.md` 的文档面均属 80.5 / 80.6。

**越界事项（宿主批末处理）**

- `tests/fixtures/contract_baselines/exception_types.json` 被重生成：该基线收集**全部类的**
  `(module, name, bases)`，新增 `AutoResumeScanner` 必然插入一条 `{"bases": [], "module":
  "heagent.agent.auto_resume", "name": "AutoResumeScanner"}`（diff 就是这 5 行）。它不在声明的写集
  内，但属**机器派生**基线、不改即 `tests/test_contract_baselines.py` 必红；若宿主不接受，回退
  一条命令：`git checkout -- tests/fixtures/contract_baselines/exception_types.json`。
- 派生文档与统计数字（`docs/framework.md` 模块规模、`docs/frame/agent.md` 的模块表、`docs/testing.md`
  L0 用例清单）未在本 entry 更新，交宿主批末统一处理。

## 收口审查（entry 级，2026-11-29）

只读审读子会话按 R1（规格对账，10 个硬点）+ R2（守卫有牙，给注入配方）各查一遍，宿主串行执行注入与落改。**结论 = 有条件通过，三项必须当轮落改（均已在写集内完成）。**

**R1 结论**：10 个硬点无 High —— 不打断全新 run（`_schedule_auto_resume` 是同步 `def`、零 await、异常降级、`run_started` 不被吞）、INV-1 关档零痕迹、INV-3 候选恒等于入参（全模块无 `list_runs`）、INV-6 占位先 add 再投递且占位与投递间无 await、INV-4 顺序敏感配对、INV-2 `engine/` 零改动零反向导入、判定器纯函数、R8 report 档零执行，逐条实证通过。

**当轮落改（三项）**

1. 补 `tests/test_auto_resume_scan.py::test_enabled_config_actually_reaches_the_scanner` —— 审查实测：把接线写死 `mode="off"` 或 `if closed:` 改成 `if not closed:`，原 32 例**全绿**（R2/R8 的核心接线零守卫）。补例后两条注入各变红。
2. 补 `tests/test_auto_resume_judge.py::test_partially_paired_multi_call_is_in_flight` —— 原实现正确，但「同轮多 call 部分配对」无用例；按 assistant 粒度当全配对的注入原本可静默存活。
3. 订正 epic Notes 的取消态 `Decision`（原文「缺失/假值按不可续处理」若当真会让 R2/R8 恒不触发）⇒ 已追加订正行，写明「真值即拒、缺失/假值即放行」，并说明与 R6/80.4 一致。

**顺手落改（Low）**：`clone_loop_for_resume` 补 `delegation_depth` / `subagent_announcer`（否则续跑段再委派会以 depth=0 绕过递归上限、横幅缺失）；plan 第 39 行「不碰 loop 的任何属性」订正为「不读 loop 的运行态属性」。

**R2 注入反证表（宿主实跑，复原后两文件 sha256 逐字节相同）**

| 注入 | 期望 | 实测（补例后） |
| --- | --- | --- |
| 在途证据按 assistant 粒度当全配对 | 部分配对例红 | `2 failed, 32 passed` |
| 接线写死 `mode="off"` | 接线例红 | `1 failed, 33 passed` |
| 接线 `if closed:` → `if not closed:` | 接线例红 | `1 failed, 33 passed` |
| 全部复原 | 34 passed | `34 passed` |

**未落改项与去向**

- `_judge_into` 的 `run_store.load` 在 `try` 之外（读盘异常终止整批、由 `_on_auto_resume_done` 记一条 WARNING，不影响新 run）：审查判 Low 且「可选」，**去向 = 80.5 契约判据批**（若届时想逐条降级再包 try）。
- 派生文档与规模数字（`docs/frame/agent.md` 模块表、`docs/framework.md` 规模、`docs/testing.md` L0 清单）：**去向 = 宿主批末 / 80.6**。
- `exception_types.json` 越界重生成：属机器派生基线（新增类必插一条），由宿主随本条一并提交。
