---
ticket: 2
ref: 81.2
code: E81-S02
epic: epic-81-auto-resume-hardening
risk: low
hitl: false
covers: ["R5"]
baseline_revision: eaade6be8442703bf5414a7241cd7dcf7a96efce
status: built
---

# E81-S02 · resume 档被拒候选补一条汇总 WARNING（A83①）

## Tasks & Acceptance

映射到 epic 的 **R5**（← A83）：「`resume` 档收尾补一条与 `report` 档同格式的汇总 WARNING
（被拒候选含 `reason`）」。本 entry 只做该条的**日志侧一半**；`report` 档只读重算入口是 E81-S04。

- [x] **T1** `AutoResumeScanner._resume_all` 收尾（`self.last_report = report` 之前）打**一条**
      WARNING：`run_auto_resume mode=%s candidates=%d executed=[%s] skipped=[%s]`。空
      `candidate_ids` 不产日志（`submit()` 已在空清单返 `None`，此处只作保底）。
- [x] **T2** `executed` 栏元素 = `<run_id>@<resumed_from_iteration>`，与 `report` 档 `resumable`
      栏同形 ⇒ 两档可用一条 `grep` 同口径读。实现走新增模块级 helper `_executed_entries(report)`
      （按 run_id 回查 `report.resumable` 的重放起点；落空退化成裸 run_id，理由写进 docstring）。
- [x] **T3** 逐 run 三处既有日志（`run_id=… resumed_from_iteration=… mode=…` 公告 / `judge_error` /
      `resume_failed`）逐字不变；`report` 档清单行逐字不变；`off` 档行为不变（该档不构造扫描器）。
- [x] **T4** `scan_once` 与 `_resume_all` 的 docstring 各补一句「`resume` 档的清单出口 = 收尾这条
      汇总行（与 `report` 档同形）」的对称说明。
- [x] **T5** 修 `test_one_auto_resume_warning_per_resume`：原来的「恰 1 条」在加汇总行后必红。
      改成「公告 1 条 + 汇总 1 条」的显式断言（按行内是否含 `candidates=` 分流，不用 `>= 1`）。
- [x] **T6** 新增 `test_resume_mode_logs_one_summary_of_resumed_and_rejected`：一次投递 4 条候选
      （1 条真可续 + `superseded_by` / `cancelled` / `in_flight_tool` 三类被拒，四条全部来自
      **真 sweep**）⇒ 恰 1 条汇总行，字段逐项钉字面值。

**不做**（票面硬约束）：不动 `RunEventKind` / `RunStatus` / `SCHEMA_VERSION` / 快照格式 /
`judge_auto_resume` / 6 条 `REASON_*` / `_claim` 语义；不改 `tests/test_architecture_contracts.py`、
`docs/framework.md`、`docs/frame/*.md`（文档同步归 E81-S09）。

## Code Map

| 落点 | 作用 |
| --- | --- |
| `src/heagent/agent/auto_resume.py::_executed_entries` | 新增（模块级私有）：把 `report.executed`（`list[str]`）渲染成 `<run_id>@<iter>`，重放起点回查 `report.resumable` |
| `src/heagent/agent/auto_resume.py::AutoResumeScanner.scan_once` | docstring 增 2 行：与 `resume` 档汇总行的对称关系（**行为零变化**） |
| `src/heagent/agent/auto_resume.py::AutoResumeScanner._resume_all` | docstring 扩写（清单出口 / 为什么必须收尾补 / 空候选不记）+ 收尾新增汇总 `logger.warning`（+ 一行注释） |
| `tests/test_auto_resume_visibility.py::test_one_auto_resume_warning_per_resume` | 改写：公告 1 + 汇总 1，两条分别断言 |
| `tests/test_auto_resume_visibility.py::_in_flight_messages` | 新增 helper：assistant 带 `tool_calls` 无 `role=tool` 结果 = 「崩溃停在工具执行中」 |
| `tests/test_auto_resume_visibility.py::test_resume_mode_logs_one_summary_of_resumed_and_rejected` | 新增用例（R8 对称侧段） |

