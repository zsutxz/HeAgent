---
ticket: 9
ref: 80.9
code: E80-S09
epic: epic-80-crash-auto-resume
risk: low
hitl: false
covers: ["R1"]
baseline_revision: 6dd0eae26d52d153a1b0a90c4c8fbe6ba5fd492f
status: built
---

# E80-S09 · ADR-002 判据口径补齐（四条判据 / 五域）

## Intent

<frozen-after-approval>

- ref: `80.9`；type: `story`；risk: `low`；hitl: `false`；covers: `["R1"]`；after: `[8]`；parallel_group: `pr-7`
- write_set: `docs/decisions/adr-0002-test-data-single-home.md`、`docs/decisions/README.md`
- description（完成时是什么状态）：
  `docs/decisions/adr-0002-test-data-single-home.md` 的 Decision 段把「守卫是 `tests/test_fixtures_contract.py` 的三条可执行判据」改成不写死条数的口径（原三条 → E80-S08 起四条，指向新增 Amendment），并在文末追加一条 `**Amendment（E80-S08，2026-11-29）**`：判据增至四条（新增「磁盘数据域集合 == `_DATA_DOMAINS` 白名单」双向判据）、数据域由三域扩到五域（+ `tls/`、`run_snapshots/`）；`docs/decisions/README.md` 的 ADR-002 行摘要同步为「四条可执行判据」。原 Context / Why 与决策叙述不改写，增量只进 Amendment。
- verify（必须逐条亲手跑并记结果）：
  `pytest tests/test_docs_links.py -q` 全绿 + `mkdocs build --strict` 0 warning
  + `grep -c '三条可执行判据' docs/decisions/adr-0002-test-data-single-home.md docs/decisions/README.md` 两文件均为 **0**
  + `grep -c 'Amendment（E80-S08' docs/decisions/adr-0002-test-data-single-home.md` == **1**

</frozen-after-approval>

## Boundaries & Constraints

**Always**

- 只写 3 个路径（write_set 两文件 + 本 plan）：`docs/decisions/adr-0002-test-data-single-home.md`、
  `docs/decisions/README.md`、`docs/Goal-5/tickets/epic-80-crash-auto-resume/tickets/story-e80-s09-adr-002-plan.md`。
- 增量只进文末 Amendment：Context 段、Why 段、状态行（仍是 `accepted`）、来源行（plan / commit `b75075a`）、
  治理面行全部逐字不动；Decision 段只替换「守卫是 … 三条可执行判据：…」这一句的口径。
- 遵守 `docs/decisions/README.md` 文首体例：一条一文件、一段式 Context / Decision / Why、点名 plan 与 commit、
  编号四位零填充；**不新增 ADR 文件、不动编号与「写入门槛」段**。
- 判据以实测数字回填：`tests/test_docs_links.py` 的 passed 数、`mkdocs build --strict` 的退出码与
  `^(WARNING|ERROR)` 计数、两条 `grep -c` 的实测值，一条不落。
- 写完核字节：两文件 `crlf=0`、无 BOM、末行有换行（9p 挂载上写入可能变异，实测复核）。

**Never**

- 不让 `三条可执行判据` 这个旧口径留在两个 write_set 文件里（entry verify 逐文件 `grep -c` 必须为 0）。
- 不改写 Decision 段里的三域叙述（`ws_tls/`、`contract_baselines/`、`js/`）——那是立项时的事实，
  现状五域在 Amendment 里说清。
- 不碰 `tests/**`（`tests/test_fixtures_contract.py` 与 `tests/fixtures/README.md` 均为 80.8/80.6 已交付物，
  本条零改动）、不碰 `docs/framework.md`、不碰 `_bmad-output/**`、不改 `docs/Goal-5/**` 既有文件。
- 不 `git commit`、不改票状态（状态写权限归 Step 08）。

## Plan

1. `docs/decisions/adr-0002-test-data-single-home.md:9`（Decision 段）：把「守卫是 `tests/test_fixtures_contract.py`
   的三条可执行判据：…」替换为不写死条数的口径——「守卫是 `tests/test_fixtures_contract.py` 的**可执行判据**
   （Epic 63 立项时三条，E80-S08 起四条，条数与增量见文末 Amendment）：…」，三项内容（stray / README 登记 /
   `fixtures_dir`）保留并把「`README.md` 必须登记全部数据域」收紧为「『数据域』表格行必须逐域登记全部数据域」。
   三域列举（`ws_tls/`、`contract_baselines/`、`js/`）逐字保留。
