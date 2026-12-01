---
type: review
epic: epic-83-resume-teardown-closeout
code: E83
date: 2026-12-01
review_loop_iteration: 1
---

# E83 · 收口三审（自动续跑收尾链记账补齐与判据重整）

## 范围

- **改动面**：`33d6da50`（83.1 记账）、`e1bd0ff8`（83.2 四份指针）+ 本轮的 83.3（记账面守卫）与三审落改；
  生产代码 **零改动**（`git diff 781cfdeb..HEAD -- src/` 为空）。
- **判据来源**：epic 文件 `Requirements R1–R4` / `Outcome` / `Boundaries` / `Done when`；两份（+1）plan 的
  `## Verification`；票面 `tickets.toml` 的 `verify`。
- **本轮技能名**：`R1` = `bmad-code-review`（规格与契约轴，手工执行）；`R2` = 不变量与守卫反脆弱（子会话扫描 +
  宿主注入反证）；`R3` = 技能 `code_review` **不可用**（`skill_list` 无该技能，仅有 `bmad-code-review` 的 BMAD
  多评审员流程，非三镜头形态）⇒ 按契约以**同形手工三镜头**执行，gap 如实记录（未伪造结论）。
- **实跑命令表**（宿主亲自跑）：

| # | 命令 | 结果 |
| --- | --- | --- |
| 1 | `pytest tests/test_auto_resume_single_entry.py tests/test_cli_http_lifecycle.py tests/test_auto_resume_drain.py -q` | **50 passed**（9.62s） |
| 2 | `pytest tests/test_goal5_bookkeeping_contract.py -q` | **7 passed** |
| 3 | `.heagent/tmp/Goal-5/83.3/inject.py`（两条注入 + 复原 + 阳性控制） | `VERDICT: all injections caught` |
| 4 | `pytest`（本条 + docs_links + 三个收尾判据文件） | **62 passed**（10.15s） |
| 5 | `pytest tests/test_docs_links.py -q` | **5 passed** |
| 6 | `mkdocs build --strict` | exit 0 / **0 WARNING** |
| 7 | `ruff check` / `ruff format --check` / `mypy`（改动文件） | 全绿 |
| 8 | `tickets.py status docs/Goal-5` | `counts {total: 28}`、`problems` 无、三项依赖检查全空 |

## 镜头一 · 规格对账

| Epic 要求 | 产物证据 | 代码证据 | 结论 |
| --- | --- | --- | --- |
| **R1** 收尾序只有一处真源（`close(drain_auto_resume=False)` → `announce` → `settle` → 打断兜底） | `progress.md` 83.1 记录；`E83-S01` plan T2 | `run_lifecycle.py:205` `settle_after_close`；唯一调用点 `cli/interactive.py:330` | **真交付**；`settle_auto_resume_tasks()` 无外部调用点，`http.close(` 在入口层只一处 |
| **R2** 四条失败路径显性化 | 记录 + `E83-S01` plan T2 | `run_lifecycle.py:222-256`（close 抛 Exception / 裸 `KeyboardInterrupt`·`SystemExit` / announce 抛错 / settle 被打断 / 主因归属） | **真交付**；对应 6 条用例（`single_entry` 5/6/7/11/13/14 号 + `cli_http_lifecycle` 2 例） |
| **R3** settle 每轮 wait 后重取快照；close 早退按旗标补收 | `E81-S10` / `E81-S05` 指针 | `run_lifecycle.py:187-193`（`tasks` 重取）；`cli/http.py:349-354`（`if drain_auto_resume:`） | **真交付**；追新有 `test_settle_waits_for_batches_spawned_during_the_wait` 咬住 |
| **R4** 记账补齐（`progress.md` 一条 + 四份指针 + 判据实测入账） | 记录 + 四份指针（锚点已唯一化） | 四个 `fix(e81)` 提交实存 | **真交付**；数字为实测值（三文件 50 passed / `single_entry` 14 例） |
| **Done when · `try/finally` 可对账** | 记录内零命中；全文件 4 处 | — | **成立**（`:260/:263/:266` 旧条 + `:277` 上一轮 review 审计行；票面口径已按实测收窄，见落改 M-2） |
| **Done when · `mkdocs --strict` 0 warning** | — | — | **成立**（命令表 #6） |

