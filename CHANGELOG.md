# Changelog

本文件记录 HeAgent 的对外可见变更。格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，
版本号使用纯 `X.Y.Z`（0.x 阶段 **minor 即破坏性变更**，发布流程见 `deploy/README.md`）。

约定：

- `## [Unreleased]` 段常驻，下一个版本的改动先写这里；
- 每个已发布版本一节，标题形如 `## [0.9.0] - 2026-11-11`；
- 发布前先 bump `pyproject.toml` 与 `src/heagent/__init__.py`（两处必须一致），
  再把 `Unreleased` 的内容落成版本节 —— 这三点由 `tests/test_release_workflow_contract.py` 守住。

## [Unreleased]

> 下一个版本的改动先写这里；发布时整体落成 `## [x.y.z] - YYYY-MM-DD` 节（版本两处真源同步 bump）。

### Fixed

- **WS 拒绝面留痕：错误帧不再「只上线不落日志」**。此前所有命令拒绝（`invalid_request` /
  `empty_prompt` / `run_conflict` / `project_channel_unavailable` / `unknown_project` / …）只往
  线上发一条错误帧，服务端零日志、close 行的 `close_reason` 一律 `disconnect`——「客户端发消息
  没反馈」在服务端无法判定。现在：① 每次发错误帧记一行 `ws event=command_rejected code=<稳定码>
  path=<端点> peer=<来源>`（`_send_error_frame` 单点，码与线上帧同源）；② 帧没通过白名单记
  `ws event=frame_rejected reason=<malformed|unknown_command|too_large|binary_frame>`，并把 close 行的
  结束原因改写为新增档 `frame_rejected`（`_SessionOutcome`，四条命令循环经 `on_reject` 回传）。
  顺带修掉两条静默路径：超长帧过去只 `close(1009)` 不回帧，现在先回 `request_too_large` 再关；
  二进制帧过去冒成 `server_error` + 1011（把客户端错误记成服务端错误），现在按 `invalid_request`
  + 1008 处置。判据 `tests/network/test_ws_server.py`（四条新用例）、
  `tests/network/test_endpoint_security.py`、`tests/network/test_cli_ws_e2e.py`；说明见
  `docs/frame/websocket.md`「拒绝面留痕」与 `docs/faq.md`「客户端发了消息、界面没有任何反馈」。

## [0.2.5] - 2026-12-11

### Added

- **沙箱门禁派生镜像（`docker/sandbox/Dockerfile.gates` + `scripts/build_sandbox_gates.ps1`）**：
  基础镜像只装 `git` + `ca-certificates`、容器固定 `--network=none` ⇒ 容器内跑不了
  `pytest` / `ruff` / `mypy`，此前门禁只能在宿主跑。派生镜像在**构建期**把 `requirements.lock`
  （依赖真源，不复制 `pyproject.toml` 的版本窗口）装进镜像，运行期仍无网 ⇒ 隔离语义不变、只换工具链；
  源码靠 `ENV PYTHONPATH=/workspace/src` 指向挂载工作区，不做 `pip install -e .`。
  覆盖面 = Python 三件 + 文档门：`mkdocs` / `mkdocstrings[python]` 声明在 `pyproject.toml` 的
  `docs` extra，经 `requirements.lock` 进镜像（构建脚本自检 `mkdocs --version` 验在位）。
  构建脚本幂等靠镜像 label 记的 `requirements.lock` 摘要（摘要不一致自动重建，不让镜像与 lock 静默分叉；
  `-Force` 无条件重建），构建后在 `--network=none` 下跑两段自检：门禁工具在镜像里 + 挂载工作区后
  `import heagent` 通；失败退出码可分（1 = 前置/构建，2 = 自检）。容器内无 docker CLI / socket
  ⇒ 构建只能宿主执行、且只需一次。
  切换 = `.env` 的 `SANDBOX_DOCKER_IMAGE=heagent-sandbox:3.11-gates` + 清空 `SANDBOX_DOCKER_DIGEST`
  + 重启进程（该键同时喂 MCP stdio 容器）。容器内门禁跑在 agent 可写的挂载源码上 ⇒ 只作快速自检，
  收口仍以宿主 `scripts/quality_gate.py` 为准。说明 `docs/sandbox.md` §3.2、`.env.example` 沙箱段同步，
  判据 `tests/test_sandbox_gates_image.py`。

### Changed

- **网页控制台「选择文件夹」默认由关改开（2026-12-09 用户裁定）**：`--dialog-backend` 在两条入口
  （`heagent http-server`、`heagent run`——不带提示词时即交互模式）默认值 `none` → `auto`（先探测
  `tkinter`、再退 `powershell`），透传链 `cli/console._RUN_OPTIONS` → `_run_cli_impl` →
  `interactive._embedded_http_service` → `http.build_http_service` → `_assemble_web_stack` →
  `HttpProjectConsole`；`scripts/start_heagent.ps1` 的无参数分支显式写 `--dialog-backend auto`
  （选项必须挂在 `run` 上：`heagent --dialog-backend …` 会被 click 判 `No such option`）。
  **库层不变**：`HttpProjectConsole.__init__` 的构造默认值仍是 `none`（A19 判据
  `tests/network/test_http_console_dialogs.py` 照旧），装配层一律显式传值。要关回来显式传
  `--dialog-backend none`（`POST /api/dialogs/pick-directory` 回 `dialog_unavailable`，手工输入仍在）。
  与配置写入通道 `HTTP_CONSOLE_WRITE_ENABLED`（默认仍 **False**）**口径不同**：弹窗裁定为默认可用，
  写通道默认关。安全面见 `docs/framework.md` §五「网页请求可拉起宿主 GUI 进程」与
  `docs/frame/network.md` 4.16；判据 `tests/test_cli_web_overrides.py`（两条入口默认值 / 透传链 /
  显式 `none`）+ `tests/test_cli_http.py::test_dialog_backend_defaults_to_auto`。

