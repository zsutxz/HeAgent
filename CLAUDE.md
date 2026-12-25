# CLAUDE.md

仓库代理指引。使用与开发见 [README](README.md)，模块边界和工程规范见[架构总纲](docs/architecture/README.md)。

## 工作约定

- 从仓库根启动。长会话先重读相关文件。Windows 直接用 `.venv/Scripts/` 下的绝对路径，Shell 激活状态不跨调用保留。
- 按[票据规则](docs/development/agents/issue-tracker.md)立项或领取条目。读 `docs/current` 定位目标，用 `tickets.py status <目录>` 和 `next` 核对，仅用 `mark` 改状态。历史归档只读。
- 修改前查对应契约测试。移动代码先查字符串 patch 路径，移动后跑 `tests/test_patch_targets_resolve.py`。同类错误重复出现时优先补自动检查。

<!-- bmad:context -->
## 代码与验证

- 单文件 ≤ 1000 行。跨模块用 `pub/types.py` 中的 Pydantic 模型。下层不得反向导入入口层，Provider 和 Tool 不得导入 `agent/`。
- `network/` 隔离运行栈和配置，WS 与 HTTP 服务共享 `http_protocol.py`，互不导入。改依赖同步 `FORBIDDEN_RUNTIME_IMPORTS`，增删 CLI 模块同步布局白名单。`cli/__init__.py` 不放导入。运行 `tests/test_architecture_contracts.py`。
- 工具链固定为 `PolicyEngine.evaluate()` → `ToolExecutor` → `SafetyGuard.check()` → handler。
- 测试使用 `StubProvider`，禁止调用真实 API。按 [README](README.md#开发环境与检查)验证，改 `docs/` 跑严格构建。失败先复跑干净基线。本机 Python 3.13 的 coverage 兼容问题由 CI 覆盖率检查兜底，本地省略 `--cov`。
<!-- /bmad:context -->

## 提交

- 先跑相关测试、`ruff check` 和 `mypy`。每次提交前呈报文件清单和中文 Conventional Commit 信息，获明确同意后再提交。只写改动和原因。PR 说明问题、方案、验证和兼容性。勿提交密钥、`.env`、日志或生成文件。
- 用相同 Git 参数运行 `git var GIT_AUTHOR_IDENT` 和 `git var GIT_COMMITTER_IDENT`，核对用户指定身份。沙箱有 `.heagent/local/git-tan` 时先核对脚本，再用 `sh .heagent/local/git-tan` 代替 `git` 检查和提交。禁止自填身份。提交后用 `git log -1 --format="%an <%ae> | %cn <%ce>"` 复核。

## ⚠️ 安全声明

以[架构总纲 §4.18](docs/architecture/README.md#418-安全口径canonical)为准，修改时同步以下六项。

1. `SafetyGuard`、`PolicyEngine` 和 sandbox 后端均非真正安全边界。工具和 MCP 输出进入模型上下文，按不可信内容处理。
2. Docker 后端默认未启用，启用也非绝对边界。非回环执行建议启用 Docker。MCP stdio 在 Docker 模式且 daemon 可用时入容器，否则可能回退宿主并告警（D53-1）。
3. 本地 HTTP 和 WS 默认无认证、无 TLS。回环绑定不等于可信。`WS_LOCAL_AUTH_ENABLED=true` 要求所有本地 WS 客户端携带 token。
4. 非回环默认 `external`，强制 `Authorization: Bearer <token>`，仅读用户级 `~/.heagent/setting.md`，缺失拒绝启动（fail-closed）。浏览器 WebSocket API 无法自定义请求头。生产用 `wss` 和 token，客户端用内置 CA 或 SPKI-SHA256 pin。`WS_LAN_NO_AUTH=true` 仅限私有地址，拒绝 TLS，同网段可免认证操作，须隔离网络。
5. HTTP 没有对外模式。`/api/cli/ws` 仅限回环。`/api/notifications/ws` 仅在开启 `CRON_PUSH_ENABLED` 并建立中枢后随监听器注册，`external` 需 token，`lan` 无认证。
6. 已知缺口见 `_bmad-output/open-items.md`。
