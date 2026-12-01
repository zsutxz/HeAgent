---
ticket: 1
ref: 83.1
code: E83-S01
epic: epic-83-resume-teardown-closeout
risk: low
hitl: false
covers: ["R1", "R2", "R3", "R4"]
baseline_revision: 3484ad0dbed49b30936dbcd8071c3613dd0f72af
status: built
---

# E83-S01 · progress.md 记账补齐（四提交 + 现行收尾序）

## Tasks & Acceptance

映射到 epic 的 **R1–R4**（← 信封 R19–R22）：Goal-5 的记账面必须与代码同形 —— ① 收尾序只有一处真源
`run_lifecycle.settle_after_close()`；② 四条失败路径显性化；③ settle 追新批次 / close 早退按旗标补收；
④ 记账补齐（一条 `2026-12-01` 记录 + 四份规划产物指针）。

- [x] **T1** `docs/Goal-5/progress.md` 决策日志追加**一条** `2026-12-01` 记录，写齐四个短 sha 与各自内容：
      `b5f0066a`（收尾兜底与显性失败收口）/ `b214d2ab`（收尾链健壮性五项）/ `fc6ac862`（announce 兜底与 close
      失败主因归属）/ `0b084d63`（settle 追新批次、close 早退按旗标补收）。
- [x] **T2** 同条写清**现行收尾序**：`close(drain_auto_resume=False)` → `announce` → `settle_auto_resume_tasks()`
      → 打断兜底，唯一真源 `src/heagent/agent/run_lifecycle.py:205` 的 `settle_after_close`，**入口层不再有两步收尾**。
- [x] **T3** 同条明确 2026-11-30 那条「`cli/interactive.py::_run_single` 的两条收尾」是**历史留痕、不改写原文**
      （决策日志只增不改），并写清四个提交改的是 E81 已 `done` 的实现、该形态已被 `settle_after_close` 取代。
- [x] **T4** 同条写进判据面实测数字：`tests/test_auto_resume_single_entry.py` **14 例**；连同
      `tests/test_cli_http_lifecycle.py`、`tests/test_auto_resume_drain.py` 三文件 **50 passed**。
- [x] **T5** 判据可复跑：`grep` 三样都在、`try/finally` 的命中不落在现行形态段、三文件 50 passed、`mkdocs --strict` 0 warning。

**边界**：只改 `docs/Goal-5/progress.md` 一个文件；不改任何已 `done` 的 E81 entry 状态、不改 `tickets.toml`、
不改 `docs/frame/agent.md`（该文件早已是新形态，见 `:236`）。`progress.md` 属**宿主独占写**（总则 2），
本 entry 的正文由宿主落盘。

## Code Map

| 落点 | 作用 | 规模 |
| --- | --- | --- |
| `docs/Goal-5/progress.md`（决策日志） | 追加一条 `2026-12-01` 记录（四提交 + 现行收尾序 + 历史留痕 + 判据数字） | 决策日志 +16 / −0 |
| `docs/Goal-5/progress.md`（交接块） | 按契约**整段覆盖写**（不是本条内容，但同属本条提交 `33d6da50` 的 numstat） | +27 / −13 |
| 合计（`git show --numstat 33d6da50 -- docs/Goal-5/progress.md`） | 上述两项相加 | **+43 / −13** |

## Verification

### 1. 三样内容都在（四短 sha / 现行收尾序 / 历史留痕）

```
$ grep -c "b5f0066a\|b214d2ab\|fc6ac862\|0b084d63" docs/Goal-5/progress.md
6
$ grep -c "settle_after_close" docs/Goal-5/progress.md
4
$ grep -c "历史留痕" docs/Goal-5/progress.md
1
```

（`6` = 本条记录的 1 行 + 记录里 4 个短 sha 所在行与 planning 期记录的引用；`settle_after_close` 的 4 行 = 本轮 82.1
记录 0 行 + 83.1 记录 2 行 + 第三轮 review 记录的 2 行。判据要点是「三样都能在 `2026-12-01` 记录里读到」，逐行已人工核对。）

### 2. `try/finally` 只留在历史条内（现行形态段零命中）

```
$ grep -n "try/finally" docs/Goal-5/progress.md
260:- 2026-11-30 **落改（M1 + L1 + L3 + L4）**：`cli/interactive.py::_run_single` 的两条收尾改 `try/finally`（`close()` 抛错也跑到
263:  settle** 重写（两个理由 + 二次 close 早退 + try/finally）；`retrospective-all-cycles.md` 的 A86 条补 2026-11-30 订正句与判据
266:  按「决策日志只增不改」在此留痕、不改写原文。门禁：单文件 **5 passed**、三文件 **39 passed**、注入反证（拆掉 try/finally）
277:  `docs/frame/agent.md`，但 goal 侧零记载，且本文件把落改形态记成 `try/finally`（现行代码已是 `settle_after_close`）、
```