2. 同文件文末：`---` 分隔后追加 `**Amendment（E80-S08，2026-11-29）**` + 三条 bullet——① 判据增至四条
   （点名新增的双向判据 + README 只认表格行）；② 数据域三域 → 五域（+ `tls/`、`run_snapshots/`，并声明
   Decision 段的三域是立项时叙述、现状以本条与 `_DATA_DOMAINS` 为准）；③ 理由（`tls/` 长期在 README 之外
   而旧判据仍全绿 ⇒ 单向子串判据对该域不设防）。
3. `docs/decisions/README.md:8`（索引表 ADR-002 行）：摘要 `测试数据唯一宿 `tests/fixtures/` + 三条可执行判据`
   → `测试数据唯一宿 `tests/fixtures/` + 四条可执行判据`；其余 5 行与文首体例段、文末「写入门槛」段不动。
4. 逐条跑 entry verify 四条 + 字节核查，数字回填本节下方 `## Verification` 表。
5. 新建本 plan（frontmatter `baseline_revision` = `6dd0eae26d52d153a1b0a90c4c8fbe6ba5fd492f`）。

## Tasks & Acceptance

- [x] T1 Decision 段改为不写死条数口径，三域列举逐字保留（`:9`）。
- [x] T2 文末追加 `**Amendment（E80-S08，2026-11-29）**` 三条 bullet（判据四 / 五域 / 理由）。
- [x] T3 `docs/decisions/README.md:8` 摘要改「四条可执行判据」，其余行零改动。
- [x] T4 entry verify 四条全跑并记数（pytest / mkdocs / 两条 grep）。
- [x] T5 两文件字节核查（`crlf=0` / 无 BOM / 末行有换行）+ `git diff --numstat` 自洽。

**Acceptance（对应 entry description + verify）**

- **AC1**：ADR Decision 段不再出现旧口径字符串，改为「立项时三条，E80-S08 起四条，见文末 Amendment」，
  且 `ws_tls/`、`contract_baselines/`、`js/` 三域列举与 Context / Why / 状态行逐字未动。
- **AC2**：ADR 文末有且仅有一条 `**Amendment（E80-S08，2026-11-29）**`（`grep -c` == 1），内含四判据、
  五域、理由三项，并写明 Decision 段三域属立项时叙述。
- **AC3**：`docs/decisions/README.md` ADR-002 行摘要为「… + 四条可执行判据」，同文件其余内容零改动
  （`git diff --numstat` = `1 1`）。
- **AC4**：`pytest tests/test_docs_links.py -q` 全绿；`mkdocs build --strict` 退出 0 且 `^(WARNING|ERROR)` 计数 0。

## Verification

| 命令 | 期望 / 实测 |
| --- | --- |
| `.heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_docs_links.py -q`（**entry verify**） | **5 passed in 3.10s**（plan 落盘后复跑；首跑 3.13s 同绿） |
| `.heagent/tmp/py311-venv-linux/bin/python -m mkdocs build --strict`（**entry verify**） | **EXIT=0**，`2>&1 \| grep -c -E '^(WARNING\|ERROR)'` = **0**，`Documentation built in 6.61 seconds`（首跑 7.04s） |
| `grep -c '三条可执行判据' docs/decisions/adr-0002-test-data-single-home.md docs/decisions/README.md`（**entry verify**） | **ADR = 0 / README = 0** |
| `grep -c 'Amendment（E80-S08' docs/decisions/adr-0002-test-data-single-home.md`（**entry verify**） | **1** |
| `git -c safe.directory=/workspace diff --numstat docs/decisions/` | `9  1  docs/decisions/adr-0002-test-data-single-home.md` / `1  1  docs/decisions/README.md` |
| 字节核查（两文件） | `adr-0002…md` = 2586 字节 / `crlf=0` / 无 BOM / 末行有换行；`README.md` = 1424 字节 / 同左 |
| `git -c safe.directory=/workspace status --porcelain` | 2 个 `M`（两个 write_set 文件）+ 本 plan 未跟踪；`tests/**`、`docs/framework.md`、`docs/Goal-5/**` 既有文件无改动 |

## Implementation Notes

