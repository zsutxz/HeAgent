---
name: he-loop
description: 目标驱动开发（声明式 8 步工作流）：/loop 命令与多阶段大目标的触发与执行
triggers: [/loop, loop 工作流]
negative_triggers: [/goal, code review, 代码评审, 技能评审, 重构, refactor]
---

# /loop 工作流（目标驱动开发）

## 定位

- **适用**：多阶段目标（需求到交付）。只改一处、只答一问、只做一次探查不要启动工作流。
- **两份真源**：本文件 = 参数分派 + 执行总则；同包 `workflow.md` + `references/*.md` = 流程真源（8 步顺序、票树接口、
  各步验收、产物落点），章节落在哪个文件只认 `workflow.md` 的「文件地图」。本文件不复述流程细节。
- **状态**：`docs/current` 指针 + goal 目录（`brief.md` / `progress.md` / `tickets/` / `step-NN-*/`）。规划正本 = BMAD v7 票树，
  一律经 `.heagent/skills/bmad-agent-po/scripts/tickets.py` **带显式 goal 目录**读写；不产 `epics.md` / `sprint-status.yaml`。
- **无 CLI 强制**：`status` / `review` / `approve` / `reset` 由 agent 按契约执行，脚本只保证票树状态。
- **改本包正文**：必跑 `scripts/contract_check.py` 与 `scripts/selfcheck.py`，两个都 PASS 才算绿。

## 参数分派

`$ARGUMENTS` 由命令注入；无参数 = 打印用法与当前状态。

| 参数 | 动作 |
|---|---|
| `<目标描述>` / `new <描述>` | 跑 `scripts/new-goal.py <goal-id>` 建骨架，执行 Step 01 |
| `next` | 推进下一步；Step 07 取 `tickets.py next` 的 `ready_to_start` 组批（默认整批并行，不成批时串行） |
| `auto` | **goal 级自主模式**：从当前步连跑到 Step 08 放行与收口，跨 epic 不停；审批门与 `plan_checkpoint` / `done_checkpoint` 自动放行并记决策日志；每条 entry `built` 后过 entry 级收口审查（不过就落改重审，单条上限 3 轮），通过即提交、写交接块，然后在当前会话继续。停点只剩 `hitl`、Step 02 交互轮、审查回环超限 / 显性失败、goal 完成 |
| `status` | 读 `progress.md` + `tickets.py status/next` 报告进度 |
| `review [step]` | 只读审查状态与产物一致性（判据见「只读文档审查」），不推进、不改文件 |
| `pause` / `resume <回复>` | 置 paused / 记回答进决策日志与 `brief.md` 用户补充段，恢复等待项；Step 02 交互轮的回答也走这里（原话进 `step-02-brainstorm-options/report.md`） |
| `approve` / `reject <原因>` / `amend <补充>` | 处理审批门；Step 08 的 `approve` 还会逐条 `mark done` |
| `decisions` | 回显决策日志 |
| `reset` | 清除 current 指针（goal 目录保留） |

> `auto` **不是无人值守**：它只免「等人点头」，不免验收核对与门禁；本契约不使用 cron、不建任何自动 job。

## 执行总则

1. **先读后写**：每次调用先读 `docs/current`、`progress.md` 与 `tickets.py status/next`，再动手、再落盘；绝不凭记忆续跑。
2. **每步全新子会话**：用 `task_delegate`，正文 = 该步契约全文 + 输入产物路径。子会话默认不写盘（产物正文在回复里、由宿主落盘），
   **唯一例外**是 Step 07 的实现子会话按 `write_set` 写源码、测试与 plan；`progress.md`、`mark` 与提交只由宿主写。
   同 epic 成批时改用 `task_parallel`，一条 entry 一个子会话（见总则 12）。
3. **宿主验收与落盘**：按该步「验收核对」逐条核，`command:` 类核对亲自跑；产物由宿主写盘，核对结果写进 `progress.md`；
   未过按该步处置，不得静默放行。**先落盘再继续**。
4. **状态只经脚本**：entry 状态只经 `tickets.py mark <goal 目录> <ref> <status>` 写，不手改 frontmatter；
   票树有 `problems` / `drift` / `unknown` 时先修树再推进。
5. **冻结与重切**：不手改 `brief.md` 的「原始需求」段、已批准的 epic Requirements / `Done when`、
   plan 的 `<frozen-after-approval>` 段；要改走 Step 04 / 06 重切并重新审批。
6. **默认值优先**：契约、该步产物或上一轮呈报已给推荐项的，按推荐项执行并记「按默认值执行」；
   只有无人给过默认值的开放问题才停下问。
7. **只停真门**：`auto` 下只有四个停点（`hitl`、Step 02 交互轮、审查回环超限 / 显性失败、goal 完成）；
   非 `auto` 时另在审批门与 Step 08 放行处停。不因「顺便问一句」或已呈报未被反对的事项停。
8. **`done` 由人或 `auto` 写**：用户「继续 / 推进 / 按默认值 / `approve`」即视为对已呈报推荐项的放行 ⇒
   逐条 `mark done` 并记答复原文；未表态就停在门前，`done` 永不自行写。`auto` 下 Step 08 的放行自动发生
   （逐条 `mark done` + goal 置 `done` + 决策日志记一行）；`hitl` 不在自动放行之列。
9. **只读审查**：`review` 不委派实现型子会话、不改任何文件与状态；每条发现给位置、证据、严重度、处置。
10. **显性失败**：状态文件缺失/损坏、脚本非零退出、同一子任务连续两次失败 ⇒ 如实报告并停（状态置 `blocked`），不伪造进度。
11. **完成即提交、审查、交接（每条 entry 一次）**：每条 entry 置 `built` 后单独过「entry 级收口审查」
    （不过就落改重审）→ 按「完成即自动提交」提交该条 → **覆盖写**交接块（记该条结论与「宿主上下文水位」）
    并给出可复制的续跑指令 → 再跑同批的下一条或取 `tickets.py next` 的下一批。
    **清洁点是本条 entry，不是批末**：并行批逐条提交、逐条覆盖写，批末只把 `- 本轮结论` 换成整批结论。
    `auto` 下水位为「高」也照常推进下一条：agent 不能自己 `/clear`，也不得为等换会话而停，只在回复里给建议。
12. **同 epic 内默认成批并行**：声明齐全且过「七条件」的相邻 entry 用 `task_parallel` 同时实现；
    门禁、`mark`、提交、交接仍由宿主串行收口；声明缺失、写集相交、带门、跨 epic 一律 fail-closed 串行兜底。
13. **Epic 收口三审**：该 epic 全部 entry 达 `built` / `in-review` / `done` 后自动开跑，不呈报、不等确认；
    三镜头并行审读 → 合并落盘一份 `-review.md` → 串行验证与落改 → 回顾 → 提交。它与总则 11 的 entry 级审查是
    两件事，不能用一套顶替另一套；发现的去向按总则 14。
14. **发现必须三层闭环**：收口发现的默认去向是**解决**，不是登记——本 story 当轮落改 → 越界则走 Step 06 在本 epic
    追加 entry → 本 epic 追不下再在同一 goal 追加 epic；`brief.md`「延期项」只收出 goal 的三类（外部前置 /
    待用户裁决 / 真实联调与证据缺口）。epic 收口判据 = 三审报告每条发现都有去向且「未闭合 0」，Step 08 放行前
    再核一次延期项只剩三类；判定口径见「闭环标准」。