### Fixed

- **容器内门禁的平台差异（修后八门全绿）**：`tools/sandbox/winjob.py` 的 `ctypes.WinDLL` 改为按名字取
  （`getattr`），Linux 上不再触发 mypy `attr-defined`；`tests/test_epic35.py::TestWebFetchGuardContent`
  两例声明新增的共享夹具 `stub_web_dns`（原 `tests/test_web_fetch.py` 的模块级 autouse `_stub_dns`
  提取到 `tests/conftest.py`），不再走真实 DNS。修后容器内 `python scripts/quality_gate.py`
  **八门全绿**（`6364 passed / 68 skipped / 408.76 s`，覆盖率 93.11%），`--network=none` 下不再有环境红；
  文档门 `mkdocs build --strict` 也能容器内跑（`docs` extra 经 lock 进镜像）。

- **门禁镜像构建炸雷：`requirements.lock` 裸行 `pywin32==312`**（mcp 的 Windows-only 传递依赖，全量 freeze 丢上游
  标记后进锁，Linux 门禁镜像无 wheel 可装、断构建）。`scripts/lock_requirements.py` 生成时扫环境元数据引用面，「全部引用
  都带 win-gating 标记」的包回植排序首条 marker（存在裸引用或判不出保持裸行，不猜）；锁形态相应放宽为 
  `name==version; <marker>`（仅脚本回植这一来源，freeze 外来标记行仍丢弃）。本次 lock 只对 `pywin32==312` 一行回植
  （引用源 `mcp==1.30.0` 在生成环境间逐字稳定），其余条目不动，tzdata 等 extra-gated 引用留给干净环境
  regen 一并处理。

## [0.2.3] - 2026-12-09

### Changed

- **runs / cron / memory 三项运行态改落项目声明区（修订 2026-12-05 的双根裁定）**：`<项目>/.heagent/` 在声明物
  （skills / commands / agents 等）之外承载随项目走的 `runs/`、`cron/jobs.json`、`memory/`；
  `~/.heagent/projects/<项目 slug>/` 只承载其余运行态（sessions / ledger / checkpoints / sandboxes / tmp /
  audit / console / backups / tasks / user）。全局行为，无开关。**升级动作（本布局变更本身没有专属迁移脚本）**：停掉全部 heagent
  进程，把数据根里的 `runs` / `cron` / `memory` 搬进 `<项目>/.heagent/`（并集合并、不覆盖：`runs/` 的文件直接并入，
  `cron/jobs.json`、`memory/MEMORY.md` 在目标处已有非空同名文件时先人工对并——升级后跑过一次，目标处就有新数据），
  重启核对后删除数据根里的旧目录。没搬的表现为 run 历史 / 定时任务 / 记忆为空且不报错，`heagent doctor` 以
  `doctor.legacy_runtime_state` 报出残留（与讲「旧 slug 数据根」的 `doctor.legacy_data_root` 分开两个 code）。
  `<项目>/.heagent/runs/` 的快照与 rollout 含完整 prompt 与消息，项目须自行忽略 `.heagent/`（至少 `runs/`）才不进版本库。
  换过 slug 规则的环境不必手工搬：`scripts/migrate_data_root_slug.py` 会把旧数据根里的这三项**直接路由**到
  `<项目>/.heagent/`，其余条目仍按原并集口径进当前数据根。
- **内部状态目录同时写拒**：runs / cron / memory 进了工作区围栏，`file_write` / `file_edit` 因此也能直达——
  `tools/path_safety.py` 把读拒名单那棵树一并纳入写拒（不接受 `allow_write_paths` 放行）。树的推导根收敛到
  单一来源（`_internal_state_dirs`）：显式 `root` 优先、缺省运行时绑定根，读写两条检查不再各推一套；
  `PolicyEngine._DENY_WRITE_TOOLS` 与 `_WRITE_ALLOW_TOOLS` 对齐（补上 `file_edit`，此前它只剩 handler 一层），
  handler 侧 `_writable` 的写拒带上 `workspace_root()`（与读侧同口径）。
- **`doctor.slug_collision` 少一个信息源**：它靠数据根里的 run 快照归属判撞名，新快照不再落数据根 ⇒ 旧快照
  搬走后只剩注册表可看（已知取舍）。
- `scripts/migrate_state_to_userhome.py` 的范围收为 `sessions` + `user`（`memory` 已常驻项目声明区，搬走等于
  搬进没人读的位置）。

## [0.2.2] - 2026-12-08

