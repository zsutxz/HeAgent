---
type: epic
code: E81
parent: open-items
slug: epic-81-auto-resume-hardening
covers: ["R1", "R2", "R3", "R4", "R5", "R6"]
sources: ["_bmad-output/open-items.md", "docs/Goal-5/tickets/epic-80-crash-auto-resume/epic-80-crash-auto-resume-review.md", "docs/Goal-5/tickets/epic-80-crash-auto-resume/epic-80-crash-auto-resume.md", "docs/frame/agent.md", "docs/frame/engine.md"]
after: []
risk: high
refined: true
status: done
---

# E81 · 自动续跑残余风险闭合（跨进程 claim / 取消与退出 / 可重算清单）

## Description

E80 交付了「默认关、首期 `report`」的崩溃后自动续跑，并在收口三审里把**不修**的两条风险与
三审新发现的三条缺口登记进 `_bmad-output/open-items.md`（A79 / A80 / A82 / A83 / A84；A81 已裁定
`frozen`，不属本 epic 范围）。本 epic 把这些条目从「登记」推到「闭合」：

- **A79 跨进程面**：`AUTO_RESUME_MAX_PER_PROCESS` 与 `_ATTEMPTED_RUN_IDS` 只在进程内生效，
  陈旧收尾 sweep 的 `_runs_stale_closed` 单闸同样只是进程内标志 ⇒ CLI + GUI/daemon 同时启动时
  各自扫到同一个可续 run、续跑被执行两次。同一进程内还有第二面：后台续跑 run 与前台 run
  共用同一 workspace / `registry` / `guard` / `executor`，二者可同时改同一批文件或执行 shell，
  仓内无 workspace 级互斥。
- **A80 会话面**：`resume()` 沿用既有路径，**当前实测**不写会话文件（`resume()` 不传
  `session_id`，`persist_and_cache` 的 `if loop.session and session_id` 为假）；台账原描述的
  「`session.save(base=None)` 整份覆盖」在现行代码上已不可复现 —— 但一旦有调用方给它传
  `session_id`，落盘就是 `base=None` 的整份覆盖（`AgentState.session_base` 默认 `None`）。
  故本条先复核再定形态：要么「续跑写会话且按 run 段追加、既有轮次逐条不丢」，要么裁定
  「续跑不拥有会话文件」并改写台账口径。
- **A82 取消与退出面**：`AUTO_RESUME_METADATA_KEY` 在续跑**之前**落盘，清理只有 `finish_run` /
  `on_run_failed` 两处 ⇒ `CancelledError`（用户取消、容器关闭、进程退出）直穿，盘上留着
  `auto_resume=True`；后台任务无 shutdown 钩子、无 `wait_for` 超时，进程正常退出时被硬杀，
  下一次 sweep 会把它再收尾再续跑（额度按进程重置）。
- **A83 可见性面**：`resume` 档只对「真续跑 / `judge_error` / `resume_failed`」出声，被
  `in_flight_tool` / `cancelled` / `superseded_by` / `already_completed` / `max_per_process` /
  `already_attempted` 挡下的候选一行日志都没有；`report` 档清单只能从「本进程首个新 run 启动」
  那一刻取一次，快照此后恒 FAILED、不再满足 sweep 判据 ⇒ 日志轮转或人没盯到就永久拿不回。
- **A84 顺序面**：`init_new_run` 的顺序是 `prune_ledger_once` → `prune_runs_once` →
  `close_stale_runs_once`（`src/heagent/agent/run_lifecycle.py:246-251`）⇒ 一条既陈旧又超过
  `run_retention_days`（默认 7 天）的 running 快照会被**先删掉**，既拿不到 FAILED 也进不了清单。

闭合形态以「锁与租约」为主线：跨进程互斥复用 `heagent.pub.persist.file_lock`（`goal/mutex.py`
是现成范式：进程内 `asyncio.Lock` 快速路径 + 跨进程文件锁 + advisory 锁随进程退出自动释放，
crash 不留死锁），运行级唯一执行者复用 `ExecutionLedger` 既有租约面；取消/退出面的清理必须
`asyncio.shield`（取消中的任务再被 await 会二次取消，不能照抄两处清理点）。