**`docs/frame/agent.md` 与代码逐字一致**：收尾序、`drain_auto_resume` 默认值与「只有单次入口传 `False`」、早退按旗标、
四类异常分流、announce 为 0 不打、主因归属 —— 六项逐句对上，无反向描述。

## 镜头二 · 不变量与守卫反脆弱

**跨产物一致性**：收尾序 / 四短 sha / 唯一真源行号（`run_lifecycle.py:205`）/ 14 例 / 50 passed 与
`git show --stat` 逐项一致；`_bmad-output/` 两提交零触碰（A 号与活动计数未动）。

**守卫有牙（注入反证表，宿主实跑）**：

| 注入 | 改哪 | 期望红 | 实际 | 复原 |
| --- | --- | --- | --- | --- |
| A | 删 `progress.md` 的 83.1 记录段 | 交叉引用两条 | **RED**（2 failed：锚点悬空 + 记录内容缺失） | `restored_identical=True`、复原后 7 passed |
| B | `interactive.py` 追加第二个 `settle_after_close(...)` 调用点 | 单点判据 | **RED**（1 failed） | `restored_identical=True`、复原后 7 passed |

**三审前状态（H-1 的由来）**：本条守卫落地**之前**，同样的注入 A 实测是 **全绿**（`single_entry` 14 passed /
`docs_links` 5 passed），四份指针静默悬空；`grep -rn "settle_after_close" tests/` 当时 **0 命中**。

## 镜头三 · 三镜头对抗

按 `code_review` 的三镜头（对抗 / 边界追踪 / 验证缺口）手工执行，共 12 条发现（明细与去向见「落改清单」）。
三问结论摘要：**没有一条会崩**（全部落在文档/记账面），但有 **5 条「静默错」+ 无判据**（H-1…H-5），
这正是本轮追加 S03 与四处落改的原因。

## 落改清单

