---
ticket: 4
ref: 81.4
code: E81-S04
epic: epic-81-auto-resume-hardening
risk: medium
hitl: false
covers: ["R5"]
baseline_revision: f9e1c2a08df013a032d96995369a356dfbc1c422
status: built
---

# E81-S04 · 可续清单只读重算入口 `heagent runs auto-resume`（A83②）

## Tasks & Acceptance

映射到 epic 的 **R5**（← A83）：「`report` 档清单可随时**只读重算**（不依赖『本进程首个新 run
启动』这一窗口），入口不改写任何快照」。

- [x] **T1** `src/heagent/agent/auto_resume.py` 新增重算专用纯函数
      `judge_closed_auto_resume(snapshot, messages, *, resumed_from_iteration_key=RESUMED_FROM_ITERATION_KEY)
      -> AutoResumeVerdict`：**不改** `judge_auto_resume`。可续判据 = `status is FAILED`
      且 `metadata` 无 `AUTO_RESUME_METADATA_KEY` 且无 `RESUMED_FROM_ITERATION_KEY` 且
      `metadata["cancelled"]` 不为真 且 `metadata["superseded_by"]` 为空 且 无在途工具证据
      （复用既有 `_in_flight_tool_id` / `_superseded_by` / `is_auto_resume`）；`resumed_from_iteration`
      沿用 `context.iteration`，与 `judge_auto_resume` 同口径。
- [x] **T2** 同批新增两个 `REASON_*` 常量并进 `__all__`：
      `REASON_ALREADY_RESUMED = "already_resumed"`（盘上留自动续跑痕迹）与
      `REASON_NOT_CLOSED = "not_closed"`（快照仍 RUNNING，sweep 未收尾）。
      **偏离说明**：任务书写「新增 `already_resumed` 一项」，实际需要两项——只读重算会扫到
      `status=RUNNING` 的快照，若把它记成 `already_completed` 则是假话（会让人以为该 run 跑完了）。
      两项都同批补进 `docs/frame/agent.md` 的拒绝面枚举（跨产物守卫要求逐项相等）。
      既有 6 条 `REASON_*` 取值与 `judge_auto_resume` 行为**逐字未动**。
- [x] **T3** `src/heagent/cli/runs_cmd.py`（新建）`@click.group("runs")` + 子命令 `auto-resume`：
      `--runs-dir`（缺省 `.heagent/runs`）/ `--limit N`（`click.IntRange(min=1)`，缺省 50，按 mtime
      新→旧取再按文件名排序保证输出稳定）/ `--json`。只 `path.read_text` + `json.loads` +
      `RunSnapshot.model_validate` + `judge_closed_auto_resume`：**零写盘、零执行、零事件**，
      不构造 `AgentLoop` / `EngineContainer` / `AutoResumeScanner`，不调 `resume()` / `submit()` /
      `asyncio.run`。诊断信息一律 `click.echo(..., err=True)`，**不走日志系统**（不污染 `logs/`）。
- [x] **T4** 退出码：`0` 正常（含 0 候选）；`2` runs 目录不存在 / 列不动（单份快照损坏只跳该份，
      不算目录不可用）。
- [x] **T5** `src/heagent/cli/console.py` 尾部延迟导入并 `main.add_command(runs_cmd)`
      （紧接 `tls_cmd` 之后，与 `init_cmd` / `doctor_cmd` / `audit_cmd` 同风格）。
- [x] **T6** 同步布局契约与子模块表：`tests/test_architecture_contracts.py::test_cli_package_layout_is_pinned`
      白名单加 `"runs_cmd"`（字母序，落在 `run_history` 与 `settings_audit` 之间）；
      `docs/frame/cli.md` 与 `docs/frame/layout.md` 各补一行（只补表行）。
- [x] **T7** `tests/cli/test_runs_cmd.py`（新建，8 例）：清单口径 / 只读自证 / `--json` 结构 /
      目录缺失退出 2 / 判据函数四分支（`in_flight_tool:<id>`、`already_completed`、`not_closed`、`ok`）。

## Code Map