改动规模（`git diff --numstat`）：`src/heagent/agent/auto_resume.py` **+36 / −1**；
`tests/test_auto_resume_visibility.py` **+93 / −8**。

新行样例（形态，非实测某个 run_id）：

```
run_auto_resume mode=resume candidates=4 executed=[<run_id>@4] skipped=[<id>:superseded_by:r-newer <id>:cancelled <id>:in_flight_tool:call-1]
```

## Verification

### 1. 主判据（全绿）

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_visibility.py \
    tests/test_auto_resume_scan.py tests/test_auto_resume_judge.py tests/test_auto_resume_contract.py -q
......................................................................   [100%]
70 passed in 3.84s
```

单文件（含两处改动后的全部 16 例）：

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_visibility.py -q
................                                                         [100%]
16 passed in 2.29s
```

`report` 档两例（`test_report_mode_logs_one_candidate_list_line` /
`test_report_mode_logs_even_when_every_candidate_is_skipped`）与空清单例、`off` 档例
（`test_off_mode_leaves_no_visibility_marks`）均在这 16 例里，全部保持绿 ⇒ 「逐字不变」有判据。

### 2. 注入反证（删掉汇总 `logger.warning` ⇒ 新例必须红）

```
$ python - <<'PY'   # 见 Implementation Notes「反证做法」
injected: summary warning removed
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_visibility.py -q
FAILED tests/test_auto_resume_visibility.py::test_one_auto_resume_warning_per_resume
FAILED tests/test_auto_resume_visibility.py::test_resume_mode_logs_one_summary_of_resumed_and_rejected
2 failed, 14 passed in 4.07s
```

复原后同命令回到 `16 passed`（见上面第 1 节）。**新例与改写例都随注入转红** ⇒ 两条断言都真的
钉在这条日志上，不是恒真守卫。

### 3. 静态门禁

```
$ .heagent/tmp/py311-venv-linux/bin/python -m ruff format --check src/heagent/agent/auto_resume.py tests/test_auto_resume_visibility.py
2 files already formatted
$ .heagent/tmp/py311-venv-linux/bin/python -m ruff check src/heagent/agent/auto_resume.py tests/test_auto_resume_visibility.py
All checks passed!
$ .heagent/tmp/py311-venv-linux/bin/python -m mypy src/heagent/agent/auto_resume.py
Success: no issues found in 1 source file
```

### 4. 写集自证

`git diff --numstat` 里只有上面两个文件是本 entry 的改动。同轮工作树另有两处**并行 lane**（E81-S01
的 `src/heagent/agent/run_lifecycle.py` + `tests/test_run_store_stale_running.py`，以及
`docs/Goal-5/step-06-refine-stories/report.md`）—— 不属本票，未触碰。

## Implementation Notes

- **为什么 `executed` 要回查 `resumable`**：`AutoResumeReport.executed` 是 `list[str]`，重放起点只
  存在于 `resumable` 的 `ResumeCandidate` 上。判定可续的条目一处写两栏（`_judge_into` 写
  `resumable`、`_resume_all` 成功后写 `executed`）⇒ `executed ⊆ resumable` 恒成立，回查必命中。
  仍保留「落空退化成裸 run_id」的分支：宁可少一个起点，也不让整条汇总行因一个字段消失。
- **为什么不复用逐 run 公告行做汇总**：公告只在「已占位且真进了 `resume()`」时打，被
  `in_flight_tool` / `cancelled` / `superseded_by` / `already_completed` / `already_attempted` /
  `max_per_process` 挡下的候选一行都没有 —— 这正是 A83① 的缺口。汇总行**替代不了**公告行（公告
  带的是单 run 的 `run_id` + 档位，且时间序在前），故两条并存、职责分开；改写后的用例按
  `candidates=` 字段分流断言，正是把「两者不可互相顶替」钉住。
