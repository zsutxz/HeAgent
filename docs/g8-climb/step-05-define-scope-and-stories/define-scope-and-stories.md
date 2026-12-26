# climb 任务规划

## Epic 细化

2026-12-26 按用户范围调整，E95、E96、E98 移除 Firejail 专项开发与实机验收。保留既有后端、历史用例、R01–R12、完成条件及全部依赖。E97、E99 和已构建的 E95-S01 不变。

2026-12-25 E95-S01 在委派夹具和 Docker 测试编码声明之外，补充两处基线检查的修复范围。保留 R01、R12、AD-C01 和无效父级拒绝行为，Epic 边界及完成条件不变。

2026-12-25 E95-S02 按 AD-C02 补齐既有回退测试、配置说明和用户可见诊断的修改范围。R04、R12 与完成条件保持原文。

按批准的[需求信封](../brief.md)和[架构](../architecture-climb/architecture-climb.md)划分。每条任务都有可观察的结果，完整路径见各清单的 `write_set`。跨 Epic 的前置写到具体任务，避免等待 Step 08 的最终状态。

| Epic 与清单 | 需求 | 主要决策 | 依赖交付 |
|---|---|---|---|
| [E95 · 同一运行跨命令复用临时文件](../tickets/e95-run-isolation/e95-run-isolation.md) · [清单](../tickets/e95-run-isolation/entries.toml) | R01, R02, R03, R04, R12 | AD-C01, AD-C02, AD-C03, AD-C08 | 无 |
| [E96 · 按授权执行子任务](../tickets/e96-delegation/e96-delegation.md) · [清单](../tickets/e96-delegation/entries.toml) | R01, R02, R04, R05 | AD-C01, AD-C02, AD-C03, AD-C04, AD-C08 | 95.4 |
| [E97 · 按注册权限独立触发定时任务](../tickets/e97-cron-runs/e97-cron-runs.md) · [清单](../tickets/e97-cron-runs/entries.toml) | R01, R03, R05, R06, R07, R08, R12 | AD-C01, AD-C02, AD-C03, AD-C04, AD-C05, AD-C06, AD-C08 | 96.3 |
| [E98 · 独立取消并归还资源](../tickets/e98-run-control/e98-run-control.md) · [清单](../tickets/e98-run-control/entries.toml) | R01, R03, R09, R10 | AD-C01, AD-C02, AD-C03, AD-C04, AD-C05, AD-C06, AD-C07, AD-C08 | 97.3 |
| [E99 · 查询任务来源与真实终态](../tickets/e99-run-evidence/e99-run-evidence.md) · [清单](../tickets/e99-run-evidence/entries.toml) | R07, R11, R12 | AD-C01, AD-C05, AD-C06, AD-C07, AD-C08 | 98.4 |

## Story 拆分

95.2、96.3、98.3、98.4 各移除 `src/heagent/tools/sandbox/firejail.py` 一项写入权限。共享文件中也不新增 Firejail 专项逻辑。96.3 仍须验证授权一致性，98.3、98.4 仍须验证资源上限、终止和释放确认。

95.2 保留基于 `621208c5` 的独立树、冻结段和首次失败记录。新规划提交后先核对新基线和写集，再在计划变更记录中注明新旧版本及取代关系。旧实现把探测失败提前到引擎装配阶段，导致只读入口也无法使用。按 AD-C02 分别验证装配、查询、要求隔离的新建与恢复、执行中失效和显式非隔离。复跑联合验收、全量回归、异常快照、编码、注释与静态检查。不批量扩大旧测试写集。

E95-S01 在原写集中增加 `tests/test_agent_delegation.py`。第 136 行使用了未登记的父运行，需用有效父运行验证组件传递，并保留身份测试中的拒绝断言。

基线 `a13bbb2b` 和独立工作树的架构检查均在 `tests/test_sandbox_docker.py:209` 失败。E95-S01 对该文件的修改限于给 `subprocess.check_output(text=True)` 指定 UTF-8。保留原断言和架构守卫。E95-S02 依赖 E95-S01，两条串行修改该文件。依赖、并行组和术语不变。

基线 `5d212a38` 与 95.1 均未通过以下两项检查。两项修复只服务于本条验收，复用原票号和依赖。

- `tests/test_shell_project_workspace.py:475` 原先假定 Docker 直接执行 `sh -c pwd`。挂载工作区时应核对 `sh -c <包装脚本> sh pwd`，确认脚本将第一个位置参数交给内层 Shell，`pwd` 独立传入。保留项目、会话和默认工作区挂载、目录失效时禁止启动及 Firejail 断言。缺少包装或命令传递错误须能判红。
- `scripts/normalize_loop_workflow.py:10` 仅在模块说明后补一行空行。检查差异和 Ruff 格式，不执行该脚本，不修改技能包、Git 机制或 Docker 实现。

