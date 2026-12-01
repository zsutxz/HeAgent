---
ticket: 2
ref: 83.2
code: E83-S02
epic: epic-83-resume-teardown-closeout
risk: low
hitl: false
covers: ["R4"]
baseline_revision: 3484ad0dbed49b30936dbcd8071c3613dd0f72af
status: built
---

# E83-S02 · 四份规划产物的指针（只加指针、不改结论）

## Tasks & Acceptance

映射到 epic 的 **R4**（← 信封 R22）：四份**已放行**的规划产物各补一条指针，指到 `progress.md` 的 `2026-12-01`
记录，让「谁能读到收尾链的现行形态」不只依赖 goal 侧一处记账。

- [x] **T1** `tickets/epic-81-auto-resume-hardening/tickets/E81-S05-drain-a822-plan.md` 末尾追加指针（引用块），
      并补本文件专属半句：`EmbeddedHttpService.close()` 的 `_closed` 早退分支自 `0b084d63` 起按 `drain_auto_resume`
      旗标决定是否补收 ⇒ 原文「该早退分支不 drain」仅对**首次关闭**成立。
- [x] **T2** `tickets/epic-81-auto-resume-hardening/tickets/E81-S10-plan.md` 末尾追加指针，并补半句：
      `settle_auto_resume_tasks()` 自 `0b084d63` 起每轮 `asyncio.wait` 后重取快照，续跑自身派生的新批次也会被等到。
- [x] **T3** `tickets/epic-81-auto-resume-hardening/epic-81-auto-resume-hardening-review.md` 末尾新增一节
      `## 后续加固（2026-12-01）` + 指针 + 一句「本节只记指针，镜头一/二/三的结论与计数逐字未动」。
- [x] **T4** `step-08-system-integration-test/report.md` 末尾追加一条加粗行 + 指针 + 一句「E80 / E81 两轮的集成结论
      与计数逐字未动」。
- [x] **T5** 四份文件的既有结论、判据数字与 verdict **逐字不动**（`git diff` 只有插入行）。

**边界**：只动上述四个路径；不改 `progress.md`（属 83.1 的写集，且 `progress.md` 是宿主独占写）、不改 `tickets.toml`、
不改任何 plan 的结论段（只追加）。四份产物都已放行 ⇒ **只许追加指针**，改写结语等于篡改审计痕迹。

## Code Map

| 落点 | 作用 | 规模（`git diff --numstat`） |
| --- | --- | --- |
| `E81-S05-drain-a822-plan.md` | 末尾引用块指针 + `_closed` 早退口径半句 | +6 / −0 |
| `E81-S10-plan.md` | 末尾引用块指针 + settle 追新批次半句 | +6 / −0 |
| `epic-81-auto-resume-hardening-review.md` | 新增 `## 后续加固（2026-12-01）` 一节 | +8 / −0 |
| `step-08-system-integration-test/report.md` | 末尾加粗行指针 + 两轮结论未动声明 | +5 / −0 |

合计 **+25 / −0**（插入的 5 个空行属排版：引用块 / 小节标题前必须空行，否则会被并进上一条列表项或段落）。

## Verification

### 1. 四个路径各命中 `2026-12-01`

```
$ grep -rn '2026-12-01' docs/Goal-5/tickets/epic-81-auto-resume-hardening/tickets/E81-S05-drain-a822-plan.md \
    docs/Goal-5/tickets/epic-81-auto-resume-hardening/tickets/E81-S10-plan.md \
    docs/Goal-5/tickets/epic-81-auto-resume-hardening/epic-81-auto-resume-hardening-review.md \
    docs/Goal-5/step-08-system-integration-test/report.md | awk -F: '{print $1}' | sort | uniq -c
      2 docs/Goal-5/step-08-system-integration-test/report.md
      2 docs/Goal-5/tickets/epic-81-auto-resume-hardening/epic-81-auto-resume-hardening-review.md
      2 docs/Goal-5/tickets/epic-81-auto-resume-hardening/tickets/E81-S05-drain-a822-plan.md
      2 docs/Goal-5/tickets/epic-81-auto-resume-hardening/tickets/E81-S10-plan.md
```

### 2. 只增行（零删除）