## Outcome

两个进程同时启动只产生一次续跑，且续跑与前台 run 不在同一 workspace 上并发执行；取消后快照
里没有残留的 `auto_resume` 标记、退出中途不留 pending 续跑任务且不产生第二次执行（被中断的续跑
快照仍是 `RUNNING`，交给下一进程 sweep 收尾）；`resume` 档被拒候选在 `logs/` 可读，
已 FAILED 的快照可随时只读重算出可续清单；既陈旧又超保留期的 running 快照仍进清单并在收尾后
由下次 prune 回收；`open-items.md` 中 A79 / A80 / A82 / A83 / A84 五条按闭合或退役口径迁出活动节。

## Requirements

- **R1**（← A79 上半）同一 run 在**任意进程**下最多一个执行者：CLI 与 GUI/daemon 同时启动时，同一可续 run 只被续跑一次；被挡下的一方留下可检索的 `reason`（不是静默跳过）。
- **R2**（← A79 下半）`mode=resume` 时后台续跑与前台 run 不并发改同一 workspace：以 workspace 粒度（或 run 串行）互斥，前台 run 不被长时间阻塞；`mode=report` 与 `off` 档零行为变化（零执行）。
- **R3**（← A80）续跑不以整份覆盖方式写会话：若续跑写会话，须按 run 段追加且该 session 既有轮次逐条保留；若不写，须在文档写明并给出「续跑内容去哪看」的落点。先复核现状再定形态，复核结论进 epic Notes。
- **R4**（← A82）取消与退出面闭合：`CancelledError` 分支尽力摘掉 `auto_resume` 标记（`asyncio.shield`，不二次取消）；进程退出前对后台续跑任务显式 cancel + 有界 await ⇒ **退出中途不留 pending 任务、不产生第二次执行**（被中断的续跑快照仍是 `RUNNING`，由下一进程 sweep 收尾；「不留 RUNNING」是 drain-only 形态达不到的，按 Notes 的 S11 收口 Decision 订正，E81 收口三审镜头一 F1）。
- **R5**（← A83）可见性补齐：`resume` 档收尾补一条与 `report` 档同格式的汇总 WARNING（被拒候选含 `reason`）；`report` 档清单可随时只读重算（不依赖「本进程首个新 run 启动」这一窗口），入口不改写任何快照。
- **R6**（← A84）顺序依赖消除：`close_stale_runs_once()` 先于 `prune_runs_once()` 求值（或 prune 跳过 RUNNING 快照）⇒ 同时满足「陈旧」与「超保留期」的 running 快照仍进清单并在收尾后按下次 prune 回收。

## Boundaries

- 不新增 `RunEventKind` / `RunStatus` 值、不改 `SCHEMA_VERSION`、不改快照文件格式与既有事件黄金样本。
- 不改 E80 已定稿的判定口径（三信号 + 在途工具证据 + 6 条 `judge_*` 拒绝理由）与默认关等价性（`off` 档零构造、零日志）。
- 不引入新依赖（跨进程锁只用 `heagent.pub.persist.file_lock`）。
- A81（`superseded_by` / `cancelled` 写入侧）保持 `frozen`，本 epic 不碰；恢复条件见 `open-items.md` 该条裁定指针。
- 新增 `cli/*.py` 子模块时必须同步 `tests/test_architecture_contracts.py::test_cli_package_layout_is_pinned` 的白名单（**只许改这一处**，其余架构契约不动）；`docs/framework.md` 只改 frame 索引摘要行，不碰 §4.18 / §8.x / S-3 矩阵块（守卫钉死面）。

## 已知的 Done when

- 两进程并发集成测试：同一可续 run 只被续跑一次，另一方留 `reason`；`off` 档下两进程行为与今天逐字一致。
- 取消用例：`_resume_all` 被 cancel 后快照 `metadata` 无 `auto_resume` 键、`error` 不带自动前缀；退出 drain 用例：任务被 cancel 并 await，无 pending task 告警。
- `resume` 档一次判定含「可续 + 3 类被拒」时恰一条汇总 WARNING；已 FAILED 快照上跑只读重算入口能重出同一份清单。
- 陈旧且超保留期的 running 快照进清单、被收尾为 FAILED，下一次 prune 才回收（`tests/test_run_store_stale_running.py` 扩例）。
- `pytest tests/test_auto_resume_*.py tests/test_run_store_stale_running.py tests/test_config_catalog.py -q` 全绿；`mkdocs build --strict` 0 warning。