### Added

- **门禁新增第 0 门「静态契约预检」（`scripts/static_contract_check.py`，零第三方依赖）**：守五类结构性
  漂移——运行期反向依赖（`FORBIDDEN_RUNTIME_IMPORTS` 逐包）、`src/heagent/**/*.py` 单文件 ≤1000 行、
  `cli/*.py` 与布局白名单双向相等、五份契约基线**齐全**（不缺、不留孤儿；清单复用
  `contract_snapshot.SNAPSHOT_NAMES`，不再存第二份）且 `exception_types.json` 的类仍在源码里
  （`classes` 为空、条目不是对象同样判红）、文档链接与锚点。判据真源仍是 `tests/` 的契约用例（脚本用
  AST 搬常量与纯函数内核，抽不到即 fail loud、退出码 2），因此**不需要 pydantic 也能跑**：环境缺依赖、
  pytest 收集失败时，这一门仍能点名到文件而不是只留一句 `ImportError`；门序上排在**最前**（本地第 0 门，
  CI `lint` job 里在 `pip install` 之前）。`--json` 机器可读、`--self-check` 注入反证判据有牙（11 条）。
  `ruff.toml` 按文件豁免 `S102`/`S307`：AST 搬运要 `exec`/`eval` 执行的是仓库内源码文本，且不放宽整个
  脚本层。同批接线：`scripts/quality_gate.py` 门序（原第 0 门契约快照顺延为第 0.5 门）、CI `lint` job、
  `tests/test_ci_gate_parity.py` 映射表 + 门序断言、`docs/testing.md`。

### Changed

- **运行态数据根迁用户目录（双根模型）**：`<项目>/.heagent/` 收缩为项目声明区（skills / commands / agents /
  CONTEXT.md / SOUL.md 等用户编辑物），运行态数据（runs / sessions / memory / user / cron / ledger /
  checkpoints / sandboxes / tmp / console / backups / audit / tasks）改落 `~/.heagent/projects/<项目 slug>/`
  （slug = 规范路径的可读前缀 40 字符 + 该路径 SHA-256 的前 16 位十六进制；env `HEAGENT_HOME` 可重定向家根），
  项目树零残留。存量迁移：`scripts/migrate_state_to_userhome.py`（默认 dry-run，`--apply` 实迁，只迁
  memory 与 sessions）；runs / backups / audit 等旧项目树数据废弃，旧目录人工清理。
  用户可见文档（README / faq / framework / frame 分册 / sandbox / testing）与
  `scripts/ws_tls_attest.py` 缺省证书路径（`~/.heagent/tls`）同步。
- **ADR-004 默认交付形态由「构建期内置 pin」改为「构建期内置 CA」**：内置 CA 的客户端在身份密钥轮换后不再需要
  重发安装包；同批勘误客户端口径——主机名不豁免（平台默认校验实际生效），拨号地址须在叶证书 SAN 内。
  `docs/errors.md` 第四节、`docs/frame/network.md`、`docs/framework.md` 安全口径与 `README.md`、`AGENTS.md` 同步。
- **`heagent tls rotate-key` 与 `doctor` 的指纹提示区分两类客户端**：认 pin 的客户端走双 pin 过渡并重发安装包，
  内置 CA 的客户端不受影响；提示语不再一律写「需要重发安装包」。

### Fixed

- **数据根目录名（slug）定稿：可读路径、无摘要后缀**，配套代际迁移。slug = 规范路径把非 `[A-Za-z0-9._-]`
  折成 `-` 后截 120 的可读目录名（`E:\AI\HeAgent` → `E--AI-HeAgent`）。**已知取舍**：折名不是单射
  （`E:\AI\HeAgent` 与 `E:\AI-HeAgent`、`D:\my project` 与 `D:\my\project` 同名），两个项目会共用同一
  数据根 ⇒ 已登记项目之间撞名由 `heagent doctor` 的 `slug_collision` 确定性报出（比对注册表里全部项目
  路径），要并存就用 `HEAGENT_HOME` 分流或改名其一。
  **slug 换代即换数据根**，旧目录不会被自动读取且不报错（表现为记忆清空 / cron 消失 / 台账重置）⇒ 三重兜底：
  `historical_project_slugs` 逐字登记历史代、`WorkspacePaths.data_root` 首次访问告警、`heagent doctor`
  一条 `doctor.legacy_data_root`；迁移跑 `scripts/migrate_data_root_slug.py <工作区根> --apply`（默认 dry-run）：
  **并集合并、永不覆盖**——目标缺的整块搬、同名目录逐文件并、同名文件（`memory/MEMORY.md`、`cron/jobs.json`
  这类同一份逻辑数据的两个版本）原样留在旧目录并报 `[keep]`（退出码 2 = 有冲突要人选），锁文件不是数据、
  按「先持锁再删」回收（见下条），幂等可重复跑。
