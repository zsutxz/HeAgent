---
title: "E81-S11 · GUI 退出路径同样 drain 后台续跑任务（A82② 补漏）"
ticket: 11
ref: 81.11
code: E81-S11
epic: epic-81-auto-resume-hardening
risk: medium
hitl: false
covers: ["R4"]
baseline_revision: 443ee351b4a29e9bab9274763cca846ef6bfc8e2
status: built
---

# E81-S11 · GUI 退出路径同样 drain 后台续跑任务（A82② 补漏）

## Tasks & Acceptance

映射到 epic 的 **R4**（← A82②）：「进程退出前对后台续跑任务显式 cancel + 有界 await，退出中途不留
RUNNING、下一进程不重复续跑同一 run」。R4 的 `run_lifecycle` 侧机制与两个 CLI 调用点已由 **S05** 交付；
本条补的是**第三个进程入口** —— `heagent gui`（Textual TUI）与 CLI 一样经 `init_new_run` →
`_schedule_auto_resume` 投递后台续跑任务，却既不经过 `EmbeddedHttpService.close()` 也不经过 `_serve_web`
⇒ S05 的两个调用点覆盖不到它（epic Notes 的 S05 收口 Decision 已裁定「按闭环标准走 epic 层追加」）。

- [x] **T1** `src/heagent/gui/app.py` 新增模块级 `async def _drain_auto_resume_tasks() -> int`：延迟导入
      `heagent.agent.run_lifecycle.drain_auto_resume_tasks`（`# noqa: PLC0415`，理由见 docstring：
      入口层不把运行栈拉近 GUI 导入期 + 该延迟导入同时是测试缝）、`except asyncio.CancelledError: raise`、
      `except Exception` 只记一条 WARNING `auto-resume drain at GUI exit failed (%s: %s)` 并 `return 0`。
      与 `cli/http.py::_drain_auto_resume_tasks` **同形**，docstring 明写这是刻意重复、不是漏提取。
- [x] **T2** 钩子挂两处，都调用同一个函数：`action_quit()`（在 `cron_scheduler.stop()` 之后、
      `super().action_quit()` **之前**）＋ `on_unmount()`（兜底，覆盖 `app.exit()` / `run_test()` 收尾这类
      不走 `action_quit` 的退出）。docstring 写明「为什么选这个钩子」与「覆盖不到 ``SIGKILL`` / 进程被外部
      硬杀 / driver 崩溃 / 事件循环被 ``loop.close()``」。
- [x] **T3** 新增 `tests/test_gui_auto_resume_drain.py`（4 例）：① `action_quit()` 里 drain 到终态（含 GC 后
      无 `destroyed` / `never awaited` 双断言）；② 无任务时立即返回且完全静默（幂等 / `off` 档零行为变化）；
      ③ **钩子实证**：只调 `App.exit()` 时 drain 仍发生、且经 spy 证明由 `on_unmount` 发起；
      ④ fail-safe：drain 抛错时退出流程仍走完、只留 WARNING。
- [x] **T4** 落本 plan（frontmatter + 六节）。

**不做**（宿主裁定 + epic Boundaries）：

- 不改 `src/heagent/cli/http.py`（S05 的两处调用点原样保留；不为去重去动它）。
- 不改 `src/heagent/gui/__init__.py`（GUI 包门面不在本条写集）。
- 不改 `src/heagent/agent/run_lifecycle.py`（`drain_auto_resume_tasks` 被复用，**不改**；有界预算唯一真源
  仍是它的默认 `timeout=5.0`，GUI 层不另设数字）。
- 不新增 `RunEventKind` / `RunStatus` 值、不改 `SCHEMA_VERSION`、不改快照格式与事件黄金样本。
- 不引入新依赖（`textual` 仍是可选组 `gui`，用例按 `pytest.importorskip("textual")` 跳过）。
- 不实现 81.7 的 workspace 互斥；不碰 `docs/`、`_bmad-output/`、`progress.md`、`tickets.toml`（宿主收口）。

## 钩子选择（实测）