## Notes

- `Decision: 2026-11-29`（E81-S02 收口审查升层）**取消批次是否补发汇总行**，由 E81-S03 一并裁定：`_resume_all` 的
  `except asyncio.CancelledError: raise` 分支目前直穿，整条汇总行不产 ⇒ 该批「被 `in_flight_tool` / `cancelled` 挡下」的候选
  仍无日志痕迹。两种去向：① 在取消分支用 `asyncio.shield` 补发一次汇总（与 S03 的摘标记清理同一处 `finally`）；
  ② 明确「取消批次不产汇总」并在 `docs/frame/agent.md` 与 docstring 写明。**S03 必须择一并落判据**，不得留悬空。
- `Decision: 2026-11-29`（E81-S02 收口审查发现）E81-S10 的真机判据模式需区分两类行：`grep -ahE ' WARNING \[heagent\.agent\.auto_resume\] run_auto_resume '`
  自 S02 起会同时命中「逐 run 续跑公告」（含 `run_id=` / `resumed_from_iteration=`）与「收尾汇总行」（含 `candidates=`）
  ⇒ S10 的承兑判据按行内是否含 `candidates=` 分流，不得把汇总行当成第二次续跑。
- `Decision: 2026-11-29`（E81-S04 收口审查升层）**拒绝面词表由 6 条扩到 8 条**：只读重算入口带来的
  `already_resumed`（该 run 已续跑过）与 `not_closed`（快照仍是 RUNNING，尚未被 sweep 收尾）只由
  `judge_closed_auto_resume` 产出，`judge_auto_resume` 与既有 6 条取值**逐字未变**（`git diff` 已核）⇒
  不触及 Boundaries 的「不改 6 条 `judge_*` 拒绝理由」。两个新值已同批进 `docs/frame/agent.md` 的拒绝面枚举
  （跨产物守卫 `test_documented_reject_reasons_match_the_code` 要求逐项相等）。`docs/frame/agent.md` 因此进入
  81.3 与 81.4 的 `write_set`（各改一类枚举项），81.9 只做其余文档同步、不再动枚举。
- `Decision: 2026-11-29`（E81-S05 开工前）**判据路径订正 + write_set 追加**：票面 `verify` 写的
  `tests/cli/test_http_embed.py` 在仓里不存在（`ls tests/cli/` 只有 `test_port_finder.py` / `test_runs_cmd.py`），
  真实覆盖 `EmbeddedHttpService` 生命周期的是 `tests/test_cli_http_lifecycle.py`。处置 = 判据改跑
  `pytest tests/test_auto_resume_drain.py tests/test_cli_http_lifecycle.py -q`，并把后者追加进 81.5 的
  `write_set`（只许追加调用点用例）。属**判据路径笔误**，不改语义、不触 Boundaries。
- `Decision: 2026-11-29`（E81-S05 收口审查升层）**GUI 退出路径补漏 → 追加 E81-S11**：`heagent gui`（Textual）
  同样经 `init_new_run` → `_schedule_auto_resume` 派生后台续跑任务，却既不经过 `EmbeddedHttpService.close()`
  也不经过 `_serve_web` ⇒ 81.5 的两个调用点覆盖不到它，退出时任务随事件循环关闭被硬杀（下一进程会再续一遍
  同一 run = A82② 原形状）。按闭环标准走本 epic 层追加 entry（`after=[5]`，`pr-11`），不在 81.5 内越界改
  `gui/`（不在其写集）。
