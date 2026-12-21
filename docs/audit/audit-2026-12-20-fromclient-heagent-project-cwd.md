# HeAgent 多项目审计 · Shell 工作目录未跟随目标项目

2026-12-20 · 建议优先级 P0 · 交接给 HeAgent 服务端维护者

**处理状态**　已复现，在 HeAgent `7e455c9f` 的隔离副本上验证了修复方案。正式服务尚未部署修复，待服务端复核和 Android 端到端回归。

在 AiHome 会话中 `@MyClass` 后，手机和服务端都选中了 MyClass，但回复汇报了 HeAgent 的开发状态。已确认 Shell 读取了错误仓库。依赖相对路径的写文件、编译和测试也可能作用于错误项目，本次未发现实际误写证据。

## 用户操作与现象

| 操作 | 预期 | 实际 |
|---|---|---|
| 在 AiHome 发送「报告你的状态」 | AiHome 状态 | AiHome 状态 |
| 指定 `@MyClass` 后发送「报告你的状态」 | MyClass 状态 | HeAgent 状态 |
| 当前项目已切到 MyClass，追问「一项失败是什么？」 | 依据 MyClass 的检查结果回答 | 继续解释 HeAgent 的测试失败 |
| 追问「你报的是 heagent 的状态把？」 | 核实回答依据 | 助手确认此前汇报的是 HeAgent |
| 再明确要求汇报 MyClass | MyClass 状态 | 恢复为 MyClass 状态 |

## 证据与根因

- Android `chat_history.db` 的 `messages` 表中，第 25、26 条消息的来源项目均为 AiHome（`p2d6b03be`），执行项目均为 MyClass（`p39739973`）。按客户端约定，发送时去掉 `@MyClass`，正文为「报告你的状态」。
- 在 MyClass 工作区查看 `.heagent/runs/a68929e14c0b42388fc956e9bb1da8dc.json`。该运行属于会话 `f1dffa81`，工作区和加载的项目说明均指向 MyClass。
- 同一会话更早的检查中，`git_log` 返回了 MyClass 提交 `87645c4`，Shell 执行 `git status -sb`、`git log` 却返回 HeAgent 分支 `feat/e89-context-rules` 和提交 `912df459`。此次「报告你的状态」直接沿用了已有回答，没有重新调用 Shell。现有证据能解释错误历史的来源，不能据此认定服务端把两个项目的会话合并了。

HeAgent 的 `src/heagent/tools/sandbox/process.py` 中，`PassthroughRunner` 通过 `_run_subprocess_shell()` 创建子进程。调用 `asyncio.create_subprocess_shell()` 时未传入 `cwd`，子进程继承了服务进程的启动目录。即使当前运行已通过 `bind_workspace_root()` 绑定项目，Shell 仍可能读到服务端仓库。

## 服务端独立复现与参考修复

在 HeAgent 仓库启动进程，使用同一个 `PassthroughRunner` 并发执行两个任务。各自在 `bind_workspace_root()` 作用域内绑定不同项目，再运行 `cd`（Windows）和 `git rev-parse --short HEAD`。不要在命令里手动切换目录。

| 绑定工作区 | 原实现返回的目录 | 修复副本返回的目录和提交 |
|---|---|---|
| MyClass | HeAgent | MyClass · `87645c4` |
| AiHome | HeAgent | aihome-client · `fdb5e19a` |

建议在创建子进程时读取当前运行的 `workspace_root()`，将目标目录作为该子进程的 `cwd`。避免调用进程级 `os.chdir()`，以免并发任务互相影响。目标目录不可用时应明确报错，避免静默回退到服务端启动目录。

本机参考补丁位于客户端仓库的 `.heagent/tmp/heagent-project-cwd.patch`，包含实现和 `tests/test_shell_project_workspace.py`。该临时文件未纳入版本控制，单独转发本文不会附带补丁。补丁已通过 `git apply --check`。新增并发测试修复前失败，修复后与沙箱、WebSocket 项目提交和多项目相关测试合计 207 项通过，1 项因仅适用于非 Windows 环境而跳过。Ruff 检查通过。

## 服务端排查与验收清单

- [ ] 核查直接执行、沙箱及其降级路径、持久 Shell 会话、子代理和委派任务是否继承目标项目工作区。上述复现只确认了直接执行路径的问题。
- [ ] 并发运行 A、B 两个临时项目，分别核对 Shell、Git 和文件工具的读写结果。用不同标记文件验证写入仅发生在各自目录，服务进程工作目录保持不变。
- [ ] 目标目录不可用时验证命令未在其他项目执行。将并发及失败场景加入自动化回归。
- [ ] 检查项目会话、记忆和历史记录的归属。对已有错误历史提供重新核实或纠正方式，保留原始记录。
- [ ] 部署并重启后，从 Android 客户端实测 A → `@B` → 普通追问 → `@A` → `@默认项目`。逐轮对照客户端执行项目、服务端工作区、实际工具输出和回复正文。
- [ ] 分别在新会话和已有错误历史的会话中验证，确认状态回答引用目标项目的实际文件与提交。
