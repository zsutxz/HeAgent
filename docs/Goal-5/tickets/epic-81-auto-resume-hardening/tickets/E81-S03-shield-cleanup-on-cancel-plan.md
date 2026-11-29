---
ticket: 3
ref: 81.3
code: E81-S03
epic: epic-81-auto-resume-hardening
risk: medium
hitl: false
covers: ["R4"]
baseline_revision: 58c94c37932a057eed02f98fab22eaee1e067b6f
status: built
---

# E81-S03 · 取消路径用 `asyncio.shield` 摘标记 + 取消批次补发汇总（A82①）

## Tasks & Acceptance

映射到 epic 的 **R4**（← A82①）：「取消 / 关停打断自动续跑时，已落盘的 `metadata["auto_resume"]`
必须被摘掉，否则事后人工 `resume()` 同一 run 会被误标 `trigger="auto"` 并吃
`auto-resume attempted:` 前缀」。

- [x] **T1** 新增 `AutoResumeScanner._clear_auto_resume_mark(run_id) -> bool`：`load` → 快照
      `None` 或 `is_auto_resume()` 为假 ⇒ 返回 `False`（**不无谓写盘**）→ 只 `pop`
      `AUTO_RESUME_METADATA_KEY` 后 `save`。**不动** `error`、**不动** `status`、**不动**
      `resumed_from_iteration`。任何 `Exception` 只记一条
      `run_auto_resume reason=cleanup_cancelled run_id=… error=…` 并返回 `False`，**不外抛**。
- [x] **T2** `_resume_all` 的 `except asyncio.CancelledError` 分支改为
      `await asyncio.shield(self._clear_auto_resume_mark(run_id))` 后再 `raise`。**不**调
      `_record_failed_before_start`（那条路径加 error 前缀 = 「进 `run()` 前失败」，取消不是失败）。
- [x] **T3** 同分支在 `raise` 之前用**同步** `logger.warning` 补一条取消汇总，格式与收尾汇总同形
      并带 `cancelled=true`：
      `run_auto_resume mode=%s candidates=%d executed=[%s] skipped=[%s] cancelled=true`。
      `candidates` = `len(report.candidate_ids)`、`executed` 走既有 `_executed_entries(report)`、
      `skipped` 走既有 `<run_id>:<reason>` 渲染。
- [x] **T4** 当前那一条被取消的候选以 `cancelled_by_shutdown` 记进 `report.skipped`（它既不在
      `executed`，也没有既有 skip 原因）⇒ 内存与日志同口径；同批落模块级常量
      `REASON_CANCELLED_BY_SHUTDOWN = "cancelled_by_shutdown"` 并加入 `__all__`。
- [x] **T5** 取消时**不写终态**（`mark_terminal` 禁止二次写，保持 sweep 写的 FAILED）、占位不回收
      （INV-7 不重试）。
- [x] **T6** 新增 `tests/test_auto_resume_cancel.py` 三例（判据 1/2/3，见下节）。

**不做**（票面硬约束）：不改 `judge_auto_resume` / `_claim` / `_mark_auto_resume` 的落盘内容 /
`_record_failed_before_start` 与 `resume_failed` 分支 / `report` 档 `scan_once` 那条清单行；
不新增 `RunEventKind` / `RunStatus` 值 / `SCHEMA_VERSION`；不改
`tests/test_architecture_contracts.py`、`docs/framework.md`（完整文档同步归 E81-S09）。
**唯一越界（宿主裁定 2026-11-29）**：`docs/frame/agent.md` 的拒绝面枚举补一项 `cancelled_by_shutdown` ——
该枚举与 `REASON_*` 常量有跨产物守卫（`test_documented_reject_reasons_match_the_code` 要求逐项相等），
新常量若不同批进枚举，守卫会在 S03 提交点转红；用别的前缀躲开守卫等于给这条判据开口子。
故本 entry 只改这一行枚举，S09 负责剩余文档同步且**不再动枚举**。

**常量命名（宿主裁定，已落地）**：初版为躲开跨产物守卫用了非 `REASON_*` 前缀
（`CANCELLED_BY_SHUTDOWN_REASON`），裁定改为 `REASON_CANCELLED_BY_SHUTDOWN` 并**同批**在
`docs/frame/agent.md:131` 的枚举补一项 —— 守卫的本意是「所有 reason 取值必须进文档」，
用别的前缀躲开它等于在该判据上开口子；文档枚举只补这一类的一行，其余同步仍归 S09。

## Code Map