- **锁文件回收补齐「先持锁再删」纪律**（`pub/persist.py` + `scripts/migrate_data_root_slug.py`）：
  `file_lock` 取到锁后复核路径上的 inode——「锁文件被换掉」与「被删掉」（`path.stat()` 抛
  `FileNotFoundError`）统一归 `LockReplacedError`，此前后者落通用 `OSError`，调用方会把「没人跑、只是
  回收方删了锁」误报成「正被另一执行者持有」；`retire_lock` 的 docstring 与实现对齐（拿不到锁是抛
  `OSError`，`False` 专指「锁拿到了但判定不批准」）。迁移脚本清旧锁从「直接 unlink」改为逐把走
  `retire_lock`，**任一锁仍被持有即整批拒绝搬迁**（退出码 2，提示先停掉 heagent 进程）——此前会删掉
  仍在跑的旧版进程的现役锁、并搬走它正在写的目录；同批补符号链接护栏（目标侧同名链接目录不穿透，落 `[keep]`），
  以及在 `project_slug` 常量注释里记下「120 是单段名称上限、不是全路径上界」（slug 顶满 + run_id 顶满时
  `data_root/runs/<run_id>/rollout.jsonl` 约 298 > Windows 传统 260）。
- **`prune` 的无主短锁回收也改为持锁**（`engine/store.py`）：`<run_id>.json.lock` 此前走「记录不存在 + 自身过期」双门槛后直接 `unlink`，
  与同模块 `_retire_run` 的持锁口径不一致（也是同一类隐患：扫描出候选到执行删除之间若有人正拿这把短锁写
  记录，无证明 `unlink` 会让「持有者锁着旧 inode」与「下一个写入者 open 出同路径新文件」同时成立）；现改为
  逐把走 `retire_lock`，拿不到即保留到下一轮。代价是过期 run 回收从「扫一遍 + 一次批量删」变成「每条一次
  持锁」，`prune` docstring 记了这条自觉权衡（`retention_days` 内万级目录下更慢，换不误删在跑 run）。

## [0.2.1] - 2026-11-30

### Fixed

- **单次入口（`heagent run`）退出前等自动续跑批次自然跑完**（`agent/run_lifecycle.py::settle_after_close` +
  `cli/interactive.py` 收尾序）：先关内嵌 HTTP/WS listener 再 settle（等待窗口不再收新提交）；settle 逐轮追新，
  等待期间再投递的批次同样等到；settle 被打断（如二次 Ctrl+C）兜底走有界 drain，批次不再被连坐作废；
  close 与 settle 双抛不丢因（close 原错误落日志、run 失败在途时主因归属不动）；等待前向 stderr 打一行提示。
- **`EmbeddedHttpService.close()` 增 `drain_auto_resume` 开关**（默认 `True` 不变，仅单次入口传 `False`）：
  把后台续跑收尾责任显式移交给调用方；`_closed` 早退分支按旗标补收残滞。
- **长工具在途的 run 不再被别的进程误判成死 run**（`engine/store.py` + `engine/ledger.py` +
  `agent/tool_execution.py`）：`RunStore.heartbeat()` 写 `<run_id>.alive` 心跳，工具在途续租
  （40s 一次）顺带刷新它；`close_stale_running()` 的判据从「快照 `updated_at` 超
  `RUN_STALE_IDLE_HOURS`」升级为「**且**心跳不新鲜」。收尾时清心跳，终态 `checkpoint` /
  `delete` / `prune` 一并回收。残留：单轮 provider 调用或用户 `pause()` 超过阈值仍可能被短暂
  误标（下一次 `checkpoint` 覆写回 `running` / `completed`，进程不受影响），见
  `docs/frame/engine.md` 4.12。

## [0.2.0] - 2026-11-24

### Changed

- **版本线重编号**：对外版本号由 `0.11.0` 改为 `0.2.0`（`src/heagent/__init__.py` 与 `pyproject.toml` 同一真源，
  文档页脚随 `scripts/build_docs.py` 导出）。这是编号重排、不是回退：`0.3.0`–`0.11.0` 各节原样保留为已发布记录，
  后续版本从 `0.2.0` 继续递增。
- **`docs/framework.md` 收缩为架构层**：逐模块的机制细节按原 `4.x` 编号迁到 `docs/frame/`（含索引与目录布局页，
  14 页）；全文目录树（原「六、目录结构」）迁到 `docs/frame/layout.md`（阅读辅助，`src/` 为准），完整调用链迁到
  `docs/frame/call-chains.md`。`4.18` 安全口径（canonical）、`8.x` 技术规范与 S-3 状态迁移矩阵仍留在
  `docs/framework.md`——它们是测试锚点与契约真源。

## [0.11.0] - 2026-11-23

### Changed（破坏性）

- **`/api/status` 的 listener 条目 `tls` 从布尔改为对象**（Epic 73）：`{"enabled": bool,
  "spki_sha256": str|null, "short_fingerprint": str|null, "not_after": ISO|null, "san": [str]|null}`。
  未启用 TLS 时 `enabled=false` 且其余四项为 `null`。消费方（网页控制台 / 客户端）按 `.enabled` 读；
  旧形态 `tls: true` 不再成立。

### Removed（破坏性）

