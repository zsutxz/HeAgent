# WebSocket 入口

> 状态：当前实现参考，4.16.1 节由 [framework.md](../framework.md) 经 [network.md](network.md) 迁出分册（编号不变）。
> HTTP 入口（4.16）与网页控制台（4.17）仍在 [network.md](network.md)。

## 4.16.1 WebSocket 入口

**独立 listener**：`WsServer` 自建 ASGI app，**零 HTTP 路由**（控制台页 / 静态资源 /
REST / 健康检查一律 404），默认 `127.0.0.1:9201`，配置面为 `WS_HOST` / `WS_PORT` /
`WS_MAX_CONNECTIONS` / `WS_SHUTDOWN_TIMEOUT` / `WS_CLI_BYPASS_ENABLED` / `WS_TLS_CERT_FILE` /
`WS_TLS_KEY_FILE` / `WS_LAN_NO_AUTH`（HTTP 侧不再有 `HTTP_WS_*` 旋钮）。**第二 listener（`WS_EXTERNAL_*` 一族）已退役**：非回环入口只剩这一条 listener，按
`WS_LAN_NO_AUTH` 分 `lan`（内网免认证）/ `external`（强制 Bearer）两档，见下方「监听模式（三档）」行。
**端口默认值 8766 → 9001 → 9901 → 9201**：三条既有端点路径不变，客户端只需改端口（第四条端点：通知流）。
四条端点共用 listener；**非回环（`lan` / `external`）listener 上除 CLI 旁路外都在**：

| 端点 | 作用 | `local`（回环） | `lan` / `external`（非回环） |
| --- | --- | --- | --- |
| `WS /api/runs/ws` | **集合级**：经 WS 提交 run（见下表「提交 run」行） | ✅ | ✅（`external` 在 token 后） |
| `WS /api/runs/{run_id}/ws` | 单 run 订阅 + `{cancel, cancel_run, ping}` | ✅ | ✅（`external` 在 token 后） |
| `WS /api/cli/ws` | CLI 旁路只读事件流（默认关；见「CLI 旁路订阅」） | ✅（开关开时） | ❌ **不注册** |
| `WS /api/notifications/ws` | 只读通知流：cron 执行结果（默认关；见「只读通知流」） | ✅（中枢注入时） | ✅（中枢注入时；`external` 在 token 后） |