- `Decision: 2026-11-29`（E81-S06 实现期）**跨进程锁的三条形态选择**：① **粒度按 run**
  （`<AUTO_RESUME_LOCK_DIR>/auto_resume-<run_id>.lock`）—— 临界区含分钟级的 `resume()`，整批一把锁会让
  一条慢续跑把别的 run 一起挡掉；② **锁根 cwd 锚定** `Path(".heagent")`（与 `goal/mutex.py` 的
  `.heagent/goal.lock` 同口径），刻意不去猜 runs 目录（`RunStore` 无公开路径访问器），代价写明为
  「跨 cwd 但共享 runs 目录的两进程不共享此锁」；③ **锁内二次确认用 `judge_closed_auto_resume`**，
  不用 `judge_auto_resume` —— 后者靠「不在 sweep 清单里」承载三信号、不读盘上痕迹，实测因此把同一 run
  续了两遍（判据 2 转红）。超时 5s：被挡方是后台任务，快速失败后下一批 sweep 再扫。
- `Decision: 2026-11-29`（E81-S06 越界）**拒绝面枚举同批落地**：新常量 `REASON_CROSS_PROCESS_CLAIMED`
  必须与 `docs/frame/agent.md` 的枚举同批（`test_documented_reject_reasons_match_the_code` 要求逐项相等），
  故 `docs/frame/agent.md` 进入 81.6 的 `write_set`（81.3 / 81.4 同先例），81.9 不再动枚举。
- `Decision: 2026-11-29`（E81-S07 开工即裁定）**暂不实现，置 `blocked` 等形态裁决**：票面的 workspace 闸门与
  触发点自相矛盾 —— 续跑的唯一触发点是前台 run 的 `init_new_run`，此时该前台 run 必然在执行中 ⇒ 严格实现
  「前台 run 已在同一 workspace 执行则不并发进入」会让 `resume` 档**永远** `workspace_busy`（实测
  `test_auto_resume_failure_does_not_disturb_the_new_run` 转红 = 自动续跑整体失效）。两选项已写进
  `story-e81-s07-run-workspace-a79-plan.md`：**A** 豁免触发本次 sweep 的那个 run（改动小、但 R2 字面仍被
  违背）；**B** 把续跑排到触发 run 结束之后（真正串行，需把 `write_set` 扩到 `run_lifecycle.py` 的终结三处
  与可能的 `loop.py`，属重切）。源码改动已全部回退（工作树 = `42e41128` 干净态）。
- `Decision: 2026-11-29`（连带影响）81.9 的 `after=[4,6,7,8]` 含 81.7 ⇒ 81.7 未解除前 81.9 / 81.10 不可达；
  81.8（A80 会话语义）与 81.11（GUI 退出 drain）不依赖 81.7，**可以先做**。
- `Decision: 2026-11-29`（E81-S08 复核结论 + 形态裁定）**A80 取形态②「续跑不拥有会话文件」**：复核实测
  `AgentLoop.resume()` / `resume_stream()` 调 `run(...)` / `run_stream(...)` 时**不传** `session_id` ⇒
  `persist_and_cache` 的 `if loop.session and session_id` 恒假 ⇒ 默认路径**不写**会话（`SessionStore.save` 零调用、
  会话文件逐字节不变）⇒ 台账原描述的「`save(base=None)` 整份覆盖」在默认路径**不可复现**；残存风险只剩
  「调用方同时给 `session_id` 与 `_resume`」一个方向（实测该组合确会整份覆写、既有轮次消失）。裁定不做形态①
  （让续跑写会话、按 run 段追加）：那要在**全 run 共享**的持久化主路径上新机件，风险与收益不匹配，且会让
  `docs/frame/agent.md` 的 clone 理由句变假。②的落点是**入口**唯一 fail-closed 屏蔽
  `run_lifecycle.mask_session_id_on_resume()`（`run()` / `run_stream()` 对称接线：屏蔽「续跑 + `session_id`」
  并存并留一条 WARNING），`persist_and_cache` 在续跑路径因此永远拿不到 `session_id` ⇒ 整份覆写在续跑路径
  **结构上不可达**；克隆的 `session=None` 是第二道（挡住「后台写掉前台正在进行的会话」）。判据 =
  `tests/test_agent_loop.py::TestResumeOwnsNoSessionFile` 三例（resume 不写会话 + `run` / `run_stream` 各一例屏蔽，
  另含「默认续跑零 WARNING」与「快照 `final_answer` 可定位续跑内容」）+ `tests/test_auto_resume_visibility.py::test_auto_resume_owns_no_session_file`。