Textual 1.0 的退出收尾是 `App._shutdown()`（`textual/app.py:3407`），其中 `await
self._dispatch_message(events.Unmount())`（`:3418` 附近）**await 了** Unmount handler（不是
fire-and-forget），而我们覆写的 `on_unmount()` 正是被 dispatch 的名字。四条路径都实测过
（探针 `.heagent/tmp/Goal-5/81.11/probe_unmount.py`，最小 `App` + 打点 + 在 `on_unmount` 里
`await asyncio.sleep(0.05)` 再打第二点，用来区分「被 await」与「被 fire-and-forget」）：

```
$ .heagent/tmp/py311-venv-linux/bin/python .heagent/tmp/Goal-5/81.11/probe_unmount.py
action_quit():
    action_quit:before-super
    action_quit:after-super
    inside-block-after-action_quit
    on_unmount
    on_unmount:after-await          # ← await 走完（fire-and-forget 不会有这一行）
    after-block
app.exit():
    inside-block-after-exit
    on_unmount
    on_unmount:after-await
    after-block
leave-block:                        # 连 exit() 都不调的 run_test 收尾
    on_unmount
    on_unmount:after-await
    after-block
press ctrl+q:
    action_quit:before-super
    action_quit:after-super
    inside-block-after-press
    on_unmount
    on_unmount:after-await
    after-block
```

结论 = **两个钩子都挂**，与宿主裁定一致：`action_quit()` 为主路径（退出动作返回时任务已到终态，不必等
`_shutdown`），`on_unmount()` 兜底（`app.exit()` 等路径）。幂等由 `drain_auto_resume_tasks` 自身保证（集合空
即返 0、不建协程、不打日志），所以两处都挂不产生第二次副作用 —— `test_quit_without_tasks_returns_immediately_and_silently`
钉住这一点。

两条与 `ctrl+c` 有关的实测事实（如实记录，不改 Textual BINDINGS）：

- Textual 1.0 基类 `BINDINGS` 里 `ctrl+c` 绑的是 **`help_quit`**（`textual/app.py:454`，显示「按 ctrl+q
  退出」的提示屏），**不是** 直接的 `quit`；`ctrl+q` 基类也绑了 `quit`，且 `HeAgentApp.BINDINGS`
  自己又绑了一次 `("ctrl+q", "quit", "退出")`。⇒ 「按 ctrl+c 直接退出」在这版 Textual 上**本就不成立**，
  用户实际要按 ctrl+q（或 ctrl+c 后按 ctrl+q），两次都落到 `action_quit()`。
- 因此 `action_quit()` 那条链路的覆盖面 = 「任何触达 `quit` 动作的按键 / `pilot.press("ctrl+q")`」，
  不是「ctrl+c」。若将来把 `ctrl+c` 改绑 `quit`，无需改本条的钩子（同一条 `action_quit()`）。

**覆盖不到的退出方式**（`on_unmount` docstring 已逐条点名）：`SIGKILL` / 进程被外部硬杀 / driver
（终端驱动）崩溃 / 事件循环被 `loop.close()` —— 这些路径上 Python 拿不到任何回调，快照只能留给下一进程的
sweep 收尾（这也是 R4「退出前显式 cancel」与 S06「跨进程 claim」互补、而非互相替代的原因）。

## Code Map

| 落点 | 作用 |
| --- | --- |
| `src/heagent/gui/app.py` 顶部 | `import asyncio` / `import logging`（+2） |
| `src/heagent/gui/app.py::logger` | 模块级 `logging.getLogger(__name__)`（+3） |
| `src/heagent/gui/app.py::_drain_auto_resume_tasks` | 新增（+36）：延迟导入 + fail-safe 包装，与 `cli/http.py` 同形 |
| `src/heagent/gui/app.py::HeAgentApp.action_quit` | +1 行 `await _drain_auto_resume_tasks()`（在 `super()` 之前）+ docstring 扩写 |
| `src/heagent/gui/app.py::HeAgentApp.on_unmount` | 新增（+22）：兜底 drain + 覆盖面/覆盖不到面的 docstring |
| `tests/test_gui_auto_resume_drain.py` | 新增 225 行 / 4 例 |

