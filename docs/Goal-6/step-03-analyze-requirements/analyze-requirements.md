# G6 E89 需求定稿核验 · 2026-12-19

## 需求总结

用户可以跨项目复用 Markdown 规则，在项目中覆盖同路径规则，并通过 `/rules` 核对模型实际收到哪些规则。第一期 R23–R26 覆盖常驻规则与诊断，第二期 R27–R30 覆盖条件激活、逐条启停及双项目验证。两期各项均为交付必需。

依据为 [增量说明](../brief.md) 与 [E89](../tickets/epic-89-context-rules/epic-89-context-rules.md)。旧调研及选项报告仅作为历史材料。未见专项访谈，减轻重复输入属于产品假设。

## 信封

- R23 发现两个目录的规则。来源为 [PRD R23](../prd-context-rules/prd-context-rules.md#r23)，对应 E89 R1。
- R24 稳定合并并隔离异常文件。来源为 [PRD R24](../prd-context-rules/prd-context-rules.md#r24)，对应 E89 R2。
- R25 常驻规则按预算自动刷新。来源为 [PRD R25](../prd-context-rules/prd-context-rules.md#r25)，对应 E89 R3。
- R26 用 /rules 核对实际状态。来源为 [PRD R26](../prd-context-rules/prd-context-rules.md#r26)，对应 E89 R4。
- R27 解析 paths 并按文件操作激活。来源为 [PRD R27](../prd-context-rules/prd-context-rules.md#r27)，对应 E89 R5。
- R28 在同一请求内动态注入。来源为 [PRD R28](../prd-context-rules/prd-context-rules.md#r28)，对应 E89 R6。
- R29 控制单条规则并解释冲突。来源为 [PRD R29](../prd-context-rules/prd-context-rules.md#r29)，对应 E89 R7。
- R30 端到端验证与用户文档。来源为 [PRD R30](../prd-context-rules/prd-context-rules.md#r30)，对应 E89 R8。

保留原有分层上下文顺序及预算。规则不授予工具权限，不执行 YAML 标签，不读取根外目标，不改写用户规则，不推断自然语言语义冲突。两期均须通过对应验证，保留 E84–E88 的验收记录。

## 开放问题

同路径项目文件无效时建议隔离并保留遮蔽，避免意外启用系统版。若改为回退，需要修改覆盖判据及诊断。请求取消时建议清除请求内触发状态，注入以实际进入模型输入为准。跨请求重试会破坏隔离。

## 验收与门 A

PRD 已核对八项来源及可观察结果，原 brief 全文逐字保留。`tickets.py status docs/Goal-6` 在步骤前后均返回 E84–E89 共 6 个 Epic，39 条票。`epics.toml` 前后 SHA-256 均为 `46d6624c4382d16fa0b727bf095fe99cd1e2c1b7bf0f196c1f454a5e00abd6e8`。

Step 03 要求总数为 0，实测 6，未通过。建议仅对本次增量采用既有 Epic 不变且新增为 0 的判据。该调整待用户授权，门 A 未放行。

## 复验

2026-12-19 用户原话「同意,继续auto」。仅 G6 本次 Step 03 按零新增验收。原 brief 字节保留，清单哈希不变，E84–E89 共 39 条票。auto 模式自动放行（门 A，brief.md a0c9b6fa，prd-context-rules/prd-context-rules.md dea84c87，R23–R30，按两期范围进入架构）。
