---
title: "E88-S13 · Shell 工作目录跟随当前运行的目标项目"
ticket: 13
baseline_revision: "568b3593a6e33dd15e79ef7a9e12d3a76a1bc4d1"
status: built
---

## Tasks & Acceptance

88.13 · P0 · E88 R11（Goal-6 R31） · [客户端审计与复现步骤](../../../../audit/audit-2026-12-20-fromclient-heagent-project-cwd.md)

在 A 会话指定 `@B` 后，服务端已绑定 B。以服务目录 C 启动时，Shell 的相对路径操作应落在 B，回答所引的提交与文件应可在 B 核对。

- [ ] 用两个含不同提交和标记文件的临时 Git 仓库，共享一个 `PassthroughRunner`，分别绑定 A、B 并发执行。命令不手动切目录。先复现旧实现失败，再断言 Shell、Git 与文件工具看到相同的项目、提交和标记。交叉读取相对路径写入的文件，确认另一项目与 C 无误写，服务进程 cwd 始终不变。
- [ ] 在每次创建子进程时读取运行上下文的 `workspace_root()`，通过子进程 `cwd` 指定目录。禁止进程级 `os.chdir()`。绑定后删除目标目录或替换成普通文件，命令必须明确失败，其他目录均无命令产生的标记文件。
- [ ] 核查原生沙箱及降级、持久 Shell 初始目录与项目切换、子代理及并行委派。区分宿主启动目录和容器内工作目录。对确认受影响的路径补充修复和回归，逐项记录结果与未覆盖环境。
- [ ] 对照项目会话、记忆和历史归属。已有错误回复保留原记录，重新查询目标项目后纠正。区分历史沿用和本轮实际工具调用。

## Verification

`python -m pytest -q tests/test_shell_project_workspace.py tests/test_sandbox.py tests/test_sandbox_docker.py tests/test_ws_project_adapter.py`

在 Windows 和 POSIX 核对目录及 Git 提交。部署修复并重启后，在 Android 新会话和含错误历史的旧会话分别执行 A → `@B` → 普通追问 → `@A` → `@默认项目`。逐轮记录客户端执行项目、服务端绑定目录、工具实际输出与回答依据，核对各轮均属于目标项目。

## Code Map

- `src/heagent/agent/loop.py` 与 `src/heagent/tools/path_safety.py` 提供运行级工作区绑定。
- `src/heagent/tools/sandbox/process.py` 的 `PassthroughRunner` 和 `_run_subprocess_shell()` 为已复现路径。
- `tests/test_shell_project_workspace.py` 新增并发隔离和目录失效回归。

## Implementation Notes

- `process.py` 启动 Shell 时传入当前 `workspace_root()`。Docker、WinJob、Firejail 在后端启动时优先读显式会话目录，其次读运行项目，最后沿用独立调用的后端配置。没有把项目根注册为可删除的会话目录。Firejail 的私有家目录和 Docker 的 `/workspace` 各自映射。
- 委派链 `agent/loop.py:678` → `agent/delegation.py:69` → `agent/sub.py:285,300` 传递 context_dir，子循环在 `loop.py:654` 绑定。单项及并行委派有回归，未用线上模型执行。审计中是错误历史被复用，未见会话合并证据。纠正时先核对运行项目，再重查目录、标记、提交，保留旧回答并追加更正。
- `PYTHONPATH=src`。上方 Verification 原命令 231 通过、2 个 Windows 专项跳过。`python -m pytest -q tests/test_coverage_sandbox.py tests/test_engine_p0.py tests/test_agent_delegation.py tests/test_subagent_tools.py` 132 通过、4 跳过。`python -m pytest -q tests/test_http_session_continuity.py tests/test_auto_resume_workspace.py tests/test_workspace_paths.py tests/test_session_history_window.py tests/test_memory.py tests/test_agent_loop.py tests/test_goal_workflow_smoke.py` 176 通过。
- 原始直通用例 3 项先红后绿。隔离 Python 进程将 `process.workspace_root` 替换为 `Path.cwd`，新文件 4 失败、5 通过，复原后 9 通过。静态契约、契约快照、Ruff lint/format、mypy 通过。
- Linux 实测直通、降级、会话。Docker 与 Firejail 检查启动参数，未运行真实后端。Windows、WinJob 和 Android 新旧会话验收尚无设备证据，保留原验收条件。

- 单票独立复核 R1 未见高优先级代码问题。P2 测试缺口已在并发测试第 50 行拦截运行期间的 `os.chdir`，重跑 231 通过、2 跳过。R2 注入反证成立。外部验收待补。

- Step 07 复核后补强：`_run_subprocess_shell()` 也使用会话优先目录，Docker 不可用时 SandboxSession 改用宿主 POSIX 包装，WinJob 仅在 Windows 选择 cmd 包装。会话目录失效时显式拒绝。组合回归最终 246 passed、8 skipped，Ruff、mypy、静态契约和契约快照通过。
