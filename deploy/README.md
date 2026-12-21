# HeAgent 部署说明

HeAgent 以 CLI 工具 + Python 库为主，常驻的 HTTP / WS 入口（`heagent http-server`）是可选形态。部署即安装，通过命令行或容器使用。

## 使用方式

### pip install（推荐）

```bash
pip install heagent

# 需要 MCP 桥接时加装可选 extra（核心依赖不含 MCP SDK；缺它只影响 MCP 能力）
pip install "heagent[mcp]"

# 单次执行
heagent "你的问题"

# 交互模式
heagent
```

### Windows exe（免 Python 环境）

```bash
# 单次执行
heagent.exe "你的问题"

# 交互模式
heagent.exe

# 终端 UI（textual 扩展）
heagent.exe gui
```

exe 为 PyInstaller one-file 单文件产物，含内置工具 / MCP SDK / textual GUI，无需安装 Python 与依赖。

### Docker

CLI 镜像默认设置 `HTTP_ENABLED=false` 和 `WS_ENABLED=false`，单次和交互模式都只用终端。宿主安装的两个开关仍默认开启。镜像只安装核心依赖，如需网络入口，请先在派生镜像中安装匹配版本的 `heagent[http]`，再按需用 `-e HTTP_ENABLED=true` 或 `-e WS_ENABLED=true` 覆盖。Compose 的 `.env.production` 也能覆盖镜像默认值。

#### 干净镜像冒烟（需要 Docker）

在仓库根目录用 Bash 执行。以下命令不挂载宿主配置，使用 DeepSeek 示例，发送提示词会产生模型调用费用。

```bash
docker build --no-cache -t heagent:smoke .
read -rsp 'DeepSeek API key: ' DEEPSEEK_API_KEY && echo
export DEEPSEEK_API_KEY
docker run --rm -e ACTIVE_PROVIDER=deepseek -e DEEPSEEK_API_KEY heagent:smoke '请只回复 OK'
docker run --rm -it -e ACTIVE_PROVIDER=deepseek -e DEEPSEEK_API_KEY heagent:smoke
unset DEEPSEEK_API_KEY
```

单次命令应输出模型回复并正常退出。交互命令应显示 `HeAgent interactive mode` 和输入提示符，按 Ctrl+C 退出。两种模式都不应提示安装 `heagent[http]`。若要在本地离线验证这两条路径和显式开启监听器时的缺依赖错误，运行 `python -m pytest -q tests/test_image_start.py`。

#### Compose

先根据 `.env.production.example` 创建 `.env.production` 并填入有效密钥，然后执行以下命令。

```bash
docker compose build
docker compose run --rm heagent "你的问题"   # 单次执行
docker compose run --rm heagent               # 交互模式
```

#### Compose 双卷存储

容器以 `heagent` 用户运行，根文件系统保持只读（`read_only: true`）。`/app/.env` 只读挂载，`/tmp` 是临时空间。工作目录固定为 `/app`，两处可写命名卷都要备份。

| 命名卷 | 挂载点 | 持久化内容 |
|---|---|---|
| `heagent_data`（沿用） | `/data/heagent`（`HEAGENT_HOME`） | `projects/-app/sessions/` 会话、`projects/-app/ledger/` 账本及用户配置等 |
| `heagent_project`（新增） | `/app/.heagent` | `runs/` 运行记录、`memory/MEMORY.md` 记忆、`cron/jobs.json` 定时任务及项目声明 |

升级时保留原 Compose 项目名和工作目录，先备份已有卷和旧容器中仍需保留的文件。镜像预设两个目录的属主，Docker 初始化空卷时继承权限。已有数据不会自动迁移或改属主。若遇到权限错误，先核对卷名、容器用户的 UID/GID 和卷内属主，保留原卷排查，切勿删卷重建。

#### 无 API 的容器重建验收（需要 Docker Compose）

在仓库根目录用 Bash 执行。Compose 要求 `.env.production` 存在，缺失时可新建空文件，已有文件请保留。每次生成独立项目名，使用全新卷。两个一次性容器都直接运行 Python，无需 API key，也不启动监听器。第一次按 `WorkspacePaths` 写入五个探针文件，退出后容器自动移除。重建镜像后，第二个容器只读回并核对本轮标记。探针只验证存储路径，文件内容仅供验收。

