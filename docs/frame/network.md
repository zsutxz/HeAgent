# 网络入口与网页控制台

> 状态：当前实现参考，由 [framework.md](../framework.md) 4.16 / 4.17 两节原样迁出（编号不变，
> 其它文档里按「4.16」「4.17」的引用仍指本页对应小节）。**4.16.1（WebSocket 入口）已分册为
> [websocket.md](websocket.md)**，编号归属随页走；数据流、模块 DAG、配置总表与安全口径（§4.18）
> 仍在 framework.md。

## 4.16 HTTP 网页入口 (`network/http_*` + `cli/http.py` + `web/`)

本机网页入口：`heagent http-server` 起来后，浏览器打开 stderr 提示的地址即可使用内置
聊天页；默认 CLI 也会在同一进程内自动提供该入口（见下表「默认 CLI 自启动」）。分层与 HTTP 家族既有实现同构
——`network/` 只承载传输（HTTP 协议模型 / 路由 / 运行服务 / 安全响应头 / 静态资源 / listener
生命周期），装配在入口层 `cli/http.py`；`network/` 不构造 Agent，运行入口由入口层以可调用对象注入。

**是「同进程双 server」**（HTTP + WS 各一条；第二 WS listener 已退役，非回环入口走
`lan` / `external`）：本节的 HTTP listener（默认 `127.0.0.1:9101`）只服务
HTTP+SSE 与内嵌网页，**不含任何 WS 路由**；WS 能力全部迁到独立 listener（默认 `127.0.0.1:9201`，
见 4.16.1），两者共享的只有注入的进程内状态（`HttpRunService` / `CliEventHub`）与 `network/`
同层协议模型。入口层 `EmbeddedHttpService` 拥有**两条** listener、一个生命周期：HTTP 先启动、
失败则整体回滚；关停顺序 HTTP 先（排空运行到终态）→ WS 后（关残余连接与 listener）。

