---
title: "E81-S07 · 续跑与前台 run 的 workspace 互斥（A79 下半）"
ticket: 7
ref: 81.7
code: E81-S07
epic: epic-81-auto-resume-hardening
risk: high
hitl: false
covers: ["R2"]
baseline_revision: d4b5d0256784bc70129f113b4fbb98052e63dba7
status: built
---

# E81-S07 · 续跑与前台 run 的 workspace 互斥（A79 下半）

## 为什么 blocked（不是实现失败，是规格自相矛盾）

按票面实现到一半时，判据立刻暴露出**触发点与闸门互斥**：

- 票面要求：`mode=resume` 下续跑进入执行面前取 workspace 粒度互斥，「**前台 run 若已在同一 workspace
  执行则不并发进入**」并记 `reason=workspace_busy`。
- 现实：续跑的**唯一触发点**是 `run_lifecycle.init_new_run`（`close_stale_runs_once` 之后投递），也就是
  **一个前台 run 刚刚启动的那一刻**。⇒ 后台续跑开始执行时，那个触发它的前台 run 必然仍在跑（它正是
  当前这次 `run()`/`run_stream()`）。
- 于是「前台 run 在执行 ⇒ 跳过」这条闸门在**每一次真实触发**上都会命中：`resume` 档变成
  永远 `workspace_busy`、一条 run 都不会被续 = **自动续跑整体失效**（比 A79 的「续两遍」更糟）。