| 关注点 | 实现事实 |
| --- | --- |
| 生命周期与就绪 | `WsServer.start()` / `serve_forever()` / `close()` 三件套口径对齐 `HttpServer`：绑定失败与就绪探测失败都转 `WsStartupError`（命令层给一行可读错误，**绝不**打印「已监听」）。**就绪判据是真实 TCP 连通**——本 server 没有健康端点可打。`close()` 幂等、全程有界，只做 WS 侧收尾（关订阅连接 + 停 listener），**绝不**取消运行；在途运行的排空归 HTTP `close()`，编排顺序由入口层保证。 |
| 帧契约 | `network/ws_protocol.py` 定义封闭的 `hello` / `event` / `ack` / `error` / `notification` / `projects` / `runs` 帧；**`hello` 是连接首帧**：四端点 `accept()` 后、任何配额/游标/关停判定前立即下发 `{"type":"hello","version":…}`——版本由入口层注入（`heagent.__version__`，经 `WsServer → build_ws_app → builders` 参数链），传输层不读包元数据；认证/Origin 拒绝发生在 accept 前，被拒连接不经 hello；hello 不属任何一条流（无 `run_id`/`seq`、不进环形缓冲，续传/游标语义逐字不变），客户端按「可忽略类型」处理（不认识就跳过）；空版本（测试装配形态）端点侧 debug 跳过（不静默）；事件负载嵌套复用 `RunEventPayload`（通知流用 `NotificationPayload`），错误复用 `error_envelope()` 与 `HttpErrorCode`。命令集封闭为 `{run, cancel, cancel_run, ping, projects, runs}` 六值，其中 **`run`（提交）、`projects`（项目列表）与 `runs`（run 列表）只在集合级端点 `/api/runs/ws` 有效**（单 run 端点、CLI 旁路与通知流收到任一即回 `invalid_request` 且不断连）；`cancel_run` 与 `cancel` 的差别只在目标来源（连接绑定的 run vs 帧内 `run_id`），两者复用同一个 `service.cancel_run()` 端口。**断连口径的唯一例外**：单 run 端点上的 `cancel` / `cancel_run` 命中**已消失的 run** 时回 `unknown_run` 并关闭连接（`WS_CLOSE_POLICY`）——那条连接唯一的目标都不在了，续留没有意义；集合级端点、只读 listener 与只读流上的 `invalid_request` 一律**不断连**。 |
| 事件与续传 | WS 复用 `_RunRecord` 的 ring buffer、单调 `seq`、背压踢除和终态哨兵；`?last_event_id=N` 只补 `seq > N`，越过窗口返回 `resync_required` 错误帧。重放/水位去重与 SSE 同一实现（`http_protocol.replay_then_follow`，A54④）；`resync_required` 判据算术单源 `http_protocol.cursor_out_of_window`（三条流 + WS 共用，A54⑤）；连接登记与有界关停委托 `event_stream_hub.WsRegistry`（与只读流同一实现，A54⑤）。 |
| 命令 | `cancel` 与 `DELETE /api/runs/{run_id}` 使用同一协作式取消语义并保持幂等；`ping` 返回 `ack`。断线只注销 WS 连接，不取消 run。 |
| 断线留痕与客户端四态 | 四条 listener 的 **close 行**（`ws event=submit_close` / `http event=ws_close` / `cli_ws_close` / `notification_ws_close`）带 `close_reason=<disconnect\|cancelled\|server_error\|shutdown\|rate_limited\|unknown_run\|invalid_cursor\|resync_required\|frame_rejected>` 与 `peer=<来源地址>`（`ws_auth.client_source`，无 client 信息时 `unknown`）——「连接为什么没了」自此可查（T-20261130-6 方案 C）；accept **之前**被拒（认证 / Origin）不发 close 行（连接从未 open）。会话体显式早退（席位满 / 订阅被拒 / 服务关停）在回帧前改写 reason，不误记为 `disconnect`；`uvicorn` 侧仍不打 `connection closed`（协议层缺口，不在本仓）。**客户端四态映射契约**（App 半场，`aihome-client` 仓实现）：客户端不读服务端日志，四态由本地可见信号判定——**连接中**（发出升级请求、尚未收到 `hello`）；**已连接**（收到 `hello` 首帧）；**已断开**（send 失败 / 收到 close 帧 / 异常）；**排队被拒**（收到 `WsErrorFrame` 且码属名额类：`run_conflict` / `rate_limited` / `total_inflight_limit` / `shutting_down`）。`hello` 首帧、`WsErrorFrame` 的**取码路径 `error.error.code`**（线形是双层信封 `{"type":"error","error":{"error":{"code","message"}}}`——`WsErrorFrame.error` 装的是 `HttpErrorEnvelope`，按 `error.code` 取会拿到空值）与 close 帧是三条既有协议事实，本行不改协议帧，App 侧零服务端改动即可落四态。 |
| 提交 run（`WS /api/runs/ws`） | **集合级**端点（路径无 `run_id`；与 `/api/runs/{run_id}/ws` 段数不同，不互相遮蔽）：收 `{"command":"run","prompt":…}` 后**复用** `RunRequest` 校验与 `HttpRunService.start_run` 创建（名额 / 记录 / 任务生成只有一处实现），回 `ack{command:run, run_id, status}`。错误走错误帧且**不断连**：空白 prompt `empty_prompt`、空串/超长 prompt `invalid_request`、名额满 `run_conflict` / 服务级总额 `total_inflight_limit`、关停 `shutting_down`——与 `POST /api/runs` 的状态码语义一一对应。**交互形状**：提交连接**不转事件流**，客户端拿 `run_id` 后经既有单 run 端点订阅；该连接上的 `cancel` 回 `invalid_request`（没有绑定对象）、`ping` 回连接级 ack（`run_id` 空串）。**项目扩展**：帧上加可选 `project_id`（缺省 = 启动工作区，与该字段出现之前的旧路径逐字等价）⇒ 提交到该项目；**幂等扩展**：再加可选 `request_id`（1–64、不 strip）⇒ 入口层适配器在 60s / 256 条内存窗口内对同一 `(project_id, request_id)` 只真正提交一次（在途合流、成功重放、失败不缓存），相同键的两次提交拿到**同一个** `run_id`（TTL 从提交开始计时、在途项不因过期被踢；键**不含 prompt**，同键不同 prompt 重放第一次结果——键是客户端的不透明承诺，服务端不比对载荷）；ack 仍是四格（不回声 `request_id`），窗口随进程重启失效；该键在**两条提交路径各自生效**（窗口住各自实现方、键域互不重叠：项目径 `(project_id, request_id)`、启动工作区径 `("", request_id)`——同键同路径拿到同一个 `run_id`，跨路径同键是两次独立提交），且与 HTTP 可观测性里的 `request_id`（`x-request-id` 追踪 id）**同名不同义**、互不填充；另收 `{"command":"projects"}` 回 `WsProjectsFrame`（每条三字段 + 两值 `registry_state`），见下表「项目通道」行；**断线恢复扩展**：再收 `{"command":"runs"}` 回 `WsRunsFrame`——保留窗内全部 run（在途 + 已终结）按**新→旧**排序，每条恰 `run_id` + 当时状态两键；条数上界 `WS_RUNS_FRAME_MAX_ENTRIES`（64，**线上**硬上界、**不跟随** `HTTP_RUN_HISTORY_SIZE`：保留窗调大时只回最新 64 条、截断最旧——不截断则合法配置会让帧校验失败）。客户端断线丢失 `run_id` 时凭它找回再订阅（无游标订阅即从头重放）；帧内**无项目归属字段**，多客户端同 token 时「认领哪条」由客户端按 新→旧 + 状态 自行判定；`request_id` 幂等窗口（键域 `("", request_id)`）住 `HttpRunService.start_run`，在途合流 / 成功重放 / 失败不缓存，语义单源 `network/ws_submission_cache.py`。 |
| 缺省径会话语义 | 不带 `project_id` 的 `run` 帧沿用同一条会话：入口层 `HttpAgentHandler.__call__` 在 `session_id is None` 时经 `cli.http_console.resolve_session` 解成**启动工作区最近会话**（跳过损坏文件、无则新建），与项目径同一实现 ⇒ 客户端**零改动**即可多轮续聊（T-20261208-1 A1）。帧白名单仍**不含** `session_id`（协议面零变更，多余键回 `invalid_request` 且不断连）；连续性只靠**会话落盘**，与提交连接是否存活无关（提交完即断也成立）。名额默认 1 ⇒ 客户端须**串行发送**（并发第二条得 `run_conflict`）。`run_started.details.session_id` 记录本次落点、可对账。判据 `tests/test_http_session_continuity.py` |
| 项目通道 | **注入链路**：`build_ws_servers(project_service=…)` → `WsServer.project_service` → `ws_host.build_ws_app` → 两个端点构造器（集合级端点拿实例；单 run 端点收到非 `None` 只记 `ws event=project_service_ignored` debug——它没有项目面）。**适配器只翻译**（`cli/ws_project_adapter.ProjectChannelAdapter`，`ProjectChannelService` 的唯一入口层实现）：列表投影成 `WsProjectsFrame`（每条只留 `id` / `name` / `available`，`path` / `last_opened_at` / `is_default` 不出入口层——它们会把宿主目录结构交给持 token 的对端）+ 两值 `registry_state`；提交收窄成 `SubmittedRun`（`session_id` 不出入口层）；`ConsoleOperationError` / `ProjectRegistryError` 的 `code` **逐字**搬进 `HttpRunConflictError`，不改写、不折叠（漏译让 `ValueError` 直冒，连接骨架收敛成 `server_error`）。适配器**不解析项目目录、不探测目录是否在盘、不读注册表文件**——「传输层与适配器都不认识项目目录」是结构保证，不是纪律要求。**六项落点由编排层保证**（`cli/http_console.HttpProjectConsole.start_project_run` 经 `for_workspace` 派生 per-project 运行时）：`context.workspace_root`（围栏基址）/ 会话文件（`paths.sessions`）/ 产物目录（rollout sink 与围栏同按项目根）/ `engine` 的 run 记录与 ledger / `RunContext.state_root`（默认钉容器根，与前者同源）/ memory 根（`paths.memory_file` 与 profile）。**未注入时**（`project_service=None`）`projects` 与带 `project_id` 的 `run` 回 `project_channel_unavailable`（与「帧字段拼错」的 `invalid_request` 分流——前者重试无用、要换 listener/环境，后者改代码）且不断连，**绝不静默按启动工作区执行**——「装配漏了」不能变成「跑错项目」。错误码：项目侧既有码（`unknown_project` / `invalid_project_path` / `project_unavailable` / `project_busy` / `project_limit_reached`）全部复用，新增 `project_registry_unreadable`（HTTP 500，**仅提交径**产生：适配器提交前先跑一次 `ProjectRegistry.health()` 健康探针（线程池执行，不占事件循环；`project_id="default"` 豁免——它由句柄的启动工作区直接合成、不读注册表，登记表坏了也不该让服务整体不可用），不可读即回该码——注册表读路径是 fail-soft（不可读 ⇒ 空表），不先判就会在下游被译成 `unknown_project`；列表径 fail-soft 走 `registry_state="unreadable"` + 一条 WARNING）；`project_channel_unavailable`（WS 专用、无固定 HTTP 状态）与上述新增码同计入 `HttpErrorCode` 总数 **37**。**提交上界**：端口签名不带 `timeout`（契约钉死），上界住实现方构造期 `submit_timeout`（默认 **30s**，`DEFAULT_SUBMIT_TIMEOUT_SECONDS`），`_submit` 与 `ensure_available` 的控制台调用都经 `ProjectChannelAdapter._bounded` 仲裁：它用 `asyncio.wait` 只回答「任务在期限内结束了吗」——**pending 才是本方法的时间到**（抛 `HttpRunConflictError(code=timeout)`，**复用既有码、不扩张客户端码集**，提交径文案明写 `outcome unknown`：run 可能已建起来、取消协程没有回滚语义），**done 则用 `task.result()` 把内层异常原样抛出**（含控制台自抛的 `TimeoutError`，由连接骨架收敛成 `server_error`）——`wait_for` 分不清这两个 `TimeoutError`（同一个内置类），会把别人的超时改写成这里的 30s 文案（A77）。客户端重试时若同项目已被占用会先撞 `run_conflict`。**客户端对接口径**：`project_id` 随路径派生（`p` + 路径 sha256 前 8 位）⇒ **目录移动 / 改名即换 id**，旧 id 立刻变 `unknown_project`；客户端把它当临时标识，收到 `unknown_project` 就重拉列表让用户重选（已安装的 Android 客户端改目录后需重新选择项目），不要用同一 id 重试。 |
| 同源防线 | WS 升级在 `accept()` 前复用 `_request_origin_violation` 校验 Host/Origin（**仅本地模式**；对外模式的 Host/Origin 不适用，见监听模式/认证两行）。Origin 违规时客户端看到 HTTP 403、无错误 body；缺少 Origin 的非浏览器客户端按既有 HTTP 口径放行。既有 ASGI 中间件对 `scope["type"] != "http"` 直接放行，因此 CSWSH 防线由 WS 层单独执行。 |
| 限额与心跳 | `WS_MAX_CONNECTIONS` 默认 `16`，按 run 独立于 SSE 订阅池；检查与登记在同一同步方法完成。心跳使用协议级 ping，`ws_ping_interval=15s`、`ws_ping_timeout=20s`，不发送应用层心跳帧。提交端点**不占**订阅名额（它不订阅事件、不建 run 记录）。 |
| 入站上界 | 三条上限：`WS_MAX_COMMAND_CHARS=4096`（**非 run** 帧的字符上限）、`WS_MAX_INBOUND_CHARS=6×MAX_PROMPT_CHARS+信封余量`（入站文本的廉价预检——按 `ensure_ascii` 最坏转义推算，否则合法的最大 prompt 会被挡在协议层外）、`WS_MAX_FRAME_BYTES=MAX_REQUEST_BYTES_FOR_MAX_PROMPT`（Uvicorn `ws_max_size`，与 HTTP 请求体上限同源）。应用层超限关闭码 `1009`。关闭码 `1000` 正常结束、`1001` 服务关停、`1008` 策略/协议违规、`1011` 内部错误。 |
| 可选依赖 | `websockets>=13.0,<18` 直接声明在 `http` extra；服务端不直接导入 `websockets`，由 Uvicorn 选择协议实现。缺少实现时 HTTP 仍可启动、记录一次 `ws_unavailable` 安装诊断，且 WS 升级回 **404**（可执行判据：`tests/network/test_ws_missing_dependency.py`，子进程阻断 import + 裸 socket 探测）。 |
| 监听模式（三档） | 唯一 listener 按**绑定地址 + `WS_LAN_NO_AUTH`** 切档：① 回环 = `local`（Origin/Host 防线、无认证）；② 非回环 + `WS_LAN_NO_AUTH=true` = `lan`（**内网调试入口**：无认证、无 TLS，Origin/Host 防线**保留**——无 `Origin` 的非浏览器客户端照放行、`Host` 必须等于绑定地址；三条准入 fail-loud：只接受私有地址字面量（通配 / 公网 / 主机名拒绝）、不得与 `WS_LOCAL_AUTH_ENABLED` 同开、回环绑定上开了无意义；每次启动一条 `ws event=exposed listener=lan auth=none` WARNING）；③ 其余非回环 = `external`（Host/Origin **不适用**——客户端用任意主机名连本 listener，`Host` 白名单会把它全拒掉；该 listener 的前门是 token 认证）。回环 listener 亦可经 `WS_LOCAL_AUTH_ENABLED=true` **强制 token**——开关打开时该 listener 的前门从 Origin/Host 换成 token（与对外档同一防线替换逻辑：浏览器 WS API 无法自定义请求头，token 门天然挡浏览器直连），端点集不变（旁路照挂、一并强制 token）。三档的边界地位见 §4.18。 |
| 只读旁观（`WsServerConfig.readonly`，默认关；无入口层配置键） | `WsServerConfig.readonly` 为真时该 listener **不注册**提交端点 `/api/runs/ws`（提交能力不给，连「试一下拿 `run_conflict`」的机会都没有），`projects` 命令**同样不可达**（它只在同一条集合级端点上，端到端仍零能力面），已订阅连接上的 `cancel` 回 `invalid_request` 且**不断连**（事件流照常、运行不受影响），`ping` 正常。用「不支持」而不是「静默忽略」——客户端必须知道它连的是观众席。旧旋钮 `WS_EXTERNAL_READONLY` / `--ws-external-readonly` 已退役，该字段只供程序化装配与测试；判据 `tests/network/test_ws_e2e.py` 的只读 listener 用例 + 架构契约的路由集断言。 |
| 单 listener 装配 | `cli/http_config.py::build_ws_servers()` 恒返回 **1 条** listener：`WS_HOST` 绑回环 ⇒ `local`；绑私有 IPv4 + `WS_LAN_NO_AUTH=true` ⇒ `lan`；其余非回环 ⇒ `external`（缺 token 拒绝构造）。**端点可见性由 listener 身份决定**：`/api/cli/ws` 只在 `local` 注册（终端事件可能含文件内容——口径见 §4.18 要素 5），`build_ws_app` 自身再判一次 `mode` 作为纵深（即使调用方误传 `cli_hub` 也不注册）；`lan` / `external` 上旁路跳过并打 `ws event=cli_bypass_skipped reason=non_loopback_listener` WARNING。**启动告警族**（都只喊不停）：`ws event=tls_identity`（到期余量 / SAN 不含绑定地址，各一条）、`ws event=external_without_sandbox listener=external sandbox=<backend>` 与 `ws event=lan_without_sandbox listener=lan sandbox=<backend>`（接受远程提交的档位且**启动期实际生效**的沙箱后端不是 `docker` ⇒ 各恰一条、锚点分开，判据取引擎构造期定下的 `effective_backend` 而非请求值；`lan` 单独一条是因为它没有 token 这层，同网段任何设备都能驱使代理）、`ws event=cli_bypass_skipped`（旁路因 listener 身份被跳过）。启动顺序 HTTP → WS（失败回滚已启动的全部），关停 HTTP 先、WS 后；日志与公告以 `listener=local|lan|external` 区分。**退役**：`WS_EXTERNAL_*` 五键、`--ws-external-*` 三选项与 `scripts/setup_ws_external.py` 全部删除（残留键由 `heagent doctor` 的 `doctor.retired_key` 提示）。 |
| 认证（对外模式） | 静态 token 的 `Authorization: Bearer <token>` 在 **`accept()` 之前**校验（`network/ws_auth.py` 是纯逻辑面：严格单头 `Bearer` 解析 + `hmac.compare_digest` 常量时间比较 + 按来源地址的失败滑窗)。失败 `close(1008)`、**不发错误信封**（与 Origin 拒绝同形：真实 Uvicorn 下客户端拿 HTTP 403，无 body）；"缺 token / token 错 / 被限速" 对外不可区分。token 真源是**用户级 `~/.heagent/setting.md` 的 `WS_AUTH_TOKEN`**（`Settings.user_ws_auth_token` 直读该文件）——它**不是** `Settings` 字段，项目 `.env` / 系统环境变量一律不参与（否则仓库作者可预置一个已知 token；写在项目 `.env` 里时命令层启动告警，且配置面板照常把它报成未知键）。非回环绑定缺 token ⇒ 配置构造期 `WsConfigError`（fail-closed，**绝不**降级成「无认证对外」）。凭证只走**握手头**——浏览器 WebSocket API 无法自定义请求头，故对外模式不支持浏览器直连（本机控制台走 HTTP，不受影响）。`WS_LOCAL_AUTH_ENABLED=true` 时回环主 listener 强制同一 token 门（accept 前校验、`close(1008)`、缺 token 构造期拒绝，口径逐字同对外模式），旁路端点**不再免认证**（token 真源与 fail-closed 同上）。 |
| TLS | `WS_TLS_CERT_FILE` + `WS_TLS_KEY_FILE`（PEM）**要么都给要么都不给**（半配即 `WsConfigError`），配齐则 listener 走 `wss`（uvicorn `ssl_certfile` / `ssl_keyfile`）。对外模式不配 TLS 时启动打 `ws event=plaintext_external` 告警（明文运行必须可见），本地模式配了 TLS 也照常生效。回环 + 强制认证 + 明文 ⇒ 打 `ws event=plaintext_local_auth`（token 在回环明文上传输，本机窃听可读，同样必须可见）。 |
| 安全立场 | 与 4.16 / 4.16.1 同一口径，边界地位见 §4.18（本节只列机制事实）。 |

