---
ticket: 8
ref: 80.8
code: E80-S08
epic: epic-80-crash-auto-resume
risk: low
hitl: false
covers: ["R1"]
baseline_revision: e54b35b3e29f5eea46b67fe8dd57f0f0adc52fe1
status: built
---

# E80-S08 · 跨文档枚举与夹具域契约补齐

## Intent

<frozen-after-approval>

- ref: `80.8`；type: `story`；risk: `low`；hitl: `false`；covers: `["R1"]`；after: `[6]`；parallel_group: `pr-6`
- write_set: `docs/framework.md`、`tests/test_fixtures_contract.py`
- description（完成时是什么状态）：
  `docs/framework.md` 的 frame 索引表把 `frame/agent.md` 摘要补上「自动续跑」（现在只写 façade/状态与参数/注入顺序/子 Agent）；`tests/fixtures/README.md` 已补 `tls/` 与 `run_snapshots/` 两域，故 `tests/test_fixtures_contract.py` 的数据域白名单由三域（`ws_tls` / `contract_baselines` / `js`）扩到五域，并在该文件头注释写明「新增数据域必须同时进白名单，否则本守卫对该域不设防」；判据自带注入反证（从白名单删一域 ⇒ 红）。`docs/framework.md` 只改 frame 索引摘要行，不碰 §4.18 / §8.x / S-3 矩阵块。
- verify（必须逐条亲手跑并记结果）：
  `pytest tests/test_fixtures_contract.py tests/test_docs_links.py tests/test_frame_index_contract.py tests/test_security_posture_contract.py tests/test_workflow_transition_reason.py -q` 全绿
  + `mkdocs build --strict` 0 warning
  + 注入反证（白名单删 `run_snapshots` ⇒ 该测试转红）

</frozen-after-approval>

## Boundaries & Constraints

**Always**

- 只写 3 个路径（write_set 两文件 + 本 plan）：`docs/framework.md`、`tests/test_fixtures_contract.py`、
  `docs/Goal-5/tickets/epic-80-crash-auto-resume/tickets/story-e80-s08-plan.md`。
- `docs/framework.md` 只改第七节 frame 索引表的 `frame/agent.md` **一行摘要**，改完用
  `grep -n "frame/agent.md" docs/framework.md` 复核只动索引表那一行（另一处是 §4.2 末尾的
  细节指针行 `:176`，必须逐字不动）。
- 判据以**磁盘为真源**求双向差集：新增域未进白名单 ⇒ 红；白名单留了不存在的域 ⇒ 红。
- 注入反证要**做实并复原**：临时删 `run_snapshots` ⇒ 跑红 ⇒ 逐字节回写 ⇒ `sha256sum` 前后对账。
- 注释 / docstring 用中文；段标题用 `# ── 段名 ──`；行宽 120（`ruff.toml:1`）。

**Never**

- 不改 `tests/fixtures/README.md`（80.6 已交付五域登记表，本条零改动）。
- 不碰 `docs/framework.md` 的 §4.18 安全口径（canonical）、§八技术规范（含 §8.4 / §8.5）、
  S-3 过渡矩阵块；不改任何链接与锚点。
- 不改其它判据文件：`tests/test_architecture_contracts.py`、`tests/test_docs_links.py`、
  `tests/test_frame_index_contract.py`、`tests/test_security_posture_contract.py`、
  `tests/test_workflow_transition_reason.py` 全部只读（后者是本条 verify 的守门人，不是交付面）。
- 不改 `src/**`、不新增 / 不删除 `tests/fixtures/` 下任何目录与文件。
- 不 `git commit`、不改 `docs/Goal-5/progress.md` 与 `docs/Goal-5/tickets/**` 既有文件
  （本 plan 是唯一新建项）。

## Plan

1. `docs/framework.md:506`：索引行摘要 `façade、状态与参数、注入顺序、子 Agent` →
   `façade、状态与参数、注入顺序、子 Agent、自动续跑`（`Path.read_bytes().replace()` 单次替换，
   断言 `count == 1` 防误伤；UTF-8 多字节串走字节层，避免 sed 的编码不确定性）。
2. `tests/test_fixtures_contract.py:1-21`：模块 docstring 由「三条判据」扩到四条，新增第 3 条
   （磁盘 ⇄ 白名单双向相等）与一段纪律说明「新增数据域必须同时进 `_DATA_DOMAINS` 与
   `fixtures/README.md`，否则本守卫对该域不设防」。
