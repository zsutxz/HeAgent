---
title: "E81-S09 · 文档同步与五条台账闭合"
ticket: 9
ref: 81.9
code: E81-S09
epic: epic-81-auto-resume-hardening
risk: low
hitl: false
covers: ["R1", "R2", "R3", "R4", "R5", "R6"]
baseline_revision: eee71922fd71f1c3abbd5bc351786b119c72dccc
status: done
---

# E81-S09 · 文档同步与五条台账闭合

本 entry 是**文档 / 台账票**：不改任何 `src/` 代码，只把 E81 逐条交付的机制成文，并把 Epic 80 收口时登记的五条
活动项推到「有可复跑判据」的终态。它同时承接三个前置 entry 的口径裁决（S07 的形态 B、S08 的会话形态②、S11 的
「A82 只能写不留 pending」），所以写在这里的每一句都要能对回一条判据。

## Tasks & Acceptance

映射 R1–R6（本 epic 六条 Requirement 全部涉及台账/文档面）：A79 / A80 / A82 / A83 / A84 迁「闭合历史」，
S11 的 GUI 缺口开新号，机制成文进 frame 页。

- [x] **T1 `docs/frame/agent.md`**：`resume` 档收尾汇总行（S02 / A83①，含「按 `candidates=` 分流两类日志行」的承兑口径）·
      取消路径摘标记（S03 / A82①，含三件事、`shield` 理由、覆盖面窗口、判据三例）· 已知缺口段重述（A79 / A80 / A82 /
      A83 / A84 状态 + S11 的 GUI 前台/手动续跑缺口「不扩 drain、靠 sweep 兜底」）· 常数表补 `AUTO_RESUME_LOCK_DIR`
      / `AUTO_RESUME_LOCK_TIMEOUT`。
- [x] **T2 `docs/frame/engine.md`**：新增「全新 run 启动时的三段维护顺序」段（A84 / S01：收尾必须早于 run prune，
      含「prune 只看 mtime」「收尾刷新 mtime ⇒ 本次跳过」与去重门各自独立、判据路径）。此前该页只有一句「两种崩溃语义并存」。
- [x] **T3 `_bmad-output/open-items.md`**：A79 / A80 / A82 / A83 / A84 从活动表与速读节**同步删除**；新开 **A85**
      （`frozen`，类别 = **已知缺口**）承接 S11 的 GUI 前台/手动续跑不进 drain；四处计数同步（见下表 T3 行）。
- [x] **T4 `_bmad-output/retrospective-all-cycles.md`**：§三「本轮闭合」追加五行（A79 / A80 / A82 / A83 / A84），
      每行带 origin、闭合 entry ref、判据文件或命令，并额外写死三条**防误读**口径（A80 的原描述已被证伪 / A82 的 drain
      不保证「不留 RUNNING」/ A79 的两条残余边界仍写明接受）。
- [x] **T5 `_bmad-output/epic-overview.md`**：新增「1.5 Goal-5 epic 登记（E80 / E81）」两行表格（条目数、状态、goal 树），
      并说明状态真源永远是票树；同时改两处活动项计数（1.3 的路线图 hint 与 1.4 A 组标题）。
- [x] **T6 `_bmad-output/README.md`**：导航行的活动项计数与编号清单同步。

**不做**（拒绝范围蔓延）：

- 不改 `src/` / `tests/` / `tickets.toml` / `progress.md` / epic 主文件（归宿主）。
- 不新开 epic、不改任何 Requirement 或 `Done when`。
- 不动 `docs/framework.md` 的 §4.18（安全口径 canonical）/ §八 技术规范 / S-3 矩阵块（守卫钉死面）；
  frame 索引摘要行上一轮（S08）已含「自动续跑」，本轮不动。
- 不自造 A 号：新号按「**全部台账**出现过的最大号 + 1」取证（只挑活动表会撞已闭合号并让守卫判红）。
- 不把「frozen 的已知缺口」mix 进「闭合历史」：A85 是**已知缺口**，走活动表的 `frozen` 档；五条闭合项才进 §三。

## 台账改动清单

| # | ID | 处置 | 依据（判据指针） |
| --- | --- | --- | --- |
| 1 | A79 | 活动 → `retrospective-all-cycles.md` §三「本轮闭合」 | 81.6 / 81.7：`tests/test_auto_resume_claim.py`（两进程只续一次）、`tests/test_auto_resume_workspace.py`（时序 + 闸门） |
| 2 | A80 | 同上（**口径订正**：原「整份覆盖」在默认路径不可复现） | 81.8：`tests/test_agent_loop.py::TestResumeOwnsNoSessionFile`、`tests/test_auto_resume_visibility.py::test_auto_resume_owns_no_session_file` |
| 3 | A82 | 同上（**口径订正**：drain 不保证「不留 RUNNING」） | 81.3 / 81.5 / 81.11：`tests/test_auto_resume_cancel.py`、`tests/test_auto_resume_drain.py`、`tests/test_gui_auto_resume_drain.py`、`tests/test_cli_http_lifecycle.py` |
| 4 | A83 | 同上 | 81.2 / 81.4：`tests/test_auto_resume_visibility.py`、`tests/cli/test_runs_cmd.py` |
| 5 | A84 | 同上 | 81.1：`tests/test_run_store_stale_running.py::TestCloseStaleRunsOnce::test_sweep_before_prune_keeps_the_snapshot_alive` |
| 6 | **A85（新号）** | 活动表新增，`frozen`（**已知缺口**，非活动缺陷） | 81.11 收口审查 M1 + 用户裁决「其他按你」；epic Notes 的 S11 收口 Decision |