**实测证据**：按该形态实现后

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_contract.py -q
FAILED tests/test_auto_resume_contract.py::test_auto_resume_failure_does_not_disturb_the_new_run
```

该用例的语义是「后台续跑的失败不得影响触发它的那个新 run」——它转红即「后台续跑根本没跑起来」。
同一轮里 `tests/test_auto_resume_claim.py::test_two_processes_resume_the_run_exactly_once` 的败者也从
`cross_process_claimed` 变成 `workspace_busy`（跨进程那一层被更外层的 workspace 闸门先挡下），说明这条
闸门确实在最外层、也确实会挡住「本该执行」的那一次。

已回退该形态的源码改动（工作树回到 `42e41128` 的干净状态，26 条相关判据全绿），未提交任何半成品。

## 两种可选形态（需裁决，二选一）

**A. 豁免「触发本次 sweep 的那个 run」**

- 做法：`_schedule_auto_resume` 记录 `owner_task = asyncio.current_task()`，workspace 闸门忽略这个 task；
  其它前台 run 仍会挡下续跑（同进程第二个 run、以及跨进程 workspace 文件锁那一面保留）。
- 优点：改动小（`run_lifecycle.py` + `auto_resume.py` + 测试），不碰调度点；续跑仍与**触发者**并发。
- 代价：**违背 R2 字面**（「后台续跑与前台 run 不并发改同一 workspace」）—— A79 下半描述的正是
  「二者可同时改同一批文件或执行 shell」，A 只把范围缩小到「其它前台 run」，最危险的那一对（触发者
  与续跑）仍在并发。

**B. 把续跑排到触发 run 结束之后（真正的 run 串行）**

- 做法：`init_new_run` 只做 sweep、把清单挂起；续跑在一次 run 的**终结**点（`finish_run` /
  `on_run_failed`，或 `AgentLoop` 的 run 生命周期外层）才投递。等价于「同 workspace 一次只跑一条 run」。
- 优点：真正满足 R2 / A79 下半的意图；`workspace_busy` 退化成异常路径（正常流程不会命中）。
- 代价：改动面跨出本 entry 的 `write_set`（`run_lifecycle.py` 的终结三处 + 可能需要 `loop.py` 的
  run 生命周期外层），要重切 `write_set`；且语义变化可观察（续跑延后到「下一次 run 结束」，
  若进程此后不再跑任何 run，续跑要等到下一次启动 —— 需确认这是可接受的可用性代价）。

## 若裁决 B 需要同步的信息

- `write_set` 追加：`src/heagent/agent/run_lifecycle.py` 已有的三处终结（`finish_run` / `on_run_failed` /
  取消路径）与可能的 `src/heagent/agent/loop.py`；
- `mode=report` / `off` 档仍须零行为变化（清单仍由 sweep 产出、`report` 档仍只列不跑）；
- 判据要覆盖「续跑确实在触发 run 结束之后才开始」（时序判据，靠事件/日志顺序断言，
  不能只断言 `workspace_busy` 不出现）。

## 形态 B 设计（用户裁决 2026-11-29，原话「1 b」）

**为什么 B 能解掉「触发点与闸门互斥」**：矛盾来自「sweep 在 `init_new_run` 里跑，而那一刻触发它的前台
run 正要开始干活」—— 只要投递仍在那一刻，任何「前台 run 在跑 ⇒ 跳过」的闸门都会命中每一次真实触发。B 把
投递点移到 **run 终结侧**：触发本次 sweep 的前台 run 已经跑完（消息/工具/文件改动都收尾），续跑才开始。

两半缺一不可：

1. **延后投递**（`mode=resume`）：`init_new_run` 只把 sweep 清单挂进 `loop._pending_auto_resume`；
   `execute_run` / `stream_run` 的 `finally` 里按 **落盘 → 释放 workspace 锁 → 投递** 的固定顺序投递。
2. **workspace 闸门**：`auto_resume.workspace_lock_path()` 一把按 workspace 推导的锁
   （`.heagent/workspace-<sha256(root)[:16]>.lock`，唯一推导点、缺省 = cwd）；前台 run **非阻塞**持有
   （拿不到照常跑）、续跑批次 **非阻塞**尝试（拿不到整批记 `workspace_busy`）。只有 `resume` 档取锁。

## Tasks & Acceptance

映射 **R2**（← A79 下半）：「`mode=resume` 时后台续跑与前台 run 不并发改同一 workspace；前台 run 不被长时间
阻塞；`report`/`off` 零行为变化」。

- [x] **T1** `auto_resume.py`：新常量 `REASON_WORKSPACE_BUSY`（整批级，与按 run 的 `cross_process_claimed`
      和进程内的 `already_attempted` 三者语义分开）+ `workspace_lock_path()` 唯一推导点 + `AutoResumeScanner`
      增加 keyword-only `workspace_root`（缺省回落 cwd）+ `_resume_all` 拆出 `_resume_candidates`，闸门
      **整批一把、包在按 run 的 claim 锁外面**；被挡下时逐条记 `workspace_busy` + 一条汇总行，**不烧**
      `AUTO_RESUME_MAX_PER_PROCESS` 额度、盘上不留痕。
- [x] **T2** `loop.py`：`self._pending_auto_resume: list[str]`（形态 B 挂起清单）。
- [x] **T3** `run_lifecycle.py`：`init_new_run` 在 `mode=resume` 下只挂起；`_deliver_pending_auto_resume()`
      取空即清并投递；`_hold_workspace_lock()` 非阻塞取锁（非 `resume` 档直接 `None`）；`execute_run` 与
      `stream_run` 的 `finally` 三步固定顺序；`_build_scanner` 把 `context_dir` 作为 workspace 根传给扫描器。
- [x] **T4** `docs/frame/agent.md`：拒绝面枚举补 `workspace_busy`（跨产物守卫逐项相等）+ 新增「投递点与
      workspace 闸门」段 + 已知缺口句把 A79 标为已闭合（台账改写归 S09）。
- [x] **T5** `tests/test_auto_resume_workspace.py`（新，5 例）：时序 / 整批 `workspace_busy` / 不同 root 互不阻塞 /
      `report`·`off` 零行为变化 / **投递晚于释放锁**（记录型替身，确定性判据）。
- [x] **T6** 本 plan（形态 B 设计 + 任务 + 门禁 + 注入表 + 未覆盖面）。

**宿主裁定（2026-11-29，越界）**：`stream_runtime.py`（`stream_run` 的 finally 与取锁点）、
`tests/test_auto_resume_scan.py`（两扫描器用例隔离 workspace 闸门）、`tests/test_auto_resume_claim.py`
（子进程各自 workspace_root，保住「按 run 的 claim 锁」判据）三处补进 `write_set` —— 前两者是设计落点的
必要面（先前写集漏列），后两者是**行为变更的必要适配**（新闸门在最外层，原断言的理由会从
`already_attempted` / `cross_process_claimed` 变成 `workspace_busy`，那样两条既有判据就失去被测对象）。

**不做**：不改 `cli/*` 与 `gui/*`；不新增 `RunEventKind` / `RunStatus` / `SCHEMA_VERSION`；不加配置键；不引入新依赖；
不改 8 条既有 `judge_*` 拒绝理由的语义（`workspace_busy` 只由 `_resume_all` 产出，不经判定器）。

## Code Map

| 落点 | 作用 / 规模 |
| --- | --- |
| `auto_resume.py::REASON_WORKSPACE_BUSY` / `workspace_lock_path` | 整批 skip 原因 + 唯一锁键推导（docstring 写清与另两个 reason 的分工、cwd 锚定边界） |
| `auto_resume.py::AutoResumeScanner.__init__` | keyword-only `workspace_root`（老构造点不受影响） |
| `auto_resume.py::_resume_all` / `_record_workspace_busy` / `_resume_candidates` | 闸门在外、按 run 循环抽成独立方法；汇总行仍只有一条（正常路径 / 闸门忙 / 取消路径三选一） |
| `loop.py::AgentLoop.__init__` | `_pending_auto_resume` 挂起清单（+5 行含注释） |
| `run_lifecycle.py::{_build_scanner, _deliver_pending_auto_resume, _hold_workspace_lock}` | 新增三个模块级函数（+约 65 行，含口径注释） |
| `run_lifecycle.py::{init_new_run, execute_run}` / `stream_runtime.py::stream_run` | 挂起 / 取锁 / finally 三步顺序（两处逐字同口径） |
| `docs/frame/agent.md` | 枚举 +1 项、新增「投递点与 workspace 闸门」段、已知缺口句订正 |
| `tests/test_auto_resume_workspace.py` | 新建，5 例 |
| `tests/test_auto_resume_scan.py` / `tests/test_auto_resume_claim.py` | 各一处隔离适配（不同 workspace_root），判据本身不放宽 |

## Verification

```
$ pytest tests/test_auto_resume_workspace.py tests/test_auto_resume_scan.py tests/test_auto_resume_contract.py tests/test_agent_loop.py -q
98 passed
$ pytest tests/test_auto_resume_visibility.py tests/test_auto_resume_cancel.py tests/test_auto_resume_claim.py tests/test_auto_resume_judge.py tests/test_auto_resume_drain.py tests/test_architecture_contracts.py tests/test_docs_links.py tests/test_comment_conventions.py -q
（与上一条合并复跑：197 passed）
$ pytest tests -q -k "auto_resume or agent_loop or session_resume or hooks or run_store or story_loop"
267 passed, 2 skipped, 5916 deselected
$ ruff check / ruff format --check（7 文件）
All checks passed! / 7 files already formatted
$ mypy src/heagent/agent/{auto_resume,run_lifecycle,loop,stream_runtime}.py
Success: no issues found in 4 source files
$ mkdocs build --strict（改了 docs/frame/agent.md）
exit 0 / 0 WARNING
```

## Implementation Notes

**注入反证表**（每行：改一行 → 跑一条 → 立刻复原 → 复跑）：

| # | 注入 | 实测 | 复原后 |
| --- | --- | --- | --- |
| ① | `init_new_run` 的 `mode=resume` 分支加回 `_schedule_auto_resume(closed, …)`（= 投递点挪回触发点，旧行为） | `test_resume_starts_only_after_the_triggering_run_finishes` **passed → failed**（窗口内就出现公告） | 5 passed |
| ② | `workspace_lock_path` 忽略 `workspace_root`（恒 cwd） | `test_different_workspaces_do_not_block_each_other` **passed → failed**（`workspace_busy`） | 5 passed |
| ③ | `execute_run` 的 finally 把「投递」挪到「释放锁」之前 | 首轮**假绿**（投递只 `create_task`，任务跑到时锁已放掉）⇒ 补确定性判据 `test_delivery_happens_after_the_workspace_lock_is_released`（记录型替身量「投递那一刻锁是否已关」），再注入 ⇒ **passed → failed** | 5 passed |

③ 的教训已写进用例 docstring：**顺序类不变量不能用「最终是否发生」来测**，要被测量点在同一 tick 内。
另外实现子会话在写出源码后超迭代上限（无最终回报），测试、文档与 plan 由宿主接手补齐 —— 这也是 ③ 首轮
假绿被发现的原因（子会话未跑到判据校对）。

## 未覆盖面

- **跨进程的 workspace 闸门**只在 `test_two_processes_resume_the_run_exactly_once` 之外**没有**专门的两进程
  用例（该用例为保住「按 run 的 claim 锁」判据而给两个子进程不同 `workspace_root`，等于不覆盖跨进程
  `workspace_busy`）。跨进程闸门本身由「同一把锁 + 同一推导」保证，未单测。
- **前台 run 会不会被锁拖慢**：设计上非阻塞（`timeout=0`，失败即返回），但没有「拿不到锁时耗时 < X ms」的
  时延判据。
- **`report` 档仍当场投递**：它的清单行仍出现在「新 run 启动那一刻」，与形态 B 下的 `resume` 档不同时点 ——
  这是刻意的（该档零执行），但两档的日志时点差异没有跨档判据。

## 收口审查（entry 级，宿主 + 只读子会话）

只读子会话按「设计面 / 判据有牙」审读（不改文件、不跑门禁），宿主逐条复核并落去向。
计数：**C 0 / H 2（均当轮落改） / M 4 / L 2 / Info 1**，全部「当轮落改」或「升层给承接 ref」，**未闭合 0**。

| # | 严重度 | 发现 | 去向 |
| --- | --- | --- | --- |
| H1 | High | **闸门忙后候选永久丢失**：`_deliver_pending_auto_resume` 先 `clear()` 再投递，批次落 `workspace_busy` 后不回灌；本进程 sweep 有单闸、快照已是 FAILED ⇒ 下一进程 sweep 也收不到 ⇒ 「宁可少续一次」实际是「永远不续」 | **已落改**：`AutoResumeScanner` 增 `requeue` 回调，闸门忙时整批回灌 `loop._pending_auto_resume`（`_build_scanner` 装配），由下一次 run 终结侧再投；判据 `test_workspace_busy_skips_the_whole_batch` 断言 `requeued == closed` |
| H2 | High | **取锁在 `try` 之外**：取消恰落在 `_hold_workspace_lock` 的 await 上时，`finally` 三步全跳过 ⇒ 会话不落盘、快照留 RUNNING 无终态；原注释「无泄漏路径」只覆盖锁泄漏、与事实相反 | **已落改**：`execute_run` / `stream_run` 把取锁移进 `try`（`lock = None` 前置），注释改写为「取消落在抢锁那一刻时 finally 三步仍要执行」 |
| M1 | Medium | `stream_run` 零判据，且 `stream_runtime` 按名 import ⇒ 在 `run_lifecycle` 上打的桩对流式路径无效；而交互 CLI / GUI 走的正是 `run_stream` | **已落改**：新增 `test_stream_run_delivers_after_release_too`（patch `stream_runtime` 的名字，量同一顺序不变式）；注入「删流式入口的投递」⇒ 该例红 |
| M2 | Medium | 锁「键」按 workspace 推导、锁「目录」按 cwd 锚定 ⇒ 同机不同 cwd 的两个入口算出两把文件，闸门对它们不生效，而原 docstring 只承认跨机器边界 | **已落改**：`workspace_lock_path` docstring 与 `docs/frame/agent.md` 明写该边界（改锁根策略不在本条范围） |
| M3 | Medium | 新测试用 `monkeypatch.setenv` + 中途 `reset_settings()`，无 teardown ⇒ settings 单例停在 `enabled/resume`，跨文件顺序依赖 | **已落改**：本文件加 `pytestmark = pytest.mark.usefixtures("clean_settings")` |
| M4 | Medium | 闸门是**单向**的：批次不撞前台，但前台可以在批次持锁时照常开跑（规格明文，不是偏差），而原 plan/文档读起来像双向互斥 | **已落改**：`docs/frame/agent.md` 补「互斥是单向的」一句；见「未覆盖面」第 3 条 |
| L1 | Low | 「盘上不留任何痕迹」与 `file_lock` 的 `O_CREAT` 事实不符（锁文件刻意保留） | **已落改**：改成「不在 runs 快照与占位集合上留痕（锁文件按既有口径刻意保留）」 |
| L2 | Low | 取锁失败分支里的 `stack.aclose()` 是空操作（`enter_async_context` 失败不会注册回调） | **已落改**：保留调用但**不再暗示有东西要收** —— 两处注释说明「此处 stack 必为空」；同时它承担「取锁失败路径统一出口」的可读性 |
| Info-1 | Info | `report` 半边的判据原本无牙（`scan_once` 本就不经闸门） | **已落改**：补「锁文件集合差为空」（快照取在持锁之后，避免把用例自己的锁算成扫描器留的） |
| Info-2 | — | 审查确认已闭合：`resume` 路径不自投递（`init_or_resume` 的 `_resume` 分支跳过 `init_new_run`）；同 loop 连续两次 run 不会重复投递（sweep 单闸 + 取空即清）；同进程 flock 互斥成立；clone 不共享 `_pending_auto_resume` | 无需处置 |

### 未覆盖面（收口审查补记）

1. **短命入口的自动续跑会整批丢失**（收口审查 H1 的残余一面，**已知缺口**）：形态 B 把投递放在 run 终结侧，
   而 `heagent run "…"`（`asyncio.run` 单次）在 run 结束后立即收事件循环 ⇒ 投递出的 task 常在第一个
   `await` 处被取消（`_resume_all` 的 `held=False` 早退 ⇒ 不记录、不写标记），候选因「回灌只发生在闸门忙
   路径」而不回队列。长生命周期进程（daemon / 交互 CLI / GUI）不受影响（下一次 run 终结会再投）。
   台账口径归 E81-S09：登记为**已知缺口**（可读重算入口 `heagent runs auto-resume` 是当前唯一手工补救），
   并注明 E81-S10 的真机承兑步骤必须**不依赖单次 `heagent run` 触发**（用 daemon 侧 sweep）。
2. **跨进程 workspace 闸门无专门判据**：`test_two_processes_resume_the_run_exactly_once` 为保住「按 run 的
   claim 锁」判据给两个子进程各自 workspace_root（等于不覆盖跨进程 `workspace_busy`）。闸门跨进程成立性
   由「同一把锁 + 同一推导」+ flock 语义保证，未单测。
3. **互斥是单向的**：批次不会撞进正在跑的前台 run，但前台 run 可在批次持锁时照常开跑（规格明文：前台不被
   拖慢）。A79 描述的「二者同时改同一 workspace」因此被**缩小**（剩「用户在续跑进行中又提新任务」这一种），
   不是消除 —— 已在 `docs/frame/agent.md` 写明。
4. **前台取锁失败时的时延**没有判据（设计上 `timeout=0` 立即返回，未测耗时上界）。
5. **`report` 档仍当场投递**：它的清单行时点与 `resume` 档不同（刻意，该档零执行），无跨档时点判据。