改动规模（`git diff --numstat` + `wc -l`）：`src/heagent/gui/app.py` **+67 / −1**（229 行）；
`tests/test_gui_auto_resume_drain.py` **+225 / −0**（新建，未跟踪）。EOL：两文件均 `crlf=0`、无 BOM、末行
有换行。

新增用例：

- `test_action_quit_drains_background_resume_tasks`（判据 ①，含 GC 后 `destroyed` / `never awaited` 双断言）
- `test_quit_without_tasks_returns_immediately_and_silently`（判据 ②：耗时 < 0.5s + 两 logger 零噪声行）
- `test_exit_without_action_quit_still_drains`（判据 ③：钩子实证，spy `calls == ["drain"]`）
- `test_drain_failure_does_not_block_exit`（判据 ④：fail-safe，窗口内恰一条 WARNING + `return_code == 0`）

## Verification

全部由本会话亲自跑（解释器 = `.heagent/tmp/py311-venv-linux/bin/python`，裸 `python` 无 pytest/ruff/mypy）：

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_gui_auto_resume_drain.py tests/test_gui_goal.py -q
.........                                                                [100%]
9 passed in 4.41s

$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_gui_tool_state.py tests/test_auto_resume_drain.py -q
..........                                                               [100%]
10 passed in 2.63s

$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_architecture_contracts.py -q
..........................................                               [100%]
42 passed in 10.40s

$ .heagent/tmp/py311-venv-linux/bin/python -m ruff check src/heagent/gui/app.py tests/test_gui_auto_resume_drain.py
All checks passed!

$ .heagent/tmp/py311-venv-linux/bin/python -m ruff format --check src/heagent/gui/app.py tests/test_gui_auto_resume_drain.py
2 files already formatted

$ .heagent/tmp/py311-venv-linux/bin/python -m mypy src/heagent/gui/app.py
Success: no issues found in 1 source file
```

附带（注释口径守卫，本条新增中文 docstring 与 `# ── 段名 ──` 段标题）：
`pytest tests/test_comment_conventions.py -q` = **9 passed**。

判据对应票面 `verify`：① = 用例 1（`cancelled` + 集合空 + 无 `Task was destroyed but it is pending`）；
② = 用例 2（不阻塞、不产日志）；③ = 用例 4（`action_quit()` 正常返回 + 恰一条 WARNING）；票面要求的
注入反证「删掉钩子里的 drain 调用 ⇒ 用例①转红」在下一节实测。

## Implementation Notes

**注入反证表**（每行都实跑：改源码 → 跑用例 → 复原 → 复跑全绿）：

| # | 注入内容 | 预期 | 实测 |
| --- | --- | --- | --- |
| ① | 删掉 `action_quit()` 里的 `await _drain_auto_resume_tasks()` | 用例 1 转红 | `2 failed, 2 passed`：`test_action_quit_drains_background_resume_tasks` 红（`tasks[0].cancelled()` 仍 False，因为兜底 `on_unmount` 要等退出块结束才跑，而断言在块内）＋ `test_drain_failure_does_not_block_exit` 红（窗口内 WARNING 计数 1 → 0） |
| ② | fail-safe 改成不吞：`except Exception: raise` | 用例 4 转红 | `1 failed, 3 passed`：`test_drain_failure_does_not_block_exit` 红 —— 异常从 `on_unmount` → `_shutdown()` 冒出来，`RuntimeError: drain exploded` 直接打断退出收尾 |
| ③ | 把 `on_unmount` 改名（= 兜底钩子失效） | 用例 3 转红 | `1 failed, 3 passed`：`test_exit_without_action_quit_still_drains` 红（`tasks[0].cancelled()` 仍 False）⇒ 兜底钩子是真承重的，不是摆设 |

复原后：`pytest tests/test_gui_auto_resume_drain.py -q` = **4 passed**；`git status --porcelain` 只剩
`M src/heagent/gui/app.py` + 两个未跟踪新文件（plan 与本测试），无注入残留。

**设计取舍记录**：

- **刻意重复 12 行不提取**：抽公共模块要么让 `gui` 与 `cli` 两个入口层横向互相依赖（破依赖方向），要么把
  关停语义下沉进 `agent` 层（`agent` 不该知道入口层怎么退出）；两处 docstring 都写了这句，防止后人「顺手
  去重」。语义必须逐字一致：延迟导入 + `CancelledError` 传播 + 其它异常只记 WARNING 返 0。