### 拒绝面留痕（2026-12-11）

**为什么有这一节**：命令帧被拒时，服务端过去只往线上发一条错误帧、**不写任何日志**，close 行的
`close_reason` 还一律是 `disconnect`。于是「客户端发了消息没反馈」在服务端完全不可判定——分不清
「客户端连上就断 / 帧没通过白名单 / 名额被拒 / 项目 id 失效」。44 次提交连接里 34 次没起 run、日志
零线索（2026-12-11 事故）就是这条路。

两类事件（都在 `network/ws_commands.py`，各一行、单处产生）：

| 事件 | 何时 | 字段 |
| --- | --- | --- |
| `ws event=command_rejected` | 每次发错误帧（`_send_error_frame`，所有拒绝路径的唯一出口） | `code=<HttpErrorCode 稳定值>` + `path=<端点>` + `peer=<来源地址>` |
| `ws event=frame_rejected` | 帧没通过协议白名单（`_next_command`） | `reason=<malformed \| unknown_command \| too_large \| binary_frame>` + `path` + `peer` |

- **`code` 与线上帧同源**：日志与 `WsErrorFrame` 在同一函数里构造，码不会漂移；日志级别 WARNING
  （与 `auth_rejected` 同档）。
- **close 行新增一档 `frame_rejected`**：帧违例时骨架把结束原因从 `disconnect` 改写过来（细分原因
  只在 `frame_rejected` 那行，不进封闭值集）。命令级拒绝**不断连**，因此其 close 原因仍是
  `disconnect`——要看「被拒」请看 `command_rejected` 行。
