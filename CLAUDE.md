# CLAUDE.md

本文件是本仓库**唯一的代理指引**（Claude Code / Codex 等编码代理共用）：只放**去哪读**与**不可外包的纪律**；
项目事实（架构、命令、代码规范、发版、台账布局）一律外链，不在此复述——否则同一事实会有第二份真相。

> `AGENTS.md` 只剩一页指针，指向本文件（2026-12-04 合并裁定）。安全口径 canonical 见下方「安全声明」段（真源 `docs/framework.md` §4.18）。

## ⚠️ 安全声明

> **派生副本，真源 = [`docs/framework.md`](docs/framework.md) 的「安全口径（canonical）」（§4.18）。** 要素条目与真源
> 一一对应、不增不删；两者不一致时以真源为准。本段不承载独立论证，不得在此扩写要素正文。

HeAgent 执行 `shell` / 读写文件 / 调外部 API，并可连接**外部 MCP server**；工具返回内容直接进入模型上下文。

1. **三层非边界**：`SafetyGuard` / `PolicyEngine` / sandbox 后端均非真正安全边界。
2. **OS 级沙箱兜底**：容器档 Docker 后端默认未启用、启用也非绝对边界；MCP stdio 子进程在 `SANDBOX_BACKEND=docker` 且 daemon 可用时经同一镜像容器拉起（Epic 53 期二 53-5，D53-1 闭合），后端不可用时显性降级为宿主执行并每次 WARNING。
3. **本地模式**（listener 绑回环，默认）：HTTP 与 WS 均无认证、无 TLS；回环绑定不等于可信；`Origin` / `Host` 校验只是入口层 defense-in-depth；WS listener 可经 `WS_LOCAL_AUTH_ENABLED=true` 也强制 Bearer token（2026-11-04 D5 修订，默认关；开启时含旁路 `/api/cli/ws`、本机消费者都要带 token）；内网免认证档（`lan`）同样无认证、无 TLS，私有地址不等于同网段可信。
4. **非回环绑定两档，生产形态是 `wss` + token**（WS listener 绑非回环）：`external`（默认，Epic 56 D5）强制 `Authorization: Bearer <token>`（token 只读用户级 `~/.heagent/setting.md`，项目 `.env` 无效），缺 token 拒绝启动（fail-closed），认证不是绝对边界，浏览器 WebSocket API 无法自定义请求头；`WS_TLS_CERT_FILE` + `WS_TLS_KEY_FILE` 配齐即 `wss`（Epic 73），「加密 + token」才是完整生产形态，客户端不导入叶子证书，默认内置 CA（`ca.pem`，ADR-004 形态 B），备选为服务端身份公钥的 SPKI-SHA256 pin（`heagent tls fingerprint`）；两者都不随叶证书重签变化；`lan`（须显式 `WS_LAN_NO_AUTH=true`，Epic 72）无认证、无 TLS、只接受私有地址字面量，同网段任何设备都能驱使代理，每次启动 WARNING，只能靠网络侧兜底，且与 TLS **互斥**（`wss` + `WS_LAN_NO_AUTH=true` 拒绝启动）。
5. **端点可见性**：HTTP listener 没有对外模式；终端旁路 `/api/cli/ws` 只挂回环（`local`）listener，`lan` / `external` 恒不注册；只读通知流 `/api/notifications/ws` 随 listener 注册，`lan` / `external` 上同样可见（`external` 在 token 之后、`lan` 上无认证）——但仅在 `CRON_PUSH_ENABLED=true` 建起中枢时注册，默认关 ⇒ 路由不存在（客户端拿裸 403）。
6. **已知缺口与台账**：清单落 `_bmad-output/open-items.md`（「活动（未闭合）条目」节；闭合历史见 `_bmad-output/retrospective-all-cycles.md` §三），本节不复述。

落点提示：端口 / provider / 认证 / TLS 键等机制细节见 `docs/frame/network.md` 4.16（HTTP 入口）与 `docs/frame/websocket.md`（4.16.1 WS 入口）；非回环入口（`lan` / `external`）能提交 run 时**强烈建议**启用容器沙箱档（`--sandbox docker`）。

<!-- bmad:context -->
<!-- Managed by bmad-project-context. 2026-12-04 合并后代理指引真源 = CLAUDE.md；
     若 refresh 把块回填到 AGENTS.md，把块内容搬回此处并把 AGENTS.md 清回一页指针。 -->

## 文档指向（只放指针；事实一律外链）