- **空候选不记**：`submit()` 在 `not candidate_ids` 时返 `None`（`_resume_all` 根本不会跑），
  收尾的 `if report.candidate_ids:` 只作直接调用 `_resume_all([])` 时的保底，与 `report` 档
  「空清单不产日志」同口径（稳态不该刷 `logs/`）。
- **新用例为什么用真 sweep 造候选**：INV-3 规定候选只来自 sweep。四条种子快照都是 48h 陈旧的
  running，`close_stale_runs_once()` 一次收尾四条，再交给 `submit()` ⇒ 被拒的三条走的是生产
  同一条判定路径（`in_flight_tool` 靠 assistant `tool_calls` 缺结果构造、`cancelled` /
  `superseded_by` 靠 metadata 构造），不是手工塞 `ResumeCandidate` 冒充。
- **断言为什么钉字面值**：`f"executed=[{resumable_id}@4]"`、`f"{cancelled_id}:cancelled"` 这类
  串是拿测试自己的输入拼的，不拿 `report` 的渲染结果自证（否则渲染逻辑坏了断言跟着坏）。
- **反证做法**：把收尾那段 `if report.candidate_ids: … logger.warning(…)` 整块抠掉，
  跑 `pytest tests/test_auto_resume_visibility.py -q`，确认两例转红，再把整块原样插回
  `self.last_report = report` 之前（用脚本 `replace` 而非手工重打，避免复原走形）。
- 未新增任何 `REASON_*`、未改判定器与 `_claim`；`off` 档不构造扫描器 ⇒ 该档零行为变化。

## 收口审查（entry 级，只读子会话 + 宿主串行核验）

- 审查结论：**有条件通过**。R1 四栏与「逐 run 三处 + `report` 档清单行逐字未变」经 `git show HEAD` 逐行核对成立；
  R2 两条断言均真钉日志（降级 info / 删栏 / 改 mode 都红）。
- 当轮落改 4 条（均在本 entry 边界内）：
  1. **M（守卫缺口）**：补 `test_resume_mode_logs_summary_even_when_every_candidate_is_skipped`（3 条候选**全被拒** ⇒
     `executed=[]` 仍恰一条汇总）。注入 `if report.candidate_ids:` → `if report.executed:` 原本两例全绿，现 **1 failed**。
  2. **L**：`_auto_resume_warnings` 的 docstring 改成「公告 + 汇总各一条，`candidates=` 是汇总行判别特征」（原写「恒一条」已失真）。
  3. **L**：`_resume_all` 的收尾顺序对称化——`self.last_report = report` 提到日志之前，与 `scan_once` 同序并加一行说明；
     另在汇总块注明「`self.mode` 恒为 `resume`，`submit()` 是唯一入口」。
  4. **L（不落改，记明理由）**：`skipped` 栏保持逐项 `in` 断言而**不**钉整条字面顺序——`closed` 的顺序来自
     `RunStore.list_runs` 的遍历序（文件名序），与种子插入序无契约；钉整条会让用例随目录实现漂移而脆断。
- 注入反证（宿主亲自跑，`.heagent/tmp/inject_e81_s02b.py`）：`if report.executed` ⇒ 1 failed；删汇总块 ⇒ 3 failed；
  基线 **17 passed**；两次复原 `sha256` 逐字节一致。
- 落改后门禁：`pytest tests/test_auto_resume_visibility.py tests/test_auto_resume_scan.py tests/test_auto_resume_judge.py
  tests/test_auto_resume_contract.py -q` = **71 passed**。
- 升 epic 层（已记入 epic Notes 的 Decision，交 E81-S03 / S10）：
  1. 批次在 `_resume_all` 中途被 cancel 时整条汇总不产（与 S03 的 `CancelledError` + shield 清理同处代码）⇒ S03 一并裁定
     「`finally` 补发」还是「文档声明不产」；
  2. S10 的真机判据模式 `grep ' WARNING \[heagent\.agent\.auto_resume\] run_auto_resume '` 现在会同时命中汇总行
     ⇒ S10 需按行内是否含 `resumed_from_iteration=` 区分「续跑公告」。
