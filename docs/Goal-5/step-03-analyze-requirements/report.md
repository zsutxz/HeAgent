# Step 03 · 需求分析（analyze-requirements）

- goal：`Goal-5`（崩溃后续跑：run 自动恢复）
- 执行角色：`bmad-agent-analyst`
- 输入：`brief.md`（F1–F7 / A1–A3 / R1–R9）、`step-01-market-research/report.md`、`step-02-brainstorm-options/report.md`（S1/S2 + M1–M6）
- 说明：首个 Step 03 子会话在取证阶段超迭代上限（`Exceeded 15 iterations`）未回报；宿主亲自核完 6 条代码事实后，以「事实给定 + 只读两份文档」的收窄任务重跑，一次通过。

## 取证结论

- **① 返回值形态**：`close_stale_runs_once` 签名 `-> int`（`src/heagent/engine/container.py:295`，末尾 `return len(closed)`），src 内唯一调用点 `src/heagent/agent/run_lifecycle.py:171`，既有断言 `tests/test_run_store_stale_running.py:292/294/304/333` 是 `== 1 / == 0` ⇒ **推翻 Step 02 D2 的前提「返回值已是 `list[str]`」**；要拿到 id 必须拓宽返回形态（同步 4 处断言）或改注入回调。
- **② 收尾即清场**：收尾写 FAILED 并删心跳（`src/heagent/engine/store.py:223-289` 的 `mark_terminal` + `_remove_heartbeat`）⇒ M2「二段扫只吃 sweep 产出、不重扫盘」成立，且是**唯一**可行路径。
- **③ resume 的落盘语义**：`build_resume_state` 不设 `session_base`（`src/heagent/agent/resume_runtime.py:47-56`）⇒ `persist_and_cache`（`run_lifecycle.py:329-350`）走 `session.save(..., base=None)` = **整份覆盖 last-write-wins**（`src/heagent/context/session.py:529-583`），落盘前还会 `_complete_tool_transactions` 截断未完成工具事务 ⇒ 不是「重复追加」，而是**覆盖**（崩溃窗口内其它入口的追加会丢）。
- **④ 工具侧已有幂等底牌**：`f"{run_id}:{call.id}"` 缓存（`src/heagent/agent/tool_execution.py:221`），COMPLETED 命中直接返缓存不执行（`:253-261`），租约 120s / 40s 续租（`:55-56`）⇒ **推翻「整轮重放必然重复执行工具」的悲观前提**；残余风险 = 记录过期被 prune 后才真跑。在途信号 = assistant 带 `tool_calls`（`src/heagent/pub/types.py:93`）且其后无对应 tool 结果。
- **⑤ 触发点**：src 内 `close_stale_runs_once` 仅 `run_lifecycle.py:171` 一处，落在「本进程首个新 run 的初始化路径」，`_runs_stale_closed` 单闸去重 ⇒ **不存在「进程启动即扫」**；文档措辞必须是「首个新 run 启动」。
- **⑥ 取消终态**：沿用 Step 01 的 F5（`RunStatus` 三档、无 CANCELLED；HTTP 层取消只在内存）⇒ R9 取消侧记 **gap**，本 goal 只做「已被取代 + 旁路标记」。
- 总判：M1–M6 与 S1/S2 骨架成立，仅需三处修订——返回值拓宽、在途证据的兜底归 ledger、resume 覆盖 session 进 gap。

## 需求简报

- **目标**：在主循环新增一条默认关闭、首期「只报不跑」的崩溃后续跑策略，使陈旧 run 在**三信号全真且无在途工具证据**时被可见地重放到最近轮边界。
- **非目标**：
  1. 不解决多进程 claim/租约（跨进程仍只靠既有文件锁 `container.py:378` + 心跳）。
  2. 不追求无人介入（目标是「省一次人工点击 + 必须看得见续了什么」）。
  3. 不动编排层崩溃语义（`engine/workflow_runner.py:134-150` 保持现状，同仓两种语义并存并在文档写明）。
  4. 不提供工具级幂等白名单、不新增 `RunStatus.CANCELLED`、不改快照格式与 `SCHEMA_VERSION`。
  5. 不在本 goal 内修 resume 的会话覆盖缺陷（只登记）。
- **干系人**：① 运维/单机长期用户；② CLI / GUI / HTTP-WS 消费方（看 `run_started.details` 与状态）；③ 架构与事件守卫（`tests/test_architecture_contracts.py`、事件黄金测试）；④ Step 05/06（架构与票树）。
- **约束**：
  - 架构红线：`engine` 不得反向依赖 `agent`（判据 `FORBIDDEN_RUNTIME_IMPORTS`）；跨模块数据走 `pub/types.py` 模型。
  - 契约 M1–M6：M1 关时逐字零变化｜M2 收尾点一次求值、只吃 sweep 产出｜M3 重放起点三件可见｜M4 五不动｜M5 不复活 + 失败回落 + 1 次上限｜M6 二次确认 + 进程内单闸、不引入 claim。
  - 配置面：`RUN_AUTO_RESUME_ENABLED=false` + `RUN_AUTO_RESUME_MODE=off|report|resume`（默认 `off`，首期 `report`）；上限写常数不设键。

## 验收标准