| 关注点 | 实现事实 |
| --- | --- |
| 协议模型 | `network/http_protocol.py`：`HttpErrorCode` 封闭 **37** 码（含 `HttpRunConflictError.code` 的冲突映射）+ `network/ws_protocol.py`：WS `hello` / `event` / `ack` / `error` / `notification` / `projects` / `runs` 帧（`hello` 为连接首帧，见 4.16.1 帧契约）与 `{run, cancel, cancel_run, ping, projects, runs}` 命令（`run` / `projects` / `runs` 仅集合级端点有效，见 4.16.1）；错误信封与事件负载复用 HTTP/SSE 模型。 |
| 传输层 | `network/http_server/`（子包：app / listener / service / pipeline / endpoints_*）：**HTTP/SSE 独占**——listener 生命周期、路由、运行服务、安全响应头、静态资源；**不再挂任何 `WebSocketRoute`**（9101 上的 WS 升级不可达）。WS 侧全部在 `network/ws_host.py`（listener + 装配）与 `network/ws_server.py`（端点逻辑、续传、命令）。两者均不构造 Agent；`ws_server` 与 `ws_host` 均**不得**导入 `http_server`（同层传输模块互不依赖，架构契约钉住；共用的延迟导入辅助住 `network/optional_deps.py`）。 |
| 可选依赖 | `starlette` / `uvicorn` / `websockets>=13.0,<18` 由 `pyproject.toml` 的 `http` extra **直接声明**；服务端只延迟导入 Starlette/Uvicorn，不直接导入 `websockets`。缺少 HTTP 栈抛 `HttpDependencyError`；缺少 WS 协议实现时 HTTP 仍可启动并记录 `ws_unavailable`。可执行断言：`tests/test_architecture_contracts.py::test_optional_asgi_stack_is_only_imported_lazily`。 |
| 就绪门禁 | `start()` 只在「listener 已绑定**且**用真实网络连接打通一次 `/api/health`（200）」后返回；绑定失败（Uvicorn 在该路径上是 `sys.exit(STARTUP_FAILURE)`）与探测失败都转成 `HttpStartupError`，命令层给可读错误，**绝不**打印「已监听」。**通配绑定**（`0.0.0.0` / `::`）的探测改走回环地址（连 `0.0.0.0` 是未定义行为），故允许集对通配值额外接受 `127.0.0.1` / `localhost` / `[::1]`（探测的 Host 头按 authority 语法给 IPv6 加方括号）——通配绑定可从本机浏览器访问，但经其它网卡地址访问仍被 `origin_forbidden` 拒绝（非回环联网不受支持）。连接的 `limit_concurrency` 额外预留 1 条给就绪探测，否则 `HTTP_MAX_CONNECTIONS=1` 会让入口**永远起不来**；探测收尾（`writer.close()` 之后的 `await writer.wait_closed()`）**自带 `_PROBE_TIMEOUT` 上界**——对端只收不关（或黑洞）时不再把就绪门禁拖成无界等待（`tests/network/test_http_server.py::TestProbeBoundedClose`）|
| 关闭 | `close()` 幂等且全程有界：设 `should_exit` → Uvicorn `shutdown()`（连接排空受 `timeout_graceful_shutdown` 约束）→ 等待 serve 循环退出（超时则取消），整体再包一层 `wait_for`。信号**不归 Uvicorn 管**（不调 `serve()` / `capture_signals`）：`KeyboardInterrupt` 由 CLI 接住并安静退出 |
| 静态资源 | `src/heagent/web/` 内 `index.html` / `styles.css` 与脚本 `app.js`（对话与控制台）/ `panels.js`（面板公共桥）/ `tasks.js`（后台任务面板）/ `api-console.js`（同源 API 探索器）/ `status-panel.js`（服务器状态面板），经 `importlib.resources.files("heagent.web")` 读取（AD-11 唯一查找方式；wheel 里以 `zipimport` 加载）；**白名单**路由同时挡掉路径穿越与「散落文件被意外发布」，且测试双向钉住「页面引用的都在白名单」「白名单里的都被引用」 |
| 安全响应头 | 每个响应带 `Content-Security-Policy: default-src 'none'; script-src 'self'; …; frame-ancestors 'none'`、`X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer`、`Cache-Control: no-store`（**默认不落缓存副本**，覆盖会话快照与其它 JSON / 错误响应；**已显式设置的不覆盖**——静态资源保留 `no-cache`（允许缓存但必须回源校验）并带**内容 ETag**：`If-None-Match` 命中回 304（不重传正文；命中判定走 `_etag_matches`，按 RFC 9110 §13.1.2 解析多值列表 / `W/` 弱校验符 / `*`——中间层改写 ETag 不让 304 静默失效），SSE 保留 `no-store` + `x-accel-buffering: no`）；页面**不加载任何第三方脚本**（CSP 不允许内联；测试断言页面所有 `src` / `href` 都是同源绝对路径） |
| 渲染纪律 | 页面脚本只用 `textContent` / `createTextNode` 渲染提示词、回答与工具输出（**永不** `.innerHTML`）；HTML 里没有内联脚本或样式 |
| 输入与键盘 | 输入框是**多行** `<textarea>`（`rows=3`，`maxlength` = `MAX_PROMPT_CHARS`，有测试钉住「多行 + 有上限」）。**Enter 发送、Shift+Enter 换行**，Ctrl/Cmd+Enter 同样发送；**输入法组合态（`isComposing` / `keyCode 229`）一律不发送**——否则中文选词时敲回车会把半个词发出去。提交时前端 `trim()` 掉首尾空白（中间换行原样进 prompt），空内容静默忽略；行为由 `tests/test_http_web_ui.py` 的 node 探针（case E）钉住 |
| 默认 CLI 自启动 | `heagent` / `heagent "prompt"` / `heagent run ...` 在**同一个 asyncio 生命周期**内启动内嵌服务（`cli.interactive._embedded_http_service` + `cli.http.EmbeddedHttpService`）：交互模式与 REPL 共存、单次模式与那次 run 并存且 run 结束即关闭并释放端口。**该服务 = 双 server**（HTTP 9101 + WS 9201，见上段；WS 恒为**单 listener**，非回环入口走 `lan` / `external`），WS 起不来（任一 listener）时回滚已启动的全部，绝不留下「网页能开、订阅打不开」的半启动状态。`gui` / `http-server` / `init` / `replay` 都不经过该路径（**不派生第二个实例**）。启动失败（端口冲突 / 缺 `heagent[http]` / WS 配置不成立）转成命令级错误（exit 1），绝不出现「聊天正常但页面打不开」；serve 循环意外结束时交互模式如实报出并退出（AD-5 的假可用状态禁令）。`EmbeddedHttpService.failure` 的传播链（serve 循环 done callback → `_failure` → 所有者轮询）由**真实**双 listener 故障注入钉住：注入点落在 uvicorn 自己的 `Server.main_loop`（`config.callback_notify` 抛错 ⇒ 下一 tick 抛出），不替换 HeAgent 的 `serve_forever`，断言首个异常不被后续抖动覆盖、兄弟 listener 仍应答（裸 HTTP 状态行）、HTTP 健康端点仍 200、`close()` 后历史失败不被清空（A49；`tests/test_cli_http_lifecycle.py::test_one_listener_dying_is_surfaced_while_the_others_keep_serving`）|
| 运行 API | `POST /api/runs`（请求体**只认** `prompt`，`extra="forbid"` ⇒ 塞 provider/model/system/沙箱/迭代预算一律 400；单运行约束：已有在途 run 时 409 `run_conflict`，**不排队不覆盖**）、`GET /api/runs/{run_id}/events`（SSE）、`GET /api/runs/{run_id}`（只读详情：`status` + 终态 `answer` / `error`；进程内无记录时由注入的盘上来源回填并标 `live=false`，两处都没有回 404 `unknown_run`；不建订阅、不占名额）、`DELETE /api/runs/{run_id}`（协作式取消，只作用于该 run，幂等）、`GET /api/session`（会话 id / 当前运行状态 / 已完成历史）。请求体按块读取，超过 `HTTP_MAX_REQUEST_BYTES` 立即中断（413 `request_too_large`），不用 ``request.body()`` 把大小交给客户端决定；该上限默认按「最大 prompt 的最坏 JSON 字节数」派生（见配置表），两者口径不一致时中文提示词会在远未到字符上限前就被 413 拒 |
| 任务进度 API | `GET /api/tasks`（至多 64 条，最近有动静的排前面）与 `GET /api/tasks/{task_id}`（未知 / 已过保留期一律 404 `not_found`）。数据源是**入口层注入**的只读投影（`build_http_app(tasks=…)`，为 `None` 时这两条路由不注册 ⇒ 404）——传输层不认识 `engine.tasks`，故不需要 IPC、也不读磁盘；「响应 <100ms」由「只读内存 + 定长模型」这条结构保证而不是靠调优。进度注册表是**进程内**单例：网页入口与内嵌入口同进程才共享，跨进程各自独立 |
| 状态 API | `GET /api/status`（进程自身状态的只读聚合：`active_runs` / `max_inflight_runs` / `run_records` / `run_status` 五档计数 / 三条 WS 流连接数 / 后台任务条数；字段封闭，不含绝对路径、凭据与 traceback）。数据源同为**入口层注入**（`build_http_app(status=…)`，`None` ⇒ 路由不注册 ⇒ 404）：网络层只做一次内存读取，不扫盘、不采样；注入方异常收敛 500 `server_error` + 固定文案，诊断只进日志（`http event=status_failed`）。WS 计数**晚绑定**——`HttpServer` 早于 `build_ws_servers` 构造，入口层先注入 source、后 `bind_ws`；通知中枢全局一份（挂在每个 listener 上），按 listener 逐个相加会把同一批连接重复计。**部署面**同一条接缝：`listeners`（kind / label / host / **实际端口** / `local|lan|external` / TLS 身份面）、`sandbox_backend`（报**生效**档位——引擎构造期的 `sandbox_decision.effective_backend`，`auto` / daemon 不可用时降级成 `passthrough`；取不到决策才回落请求值）、`config_write_enabled`、`active_provider`（运行期读实例，`/provider` 切换即刻反映）、`routing_pools`（只给池名与池内档位名）——端口读运行中的 listener（`port=0` 与端口顺延后配置值不等于真实值），模式复用 `exposure.is_loopback_host` 的单一判定（`HttpServerConfig.mode` / `WsServerConfig.mode`），**不含**密钥值、模型名、`base_url` 与绝对路径。**依赖态**：`started_at` / `uptime_seconds`（`start()` 成功后才写，未启动为 null——0 会被读成「刚启动」）、`cron_jobs`（**进程工作区**那份 `jobs.json` 的定义与 `last_run`；网页进程不启动调度器，故**没有**「下次触发」字段）、`skill_count` / `memory_facts`；依赖态读盘走 5 秒来源侧缓存（端点本身仍只读内存），且逐项 fail-soft；**资源采样**（RSS/线程/CPU）同款 5 秒缓存——Windows 线程数走 Toolhelp 全表枚举 ~56ms/次，轮询面不得逐请求真采样（坏条目只丢一条，不让整条状态 500）。**资源**：`rss_bytes` / `threads` / `cpu_seconds` / `resource_source`——Linux 读 `/proc/self/*`、Windows 走 `ctypes`，**不引 psutil**；不支持的平台三项为 `null` 且 `resource_source="unavailable"`（绝不填 0 冒充）。**请求计数**：`requests`（总数 / 状态码四桶 / 延迟 p50 与 max / 稳定错误码频次）——中间件就地整数自增 + 有界 ring buffer，热路径无锁无 I/O；**SSE（`text/event-stream`）只计总数与错误码、不进延迟窗口**（连接寿命不是请求延迟，一条长订阅会独占 max）；错误码只从**非 2xx 且 ≤1KB 的 JSON 信封**里读，正常响应从不进这条路径；计数在响应发出**之后**记账，故读状态那一次本身不在快照里；**应用未处理异常**（`response.start` 之前抛错）按客户端实际收到的 500 归 `5xx` 桶、访问日志记 `outcome=unhandled_exception` |
| 事件与投影 | 事件类型 `text` / `tool_call` / `tool_result` / `done` / `error` / `cancelled` / `timed_out`；`id` 从 1 单调递增、`data` 是单行 JSON；文本字段入缓冲前截断到 16384 字符并显式标记；`done` 带**该次运行**的 model 与 usage。会话投影只有一条路径：仅 `COMPLETED` 的 run 投影 prompt + 最终回答，失败 / 取消 / 超时**绝不**把部分文本写进历史（AD-3）；运行记录按 `HTTP_RUN_HISTORY_SIZE` 保留，**只淘汰终态记录**（在途运行必须始终可按 id 取消 / 订阅，全部在途时宁可暂时超出上限——否则记录凭空消失而它仍占着名额），淘汰后按 id 订阅得 `unknown_run` |
| 取消、重连与终态 | 终态转换**首个获胜**（AD-10）：完成 / `DELETE` / 运行超时 / 关停竞争时只产生一个终态事件，名额在 done callback 里归还（**含「任务未被调度就被取消」的病态路径**——那时协程体不执行，靠 callback 兜底补写 `cancelled`）。`Last-Event-ID: N` 只重放**严格大于** N 的事件；游标早于缓冲窗口（`N < oldest_seq - 1`）返回 409 `resync_required`（不发看似连续的流），客户端据此拉 `/api/session` 快照；空闲流每 15 秒发一条 SSE 注释心跳（`yield None` → `: ping`，不占 ID）。重放与水位去重语义**单源** `http_protocol.replay_then_follow`（A54④；WS 侧终态判定按快照时刻捕获，与 AD-4「终态事件先于流结束」对齐）。**断线只释放订阅者、绝不取消运行**（取消只能走 `DELETE`）。订阅者队列与事件窗口**同界**：消费端被背压卡住（客户端不读）时**结束该订阅者的流**（客户端带游标重连 → ring buffer 补齐或 409 重新同步），既不无限堆积内存、也不静默跳过事件。**用户取消另有一层副作用**（A81）：`DELETE /api/runs/<id>` / WS `cancel_run` 在 `task.cancel()` **之前**先调运行栈注入的无参回调（`RunEventPublisher.set_user_cancel_hook` ← `HttpAgentHandler` 注入 `AgentLoop.mark_user_cancelled`；传输层不认识 `AgentLoop`），让快照落 `metadata["cancelled"]` ⇒ 这条 run 之后不会被自动续跑；关停 / 看门狗超时**不**调该回调（那两类 run 保持可续，见 `frame/agent.md` 4.2 的「取消面」段） |
| 限额与超时 | **三条时限都面向「卡死」而非「跑得久」**：`HTTP_IDLE_TIMEOUT`（默认 300s）是**静默**上限——既没有新事件、也没有在途工具（`tool_call` 已发、`tool_result` 未到）时才计时，到点按 `timed_out` 终结，文案 `run stalled: no activity for Ns`；`HTTP_REQUEST_TIMEOUT`（默认 **0 = 不限制**）是运维显式设的**总时长**硬上限，文案 `run exceeded the configured time limit (Ns)`；`HTTP_TOOL_INFLIGHT_TIMEOUT`（默认 **3600s**）是**单个在途工具**的最长在途时间——只数「有没有在途工具」会让永不返回的工具把在途名额无界占住，文案 `run stalled: a tool has been in flight for over Ns`（**刻意不复用** `http_idle_timeout`：长 shell / 子代理期间同样没有事件，用静默阈值会误杀正常长调用，既有用例 `test_in_flight_tool_stretches_the_idle_window` 钉住）。时限由看门狗任务以「取消运行任务」实现 ⇒ **超时是协作式的**：executor 吞掉 `CancelledError` 时时限并未生效——终态按实际结果走，但服务端记 `event=timeout_ignored`（带 `reason=idle|tool|hard`）；运行内部（provider / 网络）自己抛的 `TimeoutError` 按 **failed** 归因，不谎报「超过配置时限」。三个时限都可设 0 关闭（全关时看门狗根本不启动）。归因**看谁发的取消**：用户 `DELETE` 优先于看门狗，且 `deadline_reason` **一次性消费**——否则 executor 吞掉看门狗那次取消后，之后的 `DELETE` 会被误记成 `timed_out` 并吞掉取消。在途运行数 `HTTP_MAX_INFLIGHT_RUNS`（**每项目**各计一份，非等待式，满即 409 ⇒ 全局同时刻上限 = 项目数 × 该值，默认最多 32）。可选的 `HTTP_MAX_TOTAL_INFLIGHT`（默认 **0 = 不限**）另设**服务级**总额、跨项目共享，两类上限**同时**生效、先撞谁按谁拒（超限 ⇒ 409 `total_inflight_limit`）；客户端连接数上限交给 Uvicorn `limit_concurrency`（超额连接在**进 ASGI 之前**被拒），每 run 的 **SSE 订阅者**上限是**独立旋钮** `HTTP_MAX_SUBSCRIBERS`（默认 **16**，与连接额度同值 ⇒ 默认行为不变）；订阅者限额的**检查与登记在同一步完成**（`_RunRecord.try_add_subscriber`） |
| 运行隔离 | 入口层 `cli.http_console.HttpAgentHandler`：**每次运行新建独立 `AgentLoop`**（loop 持跨 run 可变展示态），handler 自建 engine（`approval_handler=None` ⇒ 需要审批的调用维持既有 fail-safe 阻断，**绝不**读服务进程 stdin）、不自动连接 MCP；传输层只认注入的可调用对象，不认识 `AgentLoop`（AD-1 的接缝）；**绑定完整 cron 工具面**（`enable_cron=True`）——网页会话与交互模式共用同一份项目声明区的 `<项目>/.heagent/cron/jobs.json`，`cron_add` / `cron_list` / `cron_remove` 全部可用；handler **不启动**后台调度（`_build_loop` 顺带构造的 `CronScheduler` 被丢弃——构造只赋值字段、不建 task；start/stop 属**进程级**生命周期：`cli/interactive.py`、`gui/app.py`），因此网页写的任务在本进程 IDLE 不触发，由交互模式 / GUI 的调度器执行；跨进程同分钟重复执行由 `engine` ledger 的幂等键与租约兜底（`cron:{job_id}:{分钟}`，落 `<data_root>/ledger/`；cron 绑定现行裁定见台账 A11②） |
| 缺省径会话连续性 | `POST /api/runs` / WS 集合级端点**不带 `session_id`** 的提交不再每次新会话：入口层 `HttpAgentHandler.__call__` 在 `session_id is None` 时经 `cli.http_console.resolve_session` 解成**启动工作区最近会话**（跳过损坏文件、无则新建），与项目径（`HttpProjectConsole.start_project_run`）**同一实现**——两条径的差别只在「谁把 id 传进来」。handler 未注入 `session_store` 时按 `paths.sessions` 自建，故 `cli/http.py` / `cli/interactive.py` 两处装配**无需改动**。连续性只靠**会话落盘**，与提交连接存活无关（提交完即断也成立）；`run_started.details.session_id` 记录本次落点、可事后对账。判据 `tests/test_http_session_continuity.py`（T-20261208-1 A1） |
| 来源校验 | 同源防线（AD-6；边界地位见 §4.18）：所有请求必须带**唯一**且匹配本 listener 的 `Host`（规范化小写、http 默认端口省略；**回环绑定时**接受 `127.0.0.1` / `localhost` / `[::1]` 三个等价写法，非回环只认配置的那个名字）；带 `Origin` 时必须等于 `http://<该 authority>`（拒绝 `null` 与跨站）；重复 `Host` 与任何 `forwarded` / `x-forwarded-*` / `x-real-ip` 头一律 403 `origin_forbidden`（**不信任代理**，Uvicorn 侧也已 `proxy_headers=False`）。被拒的**状态变更不产生任何副作用**（提交不建 run、取消不动 run，有测试钉住） |
| 可观测性 | 每条请求一条日志（`event=request`：不透明 `request_id` / method / path / status / `elapsed_ms`），并在响应头回 `x-request-id`；每次运行在启动与终态各一条（`event=run_started` / `event=run_finished`：`run_id` / status / `elapsed_ms`）。**日志不含** prompt、回答或工具输出正文（工具名与作用对象仍会出现——那是既有引擎 `LoggingObserver` 的行为，与 CLI/GUI 一致）；入口层插桩经 `_safe_log`，日志设施故障不影响协议行为；运行失败额外记一条 `event=run_failed`（含 traceback）——运行是后台任务，异常不会走 Uvicorn 的 traceback 通道，不记就等于丢掉真实缺陷的栈 |