| 文件 | 改动 | 行数 |
| --- | --- | --- |
| `src/heagent/agent/auto_resume.py` | 新增 `REASON_NOT_CLOSED` / `REASON_ALREADY_RESUMED`（+3）、`judge_closed_auto_resume`（+54）、`__all__` 三项 | +60 / -0 |
| `src/heagent/cli/runs_cmd.py` | **新建**：`runs` group + `auto-resume` 子命令 + 读档 / 判据 / 渲染 | +181 新文件 |
| `src/heagent/cli/console.py` | 尾部注册 `runs_cmd` | +5 / -0 |
| `tests/test_architecture_contracts.py` | 白名单加 `"runs_cmd"` | +1 / -0 |
| `tests/cli/test_runs_cmd.py` | **新建**：8 例判据 | +199 新文件 |
| `docs/frame/agent.md` | 拒绝面枚举补 `not_closed` / `already_resumed` 两项（跨产物守卫要求） | +3 / -1 |
| `docs/frame/cli.md` / `docs/frame/layout.md` | 子模块表各补一行 `runs_cmd.py` | 各 +1 |

分层：`runs_cmd` 属入口层，`heagent.engine.store` 与 `heagent.agent.auto_resume` 都在**函数内**
延迟导入（只读命令不该让每次 `heagent` 启动都拉进运行栈）；依赖方向 `engine → agent → cli` 未变，
`network/` 与 `pub/` 未被触碰。

## Verification

### 1. 主判据（门禁命令，全绿）

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/cli/test_runs_cmd.py \
    tests/test_architecture_contracts.py tests/test_auto_resume_contract.py tests/test_docs_links.py -q
.......................................................................   [100%]
71 passed in 14.11s
```

单文件：

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/cli/test_runs_cmd.py -q
........                                                                 [100%]
8 passed in 1.17s
```

`tests/test_auto_resume_contract.py` 的 `test_documented_reject_reasons_match_the_code` 在这 71 例里
⇒ 新增两个 `REASON_*` 与 `docs/frame/agent.md` 的枚举逐项相等（漏一处即红）。

### 2. 手工只读自证（真 CLI 入口，连跑两次）

```
$ .heagent/tmp/py311-venv-linux/bin/python -c "from heagent.cli.console import main; main()" \
    runs auto-resume --runs-dir .heagent/tmp/e81s04-runs-a --json      # 跑两次，输出落文件后 diff
exit: 0 0 | identical: True | stderr empty: True
BEFORE: {'r-auto.json': ('85c89b45a13bdcaf', 1795945666673087800),
         'r-cancelled.json': ('12b5834de33db7d7', 1795945666670158700),
         'r-ok.json': ('e99dcab6c397aed8', 1795945666668204700)}
AFTER : {'r-auto.json': ('85c89b45a13bdcaf', 1795945666673087800),
         'r-cancelled.json': ('12b5834de33db7d7', 1795945666670158700),
         'r-ok.json': ('e99dcab6c397aed8', 1795945666668204700)}
mtime+sha unchanged: True
DIFF-EMPTY            # diff 两次输出：无差异
```

人读输出（同一目录）：

```
r-auto  @9  failed  already_resumed
r-cancelled  @2  failed  cancelled
r-ok  @4  failed  resumable
auto-resume report: resumable=1 skipped=2
```

`--json` 输出（同一目录，`json.loads` 可解析）：

```json
{
  "candidates": [
    {"run_id": "r-ok", "resumed_from_iteration": 4, "in_flight_tool": false, "reason": "ok", "status": "failed"}
  ],
  "skipped": [
    {"run_id": "r-auto", "resumed_from_iteration": 9, "in_flight_tool": false, "reason": "already_resumed", "status": "failed"},
    {"run_id": "r-cancelled", "resumed_from_iteration": 2, "in_flight_tool": false, "reason": "cancelled", "status": "failed"}
  ],
  "closing_summary": "auto-resume report: resumable=1 skipped=2"
}
```

目录缺失面：

```
$ ... runs auto-resume --runs-dir .heagent/tmp/e81s04-runs-a/nope
exit=2
stderr: [runs] runs directory not found: .heagent/tmp/e81s04-runs-a/nope
```

### 3. 注入反证（把入口改成写盘动作 ⇒ 只读自证用例必须红）

注入点：`_evaluate` 里对**可续**行追加一次 `path.write_text(... + " ")`（模拟「重算顺手回写快照 /
改标记」这类写盘动作，正是本命令被禁止的形态）。

```
injected: resumable snapshot is rewritten (a write-disk action)
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/cli/test_runs_cmd.py -q
FAILED tests/cli/test_runs_cmd.py::test_second_run_is_byte_identical_and_writes_nothing
1 failed, 7 passed in 2.41s
```

复原后同命令回到 `8 passed`。⇒ 恰**只有**只读那一例转红（其余 7 例的口径与写盘无关），说明这条
断言真的钉在「盘面不变」上，不是恒真守卫。复原后 `git status --porcelain` 只列预期改动（见下）。