- `Decision: 2026-11-29`（E81-S08 越界裁定）**`src/heagent/agent/auto_resume.py` 与 `docs/frame/agent.md` 进 81.8 的
  `write_set`**：本 entry 的复核证伪了 `clone_loop_for_resume` 里「resume 路径以 `save(base=None)` 整份覆写会话文件
  （既有缺陷，台账 A80）」这句（默认路径零写），而唯一能改它的 81.6 已 `built`（写集窗口关闭）；`agent.md` 的
  clone 行、「续跑内容的落点」段与已知缺口 A80 句同属 R3「若不写须在文档写明」半边。故两者按宿主裁定越界落地
  （`auto_resume.py` **仅注释订正**、`agent.md` **仅那三段**），81.9 只做一致性复核 + 台账 A80 改写（其描述已补 A80 口径）。
- `Decision: 2026-11-29`（E81-S11 收口）**GUI 退出面 drain 落地 = 两处钩子 + 一处刻意重复的 fail-safe 包装**：
  `gui/app.py::action_quit`（主路径，`super()` 之前）+ `on_unmount`（兜底，Textual 1.0 的 `_shutdown()` 会
  **await** `Unmount` 事件，实测证据在 plan 的「钩子选择」表）；包装与 `cli/http.py::_drain_auto_resume_tasks`
  同形是**刻意重复**（抽公共要么造成 gui↔cli 横向入口依赖、要么把关停语义下沉进 agent 层）；有界预算不另设，
  唯一真源仍是 `run_lifecycle.drain_auto_resume_tasks` 的 `timeout=5.0`。判据 = `tests/test_gui_auto_resume_drain.py`
  4 例（drain 到终态 / 无任务静默幂等 / `App.exit()` 路径由 `on_unmount` 兜住（spy `calls == ["drain"]`）/
  drain 抛错不阻断退出）。三条注入反证全红后逐字节复原。
- `Decision: 2026-11-29`（E81-S11 收口审查升降层）① **A82 闭合口径订正**（M2）：drain-only 形态下被中断的续跑
  快照**仍是 RUNNING**（取消分支只 `raise`，写终态在 sweep 侧）⇒ 台账口径只能写「不留 pending 任务 + 不产生
  第二次执行，快照仍 RUNNING 由下一进程 sweep 收尾」，**不得**写「退出中途不留 RUNNING」；② **81.9 依赖与文档面**
  （M3）：81.9 的 `after` 加 `11`，description 点名 drain 的**三个入口**（`cli/http.py::_serve_web` /
  `EmbeddedHttpService.close()` / `gui/app.py::action_quit` + `on_unmount`）；③ **新缺口登记（类别 = 待用户裁决）**：
  GUI 的手动续跑 `gui/screens/runs.py:140`（`_pending_resume`）与前台 `gui/screens/chat.py:188/244`
  （`_pending_submit`）**都不进** `_AUTO_RESUME_TASKS`，退出时不被 drain —— 它不属 R4 字面（R4 只覆盖后台续跑任务），
  且「GUI 退出是否应等前台 run 收尾」是设计裁决（`bridge.cancel()` 已取消前台 task，只是不 await；不 await 的后果
  与崩溃同形，由下一进程 sweep + 跨进程 claim 兜底）⇒ 交用户裁决，81.9 在台账开新 A 号（取全局最大号 + 1）承接。
- `Decision: 2026-11-29`（**用户裁决，原话「1 b」**）81.7 取**形态 B（真正 run 串行）**：`mode=resume` 时
  `init_new_run` 的 sweep 结果只挂起（`loop._pending_auto_resume`），投递点移到 run 终结侧
  （`execute_run` / `stream_run` 的 `finally`，`persist_and_cache` 与释放 workspace 锁之后）；workspace 粒度
  互斥用 `.heagent/workspace-<sha256(workspace_root)[:16]>.lock`，**前台 run 非阻塞持有**（拿不到照常跑，
  绝不排队）、**续跑整批非阻塞尝试**（拿不到记 `workspace_busy` 跳过）。`report` 仍即时扫、`off` 档不挂起
  不取锁 ⇒ 两档零行为变化。票面 `description` / `verify` / `write_set` 已按 B 重写（`write_set` 增
  `loop.py` 与 `docs/frame/agent.md`），属 Step 06 重切 + 用户重新审批；判据必须含**时序断言**（续跑公告在
  触发 run 结束之后才出现），不能只断言 `workspace_busy` 不出现。