- **第二个 WS listener 退役**（Epic 72）：`WS_EXTERNAL_HOST` / `WS_EXTERNAL_PORT`（默认 `9301`）/
  `WS_EXTERNAL_TLS_CERT_FILE` / `WS_EXTERNAL_TLS_KEY_FILE` / `WS_EXTERNAL_READONLY` 五个配置键与
  `heagent http-server` 的 `--ws-external-*` 三个选项一并删除，`scripts/setup_ws_external.py` 移除。
  残留键被忽略（`Settings` 的 `extra="ignore"`），`heagent doctor` 以 `doctor.retired_key` 提示。
  迁移：非回环入口只剩主 listener —— 内网明文用 `WS_HOST=<私有 IPv4>` + `WS_LAN_NO_AUTH=true`，
  需要认证则绑同一地址并配 `WS_AUTH_TOKEN`。

### Added

- **WS TLS 安装期信任（Epic 73）**：服务端身份密钥 `identity.key` 长期固定，叶证书重签只换有效期与 SAN
  ⇒ 客户端 pin 的 `SPKI-SHA256` 不变。新增 `heagent tls {init,issue,rotate-key,fingerprint,verify}`
  （`rotate-key` 是唯一改变 pin 的动作，打印新旧指纹与双 pin 过渡）；`/api/status` 的 listener 条目增
  `tls` 子对象（`enabled` / `spki_sha256` / `short_fingerprint` / `not_after` / `san`）；TLS 启用时启动期
  自检到期余量（< 7 天）、SAN 是否覆盖绑定地址、cert/key 是否同一对（不配对拒绝启动），`heagent doctor`
  同口径三项。判据 `tests/test_tls_identity.py` / `tests/test_cli_tls.py` / `tests/test_cli_tls_selfcheck.py`。
- **内网免认证 WS 模式（`lan`）**（Epic 72）：`WS_LAN_NO_AUTH=true` + 私有 IPv4 绑定 ⇒ 非回环也免 token
  （`docs/tls-connect-guide.md` 第一步的「内网调试入口」）。三条准入 fail-loud：只接受私有地址字面量
  （通配 / 公网 / 主机名拒绝）、不得与 `WS_LOCAL_AUTH_ENABLED` 同开、回环绑定上开了无意义；Host/Origin
  防线保留，每次启动一条 `listener=lan auth=none` WARNING。判据 `tests/test_ws_lan_mode.py`。
- **API 参考站点页**（Epic 68 / 台账 A64）：`docs/api/` 13 页（索引 + 12 个核心包）由 `mkdocstrings` 从
  docstring 自动生成（`show_submodules` 展开包内公开子模块，`filters: ["!^_"]` 隐藏私有成员），
  `mkdocs.yml` 的 nav 增「API 参考」节。构建期依赖不进依赖树，安装口径为
  `pip install mkdocs "mkdocstrings[python]"`（`scripts/build_docs.py` 预检并给提示，CI 的 docs step 与
  `docs.yml` 同步）；判据 `tests/test_api_docs_pages.py`（包页集合 == 非入口层包 + nav 登记 + 索引可达）。
- **审计面保留与轮转**（台账 A61）：`pub/audit.py` 单文件达 `HEAGENT_AUDIT_SEGMENT_BYTES`（默认 8 MiB，
  `0` = 关闭）即把当前段改名为 `tool-audit.seg-NNN.jsonl`，新主文件首行写段头（`prev` ==
  `continues_from` == 上一段末行 `digest`）⇒ 哈希链可跨段续接；新增 `rotate_audit()` /
  `segment_files()` / `verify_chain_segments()` / `read_entries(include_segments=True)`，
  `heagent audit list` / `export` / `verify` 全部跨段（轮转不再让历史从查询面消失）。
- **`keyring` 可选 extra**（台账 A60）：`pip install "heagent[keyring]"`，`KEYRING_ENABLED=true` 时从系统
  凭据存储读密钥；缺包仍只打一次 WARNING 后回退环境变量 / `.env`。

## [0.10.0] - 2026-11-18

### Changed（破坏性）

- **`mcp` 移出核心依赖**（Epic 67 / R16，破坏性安装变更）：核心 `dependencies` 7 → 6，
  MCP 桥接改为可选 extra。升级影响：`pip install heagent` **不再带 MCP SDK** —— `import heagent`
  与普通 CLI 照常，MCP 相关能力在缺包时给出 `pip install "heagent[mcp]"` 诊断
  （`E_TOOL_MCP_SDK_MISSING`）。需要 MCP 的用户请显式安装该 extra；`dev` extra 仍含它（测试与 CI 不降级）。

### Changed