⚠ **安全立场**：本入口与 WS listener（4.16.1）同属入口面，边界地位见 §4.18；运行本入口
须放在容器 / VM 等 OS 级隔离中（缺口见五、已知缺口）。

## 4.17 网页控制台 (`pub/workspace.py` + `pub/projects.py` + `config/catalog/` + `config/write.py` + `cli/http.py` + `cli/dialogs.py` + `web/`)

4.16 的聊天入口在控制台形态下是**多项目**的：左栏项目与会话、右栏对话、设置独立成面板
（项目 / 会话 / 配置三层，全部走**项目内**路由）。分层与 4.16 一致——网络层只承载传输与路由，装配 / 注册表 /
会话 / 配置来源求解 / 写入流水线留在入口层 `cli/http.py` 与顶层模块（脊柱 I1：网络层不认识 `Settings`）。

| 关注点 | 实现事实 |
|---|---|
| 工作区模型 | 路径**双根模型**（真源 `pub/workspace.py`）：`<项目>/.heagent` = **项目声明区**（skills / commands / agents / CONTEXT.md / SOUL.md 等用户编辑物，加随项目走的三项运行态 runs / cron / memory；2026-12-09 修订：runs / cron / memory 改落项目声明区）；`data_root` = `~/.heagent/projects/<slug>/` = **其余运行态数据区**（sessions / ledger / user / checkpoints / sandboxes / tmp / console / backups）。`WorkspacePaths` 是路径唯一派生点（`runs` / `cron_file` / `memory_file` 落声明区，其余落 `data_root`；slug = 规范路径把非 `[A-Za-z0-9._-]` 折成 `-` 后截 120 的可读目录名，**无摘要后缀**（注：120 只是单段名称上限、**不是全路径上界**——runs 落项目树后全路径长度随项目根走，`<项目根>/.heagent/runs/<run_id>/rollout.jsonl` 在项目根之上加约 60 字符，深项目路径叠加 run_id 顶到 `RUN_ID_PATTERN` 上限 128 时仍可越 Windows 传统 260，未开 `LongPathsEnabled` 即 mkdir `OSError`）——2026-12-07 用户裁定「目录名要可读」；`resolve()` 后同一项目必得同一 slug，但折名**不是单射**（`E:\AI\HeAgent` 与 `E:\AI-HeAgent` 同名）⇒ 撞名由 `heagent doctor` 的 `slug_collision` 兜底点名（信息源 = 数据根登记表；runs 改落项目树后，曾作第二信息源的数据根内 run 快照归属对新 run 失效），要并存就用 `HEAGENT_HOME` 分流或改名其一；`historical_project_slugs` 逐字登记历史代 slug（两代带摘要 + 最早那代纯折名无截断），供 `data_root` 首次访问告警与 `scripts/migrate_data_root_slug.py` 迁移；env `HEAGENT_HOME` 可重定向家根）；入口层装配期解析一次并注入 engine 与主 / cron loop，不在每次请求时重读 cwd |
| 项目注册表 | `pub/projects.py`：`<data_root>/console/projects.json`（`~/.heagent/projects/<slug>/console/projects.json`，可用 `HTTP_CONSOLE_PROJECTS_FILE` 覆盖）。条目上限 **32**（含 `default`，可登记 **31** 条；文件被手改成 32 条登记判整表不可读 —— 否则 `list()` 会回 33 条撞上响应模型的 32 上限）；id 不透明（`p` + 8 位十六进制，由路径规范化派生）；**写侧 fail-closed**（内容无法解析时拒绝改写，绝不回写空表）；目录失效不删登记而是标 `available=false` |
| 会话持久化 | `context/session.py` 的 `SessionStore` 按项目派生（`<data_root>/sessions/<sid>.json`），与 CLI **同库同格式**；列表只读轻量元数据；**损坏文件回 `session_unreadable`**，绝不当空会话覆盖。**并发写不再整份覆盖**（见 4.5）：运行落盘带**内容基线** `base=`，别的写者追加过的消息会被保守合并（两段都保留），判不出来则退回 last-write-wins + WARNING |
| 配置来源求解（只读面） | `config/catalog/report.py::build_config_report`：四层来源 **系统环境变量 > 项目 `.env` > 用户 `~/.heagent/setting.md` > 字段默认值**，逐项给出有效值 / 来源徽标 / 可写性 / 只读原因；凭证只回「已配置 + 定长掩码」（**掩码域 = `*_API_KEY` / `*_API_KEYS` 后缀**；`*_BASE_URL` 等键的值**原样回传**——凭证写在 URL userinfo 里不会被打码，见台账同名条目）；行级诊断（重复键 / 空值键 / 行内注释 / BOM / 未知键）逐条标注 |
| 可写面划分 | 实测 **115 字段 = 白名单 48 + 排除 67、残留 0**；优先级 **显式白名单 > 模式排除**，排除之间**显式行 > 模式行**（`HTTP_CONSOLE_*` 因此归「控制台自身」而非「监听面」） |
| 配置写入通道 | `config/write.apply_config_write`：**10 步 + 1 项生效语义** —— 闸门 → 回环来源 → 键白名单 → 值守卫 → 指纹 → 候选构造（`Settings(_env_file=候选)` 必须能构造）→ 备份 → 保真写 → 回读 → 审计；第 11 项 = 让该项目运行时缓存失效。**回环判定留在传输层**（网络层不认识 Settings），`envfile.py` 做行级保真（**只重写值区**：EOL / BOM / 注释 / 未修改行字节逐一不变），`pub/persist.atomic_update_bytes` 做字节级原子写 + **锁内**回读校验与回滚。**跨进程锁内只做「指纹判定 + 备份 + 落盘」**（台账 A14③）：候选构造（候选构造经 `with_user_setting_layer` 注入用户层 md + 读候选临时文件 + 环境，是整条流水线最贵的一步）与**备份目录回收**都移到锁外；锁外用文件快照构造的候选会在锁内**复检内容基线**，快照过期（含「改走又改回」这种病态形态）则在锁内重做一次，绝不把基于旧内容的候选写下去。回收失败只告警（维护动作），不把已经落盘的写改写成错误——**回滚本身失败**时抛 `persist.RollbackFailedError`（`__cause__` = 原回读异常，`rollback_error` = 回滚失败原因），写通道据此给出如实文案（不再无条件宣称「已回滚」）并落 `rollback_failed` 审计（台账 A14②）。⚠ **副作用**：锁文件与目标**同目录**（`<项目根>/.env.lock`），即写一次项目配置就在**用户的项目根**留下一个锁文件——HeAgent 自己的仓库有 `.gitignore` 条目，用户的项目没有；锁的落点语义不改（改落点会破坏「同一把锁贯穿读改写」），故这里只作说明（台账同名条目记录） |
| 资源旋钮上界 | `config/catalog/guards.py::RESOURCE_CEILINGS`：21 个「只有下界」的数值键按族给上界（days 3650 / seconds 604800 / bytes 8 MiB / tokens 1M / count 100；迭代 10000 与上下文窗口 16M 自成刻度）。**只作用于写通道与面板展示**，不改 `Settings` 定义语义（手工改 `.env` 不受约束）。**同一常量还是「高影响键」的事实源**（台账 A13）：`impact_for(key)` → 配置项的 `impact` 字段（`high` / `normal`），面板据此挂徽标并在写入确认框里点名 —— 文案取自后端 `labels`，**前端零硬编码键名**（UX-DR3 的差异化确认） |
| 生效语义 | 写成功后**丢该项目运行时缓存** ⇒ 下一次 run 重新解析快照、**在途 run 继续用旧快照**（无热生效；响应里 `applied=next_run`） |
| 审计 | `<data_root>/console/audit.jsonl`（`~/.heagent/projects/<slug>/console/audit.jsonl`）：一行一 JSON，只有键名 / 值的**哈希与长度** / 结果（`applied` / `rolled_back` / `rollback_failed`——后两者分别表示「回读不符但已还原」与「回读不符**且还原也失败**」），**不含值**；行数上限 500（超限裁到最近 500 条，且只认这一个文件名 ⇒ 不碰同目录的 `projects.json`）；追加失败不阻断已成功的写，但响应如实带 `audit_recorded=false` |
| 路由 | 项目 `GET/POST/PATCH/DELETE /api/projects*`；会话 `…/sessions*`；项目内运行 `POST /api/projects/{id}/runs`；配置 `GET/PUT /api/projects/{id}/config`；原生目录选择 `POST /api/dialogs/pick-directory`（**非项目作用域**）；运行事件与取消沿用 4.16 的 `GET /api/runs/{id}/events`（SSE）与 `DELETE /api/runs/{id}` |
| 原生目录选择 | `cli/dialogs.py`：浏览器**拿不到**本机绝对路径，故「选文件夹」由**服务端所在机器**弹原生窗口。后端顺序 `tkinter` → `powershell`（PS 5.1 `FolderBrowserDialog`）→ `none`（`--dialog-backend` 可钉死，**入口层默认 `auto`** = 探测 `tkinter` 再退 `powershell`；库层构造默认 `none`），对话框跑在**子进程**里（`asyncio.create_subprocess_exec` + 冻结 argv + 超时 300s + kill + 有界回收 + 凭证剥离 env），只解析 stdout 的 ASCII 标记行并复验 `is_dir()`（脏值 / 取消 / 超时一律 `cancelled=true`）；入口层持有**单在途**（并发 → `dialog_busy`）。返回值**不是权限**：登记仍走 `POST /api/projects` 的全套校验 |
| 网页 cron 能力 | `HttpAgentHandler.new_loop()` 以 `enable_cron=True` 组装：网页会话与交互模式 / GUI 共用同一份项目声明区的 `<项目>/.heagent/cron/jobs.json`，`cron_add` / `cron_list` / `cron_remove` 全部可用（现行裁定见台账 A11②）。**handler 不启停调度器**：`_build_loop` 在有会话时顺带构造的 `CronScheduler` 被丢弃（构造只赋值字段、不建 task，无泄漏），start/stop 属进程级生命周期（`cli/interactive.py`、`gui/app.py`）⇒ 网页写的任务在本进程不触发，由那些入口的调度器执行；网页进程若也要自己跑调度，应挂 `EmbeddedHttpService` 生命周期，**不能**按 run 启停。同分钟跨进程重复执行由 `engine` ledger 的幂等键 + 租约兜底（`cron:{job_id}:{分钟}`，落 `<data_root>/ledger/`）。⚠ 代价：绑定的是**可写** store ⇒ 端口可达者能增删该项目的定时任务（无认证、回环亦不可信）。判据：`tests/test_cli_http.py::test_new_loop_binds_the_full_cron_surface`（`enable_cron=True` 接线 + 同一 `jobs.json` 可见性 + 丢弃 scheduler 不抛） |
| 网页侧工具结果收敛 | `cli.http_console._web_tool_output`：**两类收敛**——① `file_read` / `file_edit` 的**成功**结果内容**整份**不进网页事件流（前者是文件正文、后者是 `OK: edited …` + diff + 快照，对话区只显示「工具名 → 作用对象」）；② `content_search` 的成功结果**只留去重的命中文件清单**（`_matched_files` 剥掉 `路径:行号: 正文` 的行内容，保序去重）。**失败消息照旧**（内置工具用返回值 `Error: ...` 表达可预期失败，故判据 = `is_error` **或** 该前缀；无命中消息与超大文件跳过行同属诊断，**原样保留**）；会话文件 / `rollout.jsonl` / CLI / GUI **一字不变**（审计与回放不受影响），模型侧也照旧拿到全文 |
| 控制台体验约束 | 会话列表**默认只渲染最近 10 条**（服务端仍按时间降序给全量、硬上限 200；展开是本地 slice，且**当前会话永远可见**——落在窗口外时自动展开并隐藏展开按钮），规模提示与「显示全部」放在**会话面板最上面**（列表之上）；侧栏**一列**：项目在上、会话在下（`display:flex`/`column`，**不得回退成多栏**）；对话区**占满所在列**（`.chat-log > *` 与 `.composer > *` 只留 `width:100%`；设置面板打开时**对话列仍是三列里最宽的**）；侧栏 280px；设置面板只留**一行短状态**与逐项短只读标签，诊断 / 未知键折进默认收起的 `<details>`（标题带告警条数），逐项长说明压成徽标 + `title` |
| 错误码 | 传输层 `HttpErrorCode` 封闭 **37** 码，分组：项目注册表 8 / 会话 5 / 写通道 5 / 运行与边界 2（`confirm_required`、`loopback_required`）/ 原生目录选择 2（`dialog_unavailable`（503）、`dialog_busy`（409））/ 服务级在途总额 1（`total_inflight_limit`（409）），其余 14 为基础运行码；`project_registry_unreadable`（500，仅提交径）与 `project_channel_unavailable`（WS 专用、无固定 HTTP 状态）已计入上述分组。口径与实测方法：对控制台开工前的基线提交做成员名 diff，不靠人工计数 |
| 框架异常码 | `pub/exceptions.py` 每个异常类带 `code`（形态 `E_<分类>_<具体>`，**只增不复用**），`error_catalog()` 给出码 → 类名 / 描述 / 建议，`error_code_of(exc)` 对非框架异常返回 `E_UNKNOWN`；当前 **29** 类，码表与 `docs/errors.md` 第二节逐条一致（`tests/test_exceptions.py` 钉死）。与传输层码是两套封闭集合，刻意不合并 |
| 前端纪律 | 纯文本渲染（`createTextNode`，永不 `innerHTML`）；面板文案 / 只读原因 / 取值提示全部由后端 `labels` / `guards` / `source` 派生，**前端零硬编码**；零第三方资源、零内联脚本 / 事件属性；`[hidden]{display:none!important}` 全局兜底（作者样式的 `display:flex` 会压过 UA 的 `[hidden]`） |