### 4. 静态门禁

```
$ .heagent/tmp/py311-venv-linux/bin/python -m ruff check src/heagent/cli/runs_cmd.py \
    src/heagent/agent/auto_resume.py src/heagent/cli/console.py tests/cli/test_runs_cmd.py \
    tests/test_architecture_contracts.py
All checks passed!
$ .heagent/tmp/py311-venv-linux/bin/python -m ruff format --check <同上五个文件>
5 files already formatted
$ .heagent/tmp/py311-venv-linux/bin/python -m mypy src/heagent/cli/runs_cmd.py src/heagent/agent/auto_resume.py
Success: no issues found in 2 source files
```

### 5. 写集自证

```
$ git -c safe.directory=/workspace status --porcelain
 M docs/frame/agent.md
 M docs/frame/cli.md
 M docs/frame/layout.md
 M src/heagent/agent/auto_resume.py
 M src/heagent/cli/console.py
 M tests/test_architecture_contracts.py
?? src/heagent/cli/runs_cmd.py
?? tests/cli/test_runs_cmd.py
```

无 `docs/framework.md`、无 `tests/test_architecture_contracts.py` 之外的门禁文件、无 `.env` 改动。

## Implementation Notes

### 重算判据为什么不能复用 `judge_auto_resume`

- **资格来源相反**。`judge_auto_resume` 的调用方是 `AutoResumeScanner.scan_once(candidate_ids)`，而
  `candidate_ids` 恒等于 engine sweep 的返回清单（AD-80-1）⇒ 它**靠清单**表达「这 run 陈旧」这层
  资格，函数体只补三类否决（`cancelled` / `superseded_by` / 在途工具）与 `COMPLETED` 幂等。
  重算入口手里**没有清单**：它只有盘上的 `*.json`。若强行复用，`sweep 清单缺席` 会被读成
  「三信号不满足」——而三信号（`status==RUNNING` / 闲置超阈 / 心跳不新鲜）在 sweep 收尾当场
  必假（那正是 AD-80-1 的结论），事后更不可能成立。
- **判据方向也相反**。扫描路径要求「在清单里**且**没被否决」；重算路径要求「自己证明自己是
  一次**已收尾**的失败，**并且**盘上没有自动续跑痕迹」。后者需要 `status is FAILED` 这条反向
  门槛（`judge_auto_resume` 刻意没有），以及 `already_resumed` 这项新否决（扫描路径由进程内
  已续集合承载，跨进程重算只能看盘面）。
- **改 `judge_auto_resume` 会污染热路径**。给它加「status 必须 FAILED」会让扫描路径的语义变成
  「清单 + 状态双条件」，`scan_once` 的既有 6 例判据与 `report` 档清单口径都要重推；而这两条口径
  本就服务不同入口。故新增纯函数、复用同一批底层助手（`_in_flight_tool_id` / `_superseded_by` /
  `is_auto_resume`）与同一套 `REASON_*` 取值，保证两处 reason 词表不分叉。

### `already_resumed` 的键存在性判据（不是真值）

`metadata.get(resumed_from_iteration_key) is not None`：第 0 轮边界是合法的重放起点
（`ResumeCandidate.resumed_from_iteration` 允许 0），用真值判据会把「从第 0 轮重放过的 run」漏成可续
⇒ 重复投递。同一行也顺带覆盖 A82 的已知残留（被取消的自动续跑 run 盘上留着
`metadata["auto_resume"]`）：痕迹残留只会让重算**少报**，不会让它重复投递（fail-closed 方向正确）。

### 为什么多出 `REASON_NOT_CLOSED`

只读重算会扫到 `status=RUNNING` 的快照（正在跑的 run 就在同一目录）。把它记成 `already_completed`
是假话（会让人以为该 run 已正常跑完），记成 `cancelled` 更错；而 `judge_auto_resume` 的
`REASON_*` 里没有「还没收尾」这一档。故新增 `not_closed` 并同批补文档枚举。若宿主认为
「RUNNING 应当直接不出现在输出里」，改法是把 `_Row` 的构造处按状态过滤，判据函数无需变动
（当前选择「列出来并说明为什么不算可续」，因为「run 卡在 running」本身就是要看的信号）。

### 只读承诺的可执行化

三条一起才叫只读：① 两次输出逐字相同（排除随机序 / 时间戳）；② 全部 `*.json` 的 `sha256` 与
`mtime_ns` 不变（排除回写与 `touch`）；③ 目录文件集不变（排除新建标记文件 / 锁文件）。测试
`_fingerprint` 一次抓三样，注入反证证明它非恒真。