- 日志装配收敛：CLI 与 GUI 的 `basicConfig(format=…)` 改为 `make_formatter(settings.log_format)`，行格式只在 `pub/log_config.py` 定义一次（默认 text 输出逐字不变）。
- `release` job 增加 `if: failure()` 的失败摘要 step：写入 `$GITHUB_STEP_SUMMARY`（失败版本号 + 「PyPI 是否已占用该版本」「两处版本真源是否一致」两条重跑前必核事项 + run 链接），通知通道复用 GitHub 自带的工作流失败邮件，不引入外部 webhook secret。
- 网络层单源化清理批（A54 网络族，行为保持型）：WS run 订阅与 SSE 的「快照重放 + 水位去重」收敛到 `http_protocol.replay_then_follow` 唯一实现——WS 侧终态判定随之改为**快照时刻捕获**，微竞态窗口内客户端改收终态事件而非裸关闭（对齐 AD-4「终态事件先于流结束」）；`resync_required` 判据算术单源 `http_protocol.cursor_out_of_window`（run/SSE/CLI 旁路/通知流四处共用）；WS 连接登记与有界关停收敛到 `event_stream_hub.WsRegistry`（`HttpRunService` 组合接入，其关停日志去掉 `close_code` 字段与 hub 口径统一）；ws_server 四条端点构造器的公共骨架（握手门→accept/hello→关停检查→会话体→异常收敛→有界收尾）收进 `_ws_session`，日志事件名逐字节保持。
- 内部单源化清理批（行为零变化，判据全绿）：词级判重公式三份拷贝收单点（`compact.word_overlap_duplicate`，`FactStore.add` 反向复用）；归档小节构造与字节账收敛到 `auto_archive._append_archive`/`_fact_line_bytes`（`compact._append_archive_section` 退化为薄委托）；`auto_archive` 跨进程节流改用 `pub.persist` 的 `stamp_is_recent`/`touch_prune_stamp`（与 store/ledger/housekeeping 同一节流序列）；`EngineContainer` 两处 prune 同构孪生收敛 `_prune_gate_once`（日志文案逐字节不变）；`setup_ws_external` / `envscan` 改用 `envfile.replace_or_append` / `envfile.fingerprint`。
- 代码门禁范围扩到 `examples/`：`ruff check` / `ruff format --check` 的路径面加入 `examples`（CI、pre-commit、`scripts/quality_gate.py`、`docs/testing.md` 同步），示例代码漂移不再静默；`examples/**` 只放行 RUF001/002/003（全角标点是中文示例的写作约定），其余规则与 `src` 同标准。`mypy src` 仍不含 `examples`。
- `/help` 渲染面（列表版 / 详情版 / 未知命令建议）自 `cli/interactive.py` 拆到 `cli/help_view.py`：纯展示模块，注册与派发仍在 `interactive.py`，`/help` 输出逐字不变。
- `sandbox_decision` 退出鸭子解析（A54 ③，行为保持型）：`EngineContainer.create_run_context` 把 `SandboxDecision` **模型本身**写进 `metadata`（不再 `model_dump()` 降级成裸 dict），`AgentLoop._bound_container_workdir` 改用 `SandboxDecision.model_validate(...)` 取 `effective_backend`，形状不合法仍是 `None`（不猜）。落盘侧不变——`RunSnapshot.model_dump(mode="json")` 把模型降级成等价 dict，读回经同一校验。

### Added

- **聚合层元数据缓存**（Epic 66 / 66.1）：`providers/metadata_cache.py::ProviderMetadataCache`——`SwitchableProvider` /
  `ProviderChain` / `RoutingProvider` / `KeyRotatingProvider` 的 `get_metadata()` 走进程内 LRU（默认 64 条，
  活跃指针变化时显式 `invalidate`），带 `hits` / `misses` / `hit_rate` 观测面。
- **技能匹配预计算与结果缓存**（66.2 / 66.3）：`skills/skill_catalog.py` 的 `SkillMatchCache`（LRU 32）与
  `SkillMatchIndex`（按技能库指纹缓存，指纹 = 逐技能 `meta.yaml` / `SKILL.md` 的 `(mtime_ns, size)` 摘要）；
  打分与排序口径逐字不变，M 技能 × N prompt 时 `store.parse()` 从 M×N 降到 M。
- **provider SDK 延迟导入**（66.5）：`import heagent` 后 `openai` / `anthropic` 均不在 `sys.modules`，
  冷启动省下两个 SDK 的导入代价（判据 = 干净子进程的比值基准，`-m benchmark`）。
- **技能包索引期只读一次 entry**（66.4）：`SkillCatalog._index_package` 复用首次解析结果，单包 `scan()` 的
  entry 读取 2 次 → 1 次。
- **统一输入验证框架**（Epic 67 / 67.1）：`pub/validation.py`（`Rule` 链 + `collect_issues` / `validate` +
  结构化 `InputValidationError`）；首个接入点 = 配置写入守卫 `config/write.py::guard_reason`，对外原因文案逐字不变。
- **工具执行审计面**（67.2）：`pub/audit.py` 追加式 JSONL（`ts` / `operator` / `tool` / 脱敏 `args` / `status` /
  `duration_ms` / `error_kind`）+ `heagent audit list|export|verify`；写入 fail-soft，不影响工具执行。
- **敏感操作留痕（哈希链）**（67.3）：会话删除 / 技能删除归档 / 网页配置写入三类操作落 `prev` / `digest` 链，
  `heagent audit verify` 报首个断链行（含行号与原因）。
- **密钥轮换提醒与 keyring 读取**（67.4 / 67.5）：`KEY_ROTATION_REMIND_DAYS`（默认 90，0 关闭）在启动期按
  `key_rotation.json` 的首次观测日期告警；`KEYRING_ENABLED=true` 时密钥解析（`Settings.secret()` 唯一收敛点）
  先查系统 keyring 再回退字段值，缺 `keyring` 包只告警一次。