**为什么用 Amendment 而不改写 Context / Why**

- ADR 是**已批准决策的历史记录**（`README.md` 文首体例：一段式 Context / Decision / Why 并点名 plan 与 commit，
  状态 `accepted`）。改 Context 或 Why 等于重写「当时为什么这么定」，会让后来的读者以为 63.7 立项时就考虑了
  五域与双向判据——那是假的，且 ADR 的可追溯性（`b75075a` 那条 commit 的语境）会被抹掉。
- 决策叙述（「`tests/fixtures/` 是唯一宿」「`__file__` 锚定」）本轮并未被推翻，推翻的只是**守卫强度与域的
  清单**这两个可演进细节 ⇒ 用 Amendment 记录演进，主体保持冻结，符合「难以回退的决策记一次、演进叠加记录」。
- 因此 Decision 段只做一处最小手术：把写死条数的短语换掉，避免与现状冲突；三域列举**不**改。

**为什么保留立项时三域的叙述**

- 「分域目录（`ws_tls/`、`contract_baselines/`、`js/`）」描述的是 2026-11-18 立项时的分层形态，与
  `b75075a` 的搬迁动作一一对应；改成五域会让 Context 段「63.7 一次搬迁涉及 4 份契约基线 JSON 与 2 个 node
  探针」的叙述失去对应物。
- 现状由 Amendment 与 `tests/test_fixtures_contract.py::_DATA_DOMAINS`（唯一声明点）承载，两处同源；
  ADR 里显式写「数据域现状以 Amendment 与 `_DATA_DOMAINS` 为准」，读者不会被三域误导。

**为什么 Amendment 里要点名「单向子串判据对该域不设防」**

- 这是本次增量的**动因证据**，不是修辞：`tls/` 长期不在 README 数据域表里，旧判据仍全绿——只校验
  「白名单里声明的域有登记」，对磁盘上新增域零覆盖。只写「判据增至四条」而不写为什么，下一位读者会以为
  这是体例洁癖，进而把双向判据当可选项删掉。

## Plan Change Log

- 首版，无变更。

## 收口审查（entry 级，2026-11-29）

只读子会话（`tester` 角色）R1 规格对账 + R2 守卫有牙，结论 = **通过**（Critical 0 / High 0 / Medium 0 / Low 1 / Info 2）。

| # | 严重度 | 发现 | 去向 |
| --- | --- | --- | --- |
| 1 | Low | Decision 段把「『数据域』表格行必须逐域登记」（E80-S08 收紧后的口径）与「Epic 63 立项时三条」并列 ⇒ 时间口径轻微混叠，且该收紧在 Decision 与 Amendment 各出现一次 | **无需处置**：plan step 1 已显式授权该收紧，属受控冗余；reviewer 自评「不阻断、不必本轮改」 |
| 2 | Info | `_bmad-output/Goal-2-v6/…epic-63…` 三处仍写「三条可执行判据」 | **无需处置**：Epic 63 as-built 历史归档，改它等于篡改当时记录 |
| 3 | Info | Amendment 的「`tls/` 长期躺在 README 数据域表之外」未量化（README 行由 E80-S06 `e54b35b3` 补、判据收紧在 E80-S08 `14a6e3b6`） | **无需处置**：作动因叙述成立（判据侧全程未设防），非事实错误 |

**R2 注入反证（reviewer 实跑，只在 `.heagent/tmp/audit80s09/` 副本上做）**：把 Decision 段还原成旧句并删掉整段 Amendment ⇒ `grep -c '三条可执行判据'` 由 `0` 变 **1**、`grep -c 'Amendment（E80-S08'` 由 `1` 变 **0**，两条判据都判红；仓库文件未动。

**R1 关键核对**：`14a6e3b6~1:tests/test_fixtures_contract.py` 的旧判据实测为 `for domain in ("ws_tls","contract_baselines","js"): assert domain in text`（三域 + 全文子串单向）⇒ Amendment 对「旧状态」与「新状态」的双向描述都与代码对得上；Context / Why / 状态行 / 来源 commit `b75075a` 逐字未动。

**宿主复核**：`grep -c` 两文件 `0/0` + Amendment `1`；`pytest tests/test_docs_links.py tests/test_frame_index_contract.py tests/test_fixtures_contract.py -q` = **12 passed**；`mkdocs build --strict` = exit 0 / WARNING 0。
