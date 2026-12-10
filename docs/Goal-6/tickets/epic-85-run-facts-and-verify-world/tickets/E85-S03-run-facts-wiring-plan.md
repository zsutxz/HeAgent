---
title: "E85-S03 · 收尾接线（`agent/run_persist.py`）"
ticket: 3
status: built
baseline_revision: "a9c1b00d"
---

# E85-S03 · 收尾接线（`agent/run_persist.py`）

## Intent

**问题**：85.1 给了快照三个字段，85.2 给了采集器，但两者还没接上——真 run 收尾时没人去采集，快照的
`commits` / `dirty_files` / `base_head` 永远是默认值。

**做法**：`agent/run_persist.py` 两处接线——**起点**记下 HEAD（区间左端，单命令 `current_head`）、
**收尾**采集一次并补写进快照三字段（`_record_vcs_facts`）。两处都是 best-effort：采集失败只 WARNING，
绝不改写 run 的终态或 `final_answer`。

## Boundaries & Constraints

**Always**

- 起点只跑 `current_head`（一条 `rev-parse`，本仓实测 0.02 s）：起点是提交延迟敏感路径，不许为记一个 sha
  去跑 `status`（9p 上 1.2 s，会让 `wait_for(timeout=2)` 类判据假红）。
- 起点记的基线住 `RunContext.metadata["vcs_base_head"]`，且必须排在 `run_store.start` **之前**——起点快照
  带上该 metadata，自动续跑从快照恢复 context 时接得上同一区间。
- 收尾顺序：`mark_terminal` → `checkpoint`（既有写只读）→ `run_completed` 事件 → `_record_vcs_facts`
  （load → 赋三字段 → save）。采集慢或失败时，「已完成」已经对外可见。
- 采集 / 落盘任何异常只 `WARNING`（`safe_log` + `exc_info`），**不抛**、不改 `final_answer` / `status`。
- 非 git / 采集失败 ⇒ 三字段保持默认（`dirty_files is None`），绝不写「假的干净」（`0`）。
- 不改 `RunStore.checkpoint` 签名（85.1 的既定口径：中途 checkpoint 没有可信事实值）——收尾多一次 load + save。

**Never**

- 不在 `on_run_failed` 上采集（票面范围只到 `finish_run`；失败路径的事实面留给后续 entry）。
- 不把基线写进新 loop 属性 / 新快照字段（`RunContext` 本就随 checkpoint 深拷贝落盘）。
- 不在 `engine/vcs_state.py` 里加「跳过 status」之类的开关（起点专用函数 `current_head` 才是特化）。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
| --- | --- | --- | --- |
| git 工作区 + run 内提交 | 起点 HEAD=A，run 中提交 B | 快照 `base_head=A`、`commits=[B]`、`dirty_files=0` | 无 |
| git 工作区、无提交 | 起点 = 收尾 HEAD | `commits=[]`、`dirty_files=0` | 无 |
| 非 git 工作区 | 无 `.git` | 三字段保持默认（`dirty_files is None`） | 起点不写基线、收尾 early-return |
| `workspace_root` 空串 | 无工作区 | 不采集（`base_head is None`） | 直接 return，零 spawn |
| 采集抛错 | 替身抛异常 | 快照按 checkpoint 原样落盘 | `WARNING Failed to collect run facts …` |
| 快照已被删 | `load` 返 `None` | 不改任何东西 | 静默 return（记录已不在，无从补写） |

## Code Map

- `src/heagent/agent/run_persist.py` —— `_VCS_BASE_HEAD_KEY`、`_run_workspace_root()`、`_capture_vcs_base()`
  （`start_run_record` 调用）、`_record_vcs_facts()`（`finish_run` 末尾调用）。
- `src/heagent/engine/vcs_state.py` —— 新增 `current_head(root, *, timeout_seconds=…)`（本次 Step 06 重切补入
  `write_set`：单命令特化，失败仍走同一具名 WARNING 出口 `_warn_failure`）。
- `tests/test_run_commits.py` —— 追加 4 个 `current_head` 单测 + 2 个端到端（真 `AgentLoop` + StubProvider +
  临时仓库 / 非 git 工作区）。
- 只读参照：`src/heagent/engine/store.py` 的 `load` / `save`（收尾补写走它们，不改 `checkpoint` 签名）；
  `src/heagent/agent/loop.py::_resolve_run_context`（`context_dir` 即 `workspace_root`，E2E 夹具据此设）。

## Tasks & Acceptance

| 任务 | 验收 |
| --- | --- |
| `start_run_record` 前记基线（`current_head` → `metadata["vcs_base_head"]`） | 端到端用例里 `snapshot.base_head` == run 起点的 HEAD（不是收尾时的 HEAD） |
| `finish_run` 末尾 `_record_vcs_facts`：采集 → load → 赋三字段 → save | 端到端用例 `commits == [f"{sha}\tfeat: run 内的提交"]`、`dirty_files == 0` |
| 非 git / 空工作区不写「假的干净」 | `test_finish_run_leaves_facts_unset_outside_a_repository`：三字段全默认 |
| 起点特化 `current_head`：非 git 0 spawn、超时 `None` + WARNING、`timeout<=0` `ValueError` | 四个单测（真仓库 / 0-spawn / 超时 / 坏参数） |
| 采集异常不阻断收尾 | 代码路径 `try/except` + `safe_log`（注入查证：finish 去掉采集 ⇒ 端到端红） |

