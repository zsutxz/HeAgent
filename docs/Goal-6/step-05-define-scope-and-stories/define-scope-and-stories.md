# E89 切分与细化复核

## 05a 边界

保留已有 E89，覆盖 R23–R30，无跨 Epic 依赖。D01–D02 让提示词和诊断共享加载结果，D03 统一来源与覆盖，D04 统一预算，D05 管理路径触发，D06 隔离工作区并保护诊断信息。两期共享这些接缝，保留完整双项目验收。六个 Epic 均可读，信封可追溯，未报 problems。没有新建 Epic，保留既有细化内容。

## Epic 细化

保留已细化的 E89，R1–R8 依次对应父 R23–R30。两期均须交付，沿用原 Outcome 和 Done when。按 PRD 建议，项目规则异常时保留同路径遮蔽，取消时清除请求内状态。内部函数与测试夹具由各计划决定。

## Story 拆分

89.1–89.4 依次验证发现、合并、预算和诊断，可演示常驻规则与实际输入核对。89.5–89.8 验证路径匹配、动态注入、启停与双项目集成。按既有 after 单链分八批，各批独占 `tests/test_context_rules.py`。具体文件见 [清单](../tickets/epic-89-context-rules/entries.toml)。

## 宿主验收

按 HEAD 逐项核对原字段，保留稳定编号、单项目标和验证命令。八次 find 均返回对应本地需求，未决问题为空。八组均有写集。status 未报 problems、unpinned_after、undeclared_after 或 order_conflict，next 仅列 89.1。临时副本自检和差异检查通过。上轮把父编号写入 Story 的错误及直接索引可选字段导致的误报已纠正。

## Epic 细化

2026-12-19 复核。E89 已细化，保留两期交付、R1–R8 对应父 R23–R30、Outcome 与 Done when。`190f119b` 的三项配置检查通过，加入 `CONTEXT_RULES_SYSTEM_ENABLED` 后三项失败。配置示例与分组属于 R1 的开关交付，现有边界足以覆盖。

## Story 拆分

E89-S01 的 `write_set` 在发现模块、配置定义和发现测试之外增加 `.env.example` 与 `src/heagent/config/catalog/groups.py`。两处均由本条独占维护。计划同步标注两处交付与三项补充检查。保持原发现验证及系统规则默认关闭行为。providers 和 dig 单独核实。

| 条目 | 验证范围 | 前置 |
|---|---|---|
| 89.1 | discovery | 无 |
| 89.2 | merge | 89.1 |
| 89.3 | prompt | 89.2 |
| 89.4 | command | 89.3 |
| 89.5 | paths | 89.4 |
| 89.6 | runtime | 89.5 |
| 89.7 | controls | 89.6 |
| 89.8 | 全套上下文测试 | 89.7 |

八条保留编号、表序、需求映射、并行组、风险与检查点。无未决问题。
