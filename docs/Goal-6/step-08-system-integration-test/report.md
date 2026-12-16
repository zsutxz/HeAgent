---
type: step-report
step: 08
goal: Goal-6
tested_at: 2026-12-16
head: 9d4714f1
verdict: 通过（放行）
---

# Step 08 · 系统集成及测试（Goal-6 / sandcastle 借鉴 P1–P7）

## E88 增量放行（2026-12-16）

[增量集成报告](../tickets/epic-88-audit-remediation/epic-88-audit-remediation-integration-report.md) 逐项记录 R13–R22 的命令、结果和边界。E84–E87 下方为原版本 `af23f5d5` 的历史报告。

### 评审发现

五份审查范围内未闭合 0，未决 Critical 0。新增公开枚举说明已补齐。A89 待裁决，A91 已关闭，A92 保留四项真实联调缺证。

### 质量门禁

完整克隆回归 6686 passed、70 skipped、31 deselected、1 xfailed。跨模块 125 项和端到端四个断言通过。静态检查、类型与严格文档构建通过。无 Docker，8 项容器集成跳过。未生成 wheel。

### 系统集成结论

E88 本地验收通过，按 auto 放行。干净镜像启动、双卷重建、OCI 标签与真实 Actions 历史基线待 A92，均未计通过。

## 一、范围与环境

- **被测对象**：E84–E87 四个 epic、18 条 entry（84.1–84.6、85.1–85.5、86.1–86.6、87.1；84.7 `dropped`）+ 三处 epic 收口
  三审的落改；`git log 6547… ..af23f5d5` 之间与本 goal 相关的全部改动。
- **环境**：仓库根 `/workspace`，容器沙箱（`heagent-sandbox:3.11-gates` / Debian 13 / Python 3.11.18），
  镜像内已有 `pytest` / `ruff` / `mypy` / `mkdocs`+`mkdocstrings` / `bandit` / `coverage`；**无 docker CLI 与 socket、无外网**。
- **仓库自己的验证入口**：`pytest -m "not integration and not benchmark"`、`ruff check`、`ruff format --check`、
  `mypy src`、`bandit -r src -ll`、`mkdocs build --strict`、`scripts/contract_snapshot.py --check`、
  `tests/test_architecture_contracts.py`；逐 entry 以各 plan 的 `## Verification` 为准。
- **逐 epic 报告**：`tickets/<E>/<E>-integration-report.md`（E84 / E85 / E86 / E87 各一份）。

## 二、集成场景与确切结果

| # | 场景 | 命令 | 结果 |
|---|---|---|---|
| S1 | **跨 epic 端到端（E86 P2 → E85 ledger）**：真跑一条开了 `OUTPUT_TAG` 的 run → 快照落 `structured_output` → 真实 CLI 三档判定 | `python .heagent/tmp/Goal-6/step08/e2e_p2_ledger.py` | **4/4 PASS**：`declared=1 leaked=0` ⇒ `VERDICT: CLEAN`（rc 0）；造出声明路径 ⇒ `ledger: leak=…` + `VERDICT: LEAK`（rc 1）；P2 关再跑一条 ⇒ `VERDICT: UNVERIFIABLE`（rc 2） |
| S2 | E84 集成（纯函数 → argv → stdio 复用 → 门禁镜像 → 真容器降级） | `pytest tests/test_sandbox_docker.py tests/test_mcp_stdio_sandbox.py tests/test_sandbox_git_metadata_probe.py tests/test_sandbox_gates_image.py -q` | **114 passed in 12.70s** |
| S3 | E85 集成（采集 → 起点基线 → 收尾补写 → `verify_world` 四子命令） | `pytest tests/test_run_commits.py tests/test_verify_world.py -q` | **28 passed in 6.50s** |
| S4 | E86 集成（四键配置面 → 三条能力 → 快照 → ledger 消费；两入口同口径） | `pytest tests/test_config_catalog.py tests/test_output_contract.py tests/test_completion_signal.py tests/test_run_idle_watchdog.py -q` | **102 passed in 14.22s** |
| S5 | E87 集成（反向断言随 E84 的 argv 判据同批） | `pytest tests/test_sandbox_docker.py -q -k "argv or per_run or tiers"` | **8 passed, 63 deselected** |
| S6 | 契约面零漂移（六类基线） | `python scripts/contract_snapshot.py --check` | 五份 `[OK]`（public / routes / exceptions / transport_errors / error_codes） |
| S7 | 架构与包边界（含新模块 `idle_watchdog.py` / `output_contract.py` 的依赖方向） | `pytest tests/test_architecture_contracts.py -q` | **43 passed** |
| S8 | 文档 / 台账 / 安全口径 / 发版契约 | `pytest tests/test_docs_links.py tests/test_frame_index_contract.py tests/test_deferred_id_registry.py tests/test_deferred_ledger.py tests/test_security_posture_contract.py tests/test_workflow_transition_reason.py tests/test_release_workflow_contract.py tests/test_contract_baselines.py -q` | **155 passed / 1 skipped in 21.72s** |
| S9 | 失败与恢复路径（P4 击杀 / 暂停 / 等输入 / 撤销窗口） | `pytest tests/test_run_idle_watchdog.py tests/test_run_execution_lock.py tests/test_auto_resume_end_to_end.py -q` | 全绿（含「暂停不算无进展」「慢 follow-up 不算无进展」「看门狗击杀后执行权锁可再取」） |
| S10 | 真容器 integration（E84 `1 passed` / E84-S07 `2 passed`） | `pytest -m integration tests/test_sandbox_docker_integration.py -q -rs` | 容器内 **1 skipped**（无 docker；归台账 A91） |