- **两条已修掉的静默路径**：超长帧过去只 `close(1009)`、不回帧（客户端与服务端同时静默），现在先
  回 `request_too_large` 再关；二进制帧过去冒成 `server_error` + 1011 + traceback，现在按 `invalid_request`
  + 1008 处置并记 `reason=binary_frame`。
- **正常路径不记**：`ping` 的 ack、`hello` 首帧、事件推送都不打日志（拒绝才记，噪声只有每帧一条）。

排查一行命令（宿主侧，仓库根）：

```bash
grep -aE 'ws event=(command_rejected|frame_rejected)' logs/heagent-*.log | tail -20
```

### TLS 与 pin（信任锚分层；ADR-004）

客户端不导入整张证书，信任锚是**不随叶证书重签变化的东西**：默认形态为本地 CA（`ca.pem`，ADR-004 形态 B），备选形态为**服务端身份公钥的 SPKI-SHA256**。由此得出一条反直觉但刻意的结论：
**改 SAN、改有效期、重新签发 ⇒ pin 不变**；只有轮换身份密钥才会改 pin。

| 层次 | 具体字段 | 重签叶证书会变吗 | 由谁决定 |
| --- | --- | --- | --- |
| 证书外壳 | `serialNumber` / `validity`（notBefore、notAfter）/ `signatureValue` | **会变**（新 serial、新签名） | `openssl x509 -req -days N` |
| 证书扩展 | `extensions.subjectAltName`（SAN：IP / DNS 名单） | **会变**（`issue --san` 增删项） | `_render_leaf_config()`，`cli/tls_cmd.py:280` |
| **公钥** | `tbsCertificate.subjectPublicKeyInfo` | **不会变**（密钥不动则恒定） | `identity.key`（长期身份密钥） |
| pin 判定值 | `SHA-256(SPKI DER)` | **不会变** | `spki_sha256_of_der()`，`network/tls_identity.py:233` |

