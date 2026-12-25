---
title: 'E95-S01 · 旧入口启动并关联父子运行'
type: feature
ticket: 1
created: '2026-12-25'
status: built
baseline_revision: bb43eb8ee7efd6c54701ad2b4f13986bc10c00b7
risk: medium
review_loop_iteration: 0
---

<frozen-after-approval>

## Intent

95.1 对应 R01、R12 和 AD-C01。旧入口可以启动，运行身份稳定，父级可核实，安全字段缺失时在执行工具前报告缺项。

## Boundaries & Constraints

无前置，串行。保留 HTTP 指定 ID、旧快照和工作区默认值。只写本计划、`src/heagent/` 下的 `pub/types.py`、`engine/context.py`、`engine/container.py`、`agent/loop.py`、`agent/run_lifecycle.py` 及 `docs/architecture/engine.md`、`tests/test_climb_identity.py`。不改隔离后端、授权、Git 或技能。状态和收口由宿主处理。

## I/O & Edge-Case Matrix

| 输入 | 结果 |
|---|---|
| 旧入口省略来源 | unknown、running |
| 同会话两次新建 | ID 不同且不可改写 |
| 有效父级 | 子运行独立 ID，保留父 ID |
| 未登记、已关闭或自身作父级 | 拒绝并指出 parent_run_id |
| 运行 ID 或工作区为空白 | 指出字段，工具无副作用 |

</frozen-after-approval>

## Code Map

第 1 轮审查通过 `AgentLoop.run/resume` 和 `SessionStart` 持有实际上下文，用 `create_run_context` 验证初始化中与中断后的父级资格。锁竞争和归属冲突在重新登记前检查原父级。

`AgentLoop.run/run_stream` 共用运行初始化，`EngineContainer.create_run_context` 供主循环、HTTP、Cron 和 SubAgent 使用。角色策略用 `dataclasses.replace` 继承容器。`RunContext` 已有 UUID 和状态，`tests/test_run_tree.py` 覆盖历史孤儿聚合，未验证启动准入。通过公开构造、关闭、主循环入口与工具调用结果验证。

`tests/test_agent_delegation.py` 覆盖新运行委派。恢复走 `AgentLoop.resume` → `init_or_resume`，绕过 `_ensure_run_context`。补测 `RunStore.start` 后恢复并调用 `task_delegate`，从 `build_run_tree` 与 `load` 核对角色子运行的归属与终态。

`tests/test_agent_loop.py::TestResumeOwnsNoSessionFile` 覆盖续跑会话文件保护。`tests/test_run_execution_lock.py` 覆盖执行权互斥。身份测试补齐旧对象仍被引用时的锁竞争、快照接替和结束后父级失效。

## Tasks & Acceptance

- [x] 首条路径用旧参数创建运行，来源为 unknown，状态为 running。
- [x] 验证独立 ID、指定 ID 和不可改写。
- [x] 验证有效父级、非法关联与关闭。
- [x] 验证缺项诊断和工具副作用，更新引擎说明。
- [x] 全新和恢复的父运行均可委派 coder，子运行以独立 ID 完成，快照保留父 ID 和 `subagent` 来源。

## Design Notes

复用上下文、状态、生命周期和 ID 格式约束。区分历史记录读取与新运行准入，角色容器共享父级信息。

`RunContext` 冻结两个身份字段，保留可变状态。容器按弱引用登记，关闭即移除。`source` 缺省为 `unknown`，创建时兼容 Cron 和子代理的 `metadata.kind`。准入与历史树聚合分开，登记范围限同一进程的容器及其角色副本。详见 [运行时引擎](../../../../architecture/engine.md)。

## Implementation Notes

2026-12-25 第二轮收口审查通过。首次审查发现的初始化中断后父级仍有效、原登记保留断言不足、持锁恢复例外文档缺失均已解决。隔离副本去掉父级校验或替换 Docker 包装各触发一次预期失败，复原各通过。去掉恢复异常注销后两例判红，复原四例通过。

第 1 轮审查先跑 `test_interrupted_init_revokes_parent`。新建的异常和取消均在中断后仍能创建子运行，报 `DID NOT RAISE ValueError`，修复后身份测试 20 项通过。再扩展到恢复，原两项通过，恢复两项同因失败，修复后 22 项通过。`SessionStart` 保持实际对象的强引用，先成功创建子运行，再抛异常或取消任务。中断后对象仍为 `running`，未调用模型，以该 ID 创建子运行被拒绝。