**如实记一处与票面字面不完全一致**：票面写「命中全部落在 2026-11-30 的旧条内」，实测 `:260/:263/:266` 三行落在
2026-11-30 旧条 ✓，但 `:277` 落在 **2026-12-01 第三轮 review 的记录**里 —— 那行是**描述缺陷本身**（「本文件把落改
形态记成 `try/finally`」），不是现行形态陈述，且属上一轮已落盘的审计记录（只增不改）。
⇒ 本轮新记录刻意**不写这个字面量**（写成「两条收尾」+「历史留痕」），故「现行形态段零命中」成立；字面口径按
`:277` 的历史审计行修不为「全部落在 2026-11-30」，不改上一轮记录。

### 3. 判据面实测

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_single_entry.py \
    tests/test_cli_http_lifecycle.py tests/test_auto_resume_drain.py -q
..................................................                       [100%]
50 passed in 9.62s
$ grep -c "def test_" tests/test_auto_resume_single_entry.py
14
```

### 4. 文档门禁

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_docs_links.py -q
5 passed in 4.07s
$ .heagent/tmp/py311-venv-linux/bin/python -m mkdocs build --strict 2>&1 | grep -c WARNING
0
```

### 5. 写集自证

本条只动 `docs/Goal-5/progress.md`：决策日志 **+16 / −0**，交接块按契约**整段覆盖写**（+27 / −13），
合计 **+43 / −13**（`git show --numstat 33d6da50 -- docs/Goal-5/progress.md`）。13 行删除**不含任何决策日志正文**
—— 三审实测 `git show 33d6da50 -- docs/Goal-5/progress.md | grep '^-' | grep -v '^---'` 的全部命中都在
「## 交接块（下一轮入口）」段内。

## Implementation Notes

- **为什么这条记录必须存在**：第三轮 review 的 H2 就是「代码改了、goal 侧零记载」——任何人照 `progress.md` 复述
  收尾形态都会复述成两步收尾（已被取代的形态），而 Step 08 的集成结论也读不到这轮加固。记账不是形式，它是
  「下一轮会话只读交接块 + 票树就能续跑」这条契约的前提。
- **为什么保留旧条不改写**：`progress.md` 的决策日志是审计痕迹，2026-11-30 那条记录当时是准确的（当时的代码确实是
  两步收尾）。改它等于让「历史某时刻的事实」变成「现在的事实」，读者再也无法还原演进路径。所以新条显式标注
  「历史留痕」，指向性靠时间序 + 明确点名解决。
- **为什么数字要写进记录**：判据数字（14 例 / 50 passed）是「这轮加固没破坏既有面」的唯一可复跑凭证；只写「已加固」
  等于没证据。

## 收口审查（entry 级）

**审查方式**：本轮只读审查子会话（`supervisor`）**无执行面**（`iterations=1` 只吐未执行的 `<shell>` 伪块、无 stdout），
按 E80-S07 / E81-S05 先例改**宿主直审** R1 / R2，取证即上面 `## Verification` 的实测原文。

### R1 规格对账

| 票面要求 | 交付证据 | 结论 |
| --- | --- | --- |
| 一条 `2026-12-01` 记录 | `progress.md` 决策日志新增一条（四提交 + 收尾序 + 判据数字） | 已交付 |
| 四短 sha + 各自内容 | 记录里 `b5f0066a` / `b214d2ab` / `fc6ac862` / `0b084d63` 各带一句内容，且与 `git show --stat` 逐条吻合（4 个提交均真实存在） | 已交付 |
| 现行收尾序 + 唯一真源 | 记录写明 `close(drain_auto_resume=False)` → `announce` → `settle_auto_resume_tasks()` → 打断兜底，真源 `run_lifecycle.py:205`；代码核对 `settle_after_close` 确实在该行、调用点 `cli/interactive.py` 传 `drain_auto_resume=False` | 已交付 |
| 旧条为历史留痕、不改写 | 记录明确点名 2026-11-30 那两条收尾是历史留痕，原文未动（`git diff` 只增行） | 已交付 |
| 「改的是 E81 已 done 的实现」 | 记录首句即写明；票树侧 E81 entry 状态未动（11 条仍 `done`） | 已交付 |
| 判据数字 | 14 例 / 三文件 50 passed，实测原文在 `## Verification` 第 3 段 | 已交付 |

### R2 守卫有牙

- `grep -c` 三样（sha / settle_after_close / 历史留痕）不是恒真断言：这三样只有在记录真写进去时才有命中，删掉记录
  三条立刻归零。
- `try/finally` 那条判据的牙在于「现行形态段零命中」——若将来有人把收尾序又写成两步形态，本条记录之外的任何
  现行形态段都会多出命中（`:277` 属审计行，已在第 2 段说明为什么不改）。

### 发现与去向

| # | 严重度 | 发现 | 去向 |
| --- | --- | --- | --- |
| L1 | Low | 票面判据「`try/finally` 命中全部落在 2026-11-30 旧条内」与实测不完全一致（`:277` 在 2026-12-01 review 条内，描述缺陷本身，属已放行审计痕迹） | 本 plan 如实记录，不修改上一轮记录；本轮新记录刻意不写该字面量 ⇒ 「现行形态段零命中」成立 |
| L2 | Low | `progress.md` 属宿主独占写，本 entry 的子会话只能给正文 | 已由宿主落盘并把实测取证写进本 plan |

**结论：通过**（Critical 0 / High 0 / Medium 0 / Low 2 均当轮处置）。