- **为什么 drain 在 `super().action_quit()` 之前**：`super().action_quit()` = `self.exit()` → 投递
  `ExitApp` → 消息循环结束 → `_shutdown()`；走到 `_shutdown()` 时退出已在收尾，此刻再 cancel 后台任务等于
  在别人的收尾过程里插队。放在前面 ⇒ 退出动作返回时任务已到终态（用例 1 的断言点）。
- **`on_unmount` 里的 drain 可能被调第二次**：`action_quit()` 已 drain 过时集合为空 ⇒ 立即返回 0、零日志；
  若 drain 本身失败（注入 ②/桩），会各记一条 WARNING —— 用例 4 因此把「恰一条」的断言限定在 `action_quit`
  窗口内（`before = len(caplog.records)` 快照），全程上界 2 条并在用例里注明原因。
- **有界预算不另设**：GUI 层不给 `timeout`，唯一真源是 `run_lifecycle.drain_auto_resume_tasks` 的默认
  `5.0`；否则「取消后台协程」与 listener 的 `shutdown_timeout` 会各说各话。
- **测试为什么用 spy 而不是只看副作用**：用例 3 只调 `app.exit()`，若别处（例如未来的 `_shutdown` 覆盖）
  顺手 drain 了，只断言「任务已 cancelled」仍会绿 —— spy `calls == ["drain"]` 才证明是 `on_unmount` 这条
  钩子生效，且恰好一次。
- **清场**：四个用例都 `try/finally` 走 `_cleanup()`（从 `run_lifecycle._AUTO_RESUME_TASKS` 摘引用 + cancel
  + await），集合是**容器级全局**、不清就会污染同批其它用例（含 `tests/test_auto_resume_drain.py`）。

## 未覆盖面

- **`SIGKILL` / 外部硬杀 / driver 崩溃 / `loop.close()`**：拿不到任何回调，仍然只能靠下一进程 sweep + S06
  跨进程 claim 收尾（与本条互补，不是遗漏）。
- **真实终端 TUI 进程的端到端承兑**（起 `heagent gui` → 触发真续跑 → ctrl+q → 查盘上快照终态）：本条用
  `run_test()` pilot 覆盖钩子链路，不覆盖真 ttys / 真 provider 时延；该面属 HITL 人工验收，`hitl: false`
  只表示实现与判据不需要人来做。
- **`action_quit()` 里 drain 与 `bridge.cancel()` 的次序**：本条保序为「先取消前台 run，再 drain 后台续跑」，
  但没有为这个次序写顺序注入判据（`bridge.cancel()` 是同步调用，两条路径都在 `action_quit` 内、drain 在
  后是代码顺序的直读事实）；若将来有人调换，现有用例不会红。
- **`ctrl+c` 直退**：Textual 1.0 基类把 `ctrl+c` 绑到 `help_quit`（提示屏），所以「按 ctrl+c 就退出」在本版
  本就不成立；本条**不改** Textual BINDINGS（宿主边界）。若将来改绑 `quit`，无需改本条钩子。
- **GUI 另有两条同形状、但不在本条范围内的任务**（收口审查 M1 补记）：`gui/screens/runs.py:140` 的手动续跑
  `_pending_resume`（调 `AgentLoop.resume`）与 `gui/screens/chat.py:188/244` 的前台 `_pending_submit` **都不进**
  `_AUTO_RESUME_TASKS`，退出时同样被硬杀。R4 字面只覆盖「后台续跑任务」，故不算本条违约；兜底 = 下一进程
  `close_stale_runs_once` 把 RUNNING 快照收尾（手动续跑不带 `auto_resume` 标记，不会误导 `trigger`）。是否把它们
  也纳入 drain 是 R4 之外的独立决策（epic Notes 已记，留给 81.9 台账口径或新 A 号）。