**A 号取证**：新号 = 全台账（`open-items.md` 活动表 + `retrospective-all-cycles.md` §三/§四 + `epics/*/deferred-work.md`）
出现过的最大号 + 1 ⇒ **A85**（历史最大为 A84）。四处计数字面：`open-items.md` 头部与速读节、`epic-overview.md`
两处、`_bmad-output/README.md` 导航行 —— **9 条 → 5 条**（`frozen` 3：A65 / A81 / A85；`active` 2：A55 / A67）。

## Verification

```
$ pytest tests/test_deferred_id_registry.py tests/test_deferred_ledger.py tests/test_docs_links.py tests/test_frame_index_contract.py tests/test_auto_resume_contract.py tests/test_comment_conventions.py -q
49 passed

$ mkdocs build --strict
exit 0 / 0 WARNING（日志 .heagent/tmp/Goal-5/81.9/mkdocs.log）
```

注：台账「活动表 ⇄ 速读节双向严格相等」与「四处计数字面」由 `tests/test_deferred_id_registry.py` 直接判；
`docs/` 全部同文件/跨文件锚点与 `docs/framework.md` 手写 TOC 由 `tests/test_docs_links.py` 判；frame 页归属由
`tests/test_frame_index_contract.py` 判；`docs/frame/agent.md` 的拒绝面枚举与代码常量逐项相等由
`tests/test_auto_resume_contract.py` 判。

## Implementation Notes

**注入反证**（改一处 → 跑守卫 → 立刻复原）：

| # | 注入 | 实测 | 复原后 |
| --- | --- | --- | --- |
| ① | 速读节删掉一条**仍活动**的 ID（A67） | `test_deferred_id_registry` 转红（双向严格相等：仅活动表有 = 未进速读） | 复原后 49 passed |
| ② | 活动表删掉一条**仍在速读**的 ID（A55） | 同上转红（仅速读有 = 已闭合却未迁 archive） | 复原后 49 passed |

两次注入都是「一行删除」级别，且注入前后对 `_bmad-output/open-items.md` 取 `sha256` 复核 —— 复原必须**逐字节**相同
（台账文件是活文档，不允许留下手工痕迹）。

**口径纪律**（本轮三条易误读处已写死进文档与 §三）：

1. A80 的「`session.save(base=None)` 整份覆盖」**在默认路径不可复现**（`resume()` 不传 `session_id` ⇒ 零调用）；
   闭合形态是「续跑不拥有会话文件 + 入口屏蔽并存组合」，**不是**「改写成按 run 段追加」。
2. A82 的 drain 只保证「退出时不留 pending 任务 + 不产生第二次执行」；被中断的续跑快照**仍是 `RUNNING`**
   （取消分支只 `raise`，写终态在 sweep 侧）⇒ 台账与 frame 页都**不得**写「退出中途不留 RUNNING」。
3. A79 的两条残余边界（互斥**单向**：批次不撞前台、前台可闯批次；锁根 **cwd 锚定**：同机不同 cwd 两把文件）
   是**写明接受**的，不随闭合消失。

**已知缺口（A85）为什么 `frozen` 而不是 `active`**：`bridge.cancel()` 只取消、不 `await` 前台 run；把前台 run 纳入
退出等待会让 `ctrl+q` 最长等一个 run 的时长。后果与「进程崩溃」同形（快照停 `RUNNING`），由下一进程 sweep +
跨进程 claim 兜底 —— 不重复执行、不残留 `auto_resume` 标记。故记「设计如此 + 恢复条件」，不记待办缺陷。

### entry 级收口审查（口径订正，2026-11-29 只读 review 补记）

结论 = **由 epic 收口三审统一覆盖，本票不单独成立审查记录**（如实记录，不补造 C/H/M/L 计数）。
理由与证据：① 本票实现子会话在写出台账与文档改动后超迭代上限（`Exceeded 60 iterations`），宿主接手时只补了 plan、
注入反证与门禁复跑，未再跑一次独立只读复审；② 本票交付面是文档与台账，其判据（守卫测试 + `mkdocs --strict` +
注入反证）已逐条实跑并在 `## Verification` 留痕；③ 收口级别的审读发生在
`tickets/epic-81-auto-resume-hardening/epic-81-auto-resume-hardening-review.md`（三镜头并行）与其回顾，本票涉及的
A79/A80/A82/A83/A84/A85 口径均在该报告的「落改清单」与 §三闭合记录里有去向，未闭合 0。
⇒ 读取本 plan 的后续会话不得据此认为「该票过了独立 entry 审查」。

## 未覆盖面

- **`docs/frame/agent.md` 与 `engine.md` 的完整性只由既有守卫覆盖**（锚点 / 索引 / 枚举一致性 / `mkdocs --strict`），
  没有「frame 页必须提到某个符号」这类反向判据 ⇒ 漏写一句机制不会被机器发现。
- **`_bmad-output/epic-overview.md` 的 1.5 表格与票树实时状态可能漂移**：本轮写的是「9 `built` + 81.9 in-progress +
  81.10 planned」，81.10 完成后需再改一行（归 Step 08 或后续 entry）。
- **A85 的关闭条件不可机器判定**（依赖用户是否要求「GUI 退出等前台 run 收尾」），属 `frozen` 的正常形态。
