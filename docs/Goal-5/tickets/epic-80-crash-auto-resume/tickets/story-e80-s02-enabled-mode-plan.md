---
ticket: 2
ref: 80.2
code: E80-S02
epic: epic-80-crash-auto-resume
risk: low
hitl: false
covers: ["R1", "R8"]
baseline_revision: 17f4ac5aaff3fd708d1fdf9b95277a9e394cc9e9
status: built
---

# E80-S02 · 自动续跑配置面（enabled + mode，默认关）

## Intent

<frozen-after-approval>

`Settings` 新增 `run_auto_resume_enabled: bool = False` 与 `run_auto_resume_mode: Literal["off","report","resume"] = "off"`；`enabled=False` 时 `mode` 一律按 `off` 处理；两键进配置白名单并同步计数/分类判据；`.env.example` 与 `docs/frame/config.md` 各补一行并注明「1 次上限写常数、不设键」。

</frozen-after-approval>

## Boundaries & Constraints

**Always**

- 只写五个文件：`src/heagent/config/__init__.py`、`src/heagent/config/catalog/groups.py`、
  `tests/test_config_catalog.py`、`.env.example`、`docs/frame/config.md`。
- 默认值必须是 `False` / `"off"`：INV-1「关档逐字等价」的配置面判据就是这两个默认值（R1）。
- 两键进**可写白名单**（`WHITELIST_GROUPS`），不落任何只读排除组；新增独立组
  `ConfigGroupSpec(id="auto_resume", label="运行自动续跑")`，不塞进语义不符的 `retention`
  （保留期管「删数据」，这两键管「崩溃后要不要接着跑」）。
- 计数判据与注释链同步：`tests/test_config_catalog.py::test_whitelist_keys_all_exist` 的
  `len(whitelist()) == 56` → `58`，并在上方注释链补一行两键来由。
- 两键的默认值 / 可写性 / 档位枚举必须有**显式用例**钉住（不只靠计数），见 Plan 第 3 步。
- 文档与 `.env.example` 都要写清三条口径：三档语义、默认关、**1 次/进程启动上限写常数不设键**。

**Never**

- 不加第三个配置键（尤其「二次确认」键）：档位切换的凭证就是 `run_auto_resume_mode` 本身
  （Decision 2026-11-29）。
- 不定义 `AUTO_RESUME_MAX_PER_PROCESS`（属 80.3 的 `agent/auto_resume.py`）；本 entry 只在注释/文档里
  声明「该上限是常数、不设键」。
- 不在 `Settings` 上实现 `effective_mode` 归一化（属 80.3 消费方 `_schedule_auto_resume`）：本层只承载
  两个取值，归一化语义写在注释与文档里，避免两处实现。
- 不放宽任何守卫来换绿：`mode` 是 `Literal` ⇒ 守卫由 `_derive_guard` 自动派生为 `enum`；`enabled`
  是 bool ⇒ 无守卫。**不动** `RESOURCE_CEILINGS` / `VALUE_GUARDS`（`test_the_ceiling_table_is_exactly_the_agreed_one`
  逐条钉死，且本 entry 不新增数值键）。
- 不碰 `tests/test_architecture_contracts.py`、`docs/framework.md`、`src/heagent/engine/container.py`、
  `tests/test_run_store_stale_running.py`（并行 lane 写集）。
- 不动派生文档里的键数/行数类数字（`docs/framework.md` §八等），交宿主批末统一重算。

## Plan

1. `src/heagent/config/__init__.py`：在 run 保留期区块（`prune_min_interval_seconds` 之后）新增
   `# ── Run 崩溃后自动续跑（E80，默认关）──` 小段，落 `run_auto_resume_enabled: bool = Field(default=False)`
   与 `run_auto_resume_mode: Literal["off", "report", "resume"] = Field(default="off")`，
   注释写明 R1（默认关 = 零行为变更）、三档语义、`enabled=False` ⇒ `off`、上限写常数不设键。
2. `src/heagent/config/catalog/groups.py`：`WHITELIST_GROUPS` 末位新增 `id="auto_resume"` 组，
   带中文注释说明「为何独立成组而不是并进 retention」。
3. `tests/test_config_catalog.py`：
   - 计数 `56 → 58` + 注释链补一行；
   - 新增用例 `test_auto_resume_keys_are_writable_and_default_off`：两键 `writable is True` /
     `group == "auto_resume"`；`Settings.model_fields` 默认值 `False` / `"off"`；
     `guards_for("RUN_AUTO_RESUME_MODE")` 为 `enum` 且 `values == ("off", "report", "resume")`。
4. `.env.example`：插在 `RUN_STALE_IDLE_HOURS` 区块之后，5 行注释 + 两行注释掉的键值。
5. `docs/frame/config.md`：配置项表 `prune_min_interval_seconds` 之后补两行（`run_auto_resume_enabled` /
   `run_auto_resume_mode`），说明档位语义 + 默认关 + 1 次上限常数 + 不设「二次确认」键。
6. 判据复跑：`tests/test_config_catalog.py`、`tests/test_config.py`（`.env.example` 覆盖每个 Settings 字段
   的守卫 `test_every_settings_field_is_documented_in_env_example`）、`tests/test_config_write.py`、
   `tests/test_cli_init_wizard.py`，再跑 `ruff check` / `ruff format --check` / `mypy`。

## Tasks & Acceptance