3. 同文件 `:26-27`：新增常量 `FIXTURES_ROOT = TESTS_ROOT / "fixtures"`，把散在两处的
   `TESTS_ROOT / "fixtures"` 收成一处（第 3、4 例与 `_disk_data_domains()` 共用）。
4. 同文件 `:34-46`：新增 `# ── 数据域白名单（唯一声明点） ──` 段标题 + `_DATA_DOMAINS` 五元组
   （`ws_tls` / `contract_baselines` / `js` / `tls` / `run_snapshots`），docstring 写明
   「建目录 + 登记白名单 + 登记 README 三件事一起做」。
5. 同文件 `:63-69`：新增 `_disk_data_domains()`——`FIXTURES_ROOT.iterdir()` 只取目录，
   排除 `_RUNTIME_RESIDUE` 与 `.` 开头的隐藏目录（运行期残留在两侧都不参与判定）。
6. 同文件 `:79-83`：`test_readme_registers_all_data_domains` 登记形态由裸子串 `domain in text`
   收紧为 `` f"`{domain}/`" in text ``（反引号 + 尾斜杠），并改为收集全部缺失域一次报出。
7. 同文件 `:86-101`：新增 `test_disk_data_domains_match_whitelist`——`on_disk - declared`
   （`undeclared`）与 `declared - on_disk`（`phantom`）双差集，任一非空即红，报错文案同时点名
   两个方向与纪律原句。
8. 同文件 `:104-107`：`test_fixtures_dir_fixture_resolves` 改用 `FIXTURES_ROOT`（断言值不变）。
9. 收尾：跑 entry verify 三条 + `ruff check` / `ruff format --check` / `mypy`，数字回填本节下方
   「Verification」表。

## Tasks & Acceptance

- [x] T1 `docs/framework.md:506` 摘要补「自动续跑」，`grep -n "frame/agent.md"` 复核只动索引行
      （`:176` 的细节指针行逐字未动）。
- [x] T2 模块 docstring 扩到四条判据 + 纪律原句（`tests/test_fixtures_contract.py:1-21`）。
- [x] T3 `FIXTURES_ROOT` 常量（`:27`）+ `_disk_data_domains()`（`:63-69`）。
- [x] T4 `_DATA_DOMAINS` 五域白名单（`:34-46`），带 `# ── 段标题 ──`。
- [x] T5 README 登记判据收紧到 `` `域/` `` 形态（`:72-76`）。
- [x] T6 双向判据 `test_disk_data_domains_match_whitelist`（`:79-92`）。
- [x] T7 `test_fixtures_dir_fixture_resolves` 改用 `FIXTURES_ROOT`（`:95-99`）。
- [x] T8 注入反证 A（删 `run_snapshots` ⇒ 红）+ 复原 sha256 对账；附加反证 B（加 `phantom_domain`
      ⇒ 双向都红）后再次复原对账。

**Acceptance（对应 entry description + verify）**

- **AC1**：`docs/framework.md` 第七节索引表的 `frame/agent.md` 行摘要含「自动续跑」；diff 恰
  `1 insertion / 1 deletion`，`§4.18` / `§八` / S-3 矩阵块零改动（`test_security_posture_contract.py`
  与 `test_workflow_transition_reason.py` 全绿实证）。
- **AC2**：`_DATA_DOMAINS` == 五域，与磁盘真实子目录集合逐字相等（4 passed 实证）。
- **AC3**：白名单删一域 ⇒ `test_disk_data_domains_match_whitelist` 红且报错文案点名该域；
  逐字节复原后 sha256 与注入前一致、复绿。
- **AC4**：文件头注释含纪律原句「新增数据域必须同时进白名单…否则本守卫对该域不设防」。
- **AC5**：`tests/fixtures/README.md` 零改动（`git status --porcelain` 只列 2 个 write_set 文件 + 本 plan）。

## Verification

