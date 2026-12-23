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

2026-12-20 门 05b 补充。全量回归发现白名单计数仍为 63。用户批准将 `tests/test_config_catalog.py` 归入 89.1 独占写集。保留所有键必须存在的检查，核对新增键、上下文分组及精确计数 64。其余七条写集与全部验收命令不变。

2026-12-20 门 05b 补充。按 framework §4.1 和用户确认，将 `tests/test_architecture_contracts.py` 和 `docs/frame/cli.md` 归入 89.4 写集，分别核对 `rules_command` 的 CLI 布局契约和职责说明。其他七条未使用这两处。八条目标、验证命令、依赖及并行组均不变。

2026-12-20 用户确认 89.4 同步维护内置命令表 `tests/test_slash_help.py` 和 `README.md`、`docs/faq.md` 两处命令清单。用 `/help rules` 的详情测试和文档注册契约验证命令可发现性。

## Epic 细化

2026-12-20 E89 增量 05b 沿用父 R23–30、本地 R1–8、Outcome 和四项完成条件。三审发现恢复入口超出 S06 写集，按 D03–06 补切，不变更 05a。保留无规则行为、关闭来源隔离和项目异常文件遮蔽。每项先补证据，仅修正确认的偏差。

## Story 拆分

四条均无人工门，逐条执行 `entries.toml` 的 verify。每条新测试同时回归 `tests/test_context_rules.py` 和 `tests/test_context_loader.py`。

| 编号 | 前置 | 风险 | 对照项 | 测试文件 |
|---|---|---|---|---|
| 89.9 | 89.8 | 高 | F01、05、06 最终字节 | test_context_rules_budget.py |
| 89.10 | 89.8 | 高 | F03 与关闭来源，核对持久化文件 | test_context_rules_controls.py |
| 89.11 | 89.9、89.10 | 中 | F07、08、11、12 与读取一致性 | test_context_rules_paths.py |
| 89.12 | 89.11 | 高 | F02、04、09、10、13 恢复、清窗与单份规则 | test_context_rules_lifecycle.py 及 test_agent_loop.py |

前两条只共享只读回归输入，独占写集可并行。后两条依序收口，回到原三审报告核实全部候选后再做回顾。

### 05b 增量复核

E89 的 Outcome、Done when 和 R1–R8 保持不变。四条修复分三批，均无人工门或额外检查点。89.12 要区分路径事件只消费一次和同一请求后续轮次保留一份规则，取消及新请求不继承激活状态。

`tickets.py` 对 `bug` 强制细化，即使清单写了 `refine = false`。89.9、89.10 当前在 `ready_to_refine`，先逐条复现并明确验收，再以 `next` 确认是否可开工。89.11 和 89.12 的 `waiting_on` 分别为 `[9, 10]` 和 `[11]`，与表内前置一致。复核时逐条比对等待对象，并独立检查异常阻塞、漂移及未决问题。

# E88 增量复核（2026-12-21）

## Epic 细化

沿 Goal-6 brief R31 → E88 R11 → 88.13 核对，无 unknown。维持 Step 05a 原 E88 边界。验收覆盖并发隔离、目录失效拒绝执行及 Android 切换验证。

Decision: 2026-12-21 executor.py 无会话时直接调用 handler，原生 Docker、Firejail、WinJob 仅有会话时绑定。扩展写集覆盖上述路径，保留专用沙箱语义。

## Story 拆分

E88-S13 编号连续、标题匹配、目标单一。88.13 为 bug、high，hitl=false，after=[]，无前置冲突，covers 为 R11。project-cwd 组仅此一条，写集见 entries.toml。pytest 新增并发测试及 sandbox、docker、ws_project_adapter 回归为判据。票树未报告缺陷或依赖冲突。

## Epic 细化

R31 → E88 R11。无专用会话仍返回空会话绑定，保持 executor 契约。原生后端依次选会话、显式运行项目、原配置。

## Story 拆分

88.13 仍为唯一在做项，无前置和未决事项。project-cwd 组增加 path_safety.py 及 test_sandbox.py、test_coverage_sandbox.py 两处进程替身，保留原验证并补跑 test_engine_p0。

## Epic 细化（2026-12-22 E88 增量）

R12 对应既有 R32。保持 E88 边界和原验收，补齐上游失败提示在 SSE、WS 和详情的一致性验收。三审 F01 与 F02 同属运行记录的终态顺序约束，超出 S14 写集。

## Story 拆分（E88 增量）

88.15 在 88.14 后实施。演示窗口恰满时保留文本、只发送一次终态再结束，迟到发布不覆盖错误码，真实溢出保留背压恢复。验收命令、独占路径与并行组见 E88 清单末条。无开放问题。

## Epic 细化（E88 订阅登记）

延续 R12 / R32 和现有验收。F03 与 F04 同源，处理登记到首次读取期间的事件归属。S15 写集未含两种发送路径，需追加条目。

## Story 拆分（E88 订阅登记）

88.16 在 88.15 后实施。演示 SSE 与 WS 窗口 1、2 在登记和首次消费之间追加事件仍连续、无重复，真实溢出仍可恢复。见 entries.toml 末条命令和写集，无未决问题。

## Epic 细化（E88 F05）

保留既有边界和 Outcome。R12 对应 R32，补充首次消费前断开时的资源回收验收。2026-12-23 按用户授权决定由响应生命周期负责幂等释放，保留现有重放与背压行为。

## Story 拆分（E88 F05）

88.17 承接 88.16。演示限额为 1 时发送响应头失败或取消，登记与待重放快照归零，下一次登记成功。同步订正三审所列游标注释。验收命令和独占写集见 E88 清单末条。无未决事项。
