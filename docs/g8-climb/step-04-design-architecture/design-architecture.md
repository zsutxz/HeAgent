# G8 `climb` Step 04 架构设计

## 设计总结

架构沿现有 `RunContext`、`EngineContainer`、`SandboxSession`、`RoleSpec`、Cron 租约和事件协议扩展，新增运行上下文、授权快照、资源登记和取消协调四个小接口。Docker、Cron、子代理和 HTTP 不各自维护一套运行状态。

## 架构 Spine

详细架构位于 [`architecture-climb/architecture-climb.md`](../architecture-climb/architecture-climb.md)。核心路径如下：

```text
入口 → RunContext → PolicyEngine / SandboxSession / ResourceRegistry / Events
工具 → PolicyEngine → ResourceRegistry → Sandbox backend → release → EventSink
取消 → CancelCoordinator → 子运行/工具/进程/容器 → reap confirmation → terminal event
```

## 稳定决策

- **AD-C01**：以 `RunContext` 作为唯一运行上下文，统一 run ID、父子关系、来源、取消和资源句柄。
- **AD-C02**：安全隔离要求启用时，后端不可用或能力不明必须拒绝整个运行。Passthrough 只允许明确声明的非隔离模式。
- **AD-C03**：父运行拥有临时目录根，子代理和 Cron 使用授权子目录，父运行最终清理。
- **AD-C04**：使用不可变 `ExecutionGrant`，子代理只能缩小权限，不能通过任务文本扩大工具、网络、写入和特权能力。
- **AD-C05**：Cron 保存注册时权限快照和来源根，触发时创建独立运行，默认不重叠。
- **AD-C06**：使用 `CancelCoordinator` 按运行树集中传播取消，宽限后调用后端强制终止并确认回收。
- **AD-C07**：使用 `ResourceRegistry` 分层登记逻辑运行名额和底层资源，先观测再启用准入拒绝。
- **AD-C08**：复用版本化事件 `details` 增加来源、角色、资源和回收信息，旧消费者忽略未知字段。

## 接口、不变量与验证

- `RunContext` 负责不可变运行身份和安全必需上下文。缺失时拒绝启动。测试覆盖旧入口、父子关系和缺失字段。
- `ExecutionGrant` 负责最小权限和路径授权。子授权只能缩小。测试覆盖工具、网络、路径和特权矩阵。
- `SandboxSession` 负责 per-run 目录、跨 Shell cwd、授权子目录和待回收状态。测试覆盖遍历、链接、跨运行和清理失败。
- `ResourceRegistry` 负责准入、心跳、释放和孤儿恢复。测试覆盖超额、嵌套、释放和异常回收。
- `CancelCoordinator` 负责运行树取消、宽限、强制终止和结果确认。测试覆盖 HTTP、WS、子代理、Shell、Docker 和独立 Cron。
- `RunEvent` 负责类型化、脱敏、持久化和兼容回放。测试覆盖 JSONL、CLI、WS、Cron 和旧消费者。

2026-12-26 增量复核 AD-C02。引擎装配和只读查询不依赖本地安装 Firejail。新建、恢复及执行时按所需隔离能力准入。缺失能力不能授权宿主执行，拒绝路径要验证宿主命令零调用。保留既有 Firejail 实现，排除专项开发和实测。

真实 Docker、WinJob、Cron、Windows/Linux Shell、CPU/内存限制和长时负载不能由单元测试完全覆盖，需作为集成或外部证据记录。

## 迁移、回滚与边界

先增加适配器和类型化字段，再接入目录授权、权限快照、取消协调和资源登记。资源先观测后准入，事件字段保持可选。现有局部取消、HTTP 限额和旧 Cron 文件继续由适配器读取。无法建立安全快照时拒绝执行。详细迁移顺序、回滚路径和刻意留开参数见架构正文。

## Epic 挂接

Step 05 的 `sources:` 必须引用架构正文的 AD-C01–AD-C08。运行上下文、目录、隔离引用 AD-C01–C03。权限和 Cron 引用 AD-C04–C05。取消和资源引用 AD-C06–C07。事件和兼容引用 AD-C08。跨边界 epic 必须列出全部相关决策。

## 当前限制

本架构报告由宿主依据已批准需求、Step 02 证据和源码接缝落盘。架构子会话超过迭代上限，未返回可采信报告。取消宽限期、回收周期、资源默认值和平台终止细节仍刻意留开，需在实现和验证前确定。