```bash
(
  set -eu
  project="heagent-check-$(python3 -c 'import uuid; print(uuid.uuid4().hex)')"
  echo "验收项目 $project"
  storage_check() {
    docker compose -p "$project" run --rm -T --entrypoint python heagent - "$1" "$project" <<'PY'
import os
import sys
from pathlib import Path
from heagent.pub.workspace import WorkspacePaths

mode, marker = sys.argv[1:]
assert os.geteuid() != 0
assert os.statvfs('/').f_flag & os.ST_RDONLY
paths = WorkspacePaths.from_root(Path.cwd())
assert paths.data_root == Path('/data/heagent/projects/-app')
assert paths.state_dir == Path('/app/.heagent')
for target in (paths.sessions / 'probe', paths.ledger / 'probe', paths.runs / 'probe',
               paths.memory_file, paths.cron_file):
    if mode == 'write':
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('x', encoding='utf-8') as stream:
            stream.write(marker)
    assert target.read_text(encoding='utf-8') == marker, target
    print(mode, target)
PY
  }
  docker compose -p "$project" build
  storage_check write
  docker compose -p "$project" build
  storage_check read
)
```

两轮各输出五条路径且退出码为 0 即通过。命令保留两个验收卷，不删除任何卷。

### 定时任务

HeAgent 内置 cron 调度器（会话内经 `cron_add` 工具登记，`heagent cron status` / `heagent cron list` 查询），进程退出后不持久。生产级定时任务建议外层系统 cron 触发单次执行：

```bash
# crontab -e
0 9 * * * cd /path/to/project && docker compose run --rm heagent '每日任务 prompt'
```

## 仓库部署资产

| 文件 | 用途 | 状态 |
|------|------|------|
| `Dockerfile` | 多阶段构建，非 root 用户，OCI labels | ✅ 就绪 |
| `docker-compose.yml` | `docker compose run --rm` CLI 一次性/交互用法 | ✅ 就绪 |
| `deploy/deploy.sh` | 一键部署脚本（docker / host 两种模式） | ✅ 就绪 |
| `deploy/heagent.spec` | Windows exe 打包 spec（PyInstaller） | ✅ 就绪 |
| `deploy/README.md` | 本文件 | ✅ 当前 |

`deploy/heagent.service` 已移除（交互式 CLI 不适合作为 systemd 守护进程）。

## Windows exe 构建

前置：Windows + Python 3.11+，已安装本项目（含 `[gui]` extra）与 PyInstaller：

```bash
pip install -e ".[gui]"
pip install pyinstaller typer   # typer 仅供 mcp.cli 收集，非运行时依赖

# 构建（在 deploy/ 目录下执行，spec 内相对路径以 deploy/ 为基准）
cd deploy
..\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean heagent.spec
```

产出：`deploy/dist/heagent.exe`（one-file，约 31 MB）。

验证：

```bash
deploy/dist/heagent.exe --help     # CLI 可用
deploy/dist/heagent.exe gui --help # textual GUI 已打包
```

spec 要点：

- `console=True`：heagent 是 CLI 工具（交互式聊天 / 单次执行），非 GUI 窗口程序。
- `collect_all("mcp")`：MCP SDK 含动态子模块导入（stdio/http transport、类型注册），静态分析会漏，须整体收集。
- `collect_all("textual")`：GUI（textual 扩展）含动态 widget/screen 加载，整体收集。
- openai / anthropic / httpx / pydantic 为常规静态导入，由 Analysis 自动追踪。

## 网络入口（`heagent http-server`）

`heagent http-server` 起的是**同进程 2 个 listener**（HTTP + **单条** WS；Epic 72 起第二条 WS listener 已退役）：

| listener | 默认地址 | 内容 | 开关 |
|---|---|---|---|
| HTTP+SSE | `127.0.0.1:9101` | 网页控制台、REST、SSE；**不含任何 WS 路由** | `HTTP_HOST` / `HTTP_PORT` |
| WebSocket | `127.0.0.1:9201` | 提交 + 订阅 + 通知流（中枢注入时）+ CLI 旁路（仅回环、需开关），零 HTTP 路由 | `WS_HOST` / `WS_PORT` / `WS_LAN_NO_AUTH` |