- [x] T1 `Settings` 两键落地，默认 `False` / `"off"` ⇒ AC：`test_auto_resume_keys_are_writable_and_default_off` 断言成立。
- [x] T2 两键在白名单内且分类无残留 ⇒ AC：`len(whitelist()) == 58`、`test_partition_is_complete` 的 `residue == []`。
- [x] T3 档位枚举由 `Literal` 派生为写通道守卫 ⇒ AC：`guards_for("RUN_AUTO_RESUME_MODE").kind == "enum"`，值域与 `Settings` 字段同一（单一事实源，不手抄第二份）。
- [x] T4 `.env.example` 覆盖两键 ⇒ AC：`test_every_settings_field_is_documented_in_env_example` 通过（`missing == []`）。
- [x] T5 `docs/frame/config.md` 两行并在文案中点明「1 次上限写常数、不设键」「不加二次确认键」。

## Verification

- `.heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_config_catalog.py -q` → **61 passed**（原 60 例 + 新增 1 例）。
- `... -m pytest tests/test_config.py tests/test_config_catalog.py tests/test_config_write.py tests/test_cli_init_wizard.py -q` → **313 passed**。
- `... -m pytest tests/test_architecture_contracts.py tests/test_docs_links.py -q` → **47 passed**（只读复核，未改这两个文件）。
- `... -m ruff check <三个 py 文件>` → `All checks passed!`；`ruff format --check` → `3 files already formatted`。
- `... -m mypy src/heagent/config/__init__.py src/heagent/config/catalog/groups.py` → `Success: no issues found in 2 source files`。
- `mkdocs build --strict` 由宿主批末统一跑（本 entry 的 verify 只认 pytest）。

## Implementation Notes

- 白名单是**派生**的（`whitelist()` = `WHITELIST_GROUPS` 展开），所以「加组」即「加键」，不存在第二处登记；
  唯一需要手改的是计数断言与注释链。
- 组 id 未被任何测试枚举（`test_groups_are_emitted_once_and_cover_every_item` 只断言唯一性、
  `unclassified` 不出现、条目总数 == `len(Settings.model_fields)`）⇒ 新增 `auto_resume` 组不触发白名单外的改动。
- 归一化（`enabled=False` ⇒ `off`）刻意**不**在本层实现：80.3 的 `effective_mode` 是唯一判定点，两处实现
  会漂移；本 entry 只保证默认值把「关档」钉死（R1 的配置面）。
- `mode` 的写通道守卫靠 `_derive_guard` 从 `Literal` 派生，未进 `VALUE_GUARDS`；这与 `LOG_FORMAT` 的显式
  登记不冲突（后者是历史键，`LOG_FORMAT` 也有显式条目）。上界表 `RESOURCE_CEILINGS` 零改动。
- `src/heagent/cli/wizard.py::COMMON_KEY_GROUPS` 是**另一套面**（init 向导的 40–60 项常用清单、自洽计数），
  与本 catalog 白名单不同源，本 entry 不往里加项。
- 派生文档数字（`docs/framework.md` 的键数/行数类表述、`docs/frame/config.md` 若出现的统计行）未在本 entry
  重算，交宿主批末统一处理。

## 收口审查（entry 级，2026-11-29）

只读审读子会话按 R1（规格对账）+ R2（守卫有牙）各查一遍，宿主串行执行注入反证。

**R1 结论**：6 条断言 5 条一致落地；`enabled=False ⇒ mode 按 off` 属**文字承诺、代码零实现**，但 Step 06 已把 `effective_mode`
显式派给 80.3（`step-06-refine-stories/report.md:46`「`3 after 2` —— `effective_mode` 由两键求值」），本 plan 的 Never 也写明
不在 `Settings` 上加归一化（避免两处判定漂移）⇒ 判定为**下游约束**而非本 entry 缺口。无 Critical / High。

**R2 注入反证表（宿主实跑，复原后逐字节回到基线）**

| 注入 | 期望 | 实测 |
| --- | --- | --- |
| `tests/test_config_catalog.py:385` `== 58` → `== 56` | 计数守卫红 | `1 failed, 60 deselected`（红在 `test_whitelist_keys_all_exist`） |
| `config/__init__.py:282` 默认 `"off"` → `"report"` | 默认值断言红 | `1 failed, 60 deselected`（红在 `test_auto_resume_keys_are_writable_and_default_off`） |
| 全部复原后 | 61 passed | 已复跑确认，且 `git diff` sha256 与注入前逐字节相同 |

**必须交给下游的三条约束（宿主在 80.3 / 80.6 任务书里落）**

- **80.3 必须补判据**：`effective_mode(enabled=False, mode="resume") == "off"`，该组合下 `_schedule_auto_resume` 返 `None`、
  scanner 零构造。否则 `docs/frame/config.md:96` / `.env.example:190` / `config/__init__.py:279` 三处承诺同时落空、
  R1/INV-1 在该组合下静默失守（实测反证：`RUN_AUTO_RESUME_ENABLED=false RUN_AUTO_RESUME_MODE=resume` 下 `Settings` 两值原样保留）。
- **常数名锁定**：`AUTO_RESUME_MAX_PER_PROCESS`（本文档与 `config/__init__.py:280` 已前向引用），80.3 必须沿用该名，否则文档漂移。
- **80.6 顺手补**：`run_stale_idle_hours` 至今未进 `docs/frame/config.md` 的配置项表（既有缺口，非本轮引入）。