⚠ **安全立场**（与 4.16 同一口径，边界地位见 §4.18）：绑定告警（`network.exposure`，判定单点）与写通道
/ 项目登记 / 项目移除的**回环门**都只是 defense-in-depth——回环门**防不住「本机浏览器发起的跨站写入」**，
同源防线是 4.16 的 `Origin` / `Host` 校验。写通道默认关闭（`HTTP_CONSOLE_WRITE_ENABLED=false`），
**开启即等于「任何能连上该端口的人都能改项目 `.env`」**（启动时 stderr + 日志双通道告警），且网页
**无法通过任何请求**打开它自己。**并发口径**：在途上限 = 项目数 × `HTTP_MAX_INFLIGHT_RUNS`
（默认最多 32），**无全局软上限**；需要硬上限时用可选的 `HTTP_MAX_TOTAL_INFLIGHT`（默认 0 = 不限）。

⚠ **新增的宿主进程拉起面（边界地位见 §4.18）**：`POST /api/dialogs/pick-directory` 会让
**服务端所在机器**弹出一个原生窗口（子进程 `tkinter` / `powershell`）。防线是「回环来源 + 单在途 + 冻结
argv（无 shell、无用户输入）+ 300s 超时 kill」，但它**不是**「只有本机用户能触发」的保证——这是有意引入的**新暴露面**，已登记在五。
**默认姿态（2026-12-09 用户裁定）＝ 入口层开、库层关**：`--dialog-backend` 在**两条入口**
（`heagent http-server` 与 `heagent run`，后者同样覆盖无参数的交互模式）默认值都是 `auto`（探测 `tkinter`
再退 `powershell`）⇒ 默认 CLI 的内嵌服务**默认装得出可用选择器**；而 `HttpProjectConsole.__init__` 的
**构造**默认值仍是 `none`（A19 判据不变：显式构造控制台默认关），装配层永远显式传值 ⇒ 两层口径不冲突。
要关掉就显式传 `--dialog-backend none`（`POST /api/dialogs/pick-directory` 回 `dialog_unavailable`）。
透传链与 `--no-http` / `--no-ws` 同构：`cli/console._RUN_OPTIONS` → `_run_cli_impl` →
`interactive._embedded_http_service` → `http.build_http_service(dialog_backend=…)` → `_assemble_web_stack` →
`HttpProjectConsole`。注意这与配置写入通道的惯例**相反**（`HTTP_CONSOLE_WRITE_ENABLED` 默认 **False**）——
弹窗被裁定为默认可用，写通道仍默认关（改 `.env` 的后果比弹个窗口重）。