- `Decision: 2026-11-29`（**用户裁决「其他按你」**，宿主裁定 GUI 前台/手动续跑缺口）**不扩 drain 面**：
  `gui/screens/runs.py::_pending_resume` 与 `gui/screens/chat.py::_pending_submit` 不进 `_AUTO_RESUME_TASKS`
  是**设计如此**（`bridge.cancel()` 只取消不 await ⇒ 退出与崩溃同形，由下一进程 sweep + S06 跨进程 claim
  兜底；把前台 run 纳入退出等待会让 ctrl+q 最长等一个 run 的时长）。台账口径 = 81.9 开新 A 号登记为**已知缺口**
  （非活动缺陷），不新开 entry / epic。
- `Decision: 2026-11-29`（E81-S07 收口审查升降层）① **闸门忙必须回灌**（H1）：`AutoResumeScanner` 增
  `requeue` 回调，`_build_scanner` 装配成 `loop._pending_auto_resume.extend`；不回灌 = 候选永久丢失
  （本进程 sweep 有单闸、快照已 FAILED ⇒ 下一进程也收不到）。② **取锁移进 `try`**（H2）：取消落在抢锁
  await 上时 `finally` 三步仍须执行（会话落盘 / 终态写入 / 投递）。③ **流式入口补判据**（M1）：交互 CLI 与
  GUI 走 `run_stream`，且它按名 import ⇒ 只在 `run_lifecycle` 打桩覆盖不到，新增
  `test_stream_run_delivers_after_release_too`。④ **短命入口缺口登记**（H1 残余）：一次 `heagent run` 进程
  收尾会取消刚投递的批次 ⇒ 自动续跑在单次入口**不生效**，长生命周期进程不受影响；81.9 记为已知缺口
  （补救 = 只读重算入口 `heagent runs auto-resume`），E81-S10 的真机承兑**不得依赖单次 `heagent run` 触发**，
  要用 daemon 侧 sweep。⑤ 锁根 cwd 锚定的边界（同机不同 cwd 两把文件）已写进 `workspace_lock_path` docstring
  与 `docs/frame/agent.md`；互斥**单向**（批次不撞前台、前台可闯批次）同处成文。
- `Decision: 2026-11-29`（**用户裁决「2」= 重切为机器可承兑形态**）**S10 由真机 `hitl` 降级为端到端机器承兑**：
  原票面要求宿主写 `.env`、**重启 daemon**、并以两个长生命周期入口的人工作业撞出「两个进程都读到 RUNNING」的
  窗口 —— 这三个前提都在 agent 之外，使整条 epic 卡在一道不会自行消解的门上（第七/八轮起手取证均确认半场未执行）。
  重切后：`hitl: false`、`write_set = ["tests/test_auto_resume_end_to_end.py"]`、判据 = 真配置 + 真
  `AgentLoop.run()` 全链路（sweep → 形态 B 挂起 → `finally` 投递 → claim → `resume()`）的单进程公告/汇总行/终态/
  标记四条断言 + **两个真子进程**「后起进程零续跑、全局恰一条公告」+ `report`/`off` 两档零执行。
  **争用 reason 面刻意不在本票重复**（`cross_process_claimed` / `workspace_busy` 的确定性判据住
  `test_auto_resume_claim.py` / `test_auto_resume_workspace.py`）；真机双入口承兑作为**外部前置**写进
  `brief.md`「延期项」，不阻塞 Step 08 放行。理由与判据面见 `tickets/story-e81-s10-plan.md` 的「为什么改」节。
- `Decision: 2026-11-29`（E81 收口三审落改）**规格字面按既有 Decision 订正，不改交付范围**：Outcome 与 R4 原写
  「退出中途不留 RUNNING」，与 Notes 的 S11 收口 Decision（drain-only 形态下被中断快照仍是 `RUNNING`）自相矛盾 ⇒
  统一为「不留 pending 续跑任务 + 不产生第二次执行」。属口径订正（实现与判据都未变），不触 Boundaries。