首条路径为旧入口创建上下文。续接时已有实现与 10 项测试，缺少此前红灯证据。复跑确认原有行为，使用仓库 `StubProvider` 和标准 `tmp_path`，同一工具在无效上下文下零调用，在有效上下文下执行一次。

本轮新增恢复委派测试首次运行 1 失败、10 通过。快照记录 `parent_run_id must identify a running parent in this engine`，父运行误取为子运行准备的应答。恢复分支在取得执行锁后、启动事件前登记上下文，复跑 11 项通过。加入全新启动对照后 12 项通过。

自查覆盖主循环、角色派生、流式子运行、快照回读和关闭路径。未验证跨进程父级关联及外部客户端。孤儿历史可读，未登记父级的子运行恢复会被拒绝。

重切后原样迁移六个文件，身份与委派联合测试首次运行 24 项通过、1 项失败。`tests/test_agent_delegation.py:136` 传入未登记的 `parent-1`，第 138 行委派时触发 `parent_run_id must identify a running parent in this engine`。仅修改该测试，在同一引擎创建并持有父上下文，传入引擎和 `parent.run_id`，在 `finally` 中关闭父运行。保留全部原断言，增加委派成功、子 ID 独立及引擎一致性断言。复跑 25 项全部通过。

宿主扩展回归中，`TestResumeOwnsNoSessionFile::test_resume_does_not_write_the_session` 在旧对象仍被引用时误拒同一快照。新增锁竞争用例先复现 `run_id already registered in this engine`。`init_or_resume` 仅在外层持锁或本层取锁成功后允许接替，仍校验模型和活跃父级。相同 ID 的父级、工作区、产物根、会话或创建时间不匹配时保留原登记并指出字段。会话和创建时间两项最初只报重复 ID，改为逐字段诊断后通过。普通创建和预置登记仍拒绝重复 ID。

## Plan Change Log

2026-12-25 按已批准的 95.1 和宿主写集创建草稿。

2026-12-25 续接时补充恢复委派的回归证据，沿用 R01、R12、AD-C01 及原写集。

2026-12-25 经 `a13bbb2be6ec6d1b67164744f79580346f7a532e` 重切获批，E95-S01 写集纳入 `tests/test_agent_delegation.py` 的父运行夹具。原始基线为 `bb43eb8ee7efd6c54701ad2b4f13986bc10c00b7`，保留原冻结段及状态。

## Review Triage Log

第 1 轮 High 已修复。新建从维护调度、执行锁获取起保护已登记对象，恢复仅在登记成功后承担注销责任。注销按对象身份核对，不触发沙箱收尾，不改变原有取消标记和锁释放时序。Medium 两处均先以 `saved` 为父创建并关闭子运行，再重新登记。Low 已在引擎文档列明接替所需的执行锁、五个归属字段与异常注销规则。

自查发现的恢复登记遗漏已修复。下列复审核对了初始化失败和登记保留路径。

重切前扩展回归 20 项通过、1 项失败，委派夹具当时超出写集。重切获批后已修复，未登记和已关闭的父级仍被拒绝。

## Verification

在 `/workspace/.heagent/tmp/g8-climb/95.1/replan` 运行以下命令。身份与委派 25 项、运行树 8 项全部通过。Ruff、四个源文件的 mypy 检查和严格文档构建通过。

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python -m pytest -p no:cacheprovider -q tests/test_climb_identity.py tests/test_agent_delegation.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python -m pytest -p no:cacheprovider -q tests/test_run_tree.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python -m ruff check --no-cache src/heagent/engine/context.py src/heagent/engine/container.py src/heagent/agent/loop.py src/heagent/agent/run_lifecycle.py tests/test_climb_identity.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python -m mypy --cache-dir=/dev/null --no-incremental src/heagent/engine/context.py src/heagent/engine/container.py src/heagent/agent/loop.py src/heagent/agent/run_lifecycle.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python -m mkdocs build --strict --site-dir ../replan-docs
```

R01、R12 在本票范围内通过。旧入口缺来源时以 `unknown` 启动，独立运行 ID 不同，子运行只关联有效父级。必要上下文缺失时指出缺项，工具调用次数为零。

本次宿主回归修复后，以下 60 项全部通过，含宿主点名用例。Ruff 与两个改动源文件的 mypy 检查通过。未重跑宿主完整套件。`../host-wide.log` 另报 `tests/test_sandbox_docker.py:209` 缺显式编码，超出本次写集。

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python -m pytest -p no:cacheprovider -q tests/test_climb_identity.py tests/test_agent_loop.py::TestResumeOwnsNoSessionFile tests/test_agent_delegation.py tests/test_run_execution_lock.py tests/test_resume_persists_running.py tests/test_run_tree.py --tb=short
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python -m ruff check --no-cache src/heagent/engine/container.py src/heagent/agent/run_lifecycle.py tests/test_climb_identity.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python -m mypy --cache-dir=/dev/null --no-incremental src/heagent/engine/container.py src/heagent/agent/run_lifecycle.py
```

