# E88 增量集成报告

## 评审发现

E88-S13 在 Linux 本地完成项目并发、Shell/Git/文件工具归属、失效目录、持久会话、Firejail 降级、Docker/WinJob 降级和服务 cwd 不变的回归。Step 07 发现的 3 个 P1 组合问题已修复并重跑。当前仍缺 Windows、真实 Docker/Firejail 和 Android 设备证据。

## 质量门禁

| 命令 | 结果 |
|---|---|
| `python -m pytest -q tests/test_shell_project_workspace.py tests/test_sandbox.py tests/test_sandbox_docker.py tests/test_ws_project_adapter.py tests/test_winjob_backend.py` | 246 passed, 8 skipped |
| `ruff check src tests scripts examples` | 通过 |
| `ruff format --check src tests scripts examples` | 通过 |
| `mypy src` | 通过 |
| `python scripts/static_contract_check.py` | PASS |
| `python scripts/contract_snapshot.py --check` | PASS |

跳过项为 Windows 专属测试。当前环境没有 Docker CLI/daemon、Firejail 或 ADB，未伪造对应结果。

## 系统集成结论

Linux 本地路径可收口。S13 外部验收仍需部署重启后执行 Android 新旧会话切换矩阵，核对客户端执行项目、服务端绑定目录、工具输出和回复依据。Windows/WinJob 与真实容器/Firejail 也需分别记录实际结果。E88 暂不进入最终放行，未将未实测场景标记为通过。

## 2026-12-23 延期决定

用户将 G6 未完成的真实环境验证暂时延期。上列 S13 实机验证与真实子代理跨项目 Shell 归入 [A93](../../brief.md#延期项出-goal-三类例外)，容器与 Actions 验证沿用 A92。已有本地结果保留，缺少实测的场景仍待验证。
