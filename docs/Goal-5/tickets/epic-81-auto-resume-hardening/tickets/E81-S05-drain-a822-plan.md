---
ticket: 5
ref: 81.5
code: E81-S05
epic: epic-81-auto-resume-hardening
risk: high
hitl: false
covers: ["R4"]
baseline_revision: ae2751adbd5e50452e1a289793d96c2f2504fa34
status: done
---

# E81-S05 · 退出前有界 drain 后台续跑任务（A82②）

## Tasks & Acceptance

映射到 epic 的 **R4**（← A82②）：「进程退出前对后台续跑任务显式 cancel + 有界 await，退出中途不留
RUNNING、下一进程不重复续跑同一 run」。A82 的另一半（取消时摘盘上 `auto_resume` 标记）已由 S03 交付，
本条只做**退出面**。

- [x] **T1** `run_lifecycle` 新增 `async def drain_auto_resume_tasks(timeout: float = 5.0) -> int`：
      物化清单（过滤 `task.done()` 与 `asyncio.current_task()`）→ 逐个 `cancel()` →
      `asyncio.wait(..., timeout=timeout)` → 返回未完成数；`>0` 记一条 WARNING。
- [x] **T2** 幂等：集合为空（含 `off` 档从未构造任务）时**立即返回 0**，不建协程、不 await、不打日志；
      重复调用恒返 0。
- [x] **T3** 收尾即摘引用：`asyncio.wait` 返回后对 `done` 那批 `difference_update`（`_on_auto_resume_done`
      的幂等补位，同为 `discard` 语义）—— 退出路径没有第二次机会去等 callback 的调度时机。
- [x] **T4** `cli/http.py` 新增私有 `_drain_auto_resume_tasks()` 包装：延迟导入 `run_lifecycle.drain_auto_resume_tasks`
      （入口层不把运行栈拉进导入图；同时是测试缝），`CancelledError` 原样传播、其它异常只记 WARNING 并返 0
      （关停路径 fail-safe：不许把「正常退出」变成「退出时报错」）。
- [x] **T5** 调用点两处：`_serve_web` 的 `finally`（listener close 之后）与 `EmbeddedHttpService.close()`
      （serve 任务回收之后、`return` 之前）。`close()` 的 `self._closed` 早退分支**不** drain，理由写进 docstring。
- [x] **T6** 新增 `tests/test_auto_resume_drain.py`（3 例，判据 ①②③）。
- [x] **T7** `tests/test_cli_http_lifecycle.py` 追加 3 例：`close()` 会 drain、`_serve_web` finally 会 drain、
      drain 自己抛错时 `close()` 不抛且留 WARNING（钉住 T4 的 fail-safe 与 T5 的两个调用点）。

**不做**（票面与 epic Boundaries 的硬约束）：不改 `judge_auto_resume` / 6 条 `judge_*` 拒绝理由 / `off` 档
零构造零日志；不新增 `RunEventKind` / `RunStatus` 值 / `SCHEMA_VERSION`；不改快照格式；不动
`tests/test_architecture_contracts.py` 与 `docs/framework.md`（本条不新增 `cli/*.py`）；A81 不碰。

**判据订正（宿主裁定 2026-11-29，已记 epic Notes）**：票面 `verify` 里的 `tests/cli/test_http_embed.py`
在仓里**不存在**（`ls tests/cli/` 只有 `test_port_finder.py` / `test_runs_cmd.py`），真实覆盖
`EmbeddedHttpService` 生命周期的是 `tests/test_cli_http_lifecycle.py`。⇒ 本轮判据按
`pytest tests/test_auto_resume_drain.py tests/test_cli_http_lifecycle.py -q` 执行，并把
`tests/test_cli_http_lifecycle.py` 追加进 `write_set`（只许追加调用点用例，既有用例语义未动）。
**票面已于 2026-11-29 Step 06 重切就地回写**（`tickets.toml` 的 `verify` 路径改成该文件，三条编号判据逐字未动，
Decision 记于 epic Notes）⇒ 现在票面与实跑判据一致，无悬空路径。

