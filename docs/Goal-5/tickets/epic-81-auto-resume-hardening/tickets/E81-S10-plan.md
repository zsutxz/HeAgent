---
title: "E81-S10 · 端到端承兑（单进程真链路 + 双真进程唯一性）"
ticket: 10
ref: 81.10
code: E81-S10
epic: epic-81-auto-resume-hardening
risk: low
hitl: false
covers: ["R1", "R2"]
baseline_revision: 6fec4352e8a84b0fb36ddde0b5a3f742f5e8e327
status: done
---

# E81-S10 · 端到端承兑（单进程真链路 + 双真进程唯一性）

本 entry 原为**真机双进程承兑**（`hitl: true`：宿主置 `.env`、重启 daemon、人工制造并发窗口）。2026-11-29
用户裁决「重切为机器可承兑形态」后改写为：在真配置 + 真 `AgentLoop.run()` + 真 `RunStore` + 真锁的前提下，
用**四条可在 CI 里跑的判据**承兑同一个目标 —— 「同一 run 最多被续一次」。

## 为什么改（重切依据）

- 真机承兑的三个前提都在 agent 之外：`.env` 写入、**重启宿主 daemon**、两个长生命周期入口的**人工时序**。
  它使整条 epic 卡在一道永不自动消解的 `hitl` 门上（第七/八轮起手取证均确认半场未执行）。
- 承兑目标本身是机器可判的：要观察的是**公告条数、汇总行、快照终态、标记摘除**，与"哪台机器"无关。
- 保留真机面的价值仍在，但它是**外部前置**（见 `docs/Goal-5/brief.md`「延期项」），不阻塞本 goal 放行。

## Tasks & Acceptance

- [x] **T1 建立端到端判据文件** `tests/test_auto_resume_end_to_end.py`：真配置（env → `effective_mode`）+ 真
      `AgentLoop.run()` + 真 `RunStore`（tmp）+ 真锁根（tmp）。
- [x] **T2 单进程真链路**：`init_new_run` sweep 收尾陈旧种子 → 形态 B 挂起 → `execute_run` 的 `finally` 投递 →
      claim 锁 → `resume()`。断言逐 run 公告恰一条（含 `resumed_from_iteration=2`）、汇总行
      `executed=[<run_id>@2]`、种子终态 `completed`、`resumed_from_iteration` 保留、`auto_resume` 标记已摘、
      runs 目录不为续跑另开 run。
- [x] **T3 双真进程**：两个 `subprocess` 各跑真 `loop.run()`，共享 runs 目录 + 共享 cwd 锁根 + 同一 workspace；
      后起的第二条在「种子已被收尾」的窗口里起 ⇒ 跨进程合计恰一条公告、它零续跑、无争用行、种子不被续跑第二次。
- [x] **T4 两档零执行**：`report` 在真链路上只出一条 `candidates=` 清单行、种子仍 `failed`；`off` 零
      `run_auto_resume` 行，且**run 中途**断言 `loop._pending_auto_resume == []`（事后看永远是 `[]`，因为
      终结侧投递会取空清单 —— 这条是 entry 级审查 M1 指出的写法错误，已改）。
- [x] **T5 闸门忙回灌后重投递**：外部占着 workspace 锁 ⇒ 整批 `workspace_busy` ⇒ 候选经**生产**
      `_build_scanner` 的 `requeue` 闭包回灌 `loop._pending_auto_resume` ⇒ 锁放掉后的下一次投递真续一次。
      这条是那条闭包的**唯一**判据（既有 workspace 用例自带 `requeue` 回调，改空操作时全仓仍绿 —— entry 级审查 M4）。
- [x] **T6 前台失败仍投递**：provider 抛错 ⇒ `execute_run` 的 `finally` 仍投递挂起批次（种子已 FAILED，下一进程
      sweep 只认 RUNNING ⇒ 不投递就是永久滞留 —— entry 级审查 M5）。

**不做**（拒绝范围蔓延）：

- 不重复覆盖 `cross_process_claimed` / `workspace_busy`：这两个 reason 要有**确定性**判据只能靠"持有锁 / 持有
  workspace 锁"，那两条已住 `tests/test_auto_resume_claim.py`（含真两进程 + 文件锁）与
  `tests/test_auto_resume_workspace.py`（含时序判据）。「两个真机进程都读到 RUNNING 再抢同一把锁」只能靠时序撞，
  放本票就是 flaky 测试。
