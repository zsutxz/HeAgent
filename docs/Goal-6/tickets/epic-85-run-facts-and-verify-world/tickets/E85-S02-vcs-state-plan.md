---
title: "E85-S02 · `engine/vcs_state.py` 采集模块 + 单测"
ticket: 2
status: built
baseline_revision: 0bfd91db332a620d6385b7c1b18428b5fe1a6b10
---

# E85-S02 · `engine/vcs_state.py` 采集模块 + 单测

## Intent

**问题**：85.1 已把 `commits` / `dirty_files` / `base_head` 三字段加进 `RunSnapshot`，但**没有任何东西填它**
——快照能回答「这次 run 说了什么」，答不了「这次 run 改了什么」。采集逻辑若散在 `agent/run_persist.py` 里，
就没法单测（要起 loop）、也没法在 ledger / 后续 P2 消费方复用。

**做法**：新建 `engine/vcs_state.py` 作为**唯一采集点**——一次性、只读、幂等的 git 采集，返回冻结的
`VcsState`；失败一律「确定性空值 + 具名 WARNING」，绝不把收尾路径拖成失败。engine 只 import stdlib，
不 import `agent/` / `goal/`（INV-2）。收尾接线属 85.3，本 entry 不碰 `run_persist.py`。

## Boundaries & Constraints

**Always**

- 模块只 import stdlib（`logging` / `subprocess` / `dataclasses` / `pathlib`）；不 import `agent/` / `goal/` / `cli/`。
- 非 git（`<root>/.git` 不存在）：**0 次 subprocess spawn**、返回空 `VcsState`、**不打 WARNING**（那不是故障）。
- 失败（`TimeoutExpired` / `FileNotFoundError`（宿主无 git）/ 其余 `OSError` / 任一 git 非零退出）⇒ 空 `VcsState`
  + **一条具名 WARNING** `vcs_state event=collect_failed reason=timeout|no_git|error`；不抛、不阻断收尾。
- `dirty_files` 三态不许塌：`None` = 未采集（非 git / 失败），`0` = 采集成功且干净。失败路径绝不写 `0`。
- `timeout_seconds <= 0` 抛 `ValueError`（fail-loud，不降级为「不超时」）。
- 三条 git 命令全是只读（`rev-parse` / `status --porcelain` / `log`），不写索引、不建锁、不落盘。

**Never**

- 不缓存 / 不建索引 / 不加锁（采集期世界被并发改写 ⇒ 接受不一致，快照语义）。
- 不把超时做成配置项（`_VCS_TIMEOUT_SECONDS = 120.0` 是模块常量）。
- 不在日志里打 git 的 stderr 全文（只打具名 reason；仓库路径与内容不进日志）。
- 不改 `agent/run_persist.py`（85.3）、不改 `engine/store.py`（85.1 已交付）、不写 `scripts/verify_world.py`（85.4）。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
| --- | --- | --- | --- |
| 真仓库 + 基线 | `base_head=<run 起点 HEAD>`，区间内有 2 条提交 | `commits` = 两条 `"<sha>\t<subject>"`（时间序），`dirty_files=0`，`base_head` 原样回填 | 无 |
| 真仓库 + 无基线 | 不传 `base_head` | `commits == []`（区间退化为 `HEAD..HEAD`），`base_head` = 采集时 HEAD | 无 |
| 工作树有改动 | 改一个已跟踪文件 + 一个未跟踪文件 | `dirty_files == 2` | 无 |
| 非 git 工作区 | `<root>/.git` 不存在 | 空 `VcsState`（`dirty_files is None`） | **0 次 spawn**、无 WARNING |
| 宿主无 git | spawn 抛 `FileNotFoundError` | 空 `VcsState` | WARNING `reason=no_git` |
| 超时 | spawn 抛 `TimeoutExpired` | 空 `VcsState` | WARNING `reason=timeout` |
| 仓库无提交 | `git init` 后未 commit ⇒ `rev-parse HEAD` 非零退出 | 空 `VcsState` | WARNING `reason=error` |
| 坏参数 | `timeout_seconds` 为 0 / 负数 | 抛 `ValueError` | fail-loud，不 spawn |

