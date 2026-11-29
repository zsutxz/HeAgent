---
ticket: 10
ref: 80.10
code: E80-S10
epic: epic-80-crash-auto-resume
risk: low
hitl: false
covers: ["R8"]
baseline_revision: 8e8f0e737343bccb8df625890394505652e5cd6c
status: built
---

# E80-S10 · report 档可见性出口（可续清单落日志）

## Intent

<frozen-after-approval>

`AutoResumeScanner.scan_once()` 产出报告后打**一条** WARNING：
`run_auto_resume mode=report candidates=<n> resumable=[<run_id>@<resumed_from_iteration>] skipped=[<run_id>:<reason>]`，
使「可续清单 + 重放起点 + 在途证据」在真机 `logs/` 里可取证（现状：`scan_once` 零日志、零落盘、零事件
⇒ epic `Done when` 的「`report` 档在真机留下一行 `run_auto_resume` WARNING 与可续清单」恒不可达，
E80-S07 的真机承兑因此无法执行）；`off` 档不构造扫描器、空清单不产日志，`resume` 档既有三处可见性逐字不变；
`docs/frame/agent.md` 的可见性小节同步为「`resume` 档三处 + `report` 档一条清单日志」。

verify：`pytest tests/test_auto_resume_scan.py tests/test_auto_resume_visibility.py tests/test_auto_resume_contract.py
tests/test_docs_links.py -q` 全绿 + `mkdocs build --strict` 0 warning + 新增例：`mode=report` 一个可续候选 +
一个缺快照候选 ⇒ caplog 恰 **1** 条 WARNING 且字段齐（`mode=report` / 可续 `run_id` /
`resumed_from_iteration` / `skipped=` 的 reason）；`mode=off` 与空清单仍 0 条（注入反证：删该日志调用 ⇒ 新例红）

</frozen-after-approval>

## Boundaries & Constraints

**Always**

- 只改 `src/heagent/agent/auto_resume.py`、`tests/test_auto_resume_visibility.py`、`docs/frame/agent.md`（+ 本 plan）。
- 日志行**必须以 `run_auto_resume ` 开头**、logger 必须是本模块的 `logging.getLogger(__name__)`——E80-S07 的
  真机承兑判据是 `grep -ahE ' WARNING \[heagent\.agent\.auto_resume\] run_auto_resume ' logs/*.log`。
- 拒绝面的 `reason` 复用既有 `REASON_*` 常量值，不新造词。
- 空清单不产日志；`off` 档零日志（既有两例在守：`tests/test_auto_resume_scan.py:136` / `:327`）。

**Never**

- 不加新事件 kind（`tests/test_auto_resume_contract.py` 钉 `RunEventKind` 7 档）、不加配置键、不改快照格式与
  `SCHEMA_VERSION`。
- 不在 `_resume_all` 里加日志（`test_one_auto_resume_warning_per_resume` 断言 `resume` 档恰一条 WARNING）。
- 不改既有测试的既有断言（只许新增用例）。

## Plan

1. `src/heagent/agent/auto_resume.py` `scan_once()`：`self.last_report = report` 之后，若 `report.candidate_ids` 非空，
   打一条 `logger.warning("run_auto_resume mode=%s candidates=%d resumable=[%s] skipped=[%s]", …)`：
   `resumable` 栏 = `<run_id>@<resumed_from_iteration>` 空格连接；`skipped` 栏 = `<run_id>:<reason>` 空格连接。
   docstring 记明「这是 `report` 档唯一可见性出口、也是 E80-S07 真机承兑的判据来源」与两条刻意留白（空清单不记 /
   在途证据随 `skipped` 的 `reason`（形如 `in_flight_tool:<call_id>`）落一处）。
2. `tests/test_auto_resume_visibility.py` 末尾新增 R8 段三例（不改既有断言）：非空清单一条 WARNING 字段逐项钉、
   全被拒仍记一条、空清单零日志（放宽到 `DEBUG` 级断言本模块零行）。
3. `docs/frame/agent.md`：`AutoResumeScanner` 行补「末尾一条 `mode=report` 清单 WARNING」；「三处可见性」标题改为
   「`resume` 档三处可见性」，其后新增「`report` 档一条清单日志」小节（格式、两条边界、真机承兑 grep 口径）。

## Tasks & Acceptance

- [x] `scan_once` 收尾一条 WARNING，格式与冻结规格一致（`mode=` / `candidates=` / `resumable=[id@iter]` / `skipped=[id:reason]`）。
- [x] 空清单不产日志；`off` 档仍零构造零日志。
- [x] 三个新用例：一条字段齐、全拒仍记、空清单零日志。
- [x] `docs/frame/agent.md` 可见性小节同步，且既有三条 `resume` 档描述未删。

## Verification

| 命令 | 期望 / 实测 |
| --- | --- |
| `.heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_scan.py tests/test_auto_resume_visibility.py tests/test_auto_resume_contract.py tests/test_docs_links.py -q` | **48 passed in 5.41s** |
| `… -m pytest tests/test_auto_resume_visibility.py -q`（落改后单跑） | **15 passed in 1.98s**（新增 3 例；原 12 例零改动） |
| `… -m pytest tests/test_auto_resume_scan.py tests/test_auto_resume_visibility.py tests/test_auto_resume_contract.py -q`（无 `docs_links` 对照） | **43 passed in 3.38s** |
| `… -m mkdocs build --strict` | `EXIT=0`，`^(WARNING\|ERROR)` 计数 **0** |
| `… -m ruff check` + `… -m ruff format --check`（两文件） | `All checks passed!` / `2 files already formatted` |
| `MYPYPATH=src … -m mypy src/heagent/agent/auto_resume.py` | `Success: no issues found in 1 source file` |
| 注入反证：把新增的 `logger.warning(` 改 `logger.debug(` | **红 `2 failed, 13 passed in 3.53s`**（`test_report_mode_logs_one_candidate_list_line` / `…_even_when_every_candidate_is_skipped`） |
| 复原：逐字节回写 + `sha256sum` | 注入前后均为 `063b4faa75cd5ad2e9673e9f628cc9ef9ad8865d0c59e7372cb48cb5f56a4369` → **15 passed** |