## Code Map

| 落点 | 作用 |
| --- | --- |
| `src/heagent/agent/run_lifecycle.py::drain_auto_resume_tasks` | 新增（+40）：退出面的 cancel + 有界 await，返回未完成数 |
| `src/heagent/cli/http.py::_drain_auto_resume_tasks` | 新增（+27）：延迟导入 + fail-safe 包装（唯一入口层缝） |
| `src/heagent/cli/http.py::_serve_web` | `finally` 末尾 +4：listener close 之后 drain |
| `src/heagent/cli/http.py::EmbeddedHttpService.close` | 末尾 +3：serve 任务回收之后 drain；docstring +9（含早退分支为何不 drain） |
| `tests/test_auto_resume_drain.py` | 新增 131 行 / 3 例 |
| `tests/test_cli_http_lifecycle.py` | +60 / 3 例（`_register_background_resume` helper + 两个调用点 + fail-safe） |

改动规模（`git diff --numstat`）：`src/heagent/agent/run_lifecycle.py` **+40 / −0**；
`src/heagent/cli/http.py` **+47 / −2**；`tests/test_cli_http_lifecycle.py` **+60 / −0**；
`tests/test_auto_resume_drain.py` **+131 / −0**（新建，未跟踪）。

新增用例：

- `test_drain_cancels_and_awaits_every_background_task`（判据 ①，含 GC 后无 `destroyed` / `never awaited` 双断言）
- `test_drain_is_bounded_when_a_task_ignores_cancellation`（判据 ②）
- `test_drain_without_tasks_creates_nothing_and_logs_nothing`（判据 ③）
- `test_embedded_service_close_drains_background_resume_tasks`（调用点 A）
- `test_serve_web_finally_drains_background_resume_tasks`（调用点 B）
- `test_a_failing_drain_does_not_break_the_shutdown_path`（fail-safe）

新日志行样例（形态）：

```
auto-resume drain unfinished=1 timeout=0.05s: background resume task(s) ignored cancellation
```

## Verification

### 1. 主判据（两个判据文件全绿）

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_drain.py tests/test_cli_http_lifecycle.py -q
.............................                                            [100%]
29 passed in 5.61s
```

### 2. 相邻回归面（自动续跑五文件 + 陈旧收尾 + agent loop + 架构契约）

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_scan.py \
    tests/test_auto_resume_visibility.py tests/test_auto_resume_cancel.py \
    tests/test_auto_resume_judge.py tests/test_auto_resume_contract.py \
    tests/test_run_store_stale_running.py tests/test_agent_loop.py \
    tests/test_architecture_contracts.py -q
188 passed in 15.83s
```

### 3. 注入反证（脚本 `.heagent/tmp/Goal-5/81.5/inject.py`，宿主亲自跑）

```
$ .heagent/tmp/py311-venv-linux/bin/python .heagent/tmp/Goal-5/81.5/inject.py
A: 去掉 task.cancel(): RED (ok)  restored_identical=True
    FAILED tests/test_auto_resume_drain.py::test_drain_cancels_and_awaits_every_background_task
    FAILED tests/test_cli_http_lifecycle.py::test_embedded_service_close_drains_background_resume_tasks
    FAILED tests/test_cli_http_lifecycle.py::test_serve_web_finally_drains_background_resume_tasks
B: close() 里去掉 drain 调用: RED (ok)  restored_identical=True
    FAILED tests/test_cli_http_lifecycle.py::test_embedded_service_close_drains_background_resume_tasks
    FAILED tests/test_cli_http_lifecycle.py::test_a_failing_drain_does_not_break_the_shutdown_path
C: _serve_web finally 去掉 drain 调用: RED (ok)  restored_identical=True
    FAILED tests/test_cli_http_lifecycle.py::test_serve_web_finally_drains_background_resume_tasks
VERDICT: all injections caught
```

