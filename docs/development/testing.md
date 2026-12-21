# 测试与门禁判读说明

> 目的：让「门禁红了」这件事有**可执行的分诊流程**，而不是每轮靠记忆判断「这条大概是环境噪声」。
> 归属：`tests/` 的组织与标记口径见 `CLAUDE.md`「测试约定」与 `pyproject.toml` 的 `[tool.pytest.ini_options]`；本文件只讲**怎么跑、怎么判**。

## 一、本地全门

```bash
python scripts/quality_gate.py     # 八门：静态契约预检 → 契约快照 → goal 冒烟 → 全量回归 + 覆盖率 87% →
                                   #       ruff lint → ruff format --check → mypy → bandit -ll（fail-fast）
```

> 第 0 门 `static contract check`（2026-12-08 起）是 `scripts/static_contract_check.py`：**零第三方依赖**的
> 静态预检，守五类结构性漂移——运行期反向依赖（`FORBIDDEN_RUNTIME_IMPORTS` 逐包）、`src/heagent/**/*.py`
> 单文件 ≤1000 行、`cli/*.py` 与布局白名单双向相等、五份基线**齐全（不缺、不留孤儿）**且
> `exception_types.json` 的类仍在源码里（`classes` 为空、条目不是对象同样判红）、文档链接与锚点。单次约 1 s。
> 它的**规则真源仍是 `tests/` 的契约用例**（脚本用 AST 把常量表与纯函数内核搬出来 exec，不复制第二份规则；
> 基线清单复用 `scripts/contract_snapshot.py` 的 `SNAPSHOT_NAMES`；抽不到就 fail loud 退出码 2）；
> `tests/test_docs_links.py` 只依赖标准库，被直接按路径加载后调用。
> 用途：环境缺 pydantic / pytest 无法收集时，这一门仍能**点名到文件**，而不是只留一句 `ImportError`
> ⇒ 所以它排**第 0 门**（本地门序首位；CI `lint` job 里在 `pip install` 之前）。
> 独立复跑：`python scripts/static_contract_check.py`（`--json` 机器可读、`--self-check` 注入反证有牙，11 条）。

> 第 0.5 门 `contract snapshot`（2026-11-11 起）守 INV-1/INV-2/INV-3/INV-8：公共导出面、传输路由表
> （HTTP `Route` **与** WS `WebSocketRoute`）、异常类型集合、传输错误码与错误信封键集、框架错误码归属
> 共五份基线的漂移；
> 单次约 0.4 s。红了先跑 `python scripts/contract_snapshot.py --check` 看 diff。
>
> 五份基线：`public_exports.json` / `transport_routes.json` / `exception_types.json` /
> `transport_errors.json` / `error_codes.json`。`transport_errors.json` 每个错误码一项（`status` / `code` / `keys`），
> `status` 有值为「能静态确定」（来源见 `status_source`：集中表 `_CONSOLE_ERROR_STATUS` 或
> `_json_error(..., status_code=N)` 调用点），`null` + `status_source="unmapped"` 表示枚举里有、
> 网络层无静态可确定出口 —— **不猜值**，该清单即 `unmapped_codes`。
> `error_codes.json` 是框架错误码的**只增不复用**守卫：`{code: 归属类}` 逐条冻结，删码或改归属即红并
> 点名该 code（新增码放行）；源码侧 `code` 字面量与 `error_catalog()` 的顺序表经 AST 解析取真源，
> 与运行时的 `error_catalog()` 交叉校验（解析器漂移同样红）。
> `--print --only <kind>` 打印当前快照不落盘，供子集/棘轮类守卫读现状。

分项复跑（定位失败时用）：

```bash
pytest -q --ignore=tests/test_cli_http_lifecycle.py   # 全量回归（快，不带覆盖率）
pytest --cov --cov-report=term-missing                # 覆盖率
ruff check src tests examples && ruff format --check src tests examples
mypy src && mypy src --platform linux                 # 本地双跑：CI 在 ubuntu 上跑，平台相关告警不同
bandit -r src/ -ll
```

### 实测耗时基线（2026-11-11 起维护）

