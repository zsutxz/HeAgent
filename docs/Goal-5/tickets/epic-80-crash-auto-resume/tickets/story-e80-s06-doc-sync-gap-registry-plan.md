---
ticket: 6
ref: 80.6
code: E80-S06
epic: epic-80-crash-auto-resume
risk: low
hitl: false
covers: ["R1", "R8"]
baseline_revision: ede6fac1b4c8c5d97e498409cf0c29a04f6ecbf0
status: built
---

# E80-S06 · 文档同步与三条 gap 登记（无 hitl）

## Intent

<frozen-after-approval>

`docs/frame/agent.md` 补 `auto_resume.py` 小节（开关 / 档位 / 三信号 / 三处可见性 / 在途信标摘除 / 拒绝面与
`AUTO_RESUME_MAX_PER_PROCESS=1` 常数）；`docs/frame/engine.md` 明写「同仓两种崩溃语义并存」（主循环可选续跑
vs 编排层 checkpoint 归一化保持现状）与 `close_stale_runs_once()` 清单口径；`docs/frame/config.md` 补
`run_stale_idle_hours` 行；`tests/fixtures/README.md` 登记 `run_snapshots/` 数据域；`_bmad-output/open-items.md`
新增三条 gap（A79 跨进程双跑 / A80 `resume` 的 `session.save(base=None)` 整份覆盖 / A81 `superseded_by`
写入侧缺失，`frozen` + 裁定指针）并同步计数（open-items 头部与速读节 / epic-overview 两处 /
`_bmad-output/README.md` 一行）。

verify：`pytest tests/test_deferred_id_registry.py tests/test_deferred_ledger.py tests/test_docs_links.py
tests/test_fixtures_contract.py -q` 全绿且 `mkdocs build --strict` 0 warning

</frozen-after-approval>

## Boundaries & Constraints

**Always**

- 只写 `write_set` 七处文档 / 台账；`src/**` 与 `tests/*.py` **逐字节不变**（本条是纯文档票）。
- 台账新条目的 A 号必须取自「历史未占用」区间：A68–A70 已被 §三 闭合/退役占用，
  `tests/test_deferred_ledger.py` 的互斥断言会当场判红 ⇒ 取 **A79–A81**。
- 新增活动项必须带 `origin=新增`（反僵尸锚），`frozen` 必须带裁定指针（A81 指 epic Notes 的 80.4 收口条）。
- 三处计数字面（`当前活动项：**N 条**`、`活动台账项——当前 N 条`、`活动台账未闭合条目（N 条——…）`、
  `活动项 N 条**：…`）必须同时改成 6，否则 `test_active_count_declarations_match_the_ledger` 红。
- 速读节 ID 集合须与活动表逐字相等（含**双向**：漏列与多列都红）。

**Never**

- 不改 `docs/framework.md`（§4.18 安全口径 / §8.x 技术规范 / S-3 矩阵块各有守卫）。
- 不改 `tests/test_architecture_contracts.py`、`tests/test_deferred_*.py`（判据文件只读）。
- 不把真机承兑写进本条（已重切到 80.7，`hitl=true`）。
- 不在 `docs/` 里写指向 `todo/` 或 `_bmad-output/` 的 md 链接（前者在 docs_dir 外，后者不在 nav ⇒
  `mkdocs build --strict` 会红）。

## Plan

1. `docs/frame/agent.md`：在 `### loop.py` 与 `### middleware.py` 之间插入
   `### auto_resume.py — 崩溃后自动续跑（E80，默认关）`：组件表（`effective_mode` / `judge_auto_resume` /
   `AutoResumeScanner` / `clone_loop_for_resume` / 四个常数）+ 触发链（`run_lifecycle.py:240-242`）+
   三处可见性 + 在途信标摘除 + 拒绝面枚举 + 已知缺口指针（A79–A81）。
2. `docs/frame/engine.md`：`已知限制` 段前置两条——「同仓两种崩溃语义并存」与「`close_stale_runs_once()`
   返回本次收尾清单」。
3. `docs/frame/config.md`：`prune_min_interval_seconds` 之后补 `run_stale_idle_hours`（默认 6.0、0=禁用、
   自动续跑只在清单非空时触发）。
4. `tests/fixtures/README.md`：数据域表补 `run_snapshots/` 行（手写、不派生、消费方
   `tests/test_auto_resume_contract.py`）。