- `AC1` 开关关闭（默认）时收尾集合、日志、终态与 `error` 文案与今天逐字一致，且无 run 被续跑｜`R2`｜`M1`
- `AC2` 三信号组合全覆盖：仅全真分支进入续跑路径，其余按现状写 FAILED｜`R1`｜`M2`
- `AC3` 续跑对象只来自本次 sweep 产出（构造「已写 FAILED 且删心跳」的盘面仍能取到对象）｜`R1`｜`M2`
- `AC4` 在途工具证据默认拒放行，跳过原因进 `metadata` + 一条日志｜`R5`｜`M2`
- `AC5` 重放起点三件齐备：`run_started.details.trigger="auto"` + `RunContext.metadata["resumed_from_iteration"]` + 一条 `run_auto_resume` WARNING｜`R5`｜`M3`
- `AC6` 契约零破坏：无新增 `RunEventKind`、`SCHEMA_VERSION` 不变、未挪用 `run_resumed`、`RunStatus` 仍三档、旧快照夹具加载续跑通过｜`R6`,`R8`｜`M4`
- `AC7` 已被新 run 取代或带旁路取消标记的 run 不被续跑｜`R9`｜`M5`
- `AC8` 续跑自身失败写 FAILED 且 `error` 前缀 `auto-resume attempted:`，上限 1 次/进程启动、不进重试循环｜`R4`｜`M5`
- `AC9` 单一执行者：投递前二次 `load` 确认 + 进程内「已续集合」；单进程两扫描器用例只有一个进入续跑｜`R3`｜`M6`
- `AC10` **ledger 兜底口径**：工具不重跑靠既有幂等缓存；仅当记录已丢（120s 租约过期或被 prune）才真执行——该残余风险在日志与文档明写，不承诺工具级幂等｜`R5`｜`M3`（跨进程「记录已丢」分支无法单测覆盖 ⇒ gap）
- `AC11` **resume 覆盖风险**：`session.save(base=None)` 为整份覆盖并截断未完成工具事务，可能覆盖崩溃窗口内其它入口的追加；首期在文档显式声明并登记 `open-items.md`，本 goal 不修｜`R8`｜`M4`（gap）
- `AC12` `report` 档产出可续清单（`run_id` + 重放起点 + 在途证据标注）且零执行；`off` 时不构造扫描器、不新增日志行｜`R5`｜`M3`

## 工作拆分建议（story 粒度，供 Step 04/06）

- `S1` 配置面：新增 `RUN_AUTO_RESUME_ENABLED` + `RUN_AUTO_RESUME_MODE`（`off|report|resume`，默认 `off`）+ 上限常数；交付 config 键、`.env.example`、`docs/frame/config.md`｜依赖 无｜可并行｜小
- `S2` sweep 产出形态：`close_stale_runs_once` 返回 `list[str]`（或等价回调），同步 `tests/test_run_store_stale_running.py` 4 处断言｜依赖 无（与 S1 并行）｜可并行｜中（判据面最硬，建议最先落地）
- `S3` 可续判定器：三信号 + 在途证据配对判据纯函数化，落 agent 层｜依赖 `S2`｜后置｜中
- `S4` 扫描器与投递：`report|resume` 两档共用扫描器、后台 task 投递 `resume()`、进程内单闸 + 二次 `load` 确认｜依赖 `S1`,`S3`｜后置｜中
- `S5` 可见性与回落：`details.trigger="auto"`、`metadata["resumed_from_iteration"]`、`run_auto_resume` WARNING、失败 `error` 前缀、1 次上限｜依赖 `S4`｜部分可与 `S3` 并行｜小
- `S6` 收口：判据补齐（三信号表 / 在途两例 / 取代例 / provider 抛错例 / 两扫描器例 / 旧快照夹具）+ 事件黄金测试 + `tests/network/test_ws_event_contract.py` + 两条 gap 登记｜依赖 全部｜串行｜小

## 开放问题与竞争解释

- **O1 返回值拓宽 vs 回调注入**
  - A（拓宽 `list[str]`）：改动集中、断言可达；代价 = 4 处既有断言同步、语义从「计数」变「清单」。
  - B（注入回调/收集器）：不动返回契约、engine 侧零导入；代价 = 需在装配层造缝，且回调仍是同一份 `closed` 集合。
  - 默认：**A**；裁决方 = Step 05（若断言面被其它 lane 占用则转 B）。
- **O2 `report` 档「必须能看见」的兑现场所**
  - A（仅日志 + `metadata`）：零暴露面改动，守「三处改动」预算。
  - B（`/api/runs` 增字段）：可被前端消费；代价 = 动 HTTP/WS 暴露面与契约快照。
  - 默认：首期 **A**；B 记「后续增强」不立项。裁决方 = 用户（Step 05 报代价）。
- **O3 resume 覆盖 session 是否本 goal 内修**
  - A（不修，只登记）：守范围；代价 = `resume` 档开启即承接该缺陷。
  - B（补 `session_base` / 改追加语义）：根治；代价 = 触碰 `context/session.py` 的 `base is None` 语义与工具事务截断不变量，跨模块、判据面大。
  - 默认：**A**（AC11 + `open-items.md`），B 另立票。裁决方 = 用户。
- **O4 在途证据门「默认拒放行」的命中率代价**
  - A（默认拒）：最保守，但「工具执行期崩溃」这一最典型窗口被排除，可能近乎不触发。
  - B（默认放行 + ledger 兜底）：覆盖率优先，残余是记录已丢时的真重放。
  - 默认：**A**；Step 05 可要求先量「在途窗口占比」再定。裁决方 = Step 05。
- **O5 R3 多进程并发验收 vs 不引入 claim**
  - A（降级为「单进程内唯一」，多进程双跑记 `open-items.md`）：零新文件类型、不碰 `prune`。
  - B（最小旁路 `.claim`）：解掉双跑；代价 = 新增文件类型 + `prune` 补覆盖 + R8 边界裁定。
  - 默认：**A**（M6 已定）；B 仅在用户要求保留多进程验收时升为必须。裁决方 = 用户。