| 命令 | 期望 / 实测 |
| --- | --- |
| `.heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_fixtures_contract.py -q` | **4 passed in 2.09s** |
| `… -m pytest tests/test_fixtures_contract.py tests/test_docs_links.py tests/test_frame_index_contract.py tests/test_security_posture_contract.py tests/test_workflow_transition_reason.py -q`（**entry verify**） | **86 passed in 5.79s** |
| `.heagent/tmp/py311-venv-linux/bin/python -m mkdocs build --strict`（**entry verify**） | **EXIT=0，`^(WARNING\|ERROR)` 计数 = 0**，`Documentation built in 6.76 seconds` |
| 注入反证 A：临时删 `run_snapshots`（白名单剩四域）后 `pytest tests/test_fixtures_contract.py -q`（**entry verify**） | **红：`1 failed, 3 passed in 3.24s`**，失败断言原文见下方「注入反证」 |
| 复原 A：逐字节回写后 `sha256sum` | **`e8ac9945385007bab76233493484d18fdc415f11d9c5e642a42af80456195e15`**（与注入前逐字相同）→ 复跑 **4 passed in 2.01s** |
| 注入反证 B（附加）：白名单加 `phantom_domain` 后同命令 | **红：`2 failed, 2 passed in 3.14s`**（README 登记例 + 双向例，双向例点名「声明了但磁盘没有: `['phantom_domain']`」） |
| 复原 B：逐字节回写后 `sha256sum` | **同上 sha256 逐字相同** → 复跑 **4 passed in 2.01s** |
| `.heagent/tmp/py311-venv-linux/bin/python -m ruff check tests/test_fixtures_contract.py` | `All checks passed!` |
| `… -m ruff format --check tests/test_fixtures_contract.py` | `1 file already formatted` |
| `MYPYPATH=src … -m mypy tests/test_fixtures_contract.py` | `Success: no issues found in 1 source file` |
| `git -c safe.directory='*' diff --numstat` | `1  1  docs/framework.md` / `55  10  tests/test_fixtures_contract.py`（后者 HEAD 55 行 → 本轮 **100 行**，与 `55 − 10` 自洽） |
| `grep -n "frame/agent.md" docs/framework.md` | `:176` 细节指针行未动、`:506` 索引行含「自动续跑」 |
| `sha256sum docs/framework.md tests/test_fixtures_contract.py` | `875bd223ebdb…22916` / `e8ac99453850…56195e15` |

### 注入反证 A 的失败断言原文

```
E       AssertionError: tests/fixtures/ 的数据域与 _DATA_DOMAINS 白名单不一致（磁盘有而未声明: ['run_snapshots']；声明了但磁盘没有: []） —— 新增数据域必须同时进白名单与 fixtures/README.md，否则本守卫对该域不设防
E       assert (not ['run_snapshots'])
tests/test_fixtures_contract.py:88: AssertionError
```

## Implementation Notes

**为什么不能只把三域元组扩成五域（收口审查发现 ② 的实质）**

- 旧断言是**单向**的：`for domain in ("ws_tls", "contract_baselines", "js"): assert domain in text`。
  它只回答「白名单里写了的域在 README 里有登记」，对「磁盘上多出来的域」零覆盖。
- 实证（本轮只读探针，见下）：`tests/fixtures/tls/` 这些天一直躺在判据之外——即使在旧版上把
  README 的 `tls/` 整行删掉，裸子串判据仍为 `True`（`"tls" in text` 被 `ws_tls` 命中）。
- 所以「扩成五域」只是把**声明**补全，判据方向没变；entry verify 要求的「删一域 ⇒ 红」在单向
  断言下**做不到**（删白名单只会让测试更弱）。必须补反方向：以磁盘真实子目录集合为真源，
  求 `on_disk - declared` 与 `declared - on_disk` 双差集。

**三处细节设计的理由**

- **README 登记判据收紧到 `` `域/` ``**：`tls` 是 `ws_tls` 的子串，裸子串匹配会让 `tls` 的登记
  检查恒真。带反引号与尾斜杠后与 README 表格的真实写法一致（表格列名就是 `` `tls/` ``），
  且不误伤 `` `ws_tls/README.md` `` 这类顺带提到的形态之外的内容（该形态本身仍含 `` `ws_tls` `` 之外
  的尾斜杠，命中来自表格首列）。
- **磁盘侧排除运行期残留与隐藏目录**：`fixtures/__pycache__`、`fixtures/.pytest_cache` 会在跑测试
  后凭空出现，纳进判定会让守卫变成「跑过一次就红」的噪声源。排除名单与第 1 例共用
  `_RUNTIME_RESIDUE`，两侧口径同源。
- **报错文案带纪律原句**：注入反证时人第一眼看到的就是这条 message，把「新增数据域必须同时进
  白名单与 fixtures/README.md」写进断言体，比写在 docstring 里更难被跳过。

**实证：旧判据对 `tls/` 不设防（只读探针，未改 README）**