| 落点 | 作用 |
| --- | --- |
| `src/heagent/agent/auto_resume.py::REASON_CANCELLED_BY_SHUTDOWN` | 新增模块级常量（+6 行注释说明为何与文档枚举同批落地） |
| `docs/frame/agent.md:129-131`（拒绝面枚举） | 补一项 `cancelled_by_shutdown`（唯一越界，宿主裁定；跨产物守卫要求逐项相等） |
| `src/heagent/agent/auto_resume.py::AutoResumeScanner._clear_auto_resume_mark` | 新增（私有，+26 行）：取消路径专用摘标记原语，零前缀、零状态改动、异常外抛禁止 |
| `src/heagent/agent/auto_resume.py::AutoResumeScanner._resume_all` | 取消分支 `+19/−1`：追加 `skipped` 条目 → 落 `last_report` → 同步汇总 WARNING → `shield` 摘标记 → `raise`；docstring 增 6 行说明取消侧出口 |
| `src/heagent/agent/auto_resume.py::__all__` | `+1`：登记新常量 |
| `tests/test_auto_resume_cancel.py` | 新增 283 行 / 3 例（`_stale_ctx` / `_seed` / `_swept_engine` / `_GatedLoop` / `_summaries` helper 与 `test_auto_resume_visibility.py` 同风格） |

改动规模（`git diff --numstat`）：`src/heagent/agent/auto_resume.py` **+62 / −1**；
`tests/test_auto_resume_cancel.py` **+283 / −0**（新建，未跟踪）。

新增/修改用例：

- `test_cancel_clears_the_mark_and_keeps_the_sweep_terminal`（判据 1）
- `test_second_cancel_during_cleanup_still_clears_the_mark`（判据 2）
- `test_cancel_without_mark_performs_no_write`（判据 3）

新日志行样例（形态，非实测某个 run_id）：

```
run_auto_resume mode=resume candidates=1 executed=[] skipped=[<run_id>:cancelled_by_shutdown] cancelled=true
```

## Verification

### 1. 主判据（五个文件全绿）

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_cancel.py \
    tests/test_auto_resume_visibility.py tests/test_auto_resume_scan.py \
    tests/test_auto_resume_judge.py tests/test_auto_resume_contract.py -q
........................................................................ [ 97%]
..                                                                       [100%]
74 passed in 4.07s
```

单文件（三例逐条）：

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_cancel.py -v
tests/test_auto_resume_cancel.py::test_cancel_clears_the_mark_and_keeps_the_sweep_terminal PASSED [ 33%]
tests/test_auto_resume_cancel.py::test_second_cancel_during_cleanup_still_clears_the_mark PASSED [ 66%]
tests/test_auto_resume_cancel.py::test_cancel_without_mark_performs_no_write PASSED [100%]
============================== 3 passed in 1.86s ===============================
```

`test_auto_resume_contract.py` 在列内且全绿 ⇒ 新增常量**没有**撞上拒绝面枚举的跨产物判据
（这正是上面那条命名偏离的原因，红/绿对照见「Implementation Notes · 命名」）。

### 2. 注入反证 ①：去掉 `asyncio.shield`（改成直接 await）⇒ 判据 2 转红

做法：脚本把 `await asyncio.shield(self._clear_auto_resume_mark(run_id))` 替换成
`await self._clear_auto_resume_mark(run_id)`（备份原文件到 `.heagent/tmp/ar_backup.py`）。

```
$ python3 -c "…replace…"      # injected: shield removed
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_cancel.py -q
FAILED tests/test_auto_resume_cancel.py::test_second_cancel_during_cleanup_still_clears_the_mark
1 failed, 2 passed in 3.35s
```

失败点 = `assert ar.AUTO_RESUME_METADATA_KEY not in snapshot.context.metadata`：没有 shield 时第二次
取消落在清理的 `await` 上，`pop` 之后的 `save` 跑不完 ⇒ 盘上留 `auto_resume=True`。

**如实记录一个反直觉结果**：判据 1（单次取消）在去掉 shield 后**仍然绿**。原因是一次 `cancel()`
投递后 `_must_cancel` 已消费，在 `except` 分支里再 await 通常能跑完 —— 所以「shield 是否必要」只有
**二次取消**（判据 2）能证明。判据 1 钉的是「摘了没有 / 前缀与终态 / 汇总行」，判据 2 钉的才是
shield 本身。

复原：把备份内容写回（`restored`），同命令回到 `74 passed`。

### 3. 注入反证 ②：删掉取消汇总那条 `logger.warning` ⇒ 判据 1 与 3 转红

```
$ python3 -c "…删掉 cancelled=true 那段 logger.warning…"   # injected: cancel summary removed
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_cancel.py -q
FAILED tests/test_auto_resume_cancel.py::test_cancel_clears_the_mark_and_keeps_the_sweep_terminal
FAILED tests/test_auto_resume_cancel.py::test_cancel_without_mark_performs_no_write
2 failed, 1 passed in 2.42s
```