## Code Map

- `src/heagent/engine/vcs_state.py`（新，143 行）—— `VcsState`（frozen dataclass）+ `collect_vcs_state()` +
  `_run_git()`（三态返回 `(stdout, "")` / `(None, reason)`）+ `_failed()`（唯一失败出口：一条 WARNING + 新空实例）。
- `src/heagent/engine/store.py` —— `RunSnapshot` 三字段与注释（85.1 已交付；其注释前向引用本模块路径，`is_dir` 口径
  与本实现一致）。**只读**。
- `tests/test_run_commits.py`（302 行）—— 上半部分 R1 四例（85.1），下半部分 R2 九例（本 entry：真仓库三例 +
  0-spawn / 超时 / 无 git / 无提交 / 坏参数两档）。
- `tests/test_architecture_contracts.py::test_engine_layout_is_pinned` —— `engine/` 平铺模块清单（新增模块必须同步，
  见「Implementation Notes · 重切」）。**只改清单一行**。
- `docs/frame/layout.md` 的 `engine/` 目录树、`docs/frame/engine.md` 的模块表 —— 各加一行（同上，重切补入 `write_set`）。
- 复用点：`goal/worktree.py::_git` 的 `subprocess.run(capture_output/text/encoding/errors/timeout/check=False)` 形态与
  `# noqa: S603  # nosec B603` 注释口径。

## Tasks & Acceptance

| 任务 | 验收 |
| --- | --- |
| 新建 `engine/vcs_state.py`：`VcsState` + `collect_vcs_state(root, *, base_head=None, timeout_seconds=120.0)` | `python -c "import heagent.engine.vcs_state"` 成功；`VcsState()` 三字段默认 `[]` / `None` / `None` |
| 非 git 先判 `.git` 存在性（`exists()` 而不是 `is_dir()`，worktree / submodule 的 `.git` 是文件）⇒ 0 次 spawn | 用例 `test_collect_on_non_git_workspace_never_spawns`：记录型替身断言调用次数为 0、无 `collect_failed` 记录 |
| 失败姿态具名化：`timeout` / `no_git` / `error` 三档 | 三例分别断言 WARNING 消息以 `reason=…` 结尾；`dirty_files is None`（不是 0） |
| `timeout_seconds <= 0` 抛 `ValueError` | `test_collect_rejects_non_positive_timeout` 两档参数化 |
| 真仓库事实：区间提交（时间序、TAB 分隔）/ 无基线 / 脏文件计数 | 三例真 git（`tmp_path` 现造仓库），`shutil.which("git")` 缺失时 `skip` |
| 同步 `engine/` 模块清单与两处文档目录 / 模块表 | `pytest tests/test_architecture_contracts.py -q` 绿；`docs/frame/layout.md` 有 `vcs_state.py` 行；`engine.md` 有 `vcs_state.py` 行且「其余七个模块」仍七条 |

## Verification

基线（改前，`/usr/local/bin/python` 3.11.18，cwd `/workspace`）：`git status --porcelain` 空；
`pytest tests/test_run_commits.py -q` = `4 passed in 1.28s`（85.1 交付）。

改后（本 entry，宿主复跑同一条解释器）：

| 命令 | 结果 |
| --- | --- |
| `python -m pytest tests/test_run_commits.py -q` | `13 passed in 1.35s`（4 → 13，新增 9 例：真仓库 3 / 0-spawn 1 / 超时 1 / 无 git 1 / 无提交 1 / 坏参数 2） |
| `python -m pytest tests/test_architecture_contracts.py -q` | `43 passed in 8.41s`（清单加 `vcs_state` 后仍绿） |
| `python -m ruff check src tests scripts` | `All checks passed!` |
| `python -m ruff format --check src/heagent/engine/vcs_state.py tests/test_run_commits.py tests/test_architecture_contracts.py` | `3 files already formatted` |
| `python -m mypy src` | `Success: no issues found in 249 source files`（248 → 249，新增模块被检查到） |
| `grep -rn "from heagent.goal\|import goal" src/heagent/engine/vcs_state.py` | 0 命中（grep 退出码 1） |
| `python -c "import heagent.engine.vcs_state"` | 成功，`VcsState(commits=[], dirty_files=None, base_head=None)` |
| `python -m pytest tests/test_docs_links.py -q` | `5 passed`（两处文档改动后） |
| `python -m mkdocs build --strict` | 退出码 0，`Documentation built in 6.75 seconds`（表格里未转义的 `|` 已改写，见 Notes） |
| `git status --porcelain` | 只有本 entry 的 `write_set` ∪ plan（见「文件清单」），无越界改动 |