- **用例 1 的 `destroyed` / `never_awaited` 两半在本文件不是承重面**（收口审查 L1）：pending 任务被全局集合
  强引用 ⇒ 不会被 GC，判 `cancelled()` + 集合空才是牙（注入 ① 实测转红）。保留两行是与
  `tests/test_auto_resume_drain.py` 同形的正向对照，不做加强。
- **`cron_scheduler.stop()` 抛错会同时带走 drain 与退出**（收口审查 L2）：`gui/app.py:209-212` 的 `stop()` 无
  try/except，属本条之前就有的形状；修它会把写集扩到既有行为，本条不动。
- **`on_unmount` 里 drain 最长 5s 且期间 driver 仍占终端**（L3）、**`CancelledError` 传播会让 `_shutdown` 半途
  中断**（L4，生产路径由 `textual/app.py` 的 `asyncio.shield` 挡单次取消）：均判不处置，与 `cli/http.py` 既有约定一致。
- **日志文案分叉（I2）**：GUI 侧是 `auto-resume drain at GUI exit failed`、CLI 侧是 `… at shutdown failed`
  ⇒ 将来写 grep 判据要用 `auto-resume drain .* failed`，别只匹配 CLI 那句。

## 收口审查（entry 级，宿主 + 只读子会话）

只读子会话按 `R1 规格对账` / `R2 守卫有牙` 审读（不改文件、不跑门禁），宿主复核每条并给去向。
计数：**C 0 / H 0 / M 3 / L 4 / Info 2**，全部「当轮落改」或「升层给出承接 ref」，**未闭合 0**。

| # | 严重度 | 发现（`文件:行`） | 去向 |
| --- | --- | --- | --- |
| M1 | Medium | `gui/screens/runs.py:140` 手动续跑 / `gui/screens/chat.py:188,244` 前台 run 不在 `_AUTO_RESUME_TASKS`，退出同样被硬杀；plan 未覆盖面漏记 | **已落改**：本节「未覆盖面」补第 5 条并标「属 R4 之外的独立决策」 |
| M2 | Medium | A82 的闭合判据「退出中途不留 RUNNING」在 drain-only 形态下不可达（取消分支只 `raise`，盘上仍 RUNNING） | **升层**：epic Notes 记 Decision，81.9 把 A82 口径改写为「不留 pending 任务 + 不产生第二次执行；快照仍 RUNNING，由下一进程 sweep 收尾」 |
| M3 | Medium | 81.9 未声明依赖 81.11、也不点名「三个 drain 调用点」⇒ GUI 面文档会永久缺失 | **已落改（票树）**：81.9 的 `after` 加 `11`，`description` 点名三个入口（cli `_serve_web` / `EmbeddedHttpService.close()` / gui `action_quit` + `on_unmount`） |
| L1 | Low | 用例 1 的 `destroyed` / `never_awaited` 两半不可达（冗余） | **已落改**：本节「未覆盖面」第 6 条说明判力归属 |
| L2 | Low | `cron_scheduler.stop()` 抛错会带走 drain 与退出 | **已落改**：本节第 7 条（不改代码，属既有形状） |
| L3 | Low | `on_unmount` 里 drain 最长 5s，driver 仍占终端 | **已落改**：本节第 8 条（有界即设计，不处置） |
| L4 | Low | `on_unmount` 里 `CancelledError` 传播会让 `_shutdown` 半途中断 | **已落改**：本节第 8 条（生产路径有 `shield`，窗口极窄） |
| Info-1 | Info | 清场互不污染已核实（`conftest` autouse 逐例 `clear()`） | 不处置 |
| Info-2 | Info | GUI 与 CLI 的 drain 失败文案分叉 ⇒ grep 判据要写宽 | **已落改**：本节第 9 条 |

**宿主侧独立核实**：`on_unmount` 在 Textual 1.0 确实被 `await`（评审核 `textual/app.py:3416` 的
`await self._dispatch_message(events.Unmount())` 与 `textual/message.py:86` 的 handler 命名）；`ctrl+c` 绑
`help_quit`（`textual/app.py:454`）与 plan 结论一致；全仓 `AgentLoop(` 三处构造点（`cli/composition.py` /
`cli/wiring.py` / `gui/__init__.py`）已核 ⇒ 无第四个进程入口漏网。
