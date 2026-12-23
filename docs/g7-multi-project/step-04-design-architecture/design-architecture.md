# Goal-7 架构设计核对

[架构设计](../architecture-multi-project/architecture-multi-project.md)基于[需求简报](../brief.md)及[PRD](../prd-multi-project/prd-multi-project.md)。后续凡涉及 G7-01 至 G8-05 的 Epic，均在 `sources:` 引用 `docs/g7-multi-project/architecture-multi-project/architecture-multi-project.md`，并按实际覆盖范围引用以下决策。此表映射路线图范围，不预设 Epic 数量。

| 范围 | 共享决策编号（前缀 `G7-ADR-`） | 验收 |
| --- | --- | --- |
| G7-01 选择项目 | 001、002、003 | AC01、AC03 |
| G7-02 会话归属 | 002、003、004 | AC01 |
| G7-03 执行目录 | 002、004 | AC02、AC03 |
| G7-04 规则诊断 | 006 | AC04 |
| G7-05 并发反馈 | 002、003、005 | AC05 |
| G8-01 最近任务 | 007 | AC06 |
| G8-02 运行详情 | 007 | AC06、AC07 |
| G8-03 保存位置 | 002、003、008 | AC09、AC10 |
| G8-04 重连补收 | 008、009 | AC09 至 AC11 |
| G8-05 异常状态 | 003、009 | AC08、AC11 |

## 设计取舍与证据

- `ws_protocol.py` 的 `WsAckFrame` 和 `WsErrorFrame` 使用严格字段。`ws_commands.py` 在同一提交连接逐条等待命令完成。暂不引入回显字段，按连接关联待确认命令。代价是单条连接等待确认期间不能再提交。任务取得运行 ID 后仍可并行执行。
- `cli/http_console.py` 在项目运行时解析会话，`cli/ws_project_adapter.py` 保留运行 ID 和状态。客户端视图映射与服务端实际会话必须通过同一运行交叉核对。
- `tools/sandbox/process.py` 优先选取会话工作区。补测时需同时检查原项目失效且会话目录仍在的情况。此处是待验证路径，尚未判定实现已满足。
- `context/loader.py` 已有文件预算结果，`rules_command.py` 现有规则行不包含分层项目文件。单独投影便于保持既有启停逻辑和提示词不变。

## 核对结论

九条决策已明确模块依赖、接口、不变量、失败处理、兼容与验证方式，覆盖 R01 至 R18。手机端交付清单，无需访问客户端仓库。服务端仍需核对 Windows 和真实沙箱证据。原多项目及新增历史恢复范围的 Epic 均须挂同一架构。旧快照兼容、按项目隔离、恢复去重与零新增调用需各自验证。本步未修改票树。

## 追加 CLI 范围核对

E94 的 `sources` 继续引用 [架构主文档](../architecture-multi-project/architecture-multi-project.md)，补充 PRD。G7-ADR-010、011 分别固定 AC12、AC13 的模块归属、接口、输入状态、不变量、失败处理、回归与回滚路径。CLI 交互循环与词表中的模型主循环分开表述，无新领域词条。未改票树。