```
$ git -c safe.directory=/workspace diff --stat -- <四路径>
 docs/Goal-5/step-08-system-integration-test/report.md             | 5 +++++
 .../epic-81-auto-resume-hardening-review.md                       | 8 ++++++++
 .../tickets/E81-S05-drain-a822-plan.md                             | 6 ++++++
 .../tickets/epic-81-auto-resume-hardening/tickets/E81-S10-plan.md | 6 ++++++
 4 files changed, 25 insertions(+)

$ git -c safe.directory=/workspace diff -- <四路径> | grep '^-' | grep -v '^---'
（空）
```

删除行为空 ⇒ 既有结论 / 判据数字 / verdict 逐字未动；插入行全部是 `+N,0` 纯插入 hunk（`git diff --unified=0`
实测 `@@ -107,0 +108,5 @@` / `@@ -194,0 +195,8 @@` / `@@ -225,0 +226,6 @@` / `@@ -130,0 +131,6 @@`）。

### 3. 文档门禁

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_docs_links.py -q
5 passed in 4.07s
$ .heagent/tmp/py311-venv-linux/bin/python -m mkdocs build --strict 2>&1 | grep -c WARNING
0
```

### 4. 写集自证

`git status --porcelain` 里本条的 4 个路径全部在 `write_set` 内；`progress.md`（83.1）、`tickets.toml`、`todo/` 未动。

## Implementation Notes

- **为什么不复制正文**：四份产物都已放行，把收尾序正文抄一遍就有两份真相，未来改一处必漏另一处。指针只写
  「日期 + 一句形态 + 指到 progress.md 的 2026-12-01 记录」，细节只有一处真源。
- **为什么 `E81-S05` 与 `E81-S10` 要各加半句而不是同一条模板**：这两份 plan 的正文里各有一句已被后续提交**局部取代**
  的结论（`_closed` 早退不 drain；settle 只等当轮批次）。冻结段不能改，所以用指针的半句就地标出「原文对什么仍成立」，
  读者不会拿旧句当现行事实。
- **为什么插入空行也算交付**：`> 引用块` / `## 标题` 紧贴上一行时会被 Markdown 并进列表项或段落（渲染后指针被吞进
  一条 bullet 里），空行是让指针真正独立成段的最小改动；它同样是「只增行」。

## 收口审查（entry 级）

**审查方式**：只读审查子会话本轮**无执行面**（`supervisor` 的 `iterations=1` 只吐未执行的 `<shell>` 伪块），
按 E80-S07 / E81-S05 先例改**宿主直审** R1 / R2；实现子会话（`coder`）真跑了追加与五条自证命令，宿主逐条复跑核心三条。

### R1 规格对账

| 票面要求 | 交付证据 | 结论 |
| --- | --- | --- |
| 四份产物各补一条指针、指到 `progress.md` 的 2026-12-01 记录 | 四路径 `grep '2026-12-01'` 各 2 行命中；指针正文含四短 sha 与收尾序 | 已交付 |
| 只许追加、既定结论逐字不动 | `git diff` 删除行为空、`--stat` 全为 `+N / −0`、`--unified=0` 四个 hunk 皆 `+N,0` | 已交付 |
| 指针写成「日期 + 一句形态 + 指到 progress.md」 | 四份形态一致（引用块 / 小节 / 加粗行），均不复制正文 | 已交付 |
| 文档门禁不红 | `tests/test_docs_links.py` 5 passed、`mkdocs --strict` WARNING 计数 0 | 已交付 |

### R2 守卫有牙

- 「只增行」不是靠人眼看：`git diff | grep '^-'` 这条断言在**任何**改写既有结论的改动下都会立刻有输出
  （删一行就命中，排除 `---` 头）。本轮的牙就落在这条命令上，而不是「我追加了」。
- 空行补插（+5 行）反过来证明排版判据也在起作用：`E81-S10` 与 `report.md` 首版紧贴上一行、`review.md` 标题前无空行，
  补齐后 `mkdocs --strict` 仍 0 WARNING 且删除行仍为空。

### 发现与去向

| # | 严重度 | 发现 | 去向 |
| --- | --- | --- | --- |
| L1 | Low | 首版追加在 `E81-S10` / `report.md` 紧贴上一行、`review.md` 标题前缺空行（渲染时会被并进上一条列表项 / 段落） | 当轮落改：三处各补 1 个空行（仍属 `+` 行，`git diff` 删除行依旧为空） |
| L2 | Low | 票面未规定空行口径 | 本 plan 在 `## Code Map` 与 `## Implementation Notes` 写明，后续同类追加照此 |

**结论：通过**（Critical 0 / High 0 / Medium 0 / Low 2 均当轮处置）。
