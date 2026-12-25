# HeAgent

HeAgent 是单进程、异步的 Python Agent 运行时。可以在终端交互、通过本机网页使用，也可以作为库嵌入 Python 应用。

[快速开始](#快速开始) · [常用命令](#常用命令) · [HTTP 网页入口](#http-网页入口) · [配置与数据](#配置与运行时数据) · [安全说明](#安全说明) · [Python API](#python-api) · [开发](#开发)

## 适用范围

适合个人工作区和需要替换模型、工具或工作流的开发项目。项目已有日常生产使用经验，未承诺稳定 SDK、多租户隔离或服务等级。连接真实环境前请先了解[安全边界](#安全说明)。

## 快速开始

### 1. 安装

需要 Python 3.11+。使用 CLI 或 Python API 时，执行 `pip install heagent`。从源码开发请看[开发环境与检查](#开发环境与检查)。

| 可选功能 | 安装命令 | 使用说明 |
| --- | --- | --- |
| HTTP 网页入口 | `pip install "heagent[http]"` | 见 [HTTP 网页入口](#http-网页入口) |
| Textual 终端界面 | `pip install "heagent[gui]"` | 运行 `heagent gui` |
| MCP 桥接 | `pip install "heagent[mcp]"` | 自 0.10.0 起单独安装。缺少 SDK 时仅 MCP 功能报 `E_TOOL_MCP_SDK_MISSING`。 |
| 系统密钥环 | `pip install "heagent[keyring]"` | 设置 `KEYRING_ENABLED=true`，默认关闭。缺少依赖时告警一次，回退到环境变量和项目配置。 |

### 2. 配置 Provider

选择一个 Provider。使用发布包时运行 `heagent init --interactive`。在源码仓库中也可以复制下方模板并填写凭据。

配置优先级是：系统环境变量 > 项目 `.env` > 用户 `~/.heagent/setting.md` > 默认值（旧版用户层 `~/.heagent/.env` 仅是 `heagent init` 的一次性迁移锚点，不再是配置来源）。

```bash
cp .env.example .env
```

```powershell
Copy-Item .env.example .env
```

```dotenv
DEEPSEEK_API_KEY=sk-...
# OPENAI_RESPONSES_API_KEY=sk-...
# ANTHROPIC_API_KEY=...
```

本地 Ollama 不需要 API Key，但必须显式启用并指定模型：

```dotenv
OLLAMA_ENABLED=true
OLLAMA_MODEL=qwen3:8b
# OLLAMA_BASE_URL=http://127.0.0.1:11434/v1
```

本地模型的上下文窗口通常远小于默认 `MAX_CONTEXT_TOKENS=512000`；请按实际 `num_ctx` 下调该值。

### 3. 运行

```bash
# 单次执行
heagent "用 Python 写一个快速排序"

# 交互模式
heagent

# 显式子命令
heagent run --model deepseek-flash --system "你是 Python 专家" "写一个二分查找"

# 初始化用户级配置；--project 额外创建 .heagent/CONTEXT.md 模板；--interactive 走逐项向导
heagent init --project
```

## 核心能力

- **Provider**：DeepSeek、Kimi、OpenAI Responses、Anthropic 和显式启用的 Ollama；支持重试、密钥轮换、故障转移、手动切换与声明式路由池。
- **工具与治理**：`@tool` 注册、内置 shell／文件／搜索／记忆／技能／Cron／子 Agent／Web／Git 工具、MCP 桥接，以及 `PolicyEngine → ToolExecutor → SafetyGuard → handler` 执行链。
- **上下文与记忆**：会话持久化、分层上下文文件、token 计量、压缩或窗口重置；技能、事实记忆、用户画像和 `SOUL.md` 人格均可文件化管理。
- **工作流与审计**：Markdown 声明的工作流（`/loop`）、checkpoint、独立 SubAgent 步骤、事件总线、JSONL 输出、rollout 落盘和回放。
- **远程与多项目**：网页控制台的项目注册表（上限 32 含默认项）与项目内会话/配置面板；WS 单通道项目编址与远程提交；HTTP 面与 WS 面共享同一注册表（[ADR-0005](docs/decisions/adr-0005-ws-remote-project-channel.md)）。

## 常用命令

| 命令 | 说明 |
| --- | --- |
| `heagent [PROMPT]` | 直接执行 prompt；无 prompt 时进入交互模式 |
| `heagent run [PROMPT]` | 显式运行入口 |
| `heagent init [--project] [--interactive]` | 初始化用户配置（`--interactive` 为逐项向导）；`--project` 额外创建项目上下文模板 |
| `heagent doctor` | 只读配置诊断（34 个诊断码；有 error 级 finding 时退出码 1） |
| `heagent cron status` | 定时任务状态：never／running／success／failed／interrupted + 最后与下次执行 + 失败原因 |
| `heagent runs auto-resume [--limit N] [--json]` | 只读扫描已收尾的 run 快照并重算可续清单（不写盘、不续跑）；缺省扫当前工作区项目声明区下 `runs/`（`<项目>/.heagent/runs/`）的最新若干条 |
| `heagent audit list\|export\|verify` | 审计 JSONL（工具执行 + 敏感操作）：列最近条目／导出／校验 prev-digest 哈希链（含归档段） |
| `heagent gui` | 启动终端 UI，需要 `pip install -e ".[gui]"` |
| `heagent replay FILE` | 回放 JSONL rollout 或事件文件 |
| `heagent tls init\|issue\|rotate-key\|fingerprint\|verify` | WS TLS 材料签发与校验（本地 CA + 长期身份密钥，SPKI-SHA256 可作客户端 pin）；Epic 73 起唯一签发入口 |
| `heagent http-server` | 网页入口（内置聊天页 + 多项目控制台 + 任务/服务状态面板 + 同源 JSON/SSE API）；默认只绑 `127.0.0.1:9101` |

常用 `run` 选项：

| 选项 | 说明 |
| --- | --- |
| `--model NAME` | 覆盖当前 Provider 的模型；已启用路由池时请用 `/model` 选档 |
| `--system TEXT` | 设置本次运行的 system prompt |
| `--max-iterations N` | 主 Agent 最大迭代数 |
| `--continue` / `--resume ID` | 继续最近或指定会话 |
| `--plan` | 只读规划模式，禁止 shell 和写入类工具 |
| `--sandbox auto\|passthrough\|firejail\|winjob\|docker` | 选择 shell 执行后端 |
| `--json` | 单次执行时将 JSONL 事件流输出到 stdout |
| `--no-http` | 本次进程不启动内嵌 HTTP 网页入口（WS 监听不受影响） |
| `--no-ws` | 本次进程不启动内嵌 WS 监听（HTTP 网页入口不受影响） |
| `--dialog-backend auto\|tkinter\|powershell\|none` | 网页控制台「选择文件夹」的原生后端（默认 `auto` = 探测 tkinter 再退 powershell；只对回环来源生效，传 `none` 关闭） |

交互模式内置 `/provider`、`/model`、`/compact`、`/clear`、`/mcp-prompt`、`/deferred`、`/rules`（查看最近一次请求的规则和预算）、`/skill-merge`、`/help`（`/help <命令>` 给语法、参数与示例）。自定义命令放在 `~/.heagent/commands/*.md`（用户级）或 `.heagent/commands/*.md`（项目级），自定义角色放在 `.heagent/agents/*.md`。

在交互终端输入 `/` 查看分组，继续输入可按顺序模糊匹配。用 ↑ ↓ 选择候选，Tab 补全。`suite-view` 也可用 `/suite:view` 调用。Ctrl+J 换行，Enter 提交，支持终端的括号粘贴模式。回答完成后，输入框按本轮问题和回答在本地生成下一步建议。Tab 采纳后仍可修改，直接输入可忽略建议。

Ctrl+V 将剪贴板图片保存到工作区 `.heagent/clipboard/` 并插入路径。终端若拦截该快捷键，请将其交给应用。Linux 需要 `wl-paste` 或 `xclip`，Windows 使用 PowerShell，macOS 使用 `osascript`。路径只作为文本提交，文件保留在本地。要发给客户端，输入 `/send-image ` 后粘贴图片或填写工作区内 PNG、JPEG 路径，按 Enter 广播给 CLI WS 的所有订阅者。单图上限 1 MiB。客户端按同一 `run_id` 顺序拼接 `text` 事件，在 `done` 时渲染 Markdown 内嵌图片。发送结果只表示服务端发布状态。

## HTTP 网页入口

默认 CLI 会在**同一进程内**起一个本机网页入口，浏览器打开 stderr 提示的地址即可聊天：

```bash
heagent                        # 交互模式：终端 REPL 与网页入口同时可用
heagent "用一句话解释 asyncio"  # 单次模式：网页入口随这次运行存活，run 结束即关闭
heagent http-server            # 只起网页服务（不进 CLI 循环）
```

网页栈是可选依赖，缺失时命令会提示安装方式：`pip install "heagent[http]"`。**Epic 56 起是双 listener**：HTTP+SSE 与控制台固定在本节监听器（默认 `127.0.0.1:9101`），**WebSocket 能力在独立监听器**（默认 `127.0.0.1:9201`，见下节）。

```bash
heagent http-server --port 9100 --max-inflight-runs 1
heagent http-server --ws-port 9101 --ws-max-connections 8   # WS listener 独立顺延/指定
heagent http-server --host 0.0.0.0                       # ⚠ 对外暴露：启动会打「无认证 / 无 TLS」告警
heagent http-server --model deepseek-v4-pro --sandbox firejail
```

网页里可以提交提示词、逐步看到回答与**工具调用/结果**、停止在途运行、刷新后恢复进程内历史；顶栏徽标与懒加载面板提供**任务进度**与**服务器状态**（`GET /api/status`：在途 run / 部署面与 TLS / 依赖态 / 资源 / 请求计数，面板展开才轮询）。

API 与页面**同源**（`/api` 前缀，请求错误一律 `{"error":{"code","message"}}`）：

| 方法与路径 | 用途 |
| --- | --- |
| `GET /api/health` | 健康检查（服务名 / 版本 / schema 版本；不含路径与凭据） |
| `POST /api/runs` | 提交一次运行（body 只有 `prompt`；已有在途运行时 409 `run_conflict`，不排队） |
| `GET /api/runs/{id}/events` | SSE：`text` / `tool_call` / `tool_result` / `done` / `error` / `cancelled` / `timed_out` |
| `GET /api/runs/{id}` | 单 run 只读详情：`status` + 终态 `answer` / `error`（重连后先判断「要不要继续等」，不必建订阅；进程重启后按盘上快照 / rollout 回填，`live=false`） |
| `DELETE /api/runs/{id}` | 取消指定运行（协作式；不触碰其它运行） |
| `GET /api/session` | 当前进程内会话快照（历史 + 运行状态） |
| `GET /api/projects` | 多项目注册表列表（含 `available` / `is_default`；`POST` 登记走回环门，`DELETE` 需 `confirm=true` 且保留目录与数据） |
| `POST /api/projects/{id}/runs`、`…/sessions*` | 项目内运行提交（不带 `session_id` 继续最近会话）与会话增删改查 |
| `GET/PUT /api/projects/{id}/config` | 项目配置面板：生效值 + 来源 + 可写性（写需 `HTTP_CONSOLE_WRITE_ENABLED`，fail-closed） |
| `GET /api/status` | 服务器运行状态：在途 run / WS 连接数 / 部署面（绑定与 TLS、沙箱、provider 档位）/ 依赖态（uptime、cron、技能与记忆计数）/ 资源采样 / 请求计数 |
| `GET /api/tasks`（及 `/api/tasks/{task_id}`） | 后台任务进度（当前生产者：上下文压缩；经 `~/.heagent/projects/<slug>/tasks/` 落盘投影跨进程可见，在途任务不隐藏） |

- 事件带从 1 开始的单调 `id`；断线重连带 `Last-Event-ID: N` 即可续读，越过缓存窗口会得到 `409 resync_required`（页面会自动拉会话快照重新同步，**不**伪造连续流）。
- 断线**不会**取消运行；要停止必须显式 `DELETE`。空闲事件流每 15 秒一条心跳（SSE 注释帧）。

> 访问控制与隔离限制见[安全说明](#安全说明)。

- 页面不加载任何第三方脚本、带严格 CSP、提示词与 Agent 输出**按纯文本渲染**（不注入 HTML）。
- 网络入口**不连接** `.mcp.json` 的 MCP server、**不安装** stdin 审批处理器（需要审批的工具按既有 fail-safe 语义阻断）。
- 运行走的仍是既有治理链（`PolicyEngine` → `ToolExecutor` → `SafetyGuard` → handler）；请求体**不能**改 provider / model / system / 工具策略 / 沙箱 / 迭代预算。
- 会话投影与事件缓冲是**进程内状态**（进程退出即丢）；限额（连接 / 在途运行 / 请求体 / 事件缓存 / 运行时长 / 关闭等待）由 `HTTP_*` 设置控制（见 `.env.example`）。

`gui` / `http-server` / `init` / `replay` 都不会附带启动第二份 HTTP 服务；默认 CLI 起的就是这一份，随 CLI 退出而关闭。

**怎么关**（三条路，互不冲突）：

- 单次/临时：`heagent run --no-http "…"`（连 WS 一起关：`--no-http --no-ws`）；只关 WS：`--no-ws`。只影响本次进程。
  交互模式同样可用：`heagent run --no-http`。注意默认 CLI 的选项挂在 `run` 子命令上（`heagent --no-http` 会被 click 报 No such option）。
- `heagent http-server` 的同名 flag 语义相同：`heagent http-server --no-http`（只起 WS）/ `--no-ws`（只起 HTTP）；两个都给会 fail-fast 报「nothing to serve」。
- 持久：`.env` / `~/.heagent/setting.md` 里 `HTTP_ENABLED=false`（`WS_ENABLED=false` 关 WS；两者都 false = 零监听，交互模式仍可用）。改后需重启进程。
- 已在运行的进程：Ctrl+C（有界排空，`HTTP_SHUTDOWN_TIMEOUT` 默认 5 秒）或结束该 PID。**没有**运行期关停端点。

## WebSocket 入口（9201，Epic 54–56）

WS 与 HTTP+SSE **并存但拓扑分离**：独立 listener（默认 `127.0.0.1:9201`）、独立 ASGI app、**零 HTTP 路由**
（控制台页 / REST / 健康检查在这个端口上全是 404），是全部 WS 能力的唯一宿主。

> ⚠ **breaking change**：WS 端点曾挂在 HTTP 端口（8766）下；现为独立 listener，现行默认 **9201**，帧契约与端点路径逐字未变。

| 端点 | 用途 |
| --- | --- |
| `WS /api/runs/ws` | **提交 run**（Epic 56 新增）：发 `{"command":"run","prompt":"…"}`，收 `ack{run_id,status}`；名额满回 `run_conflict`（不排队）。`run` 帧可带可选 `project_id`（Epic 74–76 项目编址，见下） |
| `WS /api/runs/{run_id}/ws` | 订阅单个 run：先按 `?last_event_id=N` 重放缓存，再跟随实时事件；命令 `{"command":"cancel"}` / `{"command":"ping"}` |
| `WS /api/cli/ws` | CLI 旁路只读事件流（`WS_CLI_BYPASS_ENABLED=true` 才有）：看**终端里那一轮** run 的事件，仅 `ping` |

```bash
# 提交 → 拿 run_id → 订阅（aiohttp / websockets 等客户端示意）
ws://127.0.0.1:9201/api/runs/ws          # → {"command":"run","prompt":"写一个快速排序"}（可带 "project_id":"p…"）
ws://127.0.0.1:9201/api/runs/<run_id>/ws # → 事件帧（seq 单调）；{"command":"cancel"} 等价 DELETE
```

**远程多项目（Epic 74–76，ADR-005）**：同一条 `/api/runs/ws` 上的项目编址——

- `run` 帧的可选 `project_id` 编址到已登记项目（缺省 = 启动工作区，旧路径逐字不变）；提交前走轻量前置探测，未登记 / 目录失效分别回 `unknown_project` / `project_unavailable`。
- `{"command":"projects"}` 拉远程项目列表：每条只含 `id` / `name` / `available`（`path` 等宿主信息不出 WS 面），注册表不可读时帧内 `registry_state=unreadable` 显性上报。
- **断线恢复**（同一集合级端点）：`run` 帧可带可选 `request_id`（1–64、不透明幂等键）——同键在不同连接上重发拿回**同一个** `run_id`（60 s / 256 条内存窗口，在途合流、成功重放、失败不缓存；跨进程重启失效；键不含 prompt）；`{"command":"runs"}` 拉保留窗内的 run 列表，每条只含 `run_id` + 状态、**新→旧**、最多 64 条（标题栏不设项目归属字段：多客户端共用同一 token 时按 新→旧 + 状态 自行认领）。客户端丢了 `run_id` 时凭 `runs` 找回，再无游标订阅 `/api/runs/{run_id}/ws`（不带 `last_event_id` 即从头重放整段回复）。
- HTTP 面的项目 API（上表）与 WS 编址共享**同一**注册表与同一控制台实例；设计裁定见 [ADR-0005](docs/decisions/adr-0005-ws-remote-project-channel.md)。

**三种监听姿态，按绑定地址与显式开关切换**（`WS_HOST` / `WS_LAN_NO_AUTH` / `WS_TLS_*`）：

| | 本地模式（回环绑定，默认） | `lan` 档（显式 `WS_LAN_NO_AUTH=true` + 私有地址） | `external` 档（非回环绑定，默认） |
|---|---|---|---|
| 认证 | 无；`WS_LOCAL_AUTH_ENABLED=true` 可也强制 Bearer token | 无 | **强制** `Authorization: Bearer <token>`（握手前校验，失败 1008/HTTP 403） |
| token 来源 | 同 `external` | — | **只认** `~/.heagent/setting.md` 的 `WS_AUTH_TOKEN`（项目 `.env` 无效并告警） |
| 缺 token | 不适用（默认无认证） | 不适用 | **拒绝启动**（fail-closed，绝不降级成无认证对外） |
| Origin/Host 防线 | 启用 | **保留**（同网段只读防线，不取代认证） | 不适用（防线由 token 取代） |
| TLS | 可选 | 无 TLS，**与 TLS 互斥**（`wss` + `WS_LAN_NO_AUTH=true` 拒绝启动） | `WS_TLS_CERT_FILE` + `WS_TLS_KEY_FILE` 配齐即 `wss`；**`wss` 必须与 token 同开**（TLS 开 + 无 token 拒绝启动）；不配 = 明文 + 启动告警 |
| 启动告警 | 无 | 每次启动一条 WARNING（同网段任何设备都能驱使代理，只能靠网络侧兜底） | 无 TLS 时明文 + 启动告警 |

```bash
# lan 档示例（内网调试入口，免认证；.env: WS_HOST=192.168.2.226  WS_LAN_NO_AUTH=true）
heagent http-server --ws-host 192.168.2.226

# external 档示例（生产形态 = wss + token；token 放在用户级配置，不放项目 .env）
heagent http-server --ws-host 0.0.0.0 --ws-port 9201
#   ~/.heagent/setting.md:  WS_AUTH_TOKEN: <随机长串>
#   TLS 材料经 heagent tls 签发：heagent tls init → issue --san <绑定地址>
#   .env: WS_TLS_CERT_FILE / WS_TLS_KEY_FILE（PEM）配齐即走 wss（须同时配 token）
#   客户端默认内置 ca.pem（ADR-004 形态 B）；SPKI-SHA256 pin 为备选（heagent tls fingerprint 查看；重签叶证书不改 pin）
```

> 访问控制与隔离限制见[安全说明](#安全说明)。

经 WS 提交 run 会真的跑 Agent（含 `shell`）⇒ 非回环入口（`lan` / `external`）能提交 run 时建议启用容器沙箱档（`--sandbox docker`），机制见 [`docs/guides/sandbox.md`](docs/guides/sandbox.md)。

### 连接诊断与公网隧道

- **证书与连接**。统一用 `heagent tls` 管理证书，子命令包括 `init`、`issue`、`rotate-key`、`fingerprint` 和 `verify`。用 `scripts/ws_tls_attest.py` 核验连接，`--self-check` 可离线自检。手动验证可配合 `scripts/ws_manual_probe.py` 和 `scripts/tls_ws_stub.py`，清理孤立容器用 `scripts/cleanup_orphan_containers.ps1`。
- **cpolar 隧道**。用 `scripts/cpolar_tunnel.ps1` 启动隧道并读取公网地址，再用 `scripts/cpolar_selftest.ps1` 自检。默认 `tcp` 透传保留客户端 CA 或 pin 校验。`-Protocol http` 会在 cpolar 侧终止 TLS，导致 pin 不匹配。
- **更新客户端地址**。公网地址只通过 `<数据根>/tmp/cpolar-address.txt` 共享，数据根为 `WorkspacePaths.data_root`（`~/.heagent/projects/<slug>/`）。用 `scripts/cpolar_publish.py --apply` 更新 App 的 `websocket_endpoint`，持续同步用 `--watch`。参数详见各脚本头部说明，测试见 `tests/test_cpolar_publish.py`。

## 工作流（`/loop`）

`/loop` 由系统技能库提供，不随仓库分发。参数以 `SKILL.md` 为准，步骤、审批与验收见同包 `workflow.md` 和 `references/`。

| 操作 | 命令 |
| --- | --- |
| 创建目标 | `/loop <目标描述>` |
| 查询进度 | `/loop status` |
| 推进一步 | `/loop next` |
| 连续推进 | `/loop auto`，在授权范围内处理审批，保留验收和停点，不注册 cron 任务 |

`docs/current` 指向当前目标。目标目录下的 `progress.md` 记录进度，`tickets/` 保存任务及状态。

历史规划与台账（`open-items.md` / `epic-overview.md` / `retrospective-all-cycles.md` ＋ 三代归档）位于 [`_bmad-output/`](_bmad-output/README.md)，不作为当前运行时配置；布局与守卫测试见 [架构总纲 §8.5](docs/architecture/README.md#85-台账与规划产物布局)。

## 配置与运行时数据

完整配置、默认值和路由池示例见 [`.env.example`](.env.example)。以下是常见开关：

```dotenv
# 工具权限与 shell 后端；都只是纵深防御，不是 OS 级安全边界
PLAN_MODE=false
APPROVAL_TOOLS=shell,file_write
SANDBOX_MODE=workspace-write      # read-only | workspace-write | danger-full-access
SANDBOX_BACKEND=auto              # auto | passthrough | firejail | winjob | docker
SANDBOX_NETWORK=false

# 上下文与路由
CONTEXT_STRATEGY=compressor       # compressor | reset
TOKENIZER=auto                    # auto | estimate | tiktoken
MAX_CONTEXT_TOKENS=512000
# ROUTING_POOLS={"deepseek":{"tiers":{"fast":"deepseek-flash","pro":"deepseek-v4-pro"}}}

# 可观测性与扩展
EVENTS_ROLLOUT_ENABLED=false
MCP_ENABLED=true
HOOKS_ENABLED=false
```

路径采用**双根模型**：`<项目>/.heagent/` 是项目声明区（声明物 + runs / cron / memory 三项随项目走的运行态，随项目走），其余运行态数据写入用户目录 `~/.heagent/projects/<项目 slug>/`（2026-12-09 修订：runs / cron / memory 改落项目声明区，数据根不再收这三项；slug = 规范路径把非 `[A-Za-z0-9._-]` 折成 `-` 的**可读目录名**，如 `E--AI-HeAgent`，不带摘要后缀——折名不保证唯一，两个项目折成同名会共用数据根，`heagent doctor` 的 `slug_collision` 会点名；`HEAGENT_HOME` 可重定向家根）。**slug 规则改过**：旧规则建的目录不会被自动读取（不报错，只是会话 / 台账看起来全空——runs / cron / memory 随项目树走，不受 slug 影响），`heagent doctor` 会点名旧目录，`python scripts/migrate_data_root_slug.py <工作区根> --apply` 把它搬到当前数据根（不带 `--apply` 先看计划）。均不应提交密钥或个人状态：

| 位置 | 内容 |
| --- | --- |
| `.heagent/skills/`、`.heagent/commands/`、`.heagent/agents/` | 本地技能包、自定义命令与角色（项目级覆盖 `~/.heagent/` 下同名用户级） |
| `.heagent/CONTEXT.md`、`.heagent/SOUL.md` | 项目上下文与人格（优先级高于 `AGENTS.md`、`CLAUDE.md`；SOUL 可放用户 `~/.heagent/SOUL.md`，项目级优先） |
| `~/.heagent/setting.md`、`~/.heagent/tls/` | 用户级配置真源、证书与身份材料缺省签发落点 |
| `.heagent/runs/`、`.heagent/cron/`、`.heagent/memory/` | run 快照与 rollout、Cron 状态、事实记忆（随项目走） |
| `~/.heagent/projects/<slug>/user/` | 用户画像 |
| `~/.heagent/projects/<slug>/sessions/` | 会话历史 |
| `~/.heagent/projects/<slug>/ledger/` | 工具幂等记录 |

### 数据保留与迁移

- **保留策略**。会话、日志、编辑快照、run、ledger 和沙箱按保留期清理。技能、记忆与 Cron 不自动删除。新项目请自行将 `.heagent/` 加入 `.gitignore`，避免提交运行记录。
- **旧会话与用户画像**。`scripts/migrate_state_to_userhome.py` 默认预演，确认后加 `--apply`。只迁移项目 `.heagent/` 下的旧 `sessions` 和 `user`，任一目标非空时整批停止。其他旧目录需人工处理。
- **旧运行数据**。自 2026-12-09 起，`runs`、`cron`、`memory` 保存在项目声明区。`heagent doctor` 通过 `legacy_runtime_state` 提示数据根中已停用的旧副本。
- **项目目录名变更**。执行 `scripts/migrate_data_root_slug.py <工作区根> --apply` 合并目录，不覆盖同名文件。退出码 2 表示需要处理冲突。遇到 `[keep]` 时核对同名文件，遇到锁占用时整批停止，先退出 HeAgent 再重试。

## 安全说明

HeAgent 能执行 shell、读写文件、调用外部 API，并把工具返回内容再次送入模型上下文。请始终假定不可信网页、文件、MCP server 和工具输出可能含 prompt injection。

安全边界与端点可见性以[架构总纲 §4.18](docs/architecture/README.md#418-安全口径canonical)为准。

- `firejail` 仅适用于 Linux；不可用时回退到 `passthrough`。Windows `winjob` 仅做进程级约束，不隔离文件系统。
- Hooks 以当前用户权限执行本地命令，默认关闭；启用前必须确认仓库可信。

MCP 从 `.mcp.json` 加载，密钥应保存在环境变量中而非配置文件里。详细安全边界、工具链和已知缺口见 [架构参考](docs/architecture/README.md) 与 [部署说明](deploy/README.md)。

## Python API

```python
import asyncio

from heagent import Agent, OpenAIProvider


async def main() -> None:
    agent = Agent(OpenAIProvider(api_key="sk-...", model="gpt-4o"))
    print(await agent.run("你好"))


asyncio.run(main())
```

## 开发

编码代理的操作与提交规则见 [CLAUDE.md](CLAUDE.md)。

### 开发环境与检查

从仓库根目录启动。`workspace_root` 取进程当前目录，从盘根启动会把整盘挂进容器沙箱。Windows 可用 `powershell scripts/start_heagent.ps1` 固定工作目录。

```bash
pip install -e ".[dev]"                # 开发依赖，可选功能按需另装
pytest                                 # 默认跳过 integration 和 benchmark
pytest tests/test_agent_loop.py::TestAgentLoop::test_immediate_answer
```

| 目的 | 命令 |
| --- | --- |
| 本地全量检查，失败即停 | `python scripts/quality_gate.py` |
| 覆盖率（CI 门限 87%） | `pytest --cov --cov-report=term-missing` |
| 外部依赖集成测试 | `pytest -m integration` |
| 代码检查 | `ruff check src tests scripts examples` |
| 格式检查 | `ruff format --check src tests scripts examples` |
| 类型检查 | `mypy src` |
| 安全扫描 | `bandit -r src/ -ll` |
| 契约快照 | `python scripts/contract_snapshot.py --check` |
| 修改 `docs/` 后检查文档 | 首次安装 `pip install -e ".[docs]"`，再运行 `mkdocs build --strict` |

检查失败时，用干净的 HEAD 副本复跑同一批用例。例如运行 `python scripts/verify_baseline.py tests/test_cli_http_lifecycle.py -q`，再按[测试指南](docs/development/testing.md)解读 `VERDICT`。

### 扩展点

| 扩展 | 实现与验证 |
| --- | --- |
| [Provider](docs/architecture/providers.md) | 实现 `send`、`stream` 和 `get_metadata`。测试放在 `tests/providers/`。 |
| [Tool](docs/architecture/tools.md) | 在 `tools/builtins/` 中使用 `@tool(read_only=...)`，经 `tools/path_safety` 校验路径，在 `builtins/__init__.py` 注册。 |
| Skill | 包内提供带 frontmatter 的 `SKILL.md`，通过 `SkillPackage` 类型化读取工作流资源。 |

单元测试使用 `StubProvider` 模拟调用，避免请求真实 API。异步测试由 `pytest-asyncio` 自动驱动。包依赖和模块边界见[架构总纲](docs/architecture/README.md)。

### 发版

同步更新 `src/heagent/__init__.py` 的 `__version__` 与 `pyproject.toml` 的 `project.version`，使用 `X.Y.Z` 格式。将变更归入 `CHANGELOG.md` 对应版本，运行 `python -m pytest tests/test_release_workflow_contract.py -q` 核对版本与发布流程。

### 开发容器（devcontainer）

VS Code / Dev Containers 用户可直接「Reopen in Container」，环境自带 Python 3.11、
`dev` / `gui` / `http` 三套 extras 与 pre-commit 钩子（`.devcontainer/devcontainer.json`）：

```bash
# 首次构建 + 依赖安装约 2–3 分钟（镜像层缓存后 1 分钟内）
# 容器内可直接跑全门：
python scripts/quality_gate.py
```

容器转发两条 listener 默认端口 9101 / 9201，与 `Settings` 默认值一致，
改默认端口时须同步 `.devcontainer/devcontainer.json`（由 `tests/test_devcontainer_contract.py` 拦下）。

## 深入阅读

| 目标 | 文档 |
| --- | --- |
| 当前架构、数据流、工具与已知缺口 | [架构参考](docs/architecture/README.md) |
| 门禁红了怎么分诊、耗时基线、marker 口径 | [测试与门禁判读](docs/development/testing.md) |
| 沙箱后端、四档分级与会话目录 | [沙箱机制](docs/guides/sandbox.md) |
| 文档职责、权威顺序与阅读路径 | [文档索引](docs/README.md) |
| 项目定位、设计目标和非目标 | [设计说明](docs/design/design.md) |
| `/loop` 工作流 | 系统技能库 `loop` 技能包的 `SKILL.md`、`workflow.md` 与 `references/` |
| 远程多项目通道设计裁定（WS 单通道 + `project_id` 编址） | [ADR-0005](docs/decisions/adr-0005-ws-remote-project-channel.md) |
| 部署、Docker 与 Windows 可执行文件 | [部署说明](deploy/README.md) |
| 历史规划与验收证据 | [_bmad-output/README.md](_bmad-output/README.md) |

## 许可证

本项目采用 [MIT License](LICENSE)。使用时还应遵守依赖项及外部 Provider 的许可与服务条款。