**服务端如何保证「密钥不动」**

- `heagent tls issue`：`openssl req -new -key identity.key` 只产 CSR，再用 CA 签出新的 `cert.pem`
  （`_issue_leaf()`，`cli/tls_cmd.py:364`）——**从不执行 `genrsa`**。
- listener 加载的 `key.pem` 是 `identity.key` 的字节副本（`_ensure_identity()`，
  `cli/tls_cmd.py:360` 的 `shutil.copyfile`）⇒ `WS_TLS_KEY_FILE` 指向的内容恒等于身份密钥。
- 机器守卫：`issue_leaf_cmd()`（`cli/tls_cmd.py:540`）重签前记 `pin_before`，重签后
  `info.spki_sha256 != pin_before` 直接抛 `TlsCommandError`（「身份密钥未被复用」）⇒ 有人把 `issue`
  改成顺手换密钥时，失败形态是命令非零退出，而不是静默让所有客户端 `pin_mismatch`。
- `heagent tls rotate-key --yes` 是**唯一**改 pin 的动作（重新 `genrsa`，CA 不动），输出新旧两枚 pin，
  并说明影响面：内置 CA 的客户端无需动作，认 pin 的客户端走双 pin 过渡；未带 `--yes` 且非 TTY 时拒绝执行。

**实测对照**（同一把 `identity.key`、同一 CA，只差天数与 SAN；材料在运行态 `<data_root>/tmp/pinlab2/` 可复现）