- `Decision: 2026-11-29`（E81 收口三审镜头三 F1）**额度与占位拆成两份状态**：`AUTO_RESUME_MAX_PER_PROCESS`
  只按 `_RESUMED_RUN_IDS`（`resume()` 真被调用的那一刻）计数；`_ATTEMPTED_RUN_IDS` 继续承载「本进程不再尝试这条
  run」（INV-7 不重试）。旧形态把两者合一 ⇒ 一条被别进程占住的 run（`cross_process_claimed`）白烧掉本进程唯一额度，
  后续候选全落 `max_per_process` 且不回灌 ⇒ 候选永久丢失。判据 =
  `tests/test_auto_resume_claim.py::test_a_claimed_run_does_not_burn_the_process_budget`。
- `Decision: 2026-11-29`（E81 收口三审镜头三 F3）**盘面过滤下沉到扫描层**：`_judge_into` 在
  `judge_auto_resume` 之后过一道 `_downgrade_when_trace_present`（标记真值或 `resumed_from_iteration` 键存在 ⇒
  `already_resumed`）。判定器本身**未改**（AD-80-1 的「不读盘上痕迹」纯函数契约保持），改的是「清单 + 盘面」的汇合点
  ⇒ `report` 与 `resume` 两档对同一条 run 结论一致。判据 =
  `tests/test_auto_resume_scan.py::test_report_and_resume_modes_agree_on_a_traced_run`；连带订正
  `test_auto_resume_visibility.py::test_failed_auto_resume_prefixes_error_and_is_not_retried` 的期望 reason
  （`already_attempted` → `already_resumed`，两档同源的必然结果）。
- `Decision: 2026-11-29`（E81 收口三审镜头二 #11 / 镜头三 F2 / 镜头二 A-1、A-2）**判据面四处补齐**：
  ① `tests/cli/test_runs_cmd.py::_fingerprint` 改 `rglob`（原 `glob("*")` 对 `tmp_path/runs/` 恒返回 `{}` ⇒
  「只读不写盘」自证恒真，A83 的闭合证据链因此断过）；② `runs_cmd._snapshot_paths` 每份快照只 `stat` 一次
  （排序键不再二次 stat，否则 prune 在窗口里删档会让异常逃出、破坏 0/2 退出码契约）；③
  `EmbeddedHttpService.close()` 与 `_serve_web` 的 drain 移进 `finally`（关停链任一步抛错也不跳过后台续跑收尾）；
  ④ 补 `OSError` 在「锁已拿到」分支的判据（`resume()` 抛 `OSError` ⇒ `resume_failed` + 摘标记 + 加前缀，不记成
  `cross_process_claimed`）。四条均带注入反证（见 `-review.md` 的注入表）。
- `Decision: 2026-11-29`（**Step 06 重切回写票面**，用户裁决「3 4」）**E81-S05 的 `verify` 路径就地回写**：
  `tests/cli/test_http_embed.py`（仓里不存在）→ `tests/test_cli_http_lifecycle.py`（真实覆盖 `EmbeddedHttpService`
  生命周期的那份，原已追加进 `write_set`）。三条编号判据（cancelled 且集合为空 / 有界返回未完成数 + WARNING / 空集合
  返回 0）与 `description` / `covers` / `after` / `write_set` **逐字未动** ⇒ 属路径笔误订正，不放宽判据；动机是只读
  `/loop review` 的 L1（票面与实跑判据不一致，且票面本身没有指向订正的指针）。
- `Decision: 2026-11-29`（E81 收口三审镜头三 F5、F6 + 镜头一 F3）**CI 与台账面**：`coverage` job 的安装加 `gui` extra
  （GUI 退出 drain 的 4 例原在 CI 恒 `importorskip` 跳过）；短命入口缺口登记 **A86**（`active`，需裁定「单次入口应续」
  还是「不适用」）；「取消过的 run 此后不再自动续」（`resumed_from_iteration` 保留 ⇒ 盘面判 `already_resumed`）
  写进 `docs/frame/agent.md` 已知缺口段。