### 单份坏档的降级

`_load` 捕 `OSError` / `ValueError`（`json.JSONDecodeError` 与 pydantic `ValidationError` 都继承
`ValueError`），打一行 stderr 跳过该份，退出码仍 0：一份损坏的快照不该让整份诊断清单消失。
目录层面的不可用（不存在 / 列不动）才是退出码 2 —— 那是「参数错」，与「某条记录坏了」不同类。

### 未做（刻意）

- 没有 `--all` / 分页 / 时间过滤：`--limit` 已按 mtime 新→旧给视野，多余的过滤面会变成第二个
  判据口径。也没有 `--fix` / `--resume`：本 entry 只做只读重算，「重算之后怎么续」仍是
  `AutoResumeScanner` 的活（且需要 sweep 清单，AD-80-1 未变）。
- `console.py` 的日志初始化对所有命令都生效（既有行为），本命令自身不打任何日志行 —— 所以
  `logs/` 里不会出现 `run_auto_resume` 之外的新 WARNING。

## 收口审查（entry 级，只读子会话 + 宿主串行核验）

- 审查结论：**有条件通过**。R1 五条核心承诺实测成立（只读成立 / 判据六项一致 / 枚举逐项相等 / 输出序只依赖文件名 /
  `judge_auto_resume` 与既有 6 条 `REASON_*` 逐字未变）。两处 M 级问题当轮落改。
- 审查实测的关键数字（真 `.heagent/runs`，6034 份快照）：默认 `--limit 50` ⇒ `resumable=4 skipped=46`，`--limit 100000`
  ⇒ `resumable=916 skipped=5118` ⇒ **默认截断把 916 条可续报成 4 条，且零提示**（差 229×）。这条直接改了下述落改 1。
- 当轮落改 6 条：
  1. **M（静默截断）**：`_snapshot_paths()` 返回值改为 `(selected, total)`，汇总行带 `scanned=<n>/<total>`，`total > len(selected)`
     时另打一行 stderr `[runs] scanned … raise --limit to widen`。
  2. **M（stat 竞态）**：`glob` 与 `stat` 之间被 `RunStore.prune` unlink 的快照，`OSError` 只跳过该份 —— 保住模块 docstring 的
     「只有 0 / 2 退出码」契约（原形态会 traceback + 退出 1）。
  3. `test_second_run_is_byte_identical_and_writes_nothing` 加固：`monkeypatch.chdir(tmp_path)` + 取证面由 `runs/` 扩到
     **`tmp_path` 整树** + `caplog` 断言零 WARNING（把「只读命令不走日志系统」变成可执行判据）。
  4. 新增 `test_limit_truncation_is_visible_in_summary_and_stderr`（3 份 + `--limit 2` ⇒ 只扫最新两份、`scanned=2/3` 与提示齐）。
  5. 新增 `test_snapshot_vanishing_between_glob_and_stat_is_skipped`（`Path.stat` 注入 `FileNotFoundError` ⇒ exit 0、`scanned=1/1`）。
  6. 新增 `test_unreadable_snapshot_is_skipped_with_a_stderr_hint`（坏 JSON ⇒ exit 0 + stderr 跳过提示；原只在 plan 里写）。
  另：`_row_lines()` 同时过滤 `[runs] ` 诊断行（`CliRunner` 默认把 stderr 混进 output）。
- 注入反证（宿主亲自跑，`.heagent/tmp/inject_e81_s04.py`）：去掉 `stat` 保护 ⇒ **1 failed**；去掉 `--limit` 提示 ⇒ **1 failed**；
  基线 **11 passed**；两次复原 `sha256` 逐字节一致。
- 落改后门禁：`pytest tests/cli/test_runs_cmd.py tests/test_architecture_contracts.py tests/test_auto_resume_contract.py
  tests/test_docs_links.py tests/test_auto_resume_cancel.py tests/test_auto_resume_visibility.py -q` = **95 passed**；
  `ruff check` / `format --check` 5 文件干净；`mypy src/heagent/cli/runs_cmd.py src/heagent/agent/auto_resume.py` 无 issue。
- 升 epic 层（已落）：81.4 的 `write_set` 补 `docs/frame/agent.md`（跨产物守卫强制）；epic Notes 补 Decision 记「拒绝面词表
  6 → 8（`already_resumed` / `not_closed` 只由 `judge_closed_auto_resume` 产出，`judge_auto_resume` 逐字未动）」。