| 判据 | cert-A（1 天 / 2 项 SAN） | cert-B（30 天 / 4 项 SAN） |
| --- | --- | --- |
| serial | `2B1F…2CEB` | `2B1F…2CEC` |
| notAfter | `Nov 27 01:15:23 2026 GMT` | `Dec 26 01:15:23 2026 GMT` |
| SAN | `192.168.2.226`、`localhost` | 上述两项 + `5.tcp.cpolar.cn` + `99.tcp.vip.cpolar.cn` |
| 整证书 DER SHA-256 | `bb35d3f4…8c44`（变） | `9c888878…4413`（变） |
| **SPKI SHA-256（pin）** | `247a8b26…fd301` | `247a8b26…fd301`（**不变**） |

同一把密钥的三处对照：`identity.key` 的 SPKI、两张证书里的 SPKI、生产 `cert.pem` 的 SPKI 逐字节相等
（`spki_sha256 = 247a8b26…fd301`、`pin = sha256/JHqLJ…UP0wE=`、短指纹 `ER5I-WJUT-A7JP`）。

**客户端口径（与 SAN 的关系）**

- 客户端校验三条：身份命中（默认形态为叶证书验到内置 CA；pin 形态为 SPKI 命中 pin，最多 old + new 两个）、
  证书未过期、**主机名不豁免**（沿用客户端平台默认校验）⇒ 拨号地址必须在 SAN 内。