三次复原均 `sha256` 逐字节一致。**如实记录一次反证自身的失败**：C 的首版注入锚点只删到注释行的
前半段（`await _drain_auto_resume_tasks()` 仍在），跑出 `GREEN (NO TEETH!)` —— 判据没牙的是**注入脚本**，
不是用例；把锚点改到「注释尾行 + 调用行」整块后转红。⇒ 注入反证报绿时先怀疑注入，再怀疑判据。

### 4. 静态门禁

```
$ .heagent/tmp/py311-venv-linux/bin/python -m ruff check src/heagent/agent/run_lifecycle.py \
    src/heagent/cli/http.py tests/test_auto_resume_drain.py tests/test_cli_http_lifecycle.py
All checks passed!
$ .heagent/tmp/py311-venv-linux/bin/python -m ruff format --check \
    src/heagent/agent/run_lifecycle.py src/heagent/cli/http.py \
    tests/test_auto_resume_drain.py tests/test_cli_http_lifecycle.py
4 files already formatted
$ .heagent/tmp/py311-venv-linux/bin/python -m mypy src/heagent/agent/run_lifecycle.py src/heagent/cli/http.py
Success: no issues found in 2 source files
```

### 5. 写集自证

```
$ git -c safe.directory=/workspace status --porcelain
 M src/heagent/agent/run_lifecycle.py
 M src/heagent/cli/http.py
 M tests/test_cli_http_lifecycle.py
?? tests/test_auto_resume_drain.py
```

四个文件全部落在 write_set 内（`tests/test_cli_http_lifecycle.py` 是本轮宿主裁定追加的那一项）；
`tests/test_architecture_contracts.py`、`docs/framework.md`、`docs/frame/*` 零改动。

## Implementation Notes

- **为什么 drain 放在 listener close 之后**：listener 关闭会取消在途 run 与订阅，续跑任务若正在
  `resume()` 里就会在此刻被取消 ⇒ 先让它走完 S03 的 shield 清理（摘盘上 `auto_resume` 标记），再统一
  cancel + await。顺序反过来会出现「标记清理还没落盘，进程就带着半截续跑退出」，那正是 A82 要消除的
  形状。两处调用点用同一条注释说明这个理由。
- **为什么先物化清单**：`_on_auto_resume_done` 在任务结束瞬间 `discard`，直接 `for task in 集合` 边
  遍历边 cancel 会撞 `RuntimeError: Set changed size during iteration`。同时过滤 `done()`（无需取消）与
  `current_task()`（取消自己只会让调用方立刻吃 `CancelledError`，而调用方正是负责收尾的人）。
- **为什么 `wait` 之后再 `difference_update(done)`**：`asyncio.wait` 返回时 done callback 可能还排在
  事件循环队列里，而调用方（退出路径）紧接着就要断言「集合已空」。这是 `_on_auto_resume_done` 的幂等
  补位（同一 `discard` 语义），不是第二条所有权路径 —— docstring 里明说，避免后人误以为有两套收尾。
- **为什么 `EmbeddedHttpService.close()` 的 `self._closed` 早退分支不 drain**：首次调用已把本服务生命
  周期内派生的续跑任务收干净，第二次应是纯 no-op（既有 `test_service_lifecycle_is_idempotent_and_reports_no_failure`
  正是这么断言的）；在早退分支补 drain 会让「第二次 close 顺带阻塞至多 5 秒」成为可能，而它换不来任何
  覆盖面 —— 服务关闭后不该再派生新的续跑任务。
- **为什么入口层要包一层 `_drain_auto_resume_tasks()`**（而不是直接调）：① 延迟导入——`cli/http.py` 属
  入口层，模块级导入 `run_lifecycle` 会把整个运行栈拉进入口层的导入图，而只有真关停时才需要它；② 测试缝
  ——模块级 `from … import` 会把名字绑死在导入时刻，monkeypatch 打桩就看不见；③ fail-safe 语义集中一处
  （`CancelledError` 传播 / 其它异常记 WARNING 返 0），两个调用点不必各写一遍。
