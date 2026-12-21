---
title: "E88-S13 · Shell 工作目录跟随当前运行的目标项目"
ticket: 13
baseline_revision: "a1716737e571c122071a6a4276c9a0ce41542b61"
status: ready-for-dev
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
