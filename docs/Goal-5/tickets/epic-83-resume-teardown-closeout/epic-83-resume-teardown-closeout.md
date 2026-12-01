---
type: epic
code: E83
parent: brief
slug: epic-83-resume-teardown-closeout
covers: ["R1", "R2", "R3", "R4"]
sources: ["docs/frame/agent.md", "docs/Goal-5/progress.md", "src/heagent/agent/run_lifecycle.py"]
after: []
risk: low
refined: true
status: in-progress
---

# E83 · 自动续跑收尾链记账补齐与判据重整（settle_after_close）

## Description

E81 放行之后，单次入口（`heagent run`）的收尾链在四个 `fix(e81)` 提交里被连续加固，形态已从「入口层两步
`try/finally`」收敛成 `agent/run_lifecycle.py:205` 的 `settle_after_close()` 这一处**唯一真源**：

- `b5f0066a` 单次入口收尾兜底与显性失败收口 —— close 抛错仍要 settle（批次收尾优先于报告面），
  settle 成功才上抛 close 的原异常；双抛时先落 ERROR（显性失败，不许静默替换）。
- `b214d2ab` 收尾链健壮性五项收口 —— 调用点对齐 `cli/http.py` / `cli/interactive.py`，
  `docs/frame/agent.md` 同批；`tests/test_cli_http_lifecycle.py` 追用例。
- `fc6ac862` announce 兜底与 close 失败主因归属五项收口 —— `announce` 只做知会面（自身抛错记 WARNING、
  不拦收尾，计数为 0 不调用）；已有异常在途时主因归属不动，close 失败只落 ERROR。
- `0b084d63` settle 追新批次、close 早退按旗标补收 —— `settle_auto_resume_tasks()` 每轮 `asyncio.wait`
  之后重取快照，续跑自身派生的新批次也被等到（不追则被退出路径取消 = 作废形态）；
  `EmbeddedHttpService.close()` 早退按 `drain_auto_resume` 旗标决定是否补收。

现状 = 代码与 `docs/frame/agent.md:236` 已是新形态、判据已涨到 `tests/test_auto_resume_single_entry.py`
的 14 例，但 **Goal-5 侧零记账**：`docs/Goal-5/progress.md` 的决策日志仍把落改记成
「`cli/interactive.py::_run_single` 的两条收尾改 `try/finally`」（与现行代码**不同形**，该形态已被
`settle_after_close` 取代）；`E81-S05-drain-a822-plan.md`、`E81-S10-plan.md`、
`epic-81-auto-resume-hardening-review.md`、`step-08-system-integration-test` 报告**均无一条记载**这四个提交。
按「票树是唯一记账面」的纪律，缺记账等于交付物无出处：任何人照 `progress.md` 复述收尾形态都会复述错，
Step 08 的系统集成结论也读不到这轮加固。

## Requirements

- **R1**（← 信封 R19）单次入口收尾序只有一处真源 `run_lifecycle.settle_after_close`（`close(drain=False)` → `announce` → `settle` → 打断兜底），入口层不再有两步 `try/finally`（来源：`agent/run_lifecycle.py`、`cli/interactive.py`、提交 `b5f0066a` / `b214d2ab`）
- **R2**（← 信封 R20）四条失败路径显性化：close 抛错仍 settle（settle 成功才上抛 close 原异常）、announce 抛错只记 WARNING 不拦收尾、裸 `KeyboardInterrupt` / `SystemExit` 与 settle 被打断各自兜底有界 drain 后原样上抛、已有异常在途时主因归属不动（来源：提交 `b5f0066a` / `fc6ac862`）
- **R3**（← 信封 R21）`settle_auto_resume_tasks()` 每轮 `asyncio.wait` 之后重取快照 ⇒ 续跑自身派生的新批次也被等到；`EmbeddedHttpService.close()` 早退按 `drain_auto_resume` 旗标决定是否补收（来源：提交 `0b084d63`、`agent/run_lifecycle.py`、`cli/http.py`）
- **R4**（← 信封 R22）Goal-5 侧记账补齐：`progress.md` 一条 `2026-12-01` 记录（四提交短 sha + 现行收尾序 + 旧条为历史留痕不改写），81.5 / 81.10 的 plan、E81 `-review.md`、Step 08 报告各补指针；判据面实测入账（来源：`docs/Goal-5/progress.md` 原记的 `try/finally` 与代码不同形；三文件 50 passed）

## Outcome

