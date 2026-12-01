---
ticket: 3
ref: 83.3
code: E83-S03
epic: epic-83-resume-teardown-closeout
risk: low
hitl: false
covers: ["R1", "R4"]
baseline_revision: e1bd0ff85a5415aeae09a0d214f66b6d129be501
status: built
---

# E83-S03 · 记账面交叉引用与收尾序单点守卫

## Tasks & Acceptance

映射到 epic 的 **R4**（记账补齐）与 **R1**（收尾序只有一处真源）：把 83.1 的记账与四份指针从「人肉 grep」
变成可复跑判据。**立项来由**：E83 三审镜头二 H1 / 镜头三 M2 实测 —— 把 `progress.md` 的 83.1 记录整条删掉后
全仓测试仍绿（`single_entry` 14 passed / `docs_links` 5 passed），四份指针静默变成悬空引用；
`grep -rn "settle_after_close" tests/` 在补本条前 **零命中**（14 例全经 `_run_single` 间接断言）。

- [x] **T1** 新建 `tests/test_goal5_bookkeeping_contract.py`（4 类判据 / 7 例）：
      ① 四份指针各含锚点 `2026-12-01 记录 · 83.1`（parametrize 4 例）；
      ② 锚点不悬空 —— 记录头 `- 2026-12-01 **Step 07 收口（83.1` 在、锚点字面也在记录段内（双向可达）；
      ③ 记录段带四个短 sha 与收尾序真源 `settle_after_close`；
      ④ `run_lifecycle.settle_after_close` 可导入，且 `src/heagent/cli/interactive.py` 对它的调用点**恰一处**。
- [x] **T2** 判据形态刻意避开两类反模式：不写「散文里出现某词」的宽断言（②把断言限定在**记录段**内，
      段由记录头 + 下一条 `- 2026-` / `## ` 边界切出）；不钉行号（改动排版不会假红）。
- [x] **T3** 注入反证两条真跑（脚本 `.heagent/tmp/Goal-5/83.3/inject.py`）：A 删记录段 ⇒ ②③ 转红；
      B 追加第二个 `settle_after_close(...)` 调用点 ⇒ ④ 转红；两次复原逐字节一致、复原后各跑一次 7 passed。

**边界**：只新增一个判据文件；不改既有 14 例、不改断言口径（epic Boundaries 的追加项，见 epic Notes 的
`Decision: 2026-12-01`（Step 04 重切））。不改生产代码。

## Code Map

| 落点 | 作用 | 规模 |
| --- | --- | --- |
| `tests/test_goal5_bookkeeping_contract.py` | 新建：记账面交叉引用 + 收尾序单点守卫 | +88 / −0（新建，`ruff format` 重排后实测） |

## Verification

### 1. 主判据

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_goal5_bookkeeping_contract.py -q
.......                                                                  [100%]
7 passed in 1.09s
```

### 2. 注入反证（`.heagent/tmp/Goal-5/83.3/inject.py`，宿主亲自跑）

```
[baseline] exit=0  7 passed in 0.99s
A: 删掉 progress.md 的 83.1 记录: RED (ok)  restored_identical=True  [2 failed, 5 passed in 2.04s]
    FAILED tests/test_goal5_bookkeeping_contract.py::test_the_anchor_is_not_dangling
    FAILED tests/test_goal5_bookkeeping_contract.py::test_the_record_carries_the_four_commits_and_the_teardown_source
    restored run: exit=0  7 passed in 1.10s
B: 在 interactive.py 追加第二个 settle_after_close 调用点: RED (ok)  restored_identical=True  [1 failed, 6 passed in 2.02s]
    FAILED tests/test_goal5_bookkeeping_contract.py::test_settle_after_close_is_the_single_teardown_source
    restored run: exit=0  7 passed in 1.00s
VERDICT: all injections caught
```

- A 的红点正是「记账缺失」这条语义（悬空锚点 + 记录内容缺失），且**四份指针的 4 例仍绿** ⇒ 两类判据互不串红：
  指针只能证明「文件里有锚点」，记录头那条才证明「锚点解析得到记录」。
- B 说明「唯一真源」不是靠 `grep` 数名字：加第二个调用点立刻红（改名同理，因为断言的是 `callable(...)` + 调用点数）。

### 3. 相邻回归与文档门禁

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_goal5_bookkeeping_contract.py \
    tests/test_docs_links.py tests/test_auto_resume_single_entry.py \
    tests/test_cli_http_lifecycle.py tests/test_auto_resume_drain.py -q
62 passed in 10.15s
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_goal5_bookkeeping_contract.py tests/test_docs_links.py -q
12 passed in 3.89s
$ .heagent/tmp/py311-venv-linux/bin/python -m mkdocs build --strict 2>&1 | grep -c WARNING
0
```