5. `_bmad-output/open-items.md`：活动表补 A79（active）/ A80（active）/ A81（frozen + 裁定指针），
   头部计数改 6 条，速读节补三组归属（外部触发 / 等用户裁定 / 等排期实施）。
6. 三处外部计数字面同步：`_bmad-output/epic-overview.md`（1.3 引用行 + A 组标题）、`_bmad-output/README.md`（导航行）。

## Tasks & Acceptance

- [x] `agent.md` 新小节落盘：档位派生、三信号、三处可见性、`AUTO_RESUME_MAX_PER_PROCESS=1`、拒绝面 **9** 个 reason（`REASON_OK` 不算拒绝面）、缺口指针齐备。
- [x] `engine.md` 两条已知限制落盘：两种崩溃语义并存 + 清单口径（含「先前已 FAILED 不出现」「短路返回 `[]`」）。
- [x] `config.md` 补 `run_stale_idle_hours` 行（与 `src/heagent/config/__init__.py:270` 的 `default=6.0, ge=0` 对齐）。
- [x] `tests/fixtures/README.md` 登记 `run_snapshots/`。
- [x] 台账三条 gap 落盘：A79（跨进程 claim）/ A80（会话整份覆盖）/ A81（`superseded_by` 写入侧缺失，`frozen` + 裁定指针）。
- [x] 四处计数字面同步为 6 条；速读节与活动表 ID 集合相等。
- [x] 文档守卫与 `mkdocs build --strict` 全绿（见下「Verification」）。

## Verification

| 命令 | 期望 / 实测 |
| --- | --- |
| `.heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_deferred_id_registry.py tests/test_deferred_ledger.py tests/test_docs_links.py tests/test_fixtures_contract.py -q` | **24 passed in 7.00s**（首次跑 1 红：A68–A70 与历史闭合/退役条目撞号 ⇒ 改 A79–A81 后转绿） |
| `… -m pytest tests/test_docs_links.py tests/test_frame_index_contract.py tests/test_deferred_id_registry.py tests/test_deferred_ledger.py tests/test_fixtures_contract.py -q`（**entry verify 全量**） | **27 passed in 7.48s** |
| `… -m mkdocs build --strict`（**entry verify**） | `exit=0`，`grep -c WARNING` = **0**，`Documentation built in 6.43 seconds` |
| `… -m pytest tests/test_docs_links.py tests/test_frame_index_contract.py tests/test_deferred_id_registry.py tests/test_deferred_ledger.py tests/test_fixtures_contract.py tests/test_architecture_contracts.py -q`（收口后终跑，含架构契约） | **69 passed in 20.61s**；同轮 `mkdocs build --strict` = `exit=0` / 0 WARNING |
| `git status --porcelain` | 本条改动的 7 个 `M`（`docs/frame/{agent,engine,config}.md`、`tests/fixtures/README.md`、`_bmad-output/{open-items,epic-overview,README}.md`）+ 票树四件（epic 文件 / `tickets.toml` / 本 plan / `progress.md`）⇒ `src/**` 与 `tests/*.py` 未动（`tests/fixtures/README.md` 是 `.md`，非 `tests/*.py`） |

实测 diff：`docs/frame/agent.md` +37、`docs/frame/engine.md` +10、`docs/frame/config.md` +1、
`tests/fixtures/README.md` +1、`_bmad-output/open-items.md` +9 −1、`_bmad-output/epic-overview.md` 2 行、
`_bmad-output/README.md` 1 行。

## Implementation Notes

**A 号撞号事故（当轮发现并闭合）**：首轮按「现有最大 A 号 + 1」直觉取了 A68–A70，`test_deferred_ledger.py`
立刻报三条——`互斥破坏：['A69','A70'] 同时出现在「活动」与「本轮闭合」`、`互斥破坏：['A68'] 同时出现在
「活动」与「显式退役」`。取证后确认 A68（release 失败通知无外推通道，2026-11-21 退役）/ A69（`KeyRotatingProvider`
元数据缓存收益量化闭合）/ A70（技能库指纹加首尾抽样摘要闭合）都属历史占用，历史段最大号是 **A78** ⇒ 改取
A79–A81。教训：A 号必须按「全部台账（活动 + §三 闭合/退役 + `epics/*/deferred-work.md`）的最大号 + 1」取，
不能只看活动表。