## Implementation Notes

**日志为什么只在 `scan_once` 里、不在 `_judge_into` 里。** `_judge_into` 是「单条候选的判定」，逐条打日志会让
`resume` 档一次性产生「判定行 + 公告行」两类 `run_auto_resume` WARNING，直接把
`test_one_auto_resume_warning_per_resume` 的「恰一条」判据打破；`report` 档才需要一条**汇总行**，其信息量本就是
「这批有几条、哪条能续、其余为什么不能」，与逐条无关。

**空清单不记。** sweep 无收尾是稳态（每次启动都会走一遍），记了只会把真信号淹掉；这也是 `off` 档「不新增日志行」
（INV-1）在 `report` 档的同构表达——差别只是 `report` 档在**有**收尾时才留一行。

**在途证据为什么不另开一栏。** `ResumeCandidate.in_flight_tool` 是 **bool**（`tests/test_auto_resume_scan.py:120`
钉 `is False`），而 `reason` 已经是 `in_flight_tool:<call_id>` 形态（判定器 fail-closed 时拼上工具 id）⇒ `skipped`
栏的 `<run_id>:in_flight_tool:call-x` 已含全部信息。第一版实现曾额外拼 ` in_flight=True`，属纯噪声，已删除（见
Plan Change Log）。

**执行形态（异常记录）。** 本条实现子会话在注入反证中途超迭代上限（`Exceeded 25 iterations`），工作树留在
「`logger.debug` = 注入态」的半成品 + 未写 plan。宿主按「超迭代即接手」的口径：核回写内容 → 把 `debug` 改回
`warning` → 删掉多拼的 `in_flight` 后缀 → 补本 plan → 亲自跑全部门禁与注入反证（上表数字均为宿主实跑）。

## Plan Change Log

- 首版（宿主补写）：含「子会话超迭代、宿主接手」的处置。
- 规格修订（收口审查 M1）：`Intent` 的格式串撤掉 `in_flight=<tool>` 栏——带在途证据的候选必落 `skipped`，工具 id 已由 `reason=in_flight_tool:<call_id>` 携带；epic Notes 已记 Decision，票面 description 同步。

## 收口审查（entry 级，2026-11-29）

只读子会话（`tester` 角色）R1 规格对账 + R2 守卫有牙，结论 = **有条件通过**（Critical 0 / High 0 / Medium 1 / Low 4 + 1 观察）。

| # | 严重度 | 发现 | 去向 |
| --- | --- | --- | --- |
| M1 | Medium | 票面冻结 description 与 plan Intent 仍写 `in_flight=<tool>` 栏，实现与 docs 已撤（在途候选必落 `skipped`，工具 id 由 `reason=in_flight_tool:<call_id>` 携带） | **已落改**：epic Notes 记规格修订 Decision + 票面 description 与 plan Intent 同步为不带该栏的格式 |
| L1 | Low | docs 说「`off` 档根本不构造扫描器 ⇒ 本行恒 `mode=report`」推理不完整（`scan_once` 自身不校验 `self.mode`，保证来自调用点） | **已落改**：改指 `run_lifecycle._schedule_auto_resume` 的调用点并注明该方法不校验 mode |
| L2 | Low | `report` 档判定器抛错时 `reason=judge_error` 行与汇总行并存，「恰一条」只约束汇总行，docs 未点明 | **已落改**：新小节补半句 |
| L3 | Low | 同页 `in_flight_tool:<tool>` 与 `<call_id>` 两种叫法（实值是 `call.id`） | **已落改**：统一为 `<call_id>`，并在枚举处注明 `<tool>` 即 `call.id` |
| L4 | Low | 新例可续栏断言拿 `report` 自身渲染值拼期望串（只钉格式） | **已落改**：改钉字面 `resumable=[<run_id>@4]` + `entry.resumed_from_iteration == 4` |
| L5 | Low（观察） | 两栏全量拼接无长度上限（对比 `WS_RUNS_FRAME_MAX_ENTRIES=64` 先例） | **无需处置**：每进程至多一条汇总行、候选通常个位数；登记在审查结论里 |

**R2 有牙（reviewer 实跑，不写盘）**：① 去掉 `if report.candidate_ids` 早退 ⇒ 内存 exec 后 `scan_once([])` 产出 1 条
`candidates=0` 行 ⇒ 空清单例必红（有牙）；② `warning → debug` 降级 ⇒ 两条正例红（`_auto_resume_warnings` 先按
`levelno == WARNING` 筛）；③ 前缀 + 级别双筛不会被 `engine/store.py:291` 的 `closed stale running run` 行混淆。
`resume` 档三处可见性与 `_mark_auto_resume` / `_resume_all` 零改动（`git diff -U0` 的两个 hunk 全在 `scan_once` 内）。

**落改后再验证（宿主实跑）**：4 文件 verify **48 passed in 5.52s**；`mkdocs build --strict` 见下轮数字；
`ruff check` / `format --check` 全绿；`mypy src/heagent/agent/auto_resume.py` 无 issue。