- 因此内网地址漂移、cpolar 域名变更后要 `heagent tls issue --san <新地址>` 重签，但**不需要重发安装包**
  （信任锚不随重签变化）。启动期的 `ws event=tls_identity`（SAN 不含绑定地址，`cli/http_config.py:218`）
  对会校主机名的客户端就是失联前兆；`curl`、`openssl s_client -verify_hostname` 等标准校验路径同理。
  该告警只喊不停。
- 三个客户端本地错误码（`pin_mismatch` / `cert_expired` / `cert_unreadable`）服务端**不产生**，
  定义与 UI 要点见 `docs/guides/errors.md` 第四节。

**三个常见误区**

- 用**整张证书**的哈希当 pin ⇒ 30 天到期就得换 pin、每台设备重装一次（ADR-004 要消灭的正是这个）。
- 以为「改了 SAN 要重发安装包」⇒ 不需要；默认形态（内置 CA）下 `rotate-key` 也不需要，需要重发安装包的只有重建 CA（`heagent tls init --force`）；pin 形态下 `rotate-key` 仍要双 pin 过渡。
- 把**整证书 DER** 传给 `spki_sha256_of_der()` / `short_fingerprint_of_der()` ⇒ **不报错，但算的是另一个
  哈希**（会误判「服务端换了身份密钥」）。手里只有证书时用 `spki_sha256()` / `spki_sha256_base64()`；
  手里只有私钥时用 `key_spki_der()` 再喂 `*_of_der()`。

### CLI 旁路订阅

`/api/runs/{run_id}/ws` 订阅的是**网页创建的 run**；终端里那一轮 run 由 CLI 自己持有，既没有
`_RunRecord`，也不占 `HTTP_MAX_INFLIGHT_RUNS` 名额。`WS /api/cli/ws` 因此是**另一条流**：只读、
跨轮次、旁路（观众席）而非控制台。

| 关注点 | 实现事实 |
| --- | --- |
| 状态源 | `network/cli_event_hub.py::CliEventHub`：seq 跨轮次单调、环形缓冲 `CLI_EVENT_BUFFER_SIZE`(256)、订阅席位上限（取 `WS_MAX_CONNECTIONS`，按**整条流**计）、`close()` / `reopen()` 与 `HttpRunService` 同形态。**不建 run 记录**，因此不存在"淘汰 / 会话投影 / 取消"这些 HTTP 侧的语义。 |
| 帧契约 | `WsCliEventFrame`（`type` + **`run_id`** + `event`）与 `WsCliAckFrame`（`command` + `run_id`，**不带** `RunStatus`）。与 `WsEventFrame` / `WsAckFrame` 分开定义 ⇒ `/api/runs/{id}/ws` 的既有契约逐字不变。 |
| 命令面 | 仅 `ping`（回 ack，`run_id` 为空串表示此刻没有在跑的轮次）。`cancel` 回 `invalid_request` 错误帧但**不关闭连接**——旁路不拥有运行，「不支持」必须显式告知，不能静默忽略。`run`（提交）与 `projects`（项目列表）同理拒绝：两者都只在集合级端点 `/api/runs/ws` 有效（旁路是观众席，不是生产通道）。 |
| 续传与背压 | `?last_event_id=N` 只补 `seq > N`；窗口已淘汰开头（含「无游标但 `oldest_seq > 1`」）回 `resync_required` 错误帧。订阅队列与缓冲同界，落后一整窗口即结束该流（客户端带游标重连）——与 SSE / run-WS 同一口径。 |
| 发布点 | 入口层 `cli/interactive.py`：`_consume_stream` 逐条镜像 `StreamEvent`（text / tool_call / tool_result / done），进入即 `begin_run`、退出（含取消与异常）即 `end_run`；单次模式走非流式 `loop.run`，只发一条终态 `done`，**不假装有增量**。中枢经 `ContextVar` 传递（`_run_prompt` 的签名是 3 处测试 patch 的契约，不能加参数）。 |
| 故障隔离 | 中枢 `publish_*` 自身不抛；入口层 `_hub_call` 是第二道垫片——旁路坏了最坏只是「外部看不到」，终端输出 / 退出码 / 主循环状态逐字不变。 |
| 装配 | `cli/http_config.py::build_ws_servers` 在 `WS_CLI_BYPASS_ENABLED` 为真时建 hub 并注入**本地 listener**（宿主 = WS server，9201；对外 listener 恒不注入，且 `build_ws_app` 再判一次 `mode`）；未注入 ⇒ 路由不注册（Uvicorn 在「应用未 accept」时给客户端裸 403，不是应用层 404）。主 listener 本身是对外模式 ⇒ 旁路被**跳过**并打 `ws event=cli_bypass_skipped reason=external_listener`。开启时 stderr 打一行 `[ws] CLI event stream (read-only): ws://…/api/cli/ws`，避免「开了但不知道在哪」。 |
| 同源防线 | 与 run-WS 共用 `_request_origin_violation`（accept 前校验，违规 close ⇒ 客户端拿 403）。既有 ASGI 中间件对非 `http` scope 放行，故 CSWSH 防线由 WS 层单独执行。 |
| 安全立场 | 与其它三条端点同一口径，边界地位见 §4.18；默认关，需要时显式开。 |