### 工作区状态路径

`WorkspacePaths` 从构造时解析的项目根派生运行状态路径；HTTP 装配与 CLI loop 优先使用已注入 engine 的根，不在每次请求时重读 cwd。GUI 保留 `context_dir=None` 的既有语义。路径围栏仍是 defense-in-depth 层（边界地位见 §4.18）。

## AI 服务调用失败（E88-S14）

上游重试与回退后仍有 `ProviderError` 或其子类传出时，运行状态为 `failed`。客户端可按 `error_code` 单独展示提示，无需解析文案。

| 接口 | 识别方式 | 提示字段 |
| --- | --- | --- |
| SSE `error` 事件 | `data` 的 JSON 中 `error_code` 为 `ai_server_error` | `message` |
| WebSocket 运行事件 | `type=event`，`event.kind=error`，`event.error_code=ai_server_error` | `event.message` |
| `GET /api/runs/{run_id}` 进程内详情 | `error_code=ai_server_error` | `error` |

提示为「AI 服务调用失败，请稍后重试。」该码包含上游认证、限流、超时和响应异常，不能据此判断服务宕机或自动重试。运行自身超时仍为 `timed_out`。其他事件省略该字段。旧版本及从磁盘恢复的记录可能没有错误码，客户端应保留原有错误展示逻辑。

客户端改动、报文示例及联调验收见 [TheRepublic 客户端接入指南](../client-ai-server-error.md)。