### 文件清单

| 路径 | 改动 |
| --- | --- |
| `src/heagent/engine/vcs_state.py` | 新增 143 行（新模块） |
| `tests/test_run_commits.py` | 113 → 302 行（docstring 扩成 R1 / R2 两半 + 9 例新用例 + 夹具） |
| `tests/test_architecture_contracts.py` | `test_engine_layout_is_pinned` 清单加 `vcs_state`（1 行） |
| `docs/frame/layout.md` | `engine/` 目录树加 1 行 |
| `docs/frame/engine.md` | 模块表加 `vcs_state.py` 行（1 行） |
| `docs/Goal-6/tickets/epic-85-run-facts-and-verify-world/tickets/tickets.toml` | 85.2 的 `write_set` 补 3 条（Step 06 重切） |
| `docs/Goal-6/tickets/epic-85-run-facts-and-verify-world/epic-85-run-facts-and-verify-world.md` | Notes 加一条 `Decision:`（重切依据） |
| `docs/Goal-6/step-06-refine-stories/report.md` | 追加「追加重切（第二次）」节 |
| 本 plan | 新建（覆盖 85.2 的 stub） |

## Implementation Notes

**两处与票面字面不一致（都在实现细节层，未改 `description` / `verify`）。**

1. **`--format=%H%t%s` → `--format=%H%x09%s`**：git pretty-format 里 `%t` 是 **abbreviated tree hash**，
   直接用会把 tree 短 sha 拼进输出（`"<sha><tree><subject>"`），与票面「每行 `"<sha>\t<subject>"`」自相矛盾；
   TAB 的格式符是 `%x09`。同时加 `--reverse` 兑现 `store.py` 注释的「按时间序」（`git log` 默认新 → 老）。
2. **`collect_vcs_state` 多一个可选关键字 `base_head`**：票面签名只有 `timeout_seconds`，但 `commits` 要的是
   `base_head..HEAD`——收尾时若拿不到 run 起点 HEAD，这个区间就只能是 `HEAD..HEAD`（恒空），85.3 的端到端用例
   （「`commits` 反映该 run 内的提交」）不可能成立。故加 `base_head: str | None = None`（不传即退化为
   `HEAD..HEAD`，`base_head` 回填采集时的 HEAD），票面要求的调用形态 `collect_vcs_state(root)` 原样可用。

**为什么用 `-c safe.directory=<root>` 而不是只 `-C`。** 采集常发生在 9p / 属主不一致的工作区（容器挂载、
Windows 宿主 + WSL），git 的 dubious-ownership 检查会把纯只读命令也判死（`exit 128`）。这条 `-c` 只放宽
「谁拥有这个目录」，不改变只读语义（`rev-parse` / `status` / `log` 都不写索引），失败口径也仍走 WARNING。

**`_run_git` 的 exception 顺序是故意的**：`TimeoutExpired` 是 `SubprocessError`（不是 `OSError`），
`FileNotFoundError` 是 `OSError` 子类 ⇒ 先 `TimeoutExpired`、再 `FileNotFoundError`、最后宽 `OSError`，
三档 reason 才各自可达；顺序反了会把「无 git」误报成 `error`。

**测试里 monkeypatch 的对象**：`monkeypatch.setattr(vcs_state_module.subprocess, "run", …)` —— `vcs_state.subprocess`
就是 stdlib 模块对象，替身替换的是**同一个属性**，所以「非 git 0 次 spawn」这条不是靠测试自证，而是
「任何一次 spawn 都会打到替身并 `AssertionError`」。