> ⚠ **端口迁移（Epic 56 的唯一 breaking change）**：Epic 56 之前 WS 端点挂在 HTTP 端口 8766 下；
> 现在在独立的 WS 端口（**现行默认 9201**），路径不变。旧客户端只需把连接 URL 的端口从 8766 改成启动公告里的实际端口。

> **连接首帧（56-9 起）**：全部 WS 端点在 `accept()` 后、任何配额/游标/关停判定前下发首帧 `{"type":"hello","version":"…"}`——客户端可据此做版本兼容判断；按「可忽略类型」处理（不认识的类型跳过）即可，不处理也不影响后续帧语义。被认证/Origin 拒绝的连接不经 hello（拒绝发生在 accept 之前）。

### 四种部署姿态

1. **单机自用（默认，推荐）**：两个 listener 都绑回环，token 与 TLS 都不需要；本机客户端连
   `ws://127.0.0.1:9201/...`。
2. **对外只读订阅**：`WS_HOST=0.0.0.0` + `WS_AUTH_TOKEN`（用户级 `~/.heagent/setting.md`）——客户端必须
   带 `Authorization: Bearer <token>`；缺 token **拒绝启动**（fail-closed）。
3. **对外且加密（生产形态）**：在姿态 2 基础上配 `WS_TLS_CERT_FILE` / `WS_TLS_KEY_FILE`（PEM，二者必须同时给），
   listener 走 `wss://`。材料用 `heagent tls init` + `heagent tls issue` 生成（默认 `~/.heagent/tls/`），
   客户端**不导证书**：只 pin 服务端身份密钥的 SPKI-SHA256（`heagent tls fingerprint` 打印，
   重签叶证书不改 pin，`heagent tls rotate-key` 是唯一改 pin 的动作）。不配 TLS 时启动会打
   `event=plaintext_external` 告警（明文运行可见）。
4. **内网调试入口（明文 + 免 token，Epic 72）**：`WS_HOST=<本机私有 IPv4>` + **`WS_LAN_NO_AUTH=true`**——
   同一局域网内直接 `ws://<私有 IPv4>:9201/...`，客户端不必带 token、也不必导证书。这是**显式放宽**：
   只接受私有地址字面量（`0.0.0.0` / 公网地址 / 主机名一律拒绝启动），且同网段任何设备都能驱使代理。
   该形态与第二步（`wss://` + token）**互斥**：`WS_LAN_NO_AUTH=true` 与 `WS_TLS_*` 同开会直接拒绝启动，
   需要认证就回到姿态 2/3。

```dotenv
# 姿态 4 示例：内网调试入口（明文、无 token）；宿主回环不再监听 9201
WS_HOST=192.168.2.226
WS_PORT=9201
WS_LAN_NO_AUTH=true
WS_MAX_CONNECTIONS=16
```

**配置约束**（不满足即拒绝启动，fail-loud）：

- **CLI 旁路 `/api/cli/ws` 只挂在回环（`local`）listener 上**：`lan` / `external` 绑定不注册该路由（终端事件
  可能含文件内容）。若 `WS_HOST` 非回环且打开了 `WS_CLI_BYPASS_ENABLED`，旁路会被**跳过**并打
  `ws event=cli_bypass_skipped reason=non_loopback_listener` 告警。
- **cron 结果通知流 `/api/notifications/ws` 随 listener 注册**（Epic 58 D2）：`local` / `lan` / `external`
  都有。该端点只在 `CRON_PUSH_ENABLED=true` 时存在（默认关 ⇒ 路由不注册，客户端拿裸 403）；在 `lan` 上
  它意味着宿主 cron 的 LLM 输出对同网段可见（启动 WARNING 已写明）。
- `WS_LAN_NO_AUTH=true` 的三条准入：绑**私有地址字面量**、不得与 `WS_LOCAL_AUTH_ENABLED` 同开、
  绑回环时无意义（拒绝启动并说明改法）；此外**不得与 `WS_TLS_*` 同开**（`wss` + 免 token 拒绝启动）。
- `WS_TLS_CERT_FILE` / `WS_TLS_KEY_FILE` **成对**给或都不给（只给一半拒绝启动）；两份材料读得出时还要求
  它们真的是同一对（`heagent tls verify` 可查），否则每次握手都失败。