判据：`tests/network/test_cli_event_hub.py`（15 例：seq / 窗口 / 限额 / 背压 / 关停）、
`tests/network/test_cli_ws_e2e.py`（13 例：真实 TCP + 真 websockets 客户端）、
`tests/test_cli_ws_publish.py`（8 例：逐类镜像 / 取消与报错收尾 / 故障隔离）、
`tests/test_cli_ws_wiring.py`（5 例：装配与 ContextVar 接线）。seq / 缓冲 / 游标 / 背压 /
关停的**唯一实现**在 `network/event_stream_hub.py::EventStreamHub`，`CliEventHub` 是其薄适配。

### 只读通知流

cron 作业由后台调度器跑（`cron/scheduler.py`），一轮执行只有一个终局答案：它不是「一条 run」
（无 run 记录、无状态机、无取消），也不是「终端观众席」（旁路永不出网）。因此单开一条只读流
`WS /api/notifications/ws`：宿主 cron 的产物**主动推送**给已连接客户端。

| 关注点 | 实现事实 |
| --- | --- |
| 状态源 | `network/notification_hub.py::NotificationHub`（`EventStreamHub[NotificationPayload]` 薄适配）：seq **跨作业跨执行单调**、环形缓冲 256、订阅席位上限取 `WS_MAX_CONNECTIONS`（按整条流计）、`close()` / `reopen()` 与旁路同形态。 |
| 帧契约 | `WsNotificationFrame`（`type=notification` + `notification`）；载荷 `NotificationPayload`：`kind`（`cron_result`）/ `seq` / `job_id` / `cron`（表达式）/ `status`（`completed` / `failed`）/ `text`（终局答案或错误首行，入缓冲前 `clip_text`）。**不带** `run_id`、不带 `RunStatus`——客户端按 `job_id` + `seq` 定位，不产生「能订阅/控制一条运行」的错觉。 |
| 命令面 | 仅 `ping`（回 `WsCliAckFrame`，`run_id` 恒为空串）。`cancel` / `cancel_run` / `run` / `projects` 回 `invalid_request` 且**不断连**（只读流没有可取消、可提交或可列项目的对象）。 |
| 续传与背压 | `?last_event_id=N` 只补 `seq > N`；窗口越界（含无游标但 `oldest_seq > 1`）回 `resync_required`。订阅队列与缓冲同界，落后一整窗口即结束该流（同 SSE / run-WS / 旁路）。 |
| 可见性 | 与旁路**刻意不同**：中枢注入即注册，`local` / `lan` / `external` **都注册**——通知流送的是宿主自己排的 cron 产物，不暴露终端会话内容；`external` 上还有 token（fail-closed），`lan` 上无认证但代价（同网段可见）由启动 WARNING 写明。旁路旁观的「宿主的终端」才必须留在本地。 |
| 装配 | `cli/http_config.py::build_ws_servers` 在 `CRON_PUSH_ENABLED` 为真时建中枢并注入每一条 listener；未注入 ⇒ 路由不注册（Uvicorn 给客户端裸 403，不是应用层 404）。发布点由入口层把 `cron_notifier` 注入 `build_cron_job_runner`（一次执行一条；goal 自动推进分支不发）。 |
| 与终端回显的关系 | 两条路互不依赖：`CRON_PUSH_ENABLED` 管推送，`CRON_ECHO_TO_TERMINAL` 管终端 stderr 单行回显（`[cron <job_id>] …`），四种组合都合法。 |
| 安全立场 | 与其它三条端点同一口径，边界地位见 §4.18；对外 listener 上意味着宿主 LLM 输出会离开本机。 |

判据：`tests/network/test_event_stream_hub.py`（10 例：通用核 seq / 窗口 / 背压 / 关停）、
`tests/network/test_notification_hub.py`（7 例：载荷 / 跨作业单调 / 文本有界）、
`tests/network/test_notification_ws_e2e.py`（8 例：真实 TCP + 真 websockets 客户端）、
`tests/test_architecture_contracts.py`（端点集封闭契约：多一条端点必须走 story 评审）、
`tests/test_cron_notify.py`（6 例：发布点——最终答案 / 失败首行 + 异常上抛 / goal 分支零通知 / 通知器故障隔离）、
`tests/test_cli_cron_echo.py`（14 例：两开关四组合 + 回显形态 + 装配判据「中枢挂每个 listener、路由随开关注册」）、
`tests/network/test_notification_cron_e2e.py`（2 例：**整链**——真 AgentLoop(stub provider) → runner → notifier → 中枢 → 真实 TCP → 真 websockets 客户端，成功与失败各一条）。