- **超时预算不设在入口层**：唯一真源是 `drain_auto_resume_tasks` 的默认 5.0s。把它与 listener 的
  `shutdown_timeout`（排空在途 run）绑成同一个数会让两边互相顶：一个是「等 run 跑完」，一个是「取消后台
  续跑」。入口层不传参，就是让这个数只有一处可改。
- **判据 ① 为什么要连 GC 一起断言**：`task.cancel()` 只是「请求取消」，任务此刻仍是 PENDING —— 少一步
  `await` 就会在进程退出时被判成 `Task was destroyed but it is pending`，而用户看到的只是「那次续跑没跑
  完、下次又续了一遍」。只断言「cancel() 被调过」是恒真的，必须断言到「任务真的结束、集合真的空了」。
- **判据 ② 为什么要先等 `started`**：对**尚未启动**的协程 `throw(CancelledError)` 会直接结束任务（body
  一行都不执行），「忽略取消」就退化成「从未开始」、判据 2 恒真。故先用 `asyncio.Event` 确认假任务真的
  跑进了循环体，再调 `drain`。
- **测试任务按生产口径登记**（`_AUTO_RESUME_TASKS.add` + `_on_auto_resume_done`），不直接塞裸 set ——
  否则「结束瞬间集合被 callback 改写」这条真实约束就被绕过了。`tests/conftest.py` 已有的收尾 `clear()`
  与本文件的用例互不干扰（每例自建自清）。
- **子会话超迭代上限的接手记录**：实现子会话在 `Exceeded 25 iterations` 处失败回报，但工作树已留下
  `run_lifecycle.py` / `cli/http.py` 的完整实现与 `tests/test_auto_resume_drain.py` 全文；**缺**两项：
  `tests/test_cli_http_lifecycle.py` 的调用点用例与本 plan。宿主按「先读工作树再重派单」的口径亲自补齐，
  并亲自跑全部门禁与注入反证（三次注入全部转红）。

## 收口审查（entry 级）

**审查方式**：按契约本应起只读子会话，但本轮子 Agent 工具通道异常（`supervisor` / `coder` 回报
「无 shell、取不到任何证据」，`iterations: 1` 一步交卷）⇒ 按「显性失败不伪造结论」的口径，改由**宿主直审**
两镜头并逐项附取证（与 E80-S07 同先例）。审查对象 = `git diff` 三文件 + 新文件全文 + 本 plan。

### R1 规格对账

| 票面要求 | 交付证据 | 结论 |
| --- | --- | --- |
| `drain_auto_resume_tasks(timeout=5.0) -> int`，逐个 `cancel()` 后 `asyncio.wait` | `run_lifecycle.py::drain_auto_resume_tasks`（+40） | 已交付 |
| 返回未完成数，`>0` 记一条 WARNING（不静默） | 判据 ② 断言 `unfinished == 1` + 恰一条 `auto-resume drain unfinished=1 timeout=0.05s` | 已交付 |
| 调用点：`EmbeddedHttpService.close()` | 判据 `test_embedded_service_close_drains_background_resume_tasks`；注入 B 转红 | 已交付 |
| 调用点：`_serve_web` 的 `finally` | 判据 `test_serve_web_finally_drains_background_resume_tasks`；注入 C 转红 | 已交付 |
| 「CLI 单次 / 交互结束路径」 | `_run_single` / `_run_chat` 都经 `_embedded_http_service`（`interactive.py:215-221` → `build_http_service`）→ `EmbeddedHttpService.__aexit__`（`cli/http.py:388-389`）→ `close()` ⇒ 两处调用点已覆盖 | 已交付 |
| 幂等：集合已空立即返回 0 | 判据 ③：`all_tasks()` 前后相同 + 零日志 + 连两次均 0 | 已交付 |
| `off` 档零行为变化 | `off` 从不构造任务 ⇒ 集合恒空 ⇒ 早退分支（无 await / 无 task / 无日志），与 E80 INV-1 一致 | 已交付 |