### 95.1 重切 `5d212a38` 后的编码验证

重切将 `tests/test_sandbox_docker.py:209` 纳入写集。仅为读取 `safe.directory` 的 `subprocess.check_output` 增加 `encoding='utf-8'`，保留原断言和架构守卫。隔离准入仍由 E95-S02 交付。

在 `/workspace/.heagent/tmp/g8-climb/95.1/utf8` 修复前后各运行一次以下命令。首次 1 项失败、74 项通过（18.71 秒），架构守卫仅报上述调用缺少显式 UTF-8 编码。修复后 75 项全部通过（17.73 秒）。

```sh
PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q tests/test_architecture_contracts.py::test_explicit_utf8_encoding_for_subprocess_and_text_io tests/test_sandbox_docker.py
```

### 95.1 重切 `4b96b1e6` 后的工作区与格式验证

在 `/workspace/.heagent/tmp/g8-climb/95.1/gates` 修复前后各运行一次以下命令。

```sh
PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q tests/test_shell_project_workspace.py
python -m ruff format --no-cache --check scripts/normalize_loop_workflow.py
```

首次 39 项通过、1 项失败。`test_native_workspace_argv` 仍预期 `sh -c pwd`。修正后检查挂载时的 `sh -c <wrapper> sh pwd`，独立确认 `pwd` 作为参数传入且包装脚本含完整的 `exec sh -c "$1"` 行。保留挂载、工作目录、目录失效拒绝和 Firejail 检查，复验 40 项全部通过。

Ruff 首次仅报告模块说明后缺空行。补一空行后格式检查通过，未执行规范化脚本。

### 95.1 第 1 轮审查复验

在 `/workspace/.heagent/tmp/g8-climb/95.1/gates` 运行。身份测试最终 24 项通过，含首次取锁等待时取消、旧对象注销保留同 ID 接替者。扩展回归 64 项通过。Ruff 检查和格式检查通过，两个源文件的 mypy 检查通过。维护调度自身抛错的分支经代码核对，未单独注入故障。未跑全量套件。

```sh
PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q tests/test_climb_identity.py
PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m pytest -p no:cacheprovider -q tests/test_agent_loop.py::TestResumeOwnsNoSessionFile tests/test_agent_delegation.py tests/test_run_execution_lock.py tests/test_resume_persists_running.py tests/test_run_tree.py tests/test_user_cancel_marker.py --tb=short
python -m ruff check --no-cache src/heagent/engine/container.py src/heagent/agent/run_lifecycle.py tests/test_climb_identity.py
python -m ruff format --no-cache --check src/heagent/engine/container.py src/heagent/agent/run_lifecycle.py tests/test_climb_identity.py
PYTHONPATH=src PYTHONDONTWRITEBYTECODE=1 python -m mypy --cache-dir=/dev/null --no-incremental src/heagent/engine/container.py src/heagent/agent/run_lifecycle.py
```

### 宿主最终验证

在 4b96b1e6 上复跑上述命令，身份与委派 37、运行树 8、锁与续跑组合 66、编码和 Docker 75、工作区 40、身份 24、扩展回归 64 均通过，范围有重叠。清单联合验收 152 项通过。严格文档构建通过。独立副本运行全量单测，7114 通过、73 跳过、31 未选、1 预期失败。Ruff 格式与静态检查、mypy、静态契约、契约快照和 Bandit 均通过。

```sh
export PYTHONPATH="$PWD/src" PYTHONDONTWRITEBYTECODE=1
python -m pytest -p no:cacheprovider -q tests/test_climb_identity.py tests/test_agent_delegation.py tests/test_sandbox_docker.py tests/test_architecture_contracts.py::test_explicit_utf8_encoding_for_subprocess_and_text_io tests/test_shell_project_workspace.py
python -m pytest -p no:cacheprovider -q --tb=short
python -m ruff format --no-cache --check src tests scripts examples
python -m ruff check --no-cache src tests scripts examples
python -m mypy --cache-dir=/dev/null src
python scripts/static_contract_check.py
python scripts/contract_snapshot.py --check
python -m bandit -r src/ -ll
```