- 不新增/修改 `src/` 代码：本票只做承兑，判据若暴露缺陷，按显性失败 `mark blocked` 另立修复票。

## Code Map

| 面 | 位置 | 说明 |
| --- | --- | --- |
| 被测链路 | `agent/run_lifecycle.py::init_new_run` / `_deliver_pending_auto_resume` / `execute_run` | sweep → 挂起 → finally 投递 |
| 扫描器 | `agent/auto_resume.py::AutoResumeScanner` | claim 锁 + workspace 闸门 + 公告/汇总行 |
| 锁根 | `auto_resume.AUTO_RESUME_LOCK_DIR`（cwd 相对 `.heagent`） | 子进程靠 `cwd` 共享同一把锁 |
| 判据 | `tests/test_auto_resume_end_to_end.py` | 4 例（A/B/C/D） |

## Verification

```bash
# 本票判据（6 例）
.heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_end_to_end.py -q
# 相邻回归（9 文件，含本票）：争用面 / workspace 面 / 扫描器 / 可见性 / 取消 / 契约 / drain / 陈旧收尾
.heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_end_to_end.py \
    tests/test_auto_resume_claim.py tests/test_auto_resume_workspace.py tests/test_auto_resume_scan.py \
    tests/test_auto_resume_visibility.py tests/test_auto_resume_cancel.py tests/test_auto_resume_contract.py \
    tests/test_auto_resume_drain.py tests/test_run_store_stale_running.py -q
```

结果（2026-11-29 宿主实测）：本票 **6 passed**；上面 9 文件合计 **96 passed**（16.5s）。

注入反证（五条全红，`src/heagent/agent/run_lifecycle.py` 逐字节复原后转绿）：

| # | 注入 | 实测 |
| --- | --- | --- |
| 1 | `_deliver_pending_auto_resume` 直接 `return`（不投递） | **4 failed**（A / B / E / F） |
| 2 | 投递挪回 `init_new_run`（形态 B 破坏） | **2 failed**（A / E）；**竞态注入**，存在 `requeue` 假绿分支 ⇒ 确定性兜底住 `test_auto_resume_workspace.py` 的时序判据 |
| 3 | `_schedule_auto_resume` 的 `report` 分支改走 `submit` | **1 failed**（C：`submit` 在 `mode != resume` 处早退 ⇒ 清单行彻底消失） |
| 4 | `init_new_run` 的 `if mode == "resume"` 改 `if True`（off 档也挂起） | **1 failed**（D：run 中途 `_pending_auto_resume` 非空） |
| 5 | `_build_scanner` 的生产 `requeue` 闭包改空操作 | **1 failed**（E：候选永久丢失） |

说明：`off` 档「不构造扫描器」这一条**不由本票守**（`_schedule_auto_resume` 去掉 `off` 早退后 D 仍绿，因为
`submit` 在 `mode != resume` 处再兜一层）—— 它住 `tests/test_auto_resume_scan.py`。

## Implementation Notes

### 本轮实测（2026-11-29，宿主亲跑）

| 命令 | 结果 |
| --- | --- |
| `pytest tests/test_auto_resume_end_to_end.py -q` | **6 passed**（6.0s；A 单进程 / B 双真进程 / C report / D off / E 回灌重投递 / F 前台失败仍投递） |
| 上面 9 文件相邻回归 | **96 passed**（16.5s） |
| `ruff check` / `ruff format --check`（本票文件） | `All checks passed!` / `1 file already formatted` |
| 文档与台账守卫（`docs_links` / `deferred_id_registry` / `deferred_ledger` / `frame_index_contract` / `architecture_contracts`） | **66 passed**（16.9s） |

注入反证的实测表在 `## Verification`（五条全红）。复原方式：注入脚本按 `sha256` 校验字节一致；本轮两次
复原撞上 9p 的 `OSError [Errno 22]` / 一次脚本超时，已 `git checkout -- src/heagent/agent/run_lifecycle.py`
归位并复跑确认（提交前 `git status` 显示 `src/` 无残留改动）。