**文档面刻意不写的内容**：① 不写「自动续跑解决崩溃恢复」这类承诺句——恢复对象只是「消息级快照 + 轮边界」，
编排层的步骤状态机走另一条语义（已在 `engine.md` 并列表述）；② 不把 `AUTO_RESUME_MAX_PER_PROCESS` 写成配置项
（它是安全护栏，`config.md` 的 `run_auto_resume_mode` 行已明写「刻意不设键」）；③ 不在 `docs/` 内放 md 链接指向
`_bmad-output/`（不在 nav）。

**跨文档一致性复核**：`agent.md` 的四个常数名与 `src/heagent/agent/auto_resume.py:44/71/73/77` 逐字一致；
`config.md` 的 `run_stale_idle_hours` 默认值 6.0 与 `config/__init__.py:270` 的 `Field(default=6.0, ge=0)` 一致；
`engine.md` 的「清单口径三条」与 `container.py:295-320` 的 docstring 逐条对应（含短路 `[]` 与故障 `[]`）。

### 注入反证（实跑；每条复原后 `sha256sum -c` 逐字节一致）

| # | 注入（只动 `_bmad-output/open-items.md`） | 期望 | 实测 |
| --- | --- | --- | --- |
| I1 | 新条目 A79 改回历史占用号 A68（撞号） | `test_real_ledgers_are_conserved` 红（与「显式退役」互斥） | 红：`1 failed, 7 passed` |
| I2 | 速读节删掉 `A80` 一行（漏列） | `test_roundup_lists_exactly_the_active_ids` 红 | 红：`1 failed, 7 passed` |
| I3 | 头部计数 `**6 条**` 改 `**5 条**`（陈旧计数） | `test_active_count_declarations_match_the_ledger` 红 | 红：`1 failed` |
| 复原 | 三次注入后逐字节回写 | sha256 与注入前相同 | `_bmad-output/open-items.md: OK`（`0362a75b…`） |

## 收口审查（entry 级，2026-11-29）

只读子会话（`tester` 角色）按 R1 规格对账 + R2 守卫有牙两镜头审读，结论 = **有条件通过**，
Critical 0 / High 0 / Medium 2 / Low 7。全部发现的去向：

| # | 严重度 | 发现 | 去向 |
| --- | --- | --- | --- |
| M1 | Medium | `progress.md` 交接块仍写「80.6 `hitl`、8 条 Decision」，与重切后现实不符（该文件无任何守卫） | **已落改**：交接块按重切后现测覆盖重写 |
| M2 | Medium | `agent.md` 在途信标段漏「取消路径不摘 ⇒ 标记留存盘上」 | **已落改**：`docs/frame/agent.md` 在途信标段后新增「取消路径不摘（已知残留）」小节 |
| L1 | Low | 「三信号在 sweep 内已成立」易被读成判定器重判 `RUNNING` | **已落改**：改为「由 sweep 判定、本函数刻意不重判，只补 `COMPLETED` 幂等半边与在途证据」 |
| L2 | Low | `framework.md` 的 sibling 枚举与 frame 索引摘要未含 `auto_resume` | **已落改（一半）**：`agent.md` 引导句写明它不属那五个 sibling 策略模块；索引摘要那半边 → **追加 entry 80.8** |
| L3 | Low | `tickets.toml` 的 gap 括号串可读成三条皆 `frozen` | **已落改**：规格里逐条写死 `active` / `active` / `frozen` |
| L4 | Low | plan 写「拒绝面 10 个 reason」（`REASON_OK` 不算） | **已落改**：改 9 |
| L5 | Low | `fixtures/README.md` 数据域表仍缺 `tls/`（2026-11-19 起存在） | **已落改**：补 `tls/` 行（消费者与「手写不派生」口径一并写明） |
| L6 | Low | plan 的 `git status` 证据行数字不实 | **已落改**：据实改写并注明 `tests/fixtures/README.md` 属 `.md` |
| L7 | Low | epic Description 触发点仍写 `run_lifecycle.py:171`、`container.py:295-319` | **已落改**：订正为 `240-242` / `295-330`（实测 `def` 在 295、`return closed` 在 330） |

R2「可能无牙」两处（`test_fixtures_contract.py` 三域硬编码、`config.md` / `agent.md` 的常数与行号零守卫）中，
前者列入 **80.8** 交付；后者属「文档事实靠人肉对代码」，由本条 plan 的「跨文档一致性复核」段承担复核证据。