> `scripts/quality_gate.py:14` 的 `GATE_TIMEOUT_SECONDS = 900` 是**门限常量**，不是实测耗时。
> 下表记录真实墙钟，用于判断「这次是不是异常变慢」。

| 日期 | HEAD | 命令 | wall clock | 备注 |
|---|---|---|---|---|
| 2026-11-11 | `ec387f0` | `python scripts/quality_gate.py`（PATH 前置 py311 venv） | **316 s** | 七门全绿（含第 0 门契约快照）；bandit Medium 0 / High 0、Low 8；覆盖率门通过 |
| 2026-11-11 | `ec387f0` | `pytest tests/test_agent_loop.py -q` ×5 取中位数 | **20.8 s** | 曳光弹；单次区间 20.6–21.2 s |
| 2026-11-11 | `ec387f0` | `pytest -m "not integration and not benchmark" -q` | **200 s** | 全量回归单独跑：4296 passed / 50 skipped / 25 deselected |

判读口径：

- 全门 310 s 相对 900 s 门限余量约 **2.9×**；某次显著超过 ~600 s 时，先怀疑环境（9p 挂载 / 容器冷启动 / 依赖重装）而非回归。
- 曳光弹 20.8 s 是「改一轮代码后最快拿到反馈」的时间尺度；单条 story 的验证优先跑它而不是全门。
- **刷新规则（2026-11-13 补入）**：换机器、换 Python 大版本、或任一次实测与本表偏差 **>30%** 时重测并更新本表（参考：同一 HEAD 上已观察到全门 316 s / 302 s / 243 s 三值，量级一致、数字会漂）。
- 容器内跑必须 `export PATH=<venv>/bin:$PATH`，否则 `quality_gate.py` 在 ruff 门直接失败（`ruff: not found`）。
  用 `SANDBOX_DOCKER_IMAGE=heagent-sandbox:3.11-gates` 时**不需要**前置：镜像已把 `pytest` / `ruff` / `mypy`
  装进镜像 PATH（`docs/guides/sandbox.md` §3.2），容器内直接 `pytest` / `ruff check` / `mypy src` 即可
  （2026-12-09 实测，见 §六 末条）。venv 前置只适用于基础镜像或未切镜像的场景。
- **门数以代码为准（2026-11-13 补入）**：本地门数量与内容以 `scripts/quality_gate.py` 的 `COMMANDS` 元组为准（当前 8 门，首条是「第 0 门：静态契约预检」、第 0.5 门是「契约快照」；零依赖门必须排在首位，判据 `tests/test_ci_gate_parity.py::test_dependency_free_precheck_runs_first`）。文档与 `CLAUDE.md` 里「六门 / 七门 / 八门」之类的列举只是导读，**不在那里维护门数**。

## 二、红了怎么办：先证明「是不是我弄红的」

**先跑基线复跑脚本**，而不是先读代码：

```bash
python scripts/verify_baseline.py tests/test_cli_http_lifecycle.py -q
```

它做的事：`git worktree add --detach <临时目录> HEAD` → 在**干净的 HEAD 副本**上用当前解释器跑同一批
用例 → 打印两边结论 → 清理 worktree。判读规则：

| 现象 | 结论 | 处置 |
|---|---|---|
| 工作区红 + 基线**同样红** | 环境产物（与本次改动无关） | 在汇报里写明「基线复跑同样红」并钉住命令与数字；不要改代码去迁就 |
| 工作区红 + 基线**绿** | 本次改动引入的回归 | 必须修，不能靠 marker / skip 掩盖 |
| 基线跑不起来（缺依赖 / worktree 失败） | 脚本自身失败（exit 2） | 先解决取证环境，**不得**把「跑不起来」当成「基线绿」 |

为什么用 worktree 而不是 `git stash`：本仓可能被多个会话并发编辑（见 `AGENTS.md` 与
`_bmad-output/open-items.md`），`stash` 会动工作区、影响别人；
`worktree add --detach` 只读 HEAD，用完即删。