## Verification

基线（改前 `a9c1b00d`）：`pytest tests/test_run_commits.py -q` = `13 passed`。

改后（宿主复跑，`/usr/local/bin/python` 3.11.18，cwd `/workspace`）：

| 命令 | 结果 |
| --- | --- |
| `python -m pytest tests/test_run_commits.py -q` | `19 passed in 1.59s`（13 → 19：`current_head` 4 例 + 端到端 2 例） |
| `python -m pytest tests/test_auto_resume_contract.py tests/test_run_commits.py tests/test_architecture_contracts.py -q` | `78 passed in 10.17s` |
| `python -m pytest tests/test_auto_resume_end_to_end.py -q` | `6 passed in 7.21s`（收尾路径未回归） |
| `python -m pytest tests/test_agent_loop.py -q` | `54 passed in 45.26s`（接线首版曾 `3 failed, 51 passed in 96.71s`，见 Notes） |
| `python -m ruff check src tests scripts` | `All checks passed!` |
| `python -m ruff format --check src/heagent/agent/run_persist.py src/heagent/engine/vcs_state.py tests/test_run_commits.py` | 全部 already formatted |
| `python -m mypy src` | `Success: no issues found in 249 source files` |

## Implementation Notes

**为什么起点/收尾用两个不同的采集入口。** 首版把 `collect_vcs_state`（3 条命令）直接放在 `start_run_record`，
实测两处代价：`status --porcelain` 在本仓 9p 挂载上 1.2 s（`rev-parse` 0.02 s），`tests/test_agent_loop.py`
三条 `wait_for(..., timeout=2)` 用例因此超时（`3 failed, 51 passed in 96.71s`）。故新增 `current_head()`
（单条 `rev-parse`）供起点使用，收尾仍用完整采集。改后该文件 `54 passed in 45.26s`。

**为什么收尾要 load → 改 → save，而不是给 `RunStore.checkpoint` 加参数。** 85.1 已经把「中途 checkpoint
不可信、事实只在收尾写」写进既定口径；把三字段塞进 `checkpoint` 签名会让每轮中途的调用方也必须交一份事实值
（或者默认值，等于每轮中途把上一份事实擦掉）。代价是收尾多一次读 + 写快照，属收尾路径的线性开销。

**基线住 metadata 而不是新 loop 属性 / 新快照字段。** `RunContext` 随每次 checkpoint 深拷贝落盘，
自动续跑从快照恢复 context 时天然带同一个起点；新增 loop 属性则要改 `AgentLoop` 的字段面（越出本条 write_set），
新增快照字段则等于第二份真相。键名常量 `_VCS_BASE_HEAD_KEY` 单处定义。

**`workspace_root` 的来源。** `AgentLoop` 造 `RunContext` 时传 `workspace_root=self.context_dir`
（`loop.py` 的 `_resolve_run_context`）⇒ E2E 夹具必须把 `context_dir` 设成**被测仓库本身**，否则采集器
看到的是非 git 目录、三字段全默认（首版端到端用例正是这样红的，已写进用例 docstring）。

**不覆盖失败路径。** `on_run_failed` 不采集事实——票面只要求 `finish_run`；失败 run 的事实面（对自动续跑的
价值可能更高）留给后续 entry，不在这里顺手扩面。

## Review Triage Log

**entry 级收口审查（宿主自做）。** `R1` 规格对账：票面的四条（`finish_run` 采集一次并写快照 / 采集抛错只
WARNING / workspace 缺省不采集 / 端到端提交反映到 `commits`）逐条对上实物与两条端到端用例；`verify` 的两条命令
实测绿（19 passed / 78 passed）。两处与票面字面不一致：① 起点多了一次 `current_head`（票面只写「收尾采集一次」，
但区间左端只能在起点拿到，否则 `commits` 恒空、端到端判据不可能成立）；② `src/heagent/engine/vcs_state.py`
加了 `current_head`（Step 06 重切补入 `write_set`）。两处都记在 `## Implementation Notes`。

`R2` 守卫有牙（脚本 `.heagent/tmp/Goal-6/85.3/injections.py`）：

| 注入 | 预期 | 实测 |
| --- | --- | --- |
| `finish_run` 去掉 `_record_vcs_facts` | 端到端红 | `1 failed, 18 passed` |
| `start_run_record` 去掉 `_capture_vcs_base` | 端到端红（`commits` 空） | `1 failed, 18 passed` |
| 绕过 early-return 且 `dirty_files or 0`（非 git 写「假的干净」） | 非 git 用例红 | `1 failed, 18 passed` |
| **只**把 `dirty_files` 写成 `facts.dirty_files or 0` | 仍绿 | `19 passed` |
| 复原 | 绿 | `19 passed` |

最后一条是**刻意的冗余**：`_record_vcs_facts` 里「全默认 ⇒ early-return」与「三字段直赋」互为保护，单独
注入任一处都被另一处挡住；两条同时改才让「非 git 写成 0」可见。记 Info：不删冗余（删 early-return 会让非 git
run 白白多一次 load + save），但**别再单独放宽其中一条**——三态语义的牙在 `engine/vcs_state.py` 的
`_failed()`（85.2 三例：超时 / 无 git / 无提交都断言 `VcsState()` 空值）。