## 评审发现

- **Critical 0 / High 0 / Medium 0 / Low 0**（本步新发现 0 条）。
- 四个 epic 的 `-review.md` 逐条核对：E84 14 条 / E85 16 条 / E86 14 条 / E87 7 条，**每条都带层内去向且「未闭合 0」**；
  四份 `-retrospective.md` 的 `## 三审记录` 计数与报告一致。
- `brief.md`「延期项」核对：**2 条，全属出 goal 三类**——A89（待用户裁决）、A91（真实联调与证据缺口；本轮已把 E87 的
  三项宿主成本扩写进同一行）。无「本 goal 内应解决却外抛」的项。
- `tickets.py status docs/Goal-6`：`problems` 三项（`unpinned_after` / `undeclared_after` / `order_conflict`）全空，
  **无 `blocked` / `unknown`**。

## 质量门禁

| 门 | 命令 | 结果 |
|---|---|---|
| 全量回归 | `pytest -m "not integration and not benchmark" -q` | **6482 passed, 68 skipped, 31 deselected, 1 xfailed in 428.10s**（0 failed） |
| 静态检查 · ruff | `ruff check src tests` | `All checks passed!` |
| 静态检查 · format | `ruff format --check`（改动文件） | 全部 already formatted |
| 静态检查 · mypy | `mypy src` | `Success: no issues found in 251 source files` |
| 静态检查 · bandit | `bandit -r src/ -ll` | 0 Medium / 0 High（3 Low 属既有 `nosec` 家族噪声） |
| 契约快照 | `scripts/contract_snapshot.py --check` | 五份 `[OK]`（`IdleTimeoutError` 已按有意变更重生成基线） |
| 文档构建 | `mkdocs build --strict` | exit 0，`WARNING`/`ERROR` **0 行** |
| 文档链接 / 骨架契约 | `pytest tests/test_docs_links.py tests/test_frame_index_contract.py -q` | 含在 S8 的 155 passed 里 |
| 台账守卫 | `pytest tests/test_deferred_ledger.py tests/test_deferred_id_registry.py -q` | 含在 S8 的 155 passed 里 |
| 架构契约 | `pytest tests/test_architecture_contracts.py -q` | 43 passed |

## 系统集成结论

- 四条 P 能力**互相咬合且各有着落**：P1 的 `.git` 只读挂载住 argv（S2/S5 判据钉死）、P6 的 run 事实与 P2 的输出契约
  都经收尾 `load→save` 落同一份快照（S3/S4）、P7 的 `ledger --run` 是 P2 的**消费方**（S1 端到端 4/4 PASS）、
  P3/P4 只改 run 的终态与 metadata、不动既有兜底（S9 的独立性判据）。
- 三个「默认关」的开关在关态下逐字旧行为（各自的零开销判据 + 全量回归 6482 passed 证明没有隐性调用增量），
  开态各至少一例。
- 未决 Critical：**0**。剩余证据缺口 1 条（A91：宿主 docker 取真容器 `1 passed` 与 E87 的三项成本数字），已按
  「真实联调与证据缺口」留在 goal 外并写明回填口径。
- 结论：**通过，放行**。下一步按契约逐条 `mark done` 并把 goal 置 `done`（`auto` 模式自动放行）。