```dotenv
# 姿态 2/3 示例：单个对外 listener（不带 TLS 时明文，启动告警）
WS_HOST=0.0.0.0
WS_PORT=9201
WS_MAX_CONNECTIONS=16
WS_TLS_CERT_FILE=/etc/heagent/tls/fullchain.pem
WS_TLS_KEY_FILE=/etc/heagent/tls/privkey.pem
```

```yaml
# ~/.heagent/setting.md（用户级，优先级低于项目 .env；但 WS token 只从这里读）
---
WS_AUTH_TOKEN: <随机长串，建议 openssl rand -hex 32 生成>
---
```

**为什么 token 只认用户级文件**：项目 `.env` 常常被仓库 / CI / 其他人写，若它也能供给 token，
仓库作者就能预置一个「攻击者已知」的凭证让对外监听器照单全收。写在项目 `.env` 里**不生效**，
启动时会有显式告警，配置面板也会把它列为未知键。

### 安全前置（必读）

- HTTP 入口（9101）**无认证、无 TLS**，回环绑定不等于可信——**不要**把它绑到非回环地址后直接暴露公网，
  也不要在它前面套反向代理（`forwarded-*` 头会被直接拒绝，反向代理部署不在支持范围）。
- WS 对外模式的 token 认证**不是绝对边界**：token 会泄露、明文可被中间人观察；限速只挡同一来源的
  暴力尝试。需要更强的隔离就在前面加 TLS，并把整个进程放进容器 / VM。内网免认证档（姿态 4）更弱一层：
  没有 token 这一道门，同网段任何设备都能驱使代理（仍是单用户语义：能提交 run 就能让 Agent 执行
  `shell`），只能靠网络侧兜底（不映射公网、不在不可信网络长期监听）。
- 经 HTTP 或 WS 提交的 run 会真的执行 Agent（含 `shell` 工具）⇒ **容器沙箱档（`--sandbox docker`）
  强烈建议**（`.env` 里 `SANDBOX_BACKEND=docker`）；它仍不是绝对边界，见 `docs/guides/sandbox.md`。
- 浏览器 WebSocket API 无法自定义请求头 ⇒ 对外模式面向 IDE 插件 / 桌面客户端；浏览器侧仍用 HTTP 控制台。

## 生产前检查项

- **API Key**：通过 `.env.production` 或环境变量注入，勿硬编码。
- **数据目录**：会话、账本和快照等写入 `~/.heagent/projects/<slug>/`（`HEAGENT_HOME` 可重定向家目录）。运行记录、记忆、定时任务和声明文件写入项目 `.heagent/`。Compose 挂载见上方双卷说明。
- **OS 级沙箱**：`shell` / MCP 工具执行不可信代码，须容器或 firejail 等 OS 级隔离（`SafetyGuard` 非真正安全边界）。
- **网络权限**：限制出站到必需的 LLM API 端点即可。
- **备份**：定期备份用户级 HeAgent 家目录（含 TLS 材料）和项目 `.heagent/`，恢复时核对两处权限。
- **日志**：生产环境建议 `LOG_LEVEL=WARNING`。

## 版本发布

```bash
# 打与 pyproject.toml 一致的版本 tag 触发 CI release（PyPI + GHCR + Docker Hub）
git tag v<X.Y.Z>
git push origin v<X.Y.Z>
```

`v<X.Y.Z>` 必须与 `pyproject.toml` 和 `src/heagent/__init__.py` 的版本一致；发布 = 两处真源同步 bump + CHANGELOG 的 `Unreleased` 内容落成版本节（`tests/test_release_workflow_contract.py` 钉死）。当前状态：对外版本号于 2026-11-24 **重编为 `0.2.0`**（`0.3.0`–`0.11.0` 各节保留为已发布记录，编号重排不回退），`Unreleased` 当前为空。Docker Hub 推送还依赖 CI secrets `DOCKERHUB_USERNAME` 与 `DOCKERHUB_TOKEN`，未配置时该步骤不可用。

CI release job 自动：
1. `twine check` → PyPI（Trusted Publisher OIDC）
2. `docker buildx` → GHCR + Docker Hub（multi-arch: amd64 + arm64）