**别把两个脚本的职责混起来**：本节的 `scripts/verify_baseline.py` 判「**这次门的红是不是本次改动弄的**」
（工作区 vs 干净 HEAD 两侧 verdict）；`scripts/verify_world.py` 判「**一次 run 有没有在世界里留痕**」
（`create / doctor / ledger / cleanup` 四子命令，world 落 `<data_root>/tmp/verify/<run_id>/`，ledger 给
`CLEAN(0) / LEAK(1) / UNVERIFIABLE(2)` 三档，`HEAGENT_HOME` 未密封 / 无 docker / 无 key 一律 2 绝不 0）。

## 三、标记（marker）口径

| marker | 含义 | 默认是否运行 |
|---|---|---|
| `embedded_http_service` | 用**真实** HTTP/WS 服务与随机端口（退出 `tests/conftest.py` 的默认替身） | 运行 |
| `integration` | 真实外部依赖 E2E（需凭据 / 网络） | 不运行（`pytest -m integration` 显式） |
| `benchmark` | 性能基准（既有 `benchmark` fixture 用例，也有**比值型**判据：技能匹配提速 >30%、冷启动省 >20%） | 不运行（`pytest -m benchmark --benchmark-autosave …`） |
| `no_auto_workspace` | 路径安全测试不自动设 workspace root | 运行 |

写「端口已释放」类断言时用 **connect 判据**（未监听 ⇒ `ECONNREFUSED`），不要用 `bind`：服务关闭后
同四元组的 TIME_WAIT 会让 `bind` 报 `EADDRINUSE`（Linux 要 `SO_REUSEADDR` 才能立刻重绑，Windows 的
`SO_REUSEADDR` 又会允许抢占别人的端口 ⇒ 两头都不可靠）。历史实例见下节。

## 四、历史噪声记录（已修，勿重复归因）

| 日期 | 现象 | 根因 | 处置 |
|---|---|---|---|
| 2026-10-24 | `tests/test_cli_http_lifecycle.py` 三条「端口已释放」探针在 WSL2 / 容器上恒红（`OSError: [Errno 98] Address already in use`） | 探针用 `bind` 判定，撞上关停后的 TIME_WAIT（正常 OS 行为，不代表端口仍被监听） | 探针改为 `connect` 判据（`_assert_port_free`）；修复后该文件 **10 passed**。此前三个周期都把它当环境噪声，属**判据缺陷**而非环境限制 |

## 五、用例分层（L0–L3，2026-11-11 起）

> 目的：让「改一轮代码该跑哪一层」有统一口径，而不是每次凭感觉决定跑全量还是只跑一个文件。
> 各层耗时取自 `docs/development/testing.md` 上文的实测基线。

### L0 契约守卫（秒级，改任何代码都先跑）

```bash
python scripts/contract_snapshot.py --check          # 五份基线：公共导出面 / 传输路由 / 异常类型 / 传输错误码 / 框架错误码
pytest tests/test_contract_baselines.py tests/test_architecture_contracts.py -q
pytest tests/test_docs_links.py tests/test_frame_index_contract.py tests/test_deferred_id_registry.py -q   # 文档链接/锚点、frame 分册布局与台账计数诚实性
pytest tests/test_comment_conventions.py -q          # 注释/docstring 口径（框架 §8.4 第 5 条）
```

判据：全绿才继续；快照红了先看 diff 判断「有意变更（重生基线）」还是「意外漂移（改代码）」。
文档守卫红了就修文档而不是改断言：`test_docs_links.py` 按 GitHub slug 口径校验 `docs/**`、根
`README/AGENTS/CLAUDE`、`_bmad-output/README.md` 的链接与手写 TOC 锚点（mkdocs 侧已 ignore
anchors，这层是唯一机器守卫）；`test_deferred_id_registry.py` 要求凡出现「活动…N 条」都必须等于
`open-items.md` 的实际行数（历史快照里的旧计数同样算数）。

当前规模：**L0 = 约 55 passed / 15 s**（2026-11-19 实测；数字随守卫增加而变，**以实跑为准**，不要拿任何写死的数字当判据）。