（`62 passed` 是五个判据文件的合计，**不逐文件加总**（含参数化用例，逐文件例数不可相加为总数）；
第二条 `12 passed` 是 `ruff format` 重排后「本条 + `docs_links`」两文件的复跑。）

### 4. 静态门禁

```
$ .heagent/tmp/py311-venv-linux/bin/python -m ruff check tests/test_goal5_bookkeeping_contract.py
All checks passed!
$ .heagent/tmp/py311-venv-linux/bin/python -m ruff format --check tests/test_goal5_bookkeeping_contract.py
1 file already formatted
```

（首次 `format --check` 报 1 处需重排 —— `POINTERS` 元组第一个元素被折行；`ruff format` 重排后复跑全绿，
`pytest` 复跑 12 passed。）

## Implementation Notes

- **为什么不做「散文断言」**：`assert "某个词" in progress.md` 这类守卫的失效方式很坏 —— 任何人清理措辞都会
  假红，任何人删掉整段却可能仍有词残留而假绿（实测：删记录后 `b5f0066a` 仍命中 1 次，来自第三轮 review 的
  复盘段）。所以判据限定在**记录段**内，锚点 + 记录头 + 段内容三层才构成一条有用例。
- **为什么把 `settle_after_close` 的单点写进测试**：`grep -rn "settle_after_close" tests/` 在补本条前是 0 命中
  —— 也就是说「收尾序只有一处真源」这条 epic 要求全靠读代码保证。断言「可导入 + 入口层调用点恰一处」是这条
  不变量最小的机器表达，且不会因内部实现重排而假红。
- **为什么 `after = [2]`**：本条的锚点与指针文本由 83.2 定稿（`2026-12-01 记录 · 83.1`），先做本条会对着旧文本
  写断言。

## 收口审查（entry 级）

**审查方式**：只读审查子会话本轮无执行面（`supervisor` 的 `iterations=1` 只吐未执行的 `<shell>` 伪块），
按 E80-S07 / E81-S05 先例改**宿主直审** R1 / R2，取证即上面 `## Verification` 的实测原文。

### R1 规格对账

| 票面要求 | 交付证据 | 结论 |
| --- | --- | --- |
| 四份指针各含锚点 | `test_every_pointer_carries_the_same_anchor` × 4（parametrize）；锚点 `2026-12-01 记录 · 83.1` 在 4 份文件各命中 | 已交付 |
| 锚点不悬空（记录真在） | `test_the_anchor_is_not_dangling`：记录头 + 段内锚点；注入 A 转红 | 已交付 |
| 记录带四 sha 与收尾序真源 | `test_the_record_carries_the_four_commits_and_the_teardown_source`；注入 A 同时转红 | 已交付 |
| 收尾序单点 | `test_settle_after_close_is_the_single_teardown_source`：`callable` + `interactive.py` 调用点数 `== 1`；注入 B 转红 | 已交付 |
| 不改既有 14 例、不改生产代码 | `git status` 该测试文件为唯一新增；`src/` 零改动（注入复原后 sha256 一致） | 已交付 |

### R2 守卫有牙

- 注入 A / B 各自打红**不同**判据（A → 记录段两条；B → 单点一条），互不串红 ⇒ 三处语义各有独立用例。
- 复原为**逐字节**（`sha256` 前后一致），复原后各跑一次全绿（阳性控制），不是只看回执。

### 发现与去向

| # | 严重度 | 发现 | 去向 |
| --- | --- | --- | --- |
| L1 | Low | 首版 `POINTERS` 元组排版被 `ruff format --check` 判需重排 | 当轮落改：`ruff format` 重排 + 复跑 pytest / format 全绿 |
| L2 | Low | 本条是**三审升层**追加的 entry（非 Step 06 原计划 6 条之一） | 已走 Step 04（Boundary 追加项）+ Step 06（`[[entry]] id = 3`）重切，两条 `Decision: 2026-12-01` 记在 epic 文件；`auto` 自动放行 |

**结论：通过**（Critical 0 / High 0 / Medium 0 / Low 2 均当轮处置）。
