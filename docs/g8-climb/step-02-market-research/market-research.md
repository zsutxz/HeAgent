# G8 `g8-climb` Step 02 市场与代码现状调研

- 调研日期：2026-12-25
- 证据范围：本仓库源码、配置和测试
- 外部网页调研：未使用，外部资料不属于本轮必要证据
- 说明：两次只读子会话在 15 次迭代内未返回报告。宿主按契约补做只读核查。未能由源码确认的内容统一标记为 gap。

## 需求总结

Step 01 已确认的目标是提升 HeAgent 源码中的执行隔离、运行级临时目录生命周期、子代理和 Cron 的权限与可观测性、并发控制、取消传播及资源回收。现状调研表明，项目已经具备部分运行级 SandboxSession、Cron 运行租约、父子 run 关联、角色工具白名单、日志脱敏和分层 HTTP 在途限制，但尚未证明这些能力已经形成统一的运行上下文、权限边界、来源链和底层资源预算。

最重要的事实是，Docker 当前每条 Shell 命令启动一次 `docker run --rm`，Docker 不可用时会回退到 Passthrough。该现状与 Step 01 已确认的“安全隔离能力不足时拒绝整个运行”不一致，属于高优先级需求冲突，需在 Step 03 定稿时明确修复边界。

## 事实与证据

### 1. Sandbox、Docker 与临时目录

| 事实 | 证据 | 对决策的影响 |
|---|---|---|
| Sandbox 会话目录按 `run_id` 创建并复用 | `src/heagent/tools/sandbox/session.py:36-83, 253-267`，`sandbox_sessions_root`、`sandbox_session_dir`、`get_or_create_session` | 支持 D09 的运行级目录根，现有实现可作为基础 |
| 会话可跨命令保存 cwd | `session.py:86-90, 120`，`SandboxSession` | 支持跨 Shell 的会话状态复用 |
| 正常结束可删除或保留目录 | `session.py:244-247`、`engine/container.py:564-575` | 已有 D10 的正常清理入口，但保留策略仍是开关 |
| 孤儿目录由启动时 housekeeping 按保留期回收 | `engine/container.py:564-569` | 支持延迟回收方向，需核实扫描和占用判断 |
| 目录路径防路径遍历和符号链接锚定 | `session.py:59-82` | 支持安全路径边界 |
| Docker 使用一次性容器和 `--rm` | `docker.py:352-373` | Docker `/tmp` 不能跨容器调用共享，需运行级挂载 |
| Docker 默认使用指定网络、非 root、cap-drop、memory 和 pids 限制 | `docker.py:315-373` | 存在部分底层隔离和资源限制 |
| Docker 进程超时或取消会 kill、inspect、等待或 fallback rm | `docker.py:400-464, 712-750` | 已有终止链，但未证明所有资源均可确认回收 |
| Docker daemon 不可用时回退 Passthrough | `docker.py:656-663` | 与 D08 的“隔离失败拒绝整个运行”直接冲突 |
| `cpu_seconds` 没有被假装映射为 Docker CPU 时间 | `docker.py:20-22` | 资源限制能力存在明确缺口，不能作为已实现能力 |
| Sandbox 会话工作区默认关闭 | `config/__init__.py:383-389`、`engine/container.py:549-561` | 运行级目录能力并非所有运行默认启用 |
| sandbox 目录保留期配置默认 7 天 | `config/__init__.py:389` | 仅能证明存在配置，尚未证明清理全链路有效 |

### 2. 子代理、权限和父子关联

| 事实 | 证据 | 对决策的影响 |
|---|---|---|
| `RoleSpec` 有工具白名单、黑名单、最大迭代和元数据 | `src/heagent/pub/roles.py:27-44` | 支持 D11 的最小权限基础，但没有写入路径、网络或 Sandbox 字段 |
| 角色未知时显式返回错误 | `roles.py:56-66`、`tools/builtins/subagent.py:169-183` | 角色校验已有实现，之前的 Unknown role 会失败而不是静默注册 |
| 内置 coder 可使用 file_write 和 shell | `roles.py:213-227` | 默认 coder 权限宽，不能证明符合最小写入范围 |
| planner 仅有读取和搜索工具 | `roles.py:216-221` | 已存在只读角色样式，可作为权限扩展参考 |
| 子 Agent 使用 `parent_run_id` 建立父子树 | `agent/delegation.py:46-84`、`agent/loop.py:681`、`engine/context.py:71` | 支持父子运行关联 |
| 子 Agent 有 role 记录和事件记录基础 | `agent/run_lifecycle.py:486`、`events/protocol.py:126-198` | 支持来源和角色观测的部分基础 |
| `task_parallel` 单次调用上限为 8 | `tools/builtins/subagent.py:233-267` | 只有批次上限，未证明全局并发预算或排队机制 |
| 子代理工具通过运行时回调委派 | `tools/builtins/subagent.py:61-149, 208-280` | 权限和资源控制的核心入口在运行时回调，需继续核查具体实现 |