```
tls 行已删（内存副本）: 21 行
旧的裸子串判据 `'tls' in text`      -> True      # 被 ws_tls 命中 ⇒ 假通过
新的反引号判据 "`tls/`" in text     -> False     # 真能发现缺登记
旧三域元组 = ('ws_tls', 'contract_baselines', 'js')   # run_snapshots 完全不在守卫范围
```

**注入反证为什么选 `run_snapshots`**

- 它是五域里**最年轻**的域（E80-S05 新建，同日入 README），最贴近「将来新增域忘了登记」的真实
  场景；同时它在 `_DATA_DOMAINS` 元组末位，删改不会影响 README 登记例的判据（该例仍绿），
  能让红点精确落在双向例上（实测 `1 failed` 且失败者就是 `test_disk_data_domains_match_whitelist`）。
- 反证 B（`phantom_domain`）覆盖反方向，证明白名单不会退化成「写了没人校验的注释」。

## Plan Change Log

- 首版，无变更。

## 收口审查（entry 级，2026-11-29）

只读子会话（`tester` 角色）按 R1 规格对账 + R2 守卫有牙两镜头审读，结论 = **通过**
（Critical 0 / High 0 / Medium 0 / Low 5）。全部发现的去向：

| # | 严重度 | 发现 | 去向 |
| --- | --- | --- | --- |
| 1 | Low | `_disk_data_domains()` 排除点前缀目录 ⇒ `fixtures/.legacy/` 这类域在双向判据与 stray 判据**两侧都不可见**（审读沙箱实测注入后仍 4 passed） | **已落改**：删 `not path.name.startswith(".")`（`_RUNTIME_RESIDUE` 已覆盖真实运行期残留，该条件纯冗余），docstring 记明理由；宿主注入 `tests/fixtures/.legacy_domain/` 复核 ⇒ 红并点名 `.legacy_domain` |
| 2 | Low | README 判据原为**全文子串** ⇒ 散文里提一句即假通过（审读沙箱 J1 实测 4 passed），与 docstring「登记『数据域』表」的措辞不符 | **已落改**：只认表格行（`|` 起头）里的 `` `域/` ``；宿主注入「删 `run_snapshots/` 表格行 + 约定节散文补一句」复核 ⇒ 红 |
| 3 | Low | `## Verification` 写「后者 60 → 100 行」，实际 HEAD 55 行（同表 `55 10` numstat 自洽） | **已落改**：改为「HEAD 55 行 → 本轮 100 行，与 `55 − 10` 自洽」 |
| 4 | Low | README 形态收紧到 `` `域/` `` 后，「去尾斜杠」式重排会红 | **无需处置**：属显式严格（红，不是静默假通过）；口径已写进 test docstring |
| 5 | Low | `docs/decisions/adr-0002-test-data-single-home.md:9` 与 `docs/decisions/README.md:7` 仍写「三条可执行判据」+ 三域，与本轮「四条判据 / 五域」不一致 | 越出冻结 `write_set` ⇒ 按闭环标准在本 epic 追加 **80.9**（`hitl=false`、`after=[8]`）；ADR 正文按「Amendment 追加」处理，不改写原决策叙述 |

**落改后再验证（宿主实跑）**

| 命令 | 实测 |
| --- | --- |
| `pytest tests/test_fixtures_contract.py -q` | **4 passed**（落改后） |
| entry verify 5 文件 | **86 passed in 5.91s** |
| `ruff check` / `ruff format --check` / `mypy` | `All checks passed!` / `1 file already formatted` / `Success: no issues found` |
| `mkdocs build --strict` | exit 0，0 WARNING |
| 注入复核 ①（删白名单 `run_snapshots`） | 红：`1 failed`，点名「磁盘有而未声明: ['run_snapshots']」 |
| 注入复核 ②（建 `tests/fixtures/.legacy_domain/`） | 红：`1 failed`，点名「磁盘有而未声明: ['.legacy_domain']」 |
| 注入复核 ③（删 README `run_snapshots/` 表格行 + 散文补一句） | 红：`2 failed`（README 例 + 双向例） |
| 复原 | 三条注入全部逐字节复原：`tests/fixtures/README.md` sha256 前后均为 `15b89a89…494e6f`；工作树回到 2 个 `M` + 1 个未跟踪 plan |

R2 结论：新增/改动的守卫在**三个方向**都有反证（磁盘多域 / 白名单删域 / README 缺表格行），不是恒真守卫。