> 其中一条是**单文件行数契约**：`test_source_files_stay_under_the_line_ceiling` 断言 `src/heagent/**/*.py` 逐文件 ≤ `MAX_SOURCE_FILE_LINES = 1000`。它红了就先把目标文件拆模块（示例：`cli/help_view.py` 自 `cli/interactive.py` 拆出纯展示面），**不要**上调常量绕过。

### L1 快速单文件（10–30 秒）

```bash
pytest tests/test_agent_loop.py -q      # 曳光弹，实测中位数 20.8 s
pytest <你改动对应的测试文件> -q
```

判据：单条 story 的实现循环默认停在这一层。

### L2 全量回归（宿主约 200 秒；`heagent-sandbox:3.11-gates` 容器内约 344 秒，带 `--cov` 约 409 秒）

```bash
pytest -m "not integration and not benchmark" -q
```

判据：一个 Sprint 收口、或改动触及跨模块契约时必跑。

### L3 重活（分钟级，默认不进基线）

```bash
pytest -m integration -q        # 需真实 LLM / 外部网络
pytest -m benchmark -q          # pytest-benchmark
python scripts/quality_gate.py  # 八门全门，实测 316 s（新增零依赖预检门 +~1 s，可忽略）
```

判据：提交前、或改动了门禁/依赖/覆盖率相关文件时必须跑；容器内需先把 venv 的 `bin` 前置进 `PATH`
（用 `heagent-sandbox:3.11-gates` 时不需要，见 §一 刷新规则末条）。

## 六、容器 / 沙箱环境下取证

- 本仓可能在容器沙箱里被驱动（`shell` 的每条命令是独立一次性容器）：临时产物放运行态数据区
  `<data_root>/tmp/`（`~/.heagent/projects/<slug>/tmp/`，宿主盘、跨命令持久；env `HEAGENT_HOME` 可重定向家根），**不要**放 `/tmp`（每条命令都会丢）。
  ⚠ 容器档缺省只挂 workspace 根，`data_root` 不在挂载面——容器内要用时需把 `HEAGENT_HOME` 密封进容器（指向同一用户级家根）才能同路径可达。runs / cron / memory 三项随项目走的运行态（2026-12-09 起落声明区 `<项目>/.heagent/`）在 workspace 根挂载面**内**，不受此限。
- 缺依赖时用项目自己的 dev 环境或一次性 venv（`pip install -e ".[dev,http,gui]"`），不要用系统 Python
  硬跑后把 `ImportError` 当作「测得绿」。
- 需要真实 LLM / 外部网络的用例走 `-m integration`，不进基线。
- **门禁工具链实测（2026-12-09，`heagent-sandbox:3.11-gates`）**：容器内 `pytest 9.1.1` / `ruff 0.16.10` /
  `mypy 2.3.1` 均在镜像 PATH，且 `PYTHONPATH=/workspace/src`（镜像级 ENV）。实测
  `python scripts/quality_gate.py` → **`[quality-gate] all gates passed`**：
  `6364 passed / 68 skipped / 30 deselected / 1 xfailed in 408.76 s`（带 `--cov`），覆盖率 93.11%；
  ruff lint / format、mypy（248 files）、bandit（0 High / 0 Medium）全过。
  两处曾让容器内必红的平台差异已就地修掉：`tools/sandbox/winjob.py` 的 `ctypes.WinDLL` 改为按名字取
  （Linux 无该属性，静态访问报 `attr-defined`）；`tests/test_epic35.py::TestWebFetchGuardContent` 两例
  显式声明 `stub_web_dns`（此前走真实 DNS，`--network=none` 下红成解析失败）。
  仍缺 `node`（`tests/test_web_api_console.py` 相关用例 skip）；文档门所需的 `mkdocs` / `mkdocstrings`
  已随 `pyproject.toml` 的 `docs` extra 进 lock，重建镜像后容器内也能跑 `mkdocs build --strict`。
- **`/tmp` 跨命令丢失是实测过的**：把 `pytest` 输出重定向到 `/tmp/full_run.txt`，下一条 `shell`
  命令里该文件已不存在（每条命令一台新容器）；需要跨命令读的产物一律写 workspace 内或 `<data_root>/tmp/`。