### 3. Cron 调度、租约和状态

| 事实 | 证据 | 对决策的影响 |
|---|---|---|
| Cron 保存 `active_runs`、开始时间、完成状态、错误和成功时间 | `src/heagent/cron/jobs.py:49-63` | 支持活动运行与状态观测 |
| `start_run` 登记 run_id 并刷新活动租约 | `jobs.py:149-165` | 支持 Cron 运行独立 ID 和租约 |
| `touch_run` 只续租仍在集合中的运行 | `jobs.py:181-190` | 迟到心跳不会重新登记旧运行 |
| `finish_run` 按运行 ID收尾并保留终态 | `jobs.py:192-219` | 支持部分生命周期一致性 |
| Cron 调度为每次执行创建独立 run context | `scheduler.py:149-184` | 支持独立运行 ID |
| Cron 事件包含 job_id、schedule 和 run_id | `scheduler.py:180-197, 224-227` | 支持 job 到 run 的部分关联 |
| Cron 有租约续期和失败记录 | `scheduler.py:185-203, 303-318` | 支持执行期存活判断 |
| Scheduler 停止会取消在途任务并有 bounded wait | `scheduler.py:67-105` | 支持有限等待，但不等于所有子进程均被终止 |
| 同一任务的并发、错过触发和补跑策略未由本次源码核查完整确认 | 现有 `scheduler.py`、`jobs.py` 只证明租约和活动集合 | D12、D13 仍需在 Step 03 以事实为依据定稿，当前属于 gap |
| Cron 注册时冻结权限和完整用户来源链未由现有字段证明 | `CronJob` 字段和 `scheduler.py` metadata 主要含 job_id、cron | D12 的目标尚未实现证据 |

### 4. 并发、取消、事件和脱敏

| 事实 | 证据 | 对决策的影响 |
|---|---|---|
| HTTP 服务有每项目及服务级在途运行限制 | `config/__init__.py:440-441`、`network/http_server/config.py:38-40`、`network/http_server/service.py:107, 244` | 存在逻辑运行额度，但不是统一子代理/Cron/容器资源预算 |
| 取消入口调用同一个 `service.cancel_run` | `network/http_server/service.py:329-349`、`network/ws_commands.py:138-212` | 主运行取消已有协议入口 |
| HTTP 取消有超时日志和终态处理 | `service.py:329-349, 449-469`，`tests/network/test_http_run_service.py:414-445` | 支持部分 D14，但未证明 Docker 和所有子代理传播 |
| Docker `CancelledError` 会进入 kill/reap | `docker.py:748-750` | 支持工具级取消处理 |
| 事件协议有 run_id、iteration、tool、target、details | `events/protocol.py:126-198` | 支持运行级事件关联 |
| rollout 按 run_id 分片写入 | `events/sink.py:59-121` | 支持单 run 事件持久化 |
| 观察者对事件载荷做启发式脱敏并吞掉日志设施故障 | `engine/observability.py:106-140` | 支持 D16 的增强观测降级，但脱敏不是安全边界 |
| `redact_secrets` 失败返回 `[redaction error]`，不回吐原文 | `pub/safe_logging.py:167-204` | 支持日志脱敏失败的 fail-closed 方向 |
| 当前没有由本次证据证明统一的 CPU、内存、容器、临时空间全局预算 | `docker.py:315-326` 和 HTTP 配置只覆盖局部限制 | D15 仍是目标边界，不是现状能力 |

### 5. 测试与验证环境

| 事实 | 证据 | 对决策的影响 |
|---|---|---|
| 已有 Sandbox、Docker、Cron、事件和取消测试 | `tests/network/test_ws_cancel_run.py`、`test_http_run_service.py`、`test_notification_cron_e2e.py`、`tests/test_web_fetch.py` 及相关 Sandbox 测试 | 可复用现有测试基础 |
| 已有 HTTP 运行取消、服务关闭和终态测试 | `tests/network/test_http_run_service.py:414-445, 676-838` | D14 有部分自动化证据 |
| 已有跨项目在途运行限制测试 | `tests/network/test_g7_run_routing.py:119-152`、`test_http_console_sessions.py:405-426` | 只覆盖 HTTP 项目级额度 |
| Docker daemon、Windows 真实 Shell、真实 Cron 和长时高并发环境未由本轮执行证明可用 | 当前环境证据不足 | 必须列为外部验证缺口 |