局部通过后复跑 `python -m pytest -q` 和 `python -m ruff format --check src tests scripts examples`。E95-S01 验收命令为 `python -m pytest -q tests/test_climb_identity.py tests/test_agent_delegation.py tests/test_sandbox_docker.py tests/test_architecture_contracts.py::test_explicit_utf8_encoding_for_subprocess_and_text_io tests/test_shell_project_workspace.py && python -m ruff format --check scripts/normalize_loop_workflow.py`。

E95-S02 依赖已构建的 E95-S01。`tests/test_coverage_sandbox.py` 与 `tests/test_winjob_backend.py` 要求后端不可用时调用宿主，`tests/test_cli_display.py` 与 `tests/test_cli_http.py` 还要求提示或状态显示已回退。原写集无法同时满足这些断言和 AD-C02，故将对应测试、配置注释、CLI 提示和使用说明纳入同一条验收。

- 隔离可用时按请求执行。后端缺失、探测失败、能力不明或目录不可写时拒绝运行，核对能力、后端、阶段以及宿主命令零调用。运行中发生隔离失败时验证同批尚未启动的工具和后续批次均不执行，覆盖新建和恢复入口。
- `auto` 保留默认值，探测失败不得隐式透传。以显式 `passthrough` 为正向对照。CLI 和 HTTP 状态须区分拒绝与显式非隔离，保留既有协议字段。不得通过全局夹具切换默认模式或跳过旧用例来消除失败。
- 命令见 [E95 清单](../tickets/e95-run-isolation/entries.toml) 中 E95-S02 的 `verify`，含后端、配置、提示和状态回归。再跑全量单测、静态检查与严格文档构建。模拟后端的结果与实机证据分别记录。

在 `3f4263d5` 干净工作树复跑工作区与执行器的 6 个旧用例，全部通过。其中 `tests/test_shell_project_workspace.py` 的不可用 WinJob、Docker、Firejail 会话仍执行宿主命令，`tests/test_engine_p0.py` 的无执行器分支仍返回透传结果。上述结果仅证明旧行为。E95-S02 须分别验证后端不可用、强制隔离未绑定执行器时拒绝，宿主标记文件不存在、处理函数零调用。显式 `passthrough` 另验正常执行、工作目录和项目隔离。保留可用后端的授权成功和旧签名兼容测试。

`tests/test_climb_identity.py`、`tests/test_agent_delegation.py`、`tests/test_agent_loop.py` 仅允许对实际受默认探测影响的用例注入局部测试实例，保留无后端的默认 `auto` 拒绝用例和原身份、锁、委派断言。`src/heagent/cli/http_config.py` 仅修正回退说明。新增路径属于 95.2，95.1 保持已构建。恢复时在计划变更记录中引用新批准版本，保留原冻结段。

| 任务 | 前置 | 覆盖 | 修改文件数 |
|---|---|---|---|
| E95-S01 · 旧入口启动并关联父子运行 | 无 | R01, R12 | 11 |
| E95-S02 · 隔离能力不足时停止运行 | 95.1 | R04, R12 | 40 |
| E95-S03 · 跨 Shell 共享运行级临时目录 | 95.2 | R02, R04 | 10 |
| E95-S04 · 确认运行目录回收 | 95.3 | R02, R03 | 8 |
| E96-S01 · 委派时收窄授权 | 95.4 | R01, R05 | 10 |
| E96-S02 · 文件工具执行授权目录限制 | 96.1 | R02, R05 | 6 |
| E96-S03 · Shell 与文件工具遵守相同授权 | 96.2 | R04, R05 | 9 |
| E97-S01 · 冻结注册权限并安全读取旧作业 | 96.3 | R05, R06, R12 | 9 |
| E97-S02 · 限制错过触发与并发重叠 | 97.1 | R03, R08 | 9 |
| E97-S03 · 追踪调度来源至子运行 | 97.2 | R01, R07 | 9 |
| E98-S01 · 跨入口限制在途运行 | 97.3 | R01, R10 | 10 |
| E98-S02 · 按运行归属取消指定分支 | 98.1 | R09 | 12 |
| E98-S03 · 执行底层资源限制 | 98.1 | R10 | 11 |
| E98-S04 · 终止超时资源并确认释放 | 98.2, 98.3 | R03, R09, R10 | 10 |
| E99-S01 · 关联运行事件与回收结果 | 98.4 | R07, R11 | 9 |
| E99-S02 · 旧入口兼容并展示真实失败原因 | 99.1 | R11, R12 | 10 |

## 组批与验证

仅 98.2 和 98.3 在 98.1 交付后可同批，两者写集互斥。其他任务按前置顺序推进，跨 Epic 先完成前一组的三审。每项在实现时新增清单所列的测试。`verify` 为计划命令，验收以对应 Done when 为准。测试使用 StubProvider，不调用真实模型。

启动次序先验证同一运行跨命令读写与独立运行隔离，再核对委派权限、定时任务、取消及回放。需要 Docker、WinJob 或长时负载的结果单独留证，缺少实机时记录缺口。既有审批不包含任何默认预算值，核定依据见各 Epic 的 Notes。若需要改变批准的行为或写集，先回对应审批门。
