---
type: retrospective
code: E81
epic: epic-81-auto-resume-hardening
date: 2026-11-29
---

# E81 · 自动续跑残余风险闭合 —— 回顾

## 一、这一轮到底交付了什么

E80 把「崩溃后自动续跑」做成默认关、首期 `report` 的一档能力，并在收口三审里把**不修**的两条风险与三审新发现的
三条缺口登记为台账 A79 / A80 / A82 / A83 / A84。E81 把这五条从「登记」推到「闭合」，共 11 条 entry：

| ref | 主题 | 收口形态 |
|-----|------|----------|
| 81.1 | A84 顺序依赖 | `close_stale_runs_once()` 提到 `prune_runs_once()` 之前 |
| 81.2 | A83① `resume` 档可见性 | 收尾一条与 `report` 档同形的汇总 WARNING（含 `executed` / `skipped`） |
| 81.3 | A82① 取消面 | 取消分支 shield 摘标记 + 补发 `cancelled=true` 汇总行 |
| 81.4 | A83② 只读重算 | `heagent runs auto-resume`（零写盘 / 零执行 / 零事件）+ `judge_closed_auto_resume` |
| 81.5 | A82② 退出 drain | `drain_auto_resume_tasks(timeout=5.0)` + `_serve_web` / `EmbeddedHttpService.close()` 两入口 |
| 81.6 | A79 上半 | 按 run 的跨进程 claim 锁（`cross_process_claimed`） |
| 81.7 | A79 下半 | 形态 B：sweep 只挂起、run 终结侧投递、workspace 闸门 + 回灌 |
| 81.8 | A80 会话语义 | 形态②「续跑不拥有会话文件」：入口 `mask_session_id_on_resume` + 克隆 `session=None` |
| 81.9 | 文档与台账 | frame 页机制成文 + 五条台账闭合 + 新开 A85 |
| 81.10 | 端到端承兑 | 由真机 `hitl` 重切为机器承兑（单进程真链路 + 双真进程唯一性 + 两档零执行） |
| 81.11 | A82② 补漏 | GUI 退出路径（`action_quit` + `on_unmount`）同样 drain |

## 二、这一轮真正难的三件事（下一轮别重复踩）

1. **「闸门」与「触发点」自相矛盾**（81.7）：续跑的唯一触发点是前台 run 的 `init_new_run`，此刻前台 run 必然在
   执行中 ⇒ 按字面实现 workspace 互斥会让 `resume` 档**永远** `workspace_busy`。处置 = 停下、`mark blocked`、
   把两种形态写进 plan 交用户裁决（形态 B：延后到 run 终结侧投递），**没有**用临时方案绕过。
2. **顺序类不变量不能用「最终是否发生」测**（81.7 / 81.1）：投递只建 task，任务跑到时锁早已释放 ⇒ 调序注入假绿。
   正确形态 = 记录型替身在同一 tick 量「动作那一刻的状态」，或走真 `AgentLoop.run()` 启动路径。
3. **判据会被自己的工具调用污染**（80.7 / 80.10 遗留）：`grep run_auto_resume logs/*.log` 会把 shell 命令原文
   计数进去 ⇒ 判据改成带转义的精确模式（`grep -ahE ' WARNING \[heagent\.agent\.auto_resume\] run_auto_resume '`）。

## 三、三审记录

| 镜头 | 结论 | 发现计数 | 落改去向 | 未闭合 |
|------|------|----------|----------|--------|
| 一 · 规格对账（`bmad-code-review`） | 有条件的通过：R1/R2/R3/R5/R6 真交付，R4 字面按 S11 Decision 订正 | C0 / H0 / M0 / L4 | 3 已落改（epic 字面、frame 缺口段、投递 docstring）/ 1 判定非缺陷（三处汇总行） | **0** |
| 二 · 不变量与守卫反脆弱（宿主直审 + 6 条注入） | 通过：1 High + 4 Medium 全当轮落改 | C0 / H1 / M4 / L7 | 6 已落改（含只读自证与 drain `finally`）/ 6 判定非缺陷或已写明 | **0** |
| 三 · 三镜头对抗（`code_review`） | 通过：1 high + 4 medium 全当轮落改 | C0 / H1 / M4 / L9 | 8 已落改（含 CI `gui` extra、台账 A86）/ 5 判定非缺陷或未覆盖面 | **0** |

报告正本：`epic-81-auto-resume-hardening-review.md`（合并后 Critical 0 / High 2 / Medium 7 / Low 15，全部带去向后
未闭合 0）。注入反证 5 条实跑（额度 / 盘面过滤 / drain `finally` / 单次 stat / 只读自证双跑对照），全部「红 → 复原 → 绿」。

## 四、给下一位读者的三条口径

- **额度 ≠ 占位**：`AUTO_RESUME_MAX_PER_PROCESS` 只按 `_RESUMED_RUN_IDS`（`resume()` 真被调用）计数；被
  `cross_process_claimed` / `already_resumed` 挡下的候选不烧额度、可继续尝试后续 run。
- **两档同源**：`report` 与 `resume` 共用 `_judge_into` ⇒ 盘面痕迹过滤在这里统一生效。改任一档的判定都要看
  `tests/test_auto_resume_scan.py::test_report_and_resume_modes_agree_on_a_traced_run`。
- **单次入口不适用**（A86）：形态 B 的投递点在 run 终结侧，而单次 `heagent run` 进程随即退出 ⇒ 自动续跑只在
  长生命周期入口生效；清单可用 `heagent runs auto-resume` 随时重算。