## 反证与限制

1. **Docker 回退反证**。`DockerRunner.run()` 在 daemon 不可用时明确调用 `PassthroughRunner()`。这反驳了“隔离失败时整个运行拒绝”的现状假设。
2. **权限范围反证**。`coder` 角色的工具白名单包含 `file_write` 和 `shell`，但 `RoleSpec` 没有写入路径白名单或网络权限字段。现有角色校验不等于最小文件写入权限。
3. **并发范围限制**。`task_parallel` 的 8 是单次输入数量上限，不是全局并发预算。HTTP 的在途限制只覆盖 HTTP run，不覆盖所有子代理、Cron、Docker 进程和临时空间。
4. **来源链限制**。Cron 事件有 job_id、schedule 和 run_id，现有证据没有证明用户、注册身份、调度实例、父运行和子代理 ID 能形成完整持久来源链。
5. **取消范围限制**。当前证据证明 HTTP 运行和 Docker 命令有取消路径，不能证明父运行取消会可靠终止所有子代理、Shell、Docker 容器和派生工具。
6. **清理范围限制**。SandboxSession 有正常关闭和启动时孤儿回收说明，但本轮没有验证占用判断、清理失败标记、回收结果确认和安全元数据分离。
7. **来源范围限制**。本轮不使用外部网页资料，市场、规范和第三方实现对比未做。对于本项目源码优化，仓库内一手证据足够识别主要缺口，外部对比仍是 gap。

## 决策驱动因素

| 因素 | 证据结论 | 会改变的决策 |
|---|---|---|
| 隔离失败行为 | Docker 当前回退 Passthrough | D08 需优先转为代码约束，不能沿用静默降级 |
| 运行目录基础 | 已有 per-run SandboxSession 和 housekeeping | D09、D10 可复用既有目录和清理入口 |
| 子代理权限 | 有角色工具白名单，但无路径、网络和 Sandbox 能力字段 | D11 需要扩展运行时权限表达，不能只增加角色名称 |
| Cron 状态 | 有活动租约和 run_id，但来源链、注册权限、重叠策略证据不足 | D12、D13 需先补现状核查和明确兼容行为 |
| 取消 | HTTP、Cron stop 和 Docker 各有局部取消链 | D14 需要统一运行归属和回收确认，不能只改单个后端 |
| 并发 | HTTP 层有额度，子代理只有批次上限 | D15 需要区分逻辑运行额度与底层资源额度 |
| 观测 | 事件 run_id、rollout 分片和启发式脱敏已有 | D16、D17 可采用增量字段和兼容默认，但不能把日志当安全边界 |
| 验证 | 已有局部测试，缺跨环境和长时证据 | D05 需要逐层自动化测试并标记外部环境缺口 |

## 证据缺口

以下内容无法由本轮源码和现有测试确认，明确保留为 gap。

- Docker、Firejail、WinJob 在目标部署环境的真实隔离和终止行为。
- Docker daemon 不可用时是否允许某些非安全工具继续执行的产品边界。当前代码确实回退 Passthrough，但与本目标决策冲突。
- 临时目录占用判断、崩溃后残留回收的实际扫描与锁语义。
- Cron 注册权限冻结、错过触发、重叠执行和补跑策略的完整实现证据。
- 用户、Cron 注册任务、调度实例、run、子代理的完整来源链持久化。
- 子代理写入路径、网络、持久会话和特权操作的显式授权机制。
- 统一全局并发预算及 CPU、内存、容器、临时空间的跨运行计数。
- 取消跨子代理、Shell、容器、工具的传播完成度，以及回收确认语义。
- 固定取消宽限期和异常目录生命周期上限的参数依据。
- Docker daemon、Cron 服务、真实 Windows/Linux Shell 和长时高并发环境的实机证据。
- 本轮两次只读委派超过迭代限制，未产生可采信的子会话报告。宿主证据已覆盖可直接核查部分，其余按 gap 保留。

## 调研结论

Step 01 的 9 组待查事实均已得到带路径的答案或显式 gap。现有实现能够支撑增量改造，但 Docker 回退、子代理写入权限、Cron 来源链、统一并发和取消传播是关键缺口。Step 02 完成，下一步进入 Step 03 需求定稿。