| # | 严重度 | 发现 | 去向 |
| --- | --- | --- | --- |
| H-1 | High | **「记账存在」零自动化守卫**：删掉 `progress.md` 的 83.1 记录后全仓测试仍绿、四份指针静默悬空；`settle_after_close` 在 `tests/` 零命中 | **追加 entry E83-S03**（Step 04 Boundary 追加项 + Step 06 重切，`built`）：`tests/test_goal5_bookkeeping_contract.py` 7 例，注入 A/B 各自转红 |
| H-2 | High | 票树已 `built` 而交付（交接块刷新）停在未提交工作树 ⇒ HEAD 读不到「E83 完成」 | 已落改：本轮把 `progress.md`（含交接块）与两份 plan、S03 一并提交 |
| H-3 | High | `progress.md` 的 13 行删除（交接块整段覆盖写）未在任何地方披露 | 已落改：83.1 记录补「记账披露」条（+43/−13 拆分 + 13 行删除全在交接块段内，实测 `git show 33d6da50 -- progress.md \| grep '^-'` 全部命中交接块）+ `E83-S01` plan 的 Code Map 与写集自证段订正 |
| H-4 | High | `E83-S01` plan 的 Code Map 写「+16 / −0」与 `git diff --numstat` 的 43/13 不符（表格数字错） | 已落改：拆成决策日志 +16/−0、交接块 +27/−13、合计 +43/−13 三行 |
| H-5 | High | `E81-S05` 的指针夹带结论级订正（「该早退分支不 drain」仅对首次关闭成立），同段又自称「不改写原文任何既有结论」⇒ 同文件两套结论 | 已落改：指针重写为「原文不删不改；该句是其放行时的事实，现行口径以记录为准」，去掉自相矛盾的收尾句 |
| M-1 | Medium | 指针锚点写「`2026-12-01` 记录」，同日有 9 条记录 ⇒ 不可定位，删记录后指针成活着的孤儿 | 已落改：锚点统一为 `2026-12-01 记录 · 83.1`（四份指针 + 记录各 1 处，共 5 处命中） |
| M-2 | Medium | 票面 `E83-S01` 的 `verify` 写「`try/finally` 命中全部落在 2026-11-30 旧条内」，实测 `:277` 落在 2026-12-01 第三轮 review 记录（描述缺陷本身的审计行）⇒ 字面判据在 HEAD 不成立 | 已落改（Step 06 重切）：判据改为「不落在 83.1 新记录内、也不落在现行形态陈述里，期望 4 处并点名行号」，其余判据逐字未动 |
| M-3 | Medium | 冻结的判据数字已漂移（`E81-S05` 写 drain 3 例、现 6 例；`E81-S10` 自身 4 例 / 6 passed 并存），而指针宣称「逐字不动」 | 已落改：两份指针各加一句「本 plan 里的判据数字属放行时快照，现行计数以该记录为准」 |
| M-4 | Medium | 交叉引用单向：四份产物 → `progress.md`，反向只靠**未提交的交接块**，再覆盖即孤儿 | 已落改：83.1 记录新增「指针锚点（反向可达）」条，点名四份产物与锚点 |
| M-5 | Medium | 信封 `R19` 写 `close(drain=False)`，真实形参是 `drain_auto_resume` ⇒ 真源先走样，照抄必错 | 已落改（Step 04 重切）：`R19` 改为全名 + Notes 记 `Decision: 2026-12-01` |
| L-1 | Low | 四份产物承载形式不统一（三份引用块 / 一份加粗行） | **不采纳**：报告体（Step 08）与 plan 体例不同属有意，且四份都只加指针、不改结论 |
| L-2 | Low | 交接块「E83 只动记账面（+25/−0）」不准确 | 已落改：拆成指针 +25/−0、`progress.md` +43/−13、两份 plan +267/−0 |
| L-3 | Low | `docs/frame/agent.md` 的「判据十五条」易读成该文件 15 例（实为 14 + 1） | **不采纳**：口径正确（14 例 + 第 12 条在 `cli_http_lifecycle.py`），文件头 docstring 已注明；改它属措辞偏好 |
| Info-1 | Info | `SystemExit` 无独立用例 | 不处置：与 `KeyboardInterrupt` 同走 `except BaseException`，同一兜底分支 |
| Info-2 | Info | 三审子会话未跑 `mkdocs --strict`（只读纪律下会写 `site/`） | 宿主本轮复跑：exit 0 / 0 WARNING |
| Info-3 | Info | 工作树另有 `todo/` 两项与 `progress.md` 未提交改动 | 已声明：`todo/` 两项按用户裁决「另属一题、不提交」，`progress.md` 本轮随 E83 收口提交 |

## 结论

| 镜头 | 结论 | 发现计数 | 落改去向 | 未闭合 |
| --- | --- | --- | --- | --- |
| 镜头一 · 规格对账 | 通过 | 4（Low 1 / Info 3） | 1 落改（R19 全名）、1 复跑（mkdocs）、2 不处置 | **0** |
| 镜头二 · 不变量与守卫反脆弱 | 有条件通过 → 已落改后通过 | 5（High 1 / Medium 2 / Low 2） | 追加 S03 + 3 处落改 | **0** |
| 镜头三 · 三镜头对抗 | 有条件通过 → 已落改后通过 | 12（High 4 / Medium 3 / Low 3 / Info 2） | 4 落改 + 2 不采纳 + 2 已声明 | **0** |

**总体：E83 收口通过（未闭合 0）**。三条 entry 全 `built`；R1–R4 与 `Done when` 逐条可对账；生产代码零改动；
记账面从「人肉 grep」升级为可复跑判据（`tests/test_goal5_bookkeeping_contract.py`，注入 A/B 各自有牙）。
