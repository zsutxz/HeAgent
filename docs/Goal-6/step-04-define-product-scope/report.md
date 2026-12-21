# Goal-6 · Step 04 增量范围提案（2026-12-16）

## 产品范围

消除账本与一次性任务重复执行，验证容器启动和双根持久化，统一 Cron 行为，恢复历史性能比较并分离手动测试与发布意图。 [PRD](../prd-audit-remediation/prd-audit-remediation.md) 逐项定义验收、假设、非目标和待定决策。来源为 [全项目审查报告](../../audit/audit-2026-12-16.md)。

## 有序 Epic 提案

在 E84–E87 之后追加 [E88](../tickets/epic-88-audit-remediation/epic-88-audit-remediation.md)，覆盖 [brief](../brief.md) 的 R13–R22。E87 已完成，其成本取舍不是本次整改的技术前置，因此按表序追加且不声明阻塞依赖。未改原审批结果。

## 范围核对

审查编号逐一映射为十个目标，覆盖 P1 四项、P2 四项、P3 两项。建议采用 CLI 镜像默认关闭监听、显式选择发布的方案。维持 `refined: false`，不提前拆故事。待 Step 04 批准后进入 Step 05。