- **端点安全覆盖表 + 沙箱逃逸向量**（67.7 / 67.8）：`tests/network/test_endpoint_security.py` 以
  `transport_routes.json` 为真源做集合相等断言；`tests/test_sandbox_escape.py` 覆盖 7 个攻击向量
  （3 例需 docker，标 `integration`）。
- **依赖漏洞扫描报告导出**（67.6）：CI `lint` job 的 `pip-audit` 改 `--strict -r requirements.lock --format json
  --output pip-audit.json` 并上传 artifact；本地 `python scripts/quality_gate.py --with-audit` 跑同一命令。
- **依赖锁定**（67.10）：`requirements.lock`（102 行）+ `scripts/lock_requirements.py`（`--check` 验生成幂等）。
- **文档一键构建与 Pages 部署**（Epic 68 / 68.1 / 68.3）：`scripts/build_docs.py`（`mkdocs build --strict` +
  版本注入 + 缺 mkdocs 的安装诊断）、`.github/workflows/docs.yml`（默认分支 push 构建后发布 Pages）。
- **公开 API docstring 判据**（68.2）：`tests/test_api_docstrings.py` 覆盖 12 个核心模块，99 处缺失补到 0；
  入口层（`cli/`、`gui/`）不在范围内。
- **异常层次与统一错误码**（Epic 69 / 69.1–69.3）：`pub/exceptions.py` 三层结构（根 → 6 个分类 → 具体异常），
  每个类带 `code` / `description` / `suggestion`，`error_catalog()` 与 `error_code_of()` 可程序化解析；
  `docs/errors.md` 第二节的码表由测试与代码逐条比对。收编 3 个原先游离在层次外的异常
  （`InputValidationError` / `McpSdkMissingError` / `FactCompactConflictError`）⇒ 框架异常 **29** 类。
- **benchmark job 去掉 `--benchmark-only`**（Epic 66 收口）：该旗标只跑使用 `benchmark` fixture 的用例，
  会把「比值型」性能判据（技能匹配提速 >30%、冷启动省 >20%）整片跳过；现在 `-m benchmark` 内的普通用例照跑。

- **结构化日志**（Epic 65 / R13）：`LOG_FORMAT=json` 时日志行改为单行 JSON——`timestamp`（带本地时区偏移、毫秒）/ `level` / `logger` / `message`，`extra=` 注入落 `context`，异常落 `exc_info`；实现单点 `pub/log_config.py`，CLI（stderr+文件）/ GUI（文件）/ HTTP（复用 CLI）三个装配点共用。默认 `text`，与历史输出逐字一致（`runtime_stats` 的按行解析不受影响）；非法取值在加载期失败（`Literal` 校验）。
- **调试模式**（`DEBUG_MODE=true`）：日志级别强制 `DEBUG`（打开既有的入参与中间量插桩），CLI 错误出口在既有三段之后追加 `Traceback (DEBUG_MODE=true):` 段；无异常在飞时不追加假 traceback。默认关，不改任何安全面。
- **性能分析脚本** `scripts/profile_run.py`：标准库 `cProfile` 剖面任意模块或脚本（`--` 之后参数原样透传），报告含按 `tottime` 排的热点函数与按 `cumtime` 排的调用表，默认落 `.heagent/tmp/profile-<时间戳>.txt`；目标崩溃仍留报告，`SystemExit` 如实转成退出码。
- **开发容器** `.devcontainer/`：Python 3.11 基础镜像 + `postCreateCommand` 安装 `.[dev,gui,http]` 与 pre-commit 钩子，转发 9101/9201/9301 三条 listener 默认端口（由 `tests/test_devcontainer_contract.py` 钉住与 `Settings` 默认值一致）。
- **CI 门禁一致性契约** `tests/test_ci_gate_parity.py`：本地 7 门 ↔ CI job 的显式映射（加门不接线即红）、PR 触发面与分支过滤守卫、integration 仅 `workflow_dispatch`、`release` 失败摘要存在性。
- **PostToolUse hook 的 stdout 进对话上下文**（活动台账 A53）：非空 stdout 以 `[PostToolUse hook output]` 附注追加到工具结果——不改工具正文、不落成用户消息（hook 输出不获得用户指令权重），注入点在 ledger 记账之后（幂等缓存只存原始工具输出）；预算为单条 ≤2000 / 单次调用累计 ≤4000 字符，超限打显式截断标记。
- **重启后的运行事件回放**（活动台账 A35）：`EVENTS_ROLLOUT_ENABLED=true` 时 `GET /api/runs/<id>/events` 在进程内无该记录时从 `<项目根>/.heagent/runs/<id>/rollout.jsonl` 一次性回放（响应头 `x-heagent-replay: rollout`，支持 `Last-Event-ID`），旧 run 在页面刷新后不再只剩 404。回放是粗粒度的且如实标注：rollout 不记工具输出原文、不记文本增量（最终答案仍完整）。
- **全局级 MCP 注入签名入口**（活动台账 A36）：`<用户 home>/.heagent/injection_signatures.json` 现已**真的加载**，与项目级合并（全局作底、同名 `pattern` 项目级覆盖），坏条目报错带来源；此前该文件只触发一条「被忽略」告警。
- `tests/test_architecture_contracts.py::test_source_files_stay_under_the_line_ceiling`：`src/heagent/**/*.py` 单文件 ≤1000 行的常驻门禁（超限点名文件与行数）。Epic 62 的「单文件均低于 1000 行」Outcome 此前只有手工 `wc -l` 记账、无判据。
- web_search 内建工具（Epic 61）：按主题检索发现新 URL。引擎可插拔（`WEB_SEARCH_ENGINE`，默认 Tavily）；无密钥工具常在、调用显性报错（`WEB_SEARCH_API_KEY`）；条数/摘要/title/url/汇总四层确定性预算 + `guard_content` 注入围栏；dreamer 与主 loop 同面开放。
- `RunStore.close_stale_running`：把陈旧 running 快照收尾为 FAILED（崩溃进程遗留的 running 不再污染统计；`updated_at` 保持末次真实活动时刻，不回填时钟）。已接线：新 run 启动时自动触发一次（去重），阈值 `RUN_STALE_IDLE_HOURS`（默认 6h，0=禁用）。