### R2 守卫有牙

- 三次注入全部转红且逐字节复原（见 `## Verification` 第 3 段）；其中「删 `close()` 里的 drain」只打红
  调用点用例、「删 `_serve_web` 里的 drain」只打红 `_serve_web` 用例 ⇒ 两个调用点各自有独立判据，不是一条
  判据管两处。
- 判据 ① 不止断言 `cancel()`（恒真），还断言 `task.cancelled()` 全真 + 集合清空 + `gc.collect()` 后无
  `Task was destroyed` / `never awaited` ——「发了 cancel 就走」的实现在此会红。
- 判据 ② 先等假任务真的进循环体（`started` 事件）再 drain：否则 `throw(CancelledError)` 打在未启动协程上
  会直接结束任务，「忽略取消」退化成「从未开始」、判据恒真。
- 判据 ③ 的 `asyncio.all_tasks()` 前后比对不会被别的协程干扰：空集合分支**零 await** ⇒ 两次快照之间没有
  其它任务可被调度，比较是稳定的（这一点已写进 plan 的 Implementation Notes，避免后人误以为要加锁）。

### 发现与去向

| # | 严重度 | 发现 | 去向 |
| --- | --- | --- | --- |
| M1 | Medium | **GUI 退出路径未覆盖**：`heagent gui` 同样派生后台续跑任务，但既不经 `close()` 也不经 `_serve_web` | **追加 entry E81-S11**（`after=[5]`、`pr-11`，Step 06 重切已落 `tickets.toml`；epic Notes 记 Decision） |
| L1 | Low | `drain` 里 `difference_update(done)` 与 `_on_auto_resume_done` 并存，读起来像两条所有权路径 | 已由实现自带 docstring 消解（「幂等补位（同为 `discard` 语义），不是第二条所有权路径」），复核确认，无需再改 |
| L2 | Low | 超时预算（5.0s）与 listener `shutdown_timeout` 可能被后人误绑成一个数 | 已由 `cli/http.py::_drain_auto_resume_tasks` docstring 锁死（唯一真源在 `run_lifecycle`，入口层不传参），复核确认 |
| L3 | Info | 反证脚本首版锚点没删到 drain 调用行，跑出假绿 | 已在 `## Verification` 如实记录并改为整块锚点（注入报绿先疑注入） |

**结论：通过**（Critical 0 / High 0 / Medium 1 已升层为 E81-S11 / Low 2 当轮落改 / Info 1 已记录）。
本 entry 未新增文档段落 ⇒ 完整文档同步仍归 E81-S09。

> **后续加固（2026-12-01）**：单次入口的收尾链已由 `run_lifecycle.settle_after_close()` 统一
> （`close(drain_auto_resume=False)` → `announce` → `settle_auto_resume_tasks()` → 打断兜底）；
> 其中 `EmbeddedHttpService.close()` 的 `self._closed` 早退分支自 `0b084d63` 起按 `drain_auto_resume`
> 旗标决定是否补收。四个 `fix(e81)` 提交（`b5f0066a` / `b214d2ab` / `fc6ac862` / `0b084d63`）的逐条记账见
> `docs/Goal-5/progress.md` 的 **2026-12-01 记录 · 83.1**（同日另有 8 条 2026-12-01 记录，按 `83.1` 认这一条）。
> **原文不删不改**：正文「该早退分支不 drain」是其放行时的事实，现行口径以该记录为准；本 plan 里的判据
> 数字同属放行时的快照（如 `test_auto_resume_drain.py` 3 例 → 现 6 例），现行计数以该记录为准。