Goal-5 的记账面与代码同形：`progress.md` 的决策日志有一条 2026-12-01 的留痕，写明四个提交短 sha 与现行
收尾序（close(drain=False) → announce → settle → 打断兜底），并明确 2026-11-30 那条 `try/finally` 记录是
**历史留痕、不改写原文**；81.5 / 81.10 的 plan、E81 的 `-review.md`、Step 08 报告各自有一条指针指到该留痕。
判据面复核后可直接引用一组实测数字（三个文件 50 passed、`test_auto_resume_single_entry.py` 14 例），
E81 的 entry 状态与 Requirements 不回退。

## Boundaries

- **不重开已放行的 E81**、不改其 Requirements 与 entry 状态（81.1–81.11 全部 `done` 不回退、不重跑收口三审）。
- **生产代码零改动**：四个提交已合入主线，本 epic 只补记账与判据重整；发现新缺口按新 epic / 新 entry 另立，
  不在本 epic 内改实现（也不借机重写 `settle_after_close`）。
- 不改 `docs/frame/agent.md` 已有正文（只允许在记账核对发现「文档与代码不一致」时就地订正该句）。
- 不动 `_bmad-output/open-items.md` 的既有条目状态（A86 已于 2026-11-30 订正）；不新开 A 号（本 epic 无新缺口）。
- 判据面只在「记账核对发现某条被加固的路径无用例」时追加，不重写既有 14 例、不改其断言口径。
- `Decision: 2026-12-01`（E83 三审落改，`auto` 自动放行 Step 04 重切）**本条 Boundary 追加一项**：三审镜头二/三
  实测「记账存在」零自动化守卫（删掉 `progress.md` 的 83.1 记录后所有测试仍绿、四份指针静默悬空）⇒ 允许在本 epic
  内追加**记账面交叉引用守卫**与**收尾序单点守卫**（新增判据文件，不改既有 14 例）。

## 已知的 Done when

- `docs/Goal-5/progress.md` 有一条 `2026-12-01` 记录：四个短 sha + 现行收尾序 + 「旧条是历史留痕不改写」
  三件事齐备，且不再把 `try/finally` 写成现行形态。
- `E81-S05-drain-a822-plan.md` 与 `E81-S10-plan.md` 的收尾形态段各补一条指针；
  `epic-81-auto-resume-hardening-review.md` 与 `step-08-system-integration-test` 报告各补一节 / 一行。
- 判据面复核实测入账：`pytest tests/test_auto_resume_single_entry.py tests/test_cli_http_lifecycle.py
  tests/test_auto_resume_drain.py -q` = 50 passed（实测）；`test_auto_resume_single_entry.py` 14 例。
- `grep -rn 'settle_after_close' docs/` 与 `grep -rn 'try/finally' docs/Goal-5/progress.md` 两条结果可直接
  对账「现行形态 vs 历史留痕」，且 `docs/frame/agent.md` 的那句与代码逐字一致。
- `mkdocs build --strict` 0 warning（只动 `docs/Goal-5/` 下的规划产物，不动 nav）。

## Notes

- `Decision: 2026-12-01`（Step 06 细化）**两条 entry 可并行**（`parallel_group = "pr-e83"`）：写集不相交（`progress.md` vs 四份规划产物）；指针按本 epic 固定的内容口径写（四短 sha + 收尾序句），不依赖 83.1 先落盘 ⇒ 两条都不设 `after`。
- `Decision: 2026-12-01`（Step 06 细化）**四份既有产物只加指针、不改结论**：`E81-S05-drain-a822-plan.md` / `E81-S10-plan.md` / `epic-81-auto-resume-hardening-review.md` / `step-08-system-integration-test/report.md` 均已放行，改写结语等于篡改审计痕迹；只许在末尾追加一行 / 一节指针。
- `Decision: 2026-12-01`（Step 06 细化）`progress.md` 遵守**决策日志只增不改**：2026-11-30 的 `try/finally` 条保留原文，新条显式标注它已是历史留痕。
- `Decision: 2026-12-01`（Step 06 细化）**不追加判据用例**：四个提交的判据面已齐（14 例 + 三文件 50 passed），本 epic 只入账复核数字；真发现无覆盖才按 Boundaries 追加。
- `Decision: 2026-12-01`（E83 三审落改，`auto` 模式自动放行 Step 06 重切）**E83-S01 的 `verify` 里 `try/finally`
  一条按实测收窄**：原文「命中全部落在 2026-11-30 的旧条内」在 HEAD 已不成立 —— 第三轮 review 的 2026-12-01 记录
  里有一行 `:277` 是**描述该缺陷本身**的审计行（它正是 E83 立项的由来）。判据改为「不落在 83.1 新记录内、也不落在
  现行形态陈述里，期望 4 处并点名行号」，其余判据（四短 sha / `settle_after_close` / `历史留痕` / 三文件 50 passed /
  `mkdocs --strict` 0 warning）逐字未动。属判据与事实对齐，不是放宽。