### Security

- `KEYRING_ENABLED` 进 `EXCLUSION_GROUPS.credentials`（网页控制台不可远程改）；审计 `args` 脱敏复用
  `pub/safe_logging`；`pip-audit --strict` 对高危依赖**阻塞** CI（报告作为 artifact 留证）。

### Fixed

- `.github/workflows/docs.yml` 部署触发分支补 `master`：原 `if` 只认 `master` / `main`，而本仓默认分支是
  `feat/module-integration`（`ci.yml` 也把它列为一等分支）⇒ 日常推送下 Pages 部署会**静默不触发**；
  同步给 `mkdocs.yml` 补 `site_url`。
- `RoutingProvider.get_metadata()` 每个叶 provider 只取一次元数据（原 model / streaming / tools 各取一次，
  同一次组装里重复构造 3 次）；四个聚合层现在都能注入共享缓存实例。

- `ProviderChain` / `KeyRotatingProvider` / `SwitchableProvider` 的 `send` 不再持锁跨网络 I/O（与 stream 同口径：锁内快照索引，调用不持锁），并发 LLM 调用不再被串行化。
- `RunStore.build_run_tree` 改为单次线程卸载批量读取、只校验 `context`，万级快照下运行树查询不再逐个解析整份快照。
- 池内回退纳入 404 model 不可用：失效档位由池内兄弟模型接管（判据 `is_pool_fallback_error`；同步覆盖 OpenAI 兼容端点的 "does not exist" 措辞）。

## [0.9.0] - 2026-11-11

### Changed（破坏性）

- **斜杠命令硬改名**：`/route` → `/model`（路由池档位切换），`/model` → `/provider`（provider 切换）。
  两个旧名**都不注册、无别名** —— 输入旧名不会报错，会被当作普通 prompt 交给 `AgentLoop`
  （静默多花一次 LLM 调用）。迁移时把脚本与笔记里的 `/route` 改成 `/model`、旧 `/model` 改成 `/provider`。
- **`config/catalog.py` 拆为子包**：1350 行单文件 → `config/catalog/` 9 个文件（最大 307 行）。
  公共名 `heagent.config.catalog` 与 `__all__` 的 34 项**零变化**，子模块属内部实现细节。

### Added

- **契约基线第四份** `tests/contract_baselines/transport_errors.json`：35 个错误码的
  `status` / `code` / `keys`，配套「错误码只增不减」（INV-8）与信封键集冻结守卫。
- **WS 路由进快照**：`transport_routes.json` 从 21 条增至 25 条，补上 `/api/runs/ws`、
  `/api/runs/{run_id}/ws`、`/api/cli/ws`、`/api/notifications/ws`。
- `scripts/contract_snapshot.py --print --only <kind>`：打印当前快照、不落盘、不比对。
- **文档构建严格门**：新增 `mkdocs.yml`，CI 的 `lint` job 加 `mkdocs build --strict` step（不新建 job）。
- **发布契约断言** `tests/test_release_workflow_contract.py`：release job 的触发面 / `environment: release` /
  `id-token: write`、job 数恒 8，以及**版本号单一真源**（`__version__` == `pyproject.toml`，
  HEAD 带 `v*` tag 时 tag 必须等于版本）。
- **传输层零文档 URL 守卫** `tests/network/test_transport_no_doc_links.py`：`src/heagent/network/**`
  的字符串常量不得出现 `/docs/`、`mkdocs`、`readthedocs`。
- `deep-research` 技能：特定主题深度调研。
- WS 连接首帧 `hello` 下发服务器版本。

### Fixed

- 契约基线的描述措辞跟上第四份快照（`scripts/quality_gate.py` 第 0 门注释、`tests/test_contract_baselines.py` docstring）。

### 未回填说明

**0.9.0 之前的历史版本未逐条回填**：本文件 2026-11-11 才建立，早期版本的发布日期与条目分类无法从仓库
可靠重建（记错日期或臆造分类比留白更糟）。需要追溯时用 git 历史，它才是那些版本的权威记录：

```bash
git log v0.3.0..HEAD --oneline          # 自最后一个 tag 起的全部提交
git log --oneline --grep="!:"           # 破坏性变更
git log --oneline --grep="^feat"        # 新特性
```