**重切（Step 06，第二次）。** 实现时 `test_engine_layout_is_pinned` 实测红：它把 `engine/*.py` 的 stem 清单钉成
字面量表（`vcs_state` ≠ `workflow_events`），而 R2 明令新模块落 `engine/vcs_state.py` ⇒ 清单必须同步；docstring
另要求同步 `docs/frame/layout.md` 目录树，`docs/frame/engine.md` 的「其余七个模块」行也会失真。三处都属实现
必然触达的判据 / 文档面，原 `write_set` 漏列 ⇒ 按 85.1 的先例走 Step 06 重切补进 `write_set`（`/loop auto`
自动放行，Decision 记 E85 Notes），`description` / `verify` / `covers` / `after` / 表序逐字不动。

**md 表格里的 `|`。** `docs/frame/engine.md` 的模块表是 GFM 表格，单元格里的 `timeout|no_git|error` 会被当成
列分隔符切坏（`mkdocs build --strict` 的渲染面才看得出来）⇒ 处方式写成 `` `reason` = `timeout` / `no_git` / `error` ``。

**本 entry 不做**：`agent/run_persist.py` 的收尾接线（85.3，届时传 `base_head` 把区间收窄到本 run）、
`scripts/verify_world.py`（85.4）。85.3 接线时注意：`collect_vcs_state` 自身不抛（只 `ValueError` 的坏参数），
所以 `finish_run` 侧**不需要**再包一层 `try/except`，但仍应保证「采集不改变收尾结果」。

## Review Triage Log

**entry 级收口审查（宿主自做，2026-12-10）。** 按本机实况，`task_delegate` 的子会话工具面只有委派三件套
（无 shell / 读文件 / pytest），实现与只读审查都外包不了 ⇒ 实现与审查均由宿主承担（已记入长期记忆条目）。

`R1` 规格对账：epic R2 与本 entry `description` / `verify` 的每一条都对上实物——`VcsState` 是
`@dataclass(frozen=True)`（vcs_state.py:57）；`collect_vcs_state` 的 `timeout_seconds` 是仅关键字参数、默认
`_VCS_TIMEOUT_SECONDS = 120.0`（:75-80）；非 git 判在**任何 spawn 之前**（:92-94，替身用例反证）；三条只读命令
齐全（`rev-parse HEAD` / `status --porcelain` / `log … base..head`）；失败三档 reason 各自可达（:114-135）；
`timeout_seconds <= 0` 抛 `ValueError`（:88-89）。`verify` 三条实测：`pytest tests/test_run_commits.py -q` = 13 passed；
`grep` 0 命中；非 git 用例的 spawn 计数为 0。两处与票面字面不一致的地方（`%x09` 代 `%t`、新增可选 `base_head`）
已在 `## Implementation Notes` 具名记录，属实现细节而非判据放宽。

`R2` 守卫有牙（宿主注入反证，脚本 `.heagent/tmp/Goal-6/85.2/injections.py`，四注四红、复原转绿）：

| 注入 | 预期红的判据 | 实测 |
| --- | --- | --- |
| `_failed()` 改成 `VcsState(dirty_files=0)`（三态塌陷） | 超时 / 无 git / 无提交 三例 | `3 failed, 10 passed` |
| 去掉 `.git` 存在性前置判断（先 spawn） | `test_collect_on_non_git_workspace_never_spawns` | `1 failed, 12 passed` |
| 去掉 `--reverse` | 区间提交的时间序断言 | `1 failed, 12 passed` |
| `%x09` → `%t`（tree hash 混进分隔位） | `<sha>\t<subject>` 拆分断言 | `1 failed, 12 passed` |
| 复原 | — | `13 passed` |

**遗留（Info，不落改）**：`timeout_seconds` 是**每条命令**的超时 ⇒ 最坏情况收尾路径上三条命令各 120s（≈360s）。
按 R2「失败只 WARNING、不阻断」的口径这仍是「宁可慢也不误报」，且 `_VCS_TIMEOUT_SECONDS` 的注释已写明「单条」
语义；85.3 接线时若实测收尾变慢，杠杆是常量而不是配置项。