⇒ 两条用例的汇总断言都真钉在这条日志上，不是恒真守卫（判据 3 也断言它，因为「零写盘」下的汇总行
必须与清理解耦：取消批次不能因为无标记可摘就从日志里消失）。

### 4. 静态门禁

```
$ .heagent/tmp/py311-venv-linux/bin/python -m ruff check src/heagent/agent/auto_resume.py tests/test_auto_resume_cancel.py
All checks passed!
$ .heagent/tmp/py311-venv-linux/bin/python -m ruff format --check src/heagent/agent/auto_resume.py tests/test_auto_resume_cancel.py
2 files already formatted
$ .heagent/tmp/py311-venv-linux/bin/python -m mypy src/heagent/agent/auto_resume.py
Success: no issues found in 1 source file
```

### 5. 写集自证

```
$ git -c safe.directory=/workspace status --porcelain
 M docs/frame/agent.md
 M src/heagent/agent/auto_resume.py
?? docs/Goal-5/tickets/epic-81-auto-resume-hardening/tickets/E81-S03-shield-cleanup-on-cancel-plan.md
?? tests/test_auto_resume_cancel.py
$ git -c safe.directory=/workspace diff --numstat
1	1	docs/frame/agent.md
66	1	src/heagent/agent/auto_resume.py
```

三个文件（`auto_resume.py` 改、`tests/test_auto_resume_cancel.py` 新建、`docs/frame/agent.md` 改 1 行枚举）；
`docs/frame/agent.md` 是宿主裁定的越界（见上「唯一越界」），`tests/test_architecture_contracts.py` 与
`docs/framework.md` 零改动。`git diff` 逐段核对：取消分支、新原语、常量、`__all__`、两处 docstring
是仅有的源码改动，`_mark_auto_resume` / `_record_failed_before_start` / `resume_failed` 分支 /
`scan_once` 逐字未动。

## Implementation Notes

- **按 epic Notes 的 Decision 裁定：取消批次补发汇总 + 摘标记**。理由（一段）：这两件事是同一个
  缺口的两个面 —— `_mark_auto_resume` 在 `await resume()` **之前**落盘，而取消在 `await resume()`
  处发生，于是「标记已落盘」与「resume 没返回」之间的窗口里，既没有收尾汇总行（`CancelledError`
  直穿 `_resume_all`，`self.last_report` 与那条 `mode=%s candidates=%d …` 永不执行 ⇒ A83① 的清单
  出口在已取消批次上失效），也没有任何人清过标记（事后人工 `resume()` 被误标 `trigger="auto"`、
  吃 `auto-resume attempted:` 前缀 ⇒ A82①）。只补汇总不摘标记 = 日志说清楚了但盘是脏的；只摘
  标记不补汇总 = 盘干净了但「这批取消时停在哪一条」永久查不到。故一条 entry 同时收口，且两条断言
  各有独立反证（上面的注入 ②/①）。
- **为什么必须 `shield`**：取消中的任务再 `await` 会被立刻二次取消（关停路径上尤其常见：容器
  `aclose()` 与 `task.cancel()` 往往连发），清理协程在第一个 `await load(...)` / `await save(...)`
  处就被打断 ⇒ 标记根本没摘。`shield` 让清理跑在自己的 task 里，外层被取消也不连带。
  可观测后果只有判据 2 能证明（见反证 ① 的如实记录）。
- **为什么不复用 `_record_failed_before_start`**：它做两件事，取消路径只需要其中一件。它加的
  `auto-resume attempted:` 前缀语义是「系统尝试过自动续跑且失败」，而取消是关停打断、快照终态
  仍是 sweep 写下的 FAILED —— 加前缀会把「进程退出」写成「续跑失败」，误导事后 triage；它还
  会对 `error` 无条件改写。故新写一个只 `pop` 标记的原语，两者的 docstring 互相点名差异。
- **为什么不新写终态**：`RunContext.mark_terminal` 的现行契约是「只允许一次」（二次写会让 sweep
  已经发出的 `run_failed` 与快照不一致，且 `prune`/`resume` 两侧都按「sweep 写的 FAILED」判定）。
  取消路径刻意只摘标记，`status` 与 `error` 逐字保持 sweep 的样子。
- **汇总行为什么放在 `shield` 之前**：`logger.warning` 是同步调用、不需要 shield；放在前面才能保证
  「二次取消让 shield 那次 await 抛 `CancelledError`」时至少留一行日志（判据 2 的路径上日志不再是
  唯一判据，但真机丢日志比多次 await 更糟）。两处顺序（先 `last_report` 再日志）与收尾那条同口径。
