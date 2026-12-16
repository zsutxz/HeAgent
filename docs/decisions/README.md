# decisions/ — ADR 决策记录

已被批准的架构/工程决策，一条一文件：`adr-<4位编号>-<decision-slug>.md`（一段式：Context / Decision / Why，并点名 plan 与 commit；编号四位零填充，按批准顺序递增）。

| ADR | 决策 | 来源 commit | 状态 |
|-----|------|-------------|------|
| [ADR-001](adr-0001-benchmark-regression-gate.md) | CI 基准回归强制门禁（`scripts/benchmark_history.py check`，均值较历史基线上升超过 10% 时失败） | `cab4552` | accepted |
| [ADR-002](adr-0002-test-data-single-home.md) | 测试数据唯一宿 `tests/fixtures/` + 四条可执行判据 | `b75075a` | accepted |
| [ADR-003](adr-0003-parametrize-coverage-scope.md) | 参数化覆盖率口径 = touched-scope | `abf96d9` | accepted |
| [ADR-004](adr-0004-ws-tls-install-time-trust.md) | WS TLS 安装期信任（本地 CA + 长期身份密钥；默认构建期内置 CA，SPKI pin 为备选，证书可轮换而信任锚不变） | Epic 73 立项批；2026-11-30 修订默认形态（待办 T-20261130-8） | accepted |
| [ADR-005](adr-0005-ws-remote-project-channel.md) | 远程多项目控制 = WS 单通道 + 项目编址（提交帧可选 project_id，HTTP 面不动） | 设计访谈批（2026-11-23）；Goal-4 票树 2026-11-24 交付 | accepted |

写入门槛（来自 `bmad-retrospective` 方法）：难以回退 + 脱离上下文会显得意外 + 真实权衡的产物，且仓库内无既有记录。一次性裁定（如「某票 dropped」）不写 ADR，留在该票 plan 的 `<frozen-after-approval>` 块内。