| 想知道什么 | 权威落点 |
| --- | --- |
| 安装、Provider 配置、CLI / HTTP / WS 用法、常用命令、开发与门禁命令、发版 | [`README.md`](README.md) |
| 架构权威：数据流、模块 DAG 与依赖规则、各模块职责与边界、安全口径、技术规范（单文件 1000 行上限、包边界契约、注释与 Windows 规范） | [`docs/framework.md`](docs/framework.md) |
| 逐模块机制细节（子模块表、参数与默认值、逐 kind 发射点、调用链） | [`docs/frame/`](docs/frame/README.md)（编号同 framework 的 §4.x） |
| 安全口径（canonical）：三层非边界 / OS 沙箱兜底 / `local` · `lan` · `external` 三档 / 端点可见性 / 已知缺口 | [`docs/framework.md` §4.18](docs/framework.md#418-安全口径canonical) |
| 缺口台账与规划产物布局（goal 树、`_bmad-output/` 三代归档、台账守卫测试） | [`docs/framework.md` §8.5](docs/framework.md#85-台账与规划产物布局) |
| 门禁红了怎么分诊（`verify_baseline` 的 VERDICT 判读、耗时基线、marker 口径） | [`docs/development/testing.md`](docs/development/testing.md) |
| 沙箱后端、四档分级与会话目录 | [`docs/guides/sandbox.md`](docs/guides/sandbox.md) |
| 文档职责、权威顺序与阅读路径 | [`docs/README.md`](docs/README.md) |
| 当前 goal 与票树 | 指针 `docs/current` → `docs/<goal-id>/tickets/`：`tickets.py {status,next,mark} <goal\|epic 目录>`（**子命令在前**、目录按位置参数传，省略 `--project-root`；不带目录时按 `_bmad/custom/config.user.toml` 的 `active_initiative` 定位），`mark` 是状态唯一合法写路径 |

## 协作纪律（不可外包给工具的部分）

- **提交前必须呈报**：每次 `git commit` 前呈报提交信息与文件清单，得到明确同意后才执行；`提交代码` / `确认` 同样是触发词，不因措辞不同就自行提交。
- 提交信息用**中文** Conventional Commit（`feat(provider): 增加模型回退`）；只写修改点（改了什么 / 为什么），不写开发过程叙事（评审轮次、triage 统计、plan 闭合状态）——过程记录归 plan 与台账。提交前跑相关测试 + `ruff check` + `mypy`；PR 说明问题、方案、测试命令与兼容性影响。
- **monkeypatch 缝是搬移红线**：搬代码前先 `grep` patch 用的字符串路径（如 `heagent.cli.console._run_prompt`）。该约定现已由 `tests/test_patch_targets_resolve.py` 自动校验——`tests/` 里指向 `heagent.*` 的点分字符串目标解析不到即红，人工 `grep` 只作搬移时的定位辅助。
- 信任「读到的」而不是「记得的」：动包边界、新增 `cli/*.py` 子模块、改台账之前，先读对应契约测试（`tests/test_architecture_contracts.py`、`tests/test_deferred_*.py`）的头部注释与本文档指里的落点。

## 硬约束（违反即架构错误；判据 = `tests/test_architecture_contracts.py`）

- 依赖方向固定 `pub → config → providers/tools/context → engine → agent → cli/gui/goal`，下层不得反向导入入口层；旁支档位（memory/skills 对 engine 仅 TYPE_CHECKING、events、cron、network/、web/）见 framework §三
- 新增 provider / tool **禁止**从 `agent/` 导入
- `network/` 不得导入运行栈（agent/engine/providers/tools/memory/skills/context/cron/events）与配置（config/pub.projects/pub.workspace）；`network/ws_server.py` 不得导入 `network/http_server.py`（同层传输模块互不依赖，共享契约住 `http_protocol.py`）
- 跨模块数据用 Pydantic 模型（`pub/types.py`），**禁止**原始 dict
- 工具执行链固定为 **`PolicyEngine.evaluate()` → `ToolExecutor` → `SafetyGuard.check()` → handler**
- 改包间依赖必须同步 `FORBIDDEN_RUNTIME_IMPORTS` 并跑 `pytest tests/test_architecture_contracts.py -q`；新增/删除 `cli/*.py` 要同步 `test_cli_package_layout_is_pinned` 白名单
- `heagent/cli/__init__.py` 永不放 import（`test_cli_package_shell_stays_thin`）；子模块延迟导入必须指向实模块
- 单文件 ≤ 1000 行（framework §八「文件规模」行）

## 代理必须记住的三条操作口径

- **在仓库根启动**：`workspace_root` = 进程 cwd（从盘根启动会把整盘挂进容器沙箱）；Windows 用 `powershell scripts/start_heagent.ps1`
- **门禁红了第一步**：`python scripts/verify_baseline.py <用例> -q` 判「环境产物 vs 回归」，判读见 `docs/development/testing.md`
- **测试约定**：`StubProvider` 模拟、不调真实 API；provider 测试放 `tests/providers/`；异步由 `pytest-asyncio` 自动驱动

## 扩展点（详解见 `docs/frame/providers.md` / `docs/frame/tools.md`）

- Provider 实现 `send` / `stream` / `get_metadata`
- Tool 放 `tools/builtins/`：`@tool(read_only=...)`、路径经 `tools/path_safety` 校验、在 `builtins/__init__.py` 注册
- Skill 包必须包含带 frontmatter 的 `SKILL.md`；工作流资源用 `SkillPackage` 类型化读取

## 仓库卫生

- `.heagent/`、`_bmad-output/`、日志与本地状态是运行/规划产物；不提交密钥、`.env` 或生成文件

<!-- /bmad:context -->

## 块外手工区（refresh 不覆盖；纪律与运维指针放这里才能存活）

- **工程纪律四条款**（fails loud at load / 常量≠配置 / 空 catch 具名 / 不解释的对称破缺暗示漏提取）：canonical 在 [`docs/framework.md`](docs/framework.md) §8.4，本文件只留指针。
- **文档站与发版**：`mkdocs build --strict` 是 CI 文档门（依赖在 `pyproject.toml` 的 `docs` extra：`pip install -e ".[docs]"`），动 `docs/` 后本地先跑；发版 = `src/heagent/__init__.py::__version__` 与 `pyproject.toml` 同步 bump（纯 semver）+ `CHANGELOG.md` 归节，判据 `tests/test_release_workflow_contract.py`。
- **票树 = 新工作唯一入口**：对 bmad 说 build entry（如 62.1），独立 intent 走 bmad 立项；用法见上表「当前 goal 与票树」行；历史票树 `_bmad-output/Goal-3/tickets/`（Epic 70–73）、`Goal-2-v6/tickets/`（Epic 61–69）是只读归档；`_bmad/custom/config.user.toml` 的 `active_initiative` 是 gitignored 用户配置 ⇒ 换机器 / 新 clone 需重写；布局、读取范围与守卫测试见 framework §8.5。
- **WS/TLS 排障工具链**：`heagent tls {init,issue,rotate-key,fingerprint,verify}`（唯一签发入口）→ `scripts/ws_tls_attest.py`（四段承兑，`--self-check` 可离线自证）→ `scripts/ws_manual_probe.py`（配 `tls_ws_stub.py`）→ `scripts/cleanup_orphan_containers.ps1`；细节见各脚本头注释。
- **外网暴露（cpolar）**：`scripts/cpolar_tunnel.ps1`（起隧道并回读公网地址）→ `cpolar_selftest.ps1`（六项判据）→ `cpolar_publish.py --apply|--watch`（回填 App 的 `websocket_endpoint`）；默认 `tcp` 透传（客户端 CA / pin 照常适用），`-Protocol http` 在 cpolar 侧终结 TLS、pin 必然不匹配；公网地址唯一共享落点 `<数据根>/tmp/cpolar-address.txt`（数据根 = `~/.heagent/projects/<slug>/`，即 `WorkspacePaths.data_root`）；判据 `tests/test_cpolar_publish.py`，细节见脚本头注释。

### 规则 ↔ 强制手段对照表

> 每次人工纠偏同类失误≥2 次时优先补高一层守卫（架构 → 类型/lint/CI → 测试 → 仅规则）；表内规则一旦由架构消除则直接删行，无自动守卫项明确标「仅人工（Level 4）」。

| 规则 / 不变量 | 强制手段 |
| --- | --- |
| 依赖方向、`network/` 隔离、`cli/` 布局与薄壳、单文件 ≤1000 行 | `tests/test_architecture_contracts.py` + `scripts/static_contract_check.py`（CI + pre-commit） |
| 源码、脚本与示例禁引 `GLOBAL_*` 固化路径常量（统一动态 `HEAGENT_HOME`） | `tests/test_architecture_contracts.py::test_no_internal_frozen_global_config_constants` + `scripts/static_contract_check.py`（CI + pre-commit 共用扫描函数） |
| 源码、脚本与示例禁裸调 `.is_symlink()`（统一 `persist.is_link_or_junction`，防 Windows NTFS junction 穿透） | `tests/test_architecture_contracts.py::test_no_bare_is_symlink_calls` + `scripts/static_contract_check.py`（CI + pre-commit 共用扫描函数） |
| `src/` / `scripts/` / `examples/` / `tests/` 子进程 `text=True` 与文本读写显式 `encoding="utf-8"` | `tests/test_architecture_contracts.py::test_explicit_utf8_encoding_for_subprocess_and_text_io` + `scripts/static_contract_check.py`（CI + pre-commit 共用扫描函数） |
| 源码、脚本与示例禁裸 `.unlink()` 删锁文件（统一 `persist.retire_lock` 先持锁再删） | `tests/test_architecture_contracts.py::test_no_bare_lock_file_unlink` + `scripts/static_contract_check.py`（CI + pre-commit 共用扫描函数） |
| `tests/` 禁 `object.__new__` 绕过 `__init__`（防新增属性静默断层） | `tests/test_architecture_contracts.py::test_no_object_new_bypassing_init_in_tests` + `scripts/static_contract_check.py`（CI + pre-commit 共用扫描函数） |
| `tests/` 点分字符串 patch / monkeypatch 目标可解析 | `tests/test_patch_targets_resolve.py`（CI + pre-commit `fast-contract-guards`） |
| ruff `S###` ↔ bandit `B###` 抑制镜像、nosec 禁英文词 | `tests/test_security_suppressions.py`（CI + pre-commit `fast-contract-guards`） |
| 注释与 docstring 语言分面、段标题单一形态 `# ── 段名 ──` | `tests/test_comment_conventions.py` |
| 五份契约基线零漂移（导出 / 路由 / 异常 / 传输错误码 / 框架错误码） | `scripts/contract_snapshot.py --check` + `tests/test_contract_baselines.py`（CI + pre-commit） |
| 安全口径派生副本、WS 端点可见性、`CLAUDE.md` 单源、文档链接 | `tests/test_security_posture_contract.py` + `tests/test_architecture_contracts.py` + `tests/test_docs_links.py` + `mkdocs build --strict` |
| MkDocs 本地导航页须入库 | `tests/test_shipped_assets.py`（CI pytest + pre-commit `shipped-assets`） |
| `heagent doctor` 检查组数与诊断码数文档同步 | `tests/test_cli_doctor.py::TestDoctorDocsCountParity` |
| 本地门禁 / pre-commit ↔ CI `lint` 双向一致 + 运行态 `.heagent/{runs,cron,memory}` 零泄漏 | `tests/test_quality_gate.py` + `scripts/quality_gate.py`（CI `test` job `--check-runtime-state-clean`） |
| 台账活动计数三站点一致与 67 基线 ID 守恒 | `tests/test_deferred_id_registry.py`（CI + pre-commit 静态预检）+ `tests/test_deferred_ledger.py` |
| 发版双版本号同步与 `CHANGELOG.md` 归节 | `tests/test_release_workflow_contract.py` |
| 代码风格 / 严格类型 / 安全扫描 | `ruff check` + `ruff format --check` + `mypy src` + `bandit -r src/ -ll`（CI + pre-commit） |
| 提交前呈报、中文 Conventional Commit 写法、长会话读回防串扰 | 无自动守卫 — 仅人工 / 协作纪律（Level 4） |

## Agent skills

### Issue tracker

Repo-local BMAD ticket tree (`docs/current` → `docs/<goal-id>/tickets/`), plus `todo/todo.md` and `_bmad-output/open-items.md`. See `docs/agents/issue-tracker.md`.

### Triage labels

Canonical five-role vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context (`docs/GLOSSARY.md` + `docs/decisions/`). See `docs/agents/domain.md`.

## 本机环境注意（非项目事实）

- 本地 Python 3.13 的 `pytest --cov` 有 pydantic-settings × coverage 兼容问题 ⇒ 本地验证用不带 `--cov` 的 `pytest`，覆盖率门交给 CI 与 `scripts/quality_gate.py`。
- **venv 不激活、直接用**：跑 Python / pytest / ruff / mypy 一律走 `.venv/Scripts/` 下的解释器绝对路径（代理每次工具调用都是全新 shell，激活状态不跨调用保留，激活本身无意义）；把 `Activate.ps1` 粘进对话输入框不会执行任何命令，且 `/命令` 只有作为消息第一个词才被识别（2026-12-01/03 两起误贴靠模型补救，勿依赖）。
