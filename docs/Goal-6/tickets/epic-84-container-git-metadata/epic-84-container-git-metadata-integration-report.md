# E84 集成报告 · P1 容器内 `.git` 危险元数据只读挂载

- 被测面：84.1–84.6 六条 entry（84.7 `dropped`）+ epic 三审落改 15 条
- 被测 HEAD：`af23f5d5`（Step 08 起跑点）

## 集成场景（跨 story）

| # | 场景（跨哪几条 story） | 命令 | 结果 |
| --- | --- | --- | --- |
| E84-I1 | 纯函数 → argv 接线 → 顺序：`_git_metadata_mounts`（84.2）产出的 8 项白名单在 `build_run_argv`（84.3）里排在 workspace 挂载后、IMAGE 前，且 `:ro` 只拼一次 | `pytest tests/test_sandbox_docker.py -q` | **70 passed**（判据 26/26b–26k、27/27b/27c、28 全部在内） |
| E84-I2 | MCP stdio 子进程复用同一函数（84.3）：`is` 同一对象 + 哨兵双证（patch docker 侧无效） | `pytest tests/test_mcp_stdio_sandbox.py -q` | 包含在 E84-I1 的 114 passed 里（`tests/test_mcp_stdio_sandbox.py` 20 例） |
| E84-I3 | 判据内核与常驻门禁：三审新增的离线探针（`test_sandbox_git_metadata_probe.py`，12 例）与真容器 integration 的纯文本判据同源 | `pytest tests/test_sandbox_git_metadata_probe.py -q` | 同上（12 例） |
| E84-I4 | 门禁镜像链：`Dockerfile.gates` → lock 摘要 label → 重建判据 → 文档只承诺真能跑的覆盖面（84.5/84.6 的落改） | `pytest tests/test_sandbox_gates_image.py -q` | 同上（含 `mkdocs` 在镜像内可跑的覆盖面断言） |
| E84-I5 | 真容器路径（需宿主 daemon） | `pytest -m integration tests/test_sandbox_docker_integration.py -q` | 容器内 **1 skipped**（无 docker CLI/socket，冻结判据允许的显性降级；`1 passed` 归台账 A91） |

合计：`pytest tests/test_sandbox_docker.py tests/test_mcp_stdio_sandbox.py tests/test_sandbox_git_metadata_probe.py tests/test_sandbox_gates_image.py -q` = **114 passed in 12.70s**。

## 发现

- **Critical 0 / High 0 / Medium 0 / Low 0**（本步无新发现）。
- 已知边界全部**已在 epic 三审成文**并挂台账：A89（`.git` 目录本身与文件型缺失项，`frozen` 待裁定）、
  A90（目录型缺失项已由 S06 的 tmpfs 占位封住）、A91（真容器 `1 passed` 需宿主 daemon）。
- epic `-review.md` 的 14 条发现「未闭合 0」；`-retrospective.md` 的 `## 三审记录` 计数一致。