- **命名（已按宿主裁定修正）**：初版为避免 `test_documented_reject_reasons_match_the_code` 变红，用了
  非 `REASON_*` 前缀；宿主裁定该做法等于给「所有 reason 必须进文档」这条判据开口子 ⇒ 改为
  `REASON_CANCELLED_BY_SHUTDOWN` 并在同一批补 `docs/frame/agent.md:131` 的枚举（守卫实测绿，74 passed）。
  S09 的文档同步不得再动这一行枚举。
- **判据 3 的「零写盘」怎么造**：`_mark_auto_resume` 恒写标记，所以要造「取消时盘上无标记」只能
  把该方法的写盘面替成 no-op（`monkeypatch.setattr`，标记写入不属本 entry 的改点 ⇒ 替身不改被测
  语义），再用 `RunStore.save` 的 spy 断言取消全过程零 `save`。这条同时钉住「无标记不无谓写盘」
  这条早退分支（T1 的 `False` 返回面）。
- **取消窗口为什么自己造**：`submit()` 返回时 task 往往还没被调度，「投递后立刻 `cancel()`」会取消
  在 `_mark_auto_resume` **之前**（标记都没落盘 ⇒ 判据退化成恒真）。故用 `_GatedLoop` 把
  `AgentLoop.resume` 卡在 `asyncio.Event` 上，等 `entered` 事件（= 标记已落盘的确定性信号）再
  `cancel()`，并在取消前**额外断言标记确实在盘上**（前提取证）。
- **判据 1 的额外断言（用户可见面）**：取消后调真 `AgentLoop.resume(run_id)` ⇒ `run_started.details`
  不带 `trigger`、`error` 不以 `auto-resume attempted:` 开头。这是 A82① 真正伤到用户的那一面
  （marker 残留 ⇒ 之后每次人工续跑都被染成自动），比只断言 metadata 更接近验收意图。

## 收口审查（entry 级，只读子会话 + 宿主串行核验）

- 审查结论：**有条件通过**。R1 六项实质交付均落地（取消分支不加前缀/不写终态、shield 只包 await、清理异常不外抛、
  取消汇总同步 logger 且带 `cancelled=true`、常量改名 + 文档枚同批、既有路径逐字未变）；R1③ 与「汇总行位置」两处
  **无判据**，构成当轮落改。
- 宿主亲自复跑注入反证（`.heagent/tmp/inject_e81_s03.py` / `…_s03b.py`）：去 `shield` ⇒ **1 failed**；删取消汇总 ⇒
  **2 failed**；`except Exception` 改 `raise`（落改前无判据，现 ⇒ **1 failed**）；三次复原 `sha256` 逐字节一致。
- 当轮落改 5 条：
  1. 判据 2 补「`cancelled=true` 恰一条 + 含 `skipped=[<id>:cancelled_by_shutdown]`」⇒ 钉住汇总行必须在 `shield` **之前**。
  2. 新增判据 4 `test_cleanup_save_failure_keeps_the_cancel_semantics`：清理写盘抛 `RuntimeError` ⇒ 任务仍以
     `CancelledError` 终止、恰一条 `reason=cleanup_cancelled`、盘上标记仍在（补 A82① 的 fail-loud 留痕面）。
  3. 本 plan 三处同步（T4 常量名、Code Map 三文件、写集自证 numstat），并删去「S09 改回 REASON_*」的旧口径。
  4. `tickets.toml` 中 81.3 的 `write_set` 补 `docs/frame/agent.md`（越界一行已由宿主裁定，S09 不再重复补）。
  5. 清理注入实验残留（`.heagent/tmp/ar_backup.py`）。
- 另落改两条 docstring 措辞：`_clear_auto_resume_mark` 明确「`Exception` 不外抛、`CancelledError` 仍传播」；
  取消汇总块限定覆盖面为「标记已落盘 → `resume()` 未返回」这一窗口（更早的 `_judge_into` / `_claim` 窗口不覆盖）。
- 落改后门禁：`pytest tests/test_auto_resume_cancel.py tests/test_auto_resume_visibility.py tests/test_auto_resume_scan.py
  tests/test_auto_resume_judge.py tests/test_auto_resume_contract.py -q` = **75 passed**；`ruff check` / `format --check`
  两文件干净；`mypy src/heagent/agent/auto_resume.py` 无 issue。
- 升 epic 层（已记 epic Notes）：`_judge_into` / `_claim` 窗口的取消留痕（要把汇总提到循环外层 ⇒ 形态变更，未做）；
  `docs/frame/agent.md` 拒绝面段的解析脆弱性（守卫 `.split("。", 1)[0]`）归 S09 编辑时注意。