### entry 级收口审查（只读子会话 + 宿主串行核验）

结论 = **有条件通过**：C0 / H0 / **M5** / L6 / Info0。五条 Medium 全部**当轮落改**，Low 全部落改或写明理由，
未闭合 **0**。

| # | 发现（`文件:行`） | 处置 |
| --- | --- | --- |
| M1 | A 例在 `_wait_for(公告)` 后同步断言汇总行与终态 ⇒ 假红面（公告在 `resume()` 之前、汇总行在批次收尾） | **落改**：改为 `_wait_for("candidates=")`；终态断言移到等待之后 |
| M2 | 票面 verify 第 ③ 条「去掉 `report`/`off` 早退 ⇒ C 与 D 红」的 **off 半句不成立**（`submit` 在 `mode != resume` 再兜一层） | **落改**：verify 改写为五条注入、off 早退明确交由 `test_auto_resume_scan.py` |
| M3 | plan 把「投递挪回 `init_new_run`」记为确定性红，实为竞态、存在 `requeue` 假绿分支 | **落改**：`## Verification` 注明「竞态注入」，确定性兜底指向 `test_auto_resume_workspace.py` 的时序判据 |
| M4 | `run_lifecycle.py:101-104` 的生产 `requeue` 闭包**无任何判据**（既有 workspace 用例自带回调）⇒ 改空操作时全仓绿 | **落改**：新增 E 例 + 注入 5 |
| M5 | `execute_run` 的**失败路径投递**无判据（A 例只走成功路径） | **落改**：新增 F 例 |
| L1 | B 例「无 `cross_process_claimed` / `workspace_busy`」恒真 | **落改**：注释写实「证明空 sweep 不复生已收口的 run，不证明 claim 锁挡住了谁」 |
| L2 | `resumed_from_iteration` 可在 `resume()` 未完成时即绿 | **落改**：注释标注「不独立成立，靠『标记已摘』兜住」 |
| L3 | report 例的「无标记」近似恒真 | **落改**：注释标注冗余与保留理由 |
| L4 | 只断言公告里的重放起点，不断言真实重放起点 | **不落改**（已声明）：真实重放起点由 `test_session_resume` / `resume_runtime` 的既有判据覆盖；本票目标是「续一次」，不是「续得对」 |
| L5 | plan 三处不自洽（94 数字不可复现 / 注入 3 vs 4 / 措辞） | **落改**：`## Verification` 与本节数字全部按本轮实测重写 |
| L6 | 子进程 `PIPE` 在 `wait()` 之后才读，失败路径可能互锁 | **落改**：改 `communicate()` |

### 未覆盖面（有意，且已声明）

- **真机双入口承兑**（`.env` + daemon 重启 + 两个长生命周期入口的人工时序）→ `brief.md`「延期项」，类别 = 外部前置。
- **争用 reason**（`cross_process_claimed` / `workspace_busy`）→ 住 `test_auto_resume_claim.py` / `test_auto_resume_workspace.py`
  的确定性判据；本票 B 例只断言「后起进程零续跑、无争用行」，不重复覆盖它们的判据形态。
- **`stream_run` 真链路** → 住 `test_auto_resume_workspace.py::test_stream_run_delivers_after_release_too`（替身探针）。
- **`off` 档不构造扫描器** → 住 `test_auto_resume_scan.py`。

> **后续加固（2026-12-01）**：单次入口的收尾链已由 `run_lifecycle.settle_after_close()` 统一
> （`close(drain_auto_resume=False)` → `announce` → `settle_auto_resume_tasks()` → 打断兜底）；
> 其中 `settle_auto_resume_tasks()` 自 `0b084d63` 起每轮 `asyncio.wait` 后重取快照，续跑自身派生的
> 新批次也会被等到。四个 `fix(e81)` 提交（`b5f0066a` / `b214d2ab` / `fc6ac862` / `0b084d63`）的逐条记账
> 见 `docs/Goal-5/progress.md` 的 **2026-12-01 记录 · 83.1**（同日另有 8 条 2026-12-01 记录，按 `83.1` 认这一条）。
> **原文不删不改**：本 plan 里的判据数字属放行时的快照，现行计数以该记录为准。
