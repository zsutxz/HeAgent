# goal 进度：Goal-5

- 目标：崩溃后续跑：run 自动恢复（引擎评估自研补齐项）
- Initiative：Goal-5（goal 目录本身即 initiative 根，Step 04 写定）
- 状态：in-progress
- 当前步骤：step-07-implement-story（`pr-1` 已收口：80.1 / 80.2 `built`；下一批 `pr-2` = 80.3）

## 步骤状态

| 步骤 | 名称 | 状态 | 产物 |
|---|---|---|---|
| 01 | market-research | completed（2026-11-29） | `step-01-market-research/report.md`；`brief.md` 的「总结的需求」已写入 |
| 02 | brainstorm-options | completed（2026-11-29，轮 0 → 轮 1 → 收敛轮均落盘；待答问题清零） | `step-02-brainstorm-options/report.md`（D1–D6 + 短名单 S1/S2 + 契约 M1–M6 + 默认口径表 + 交叉裁决点） |
| 03 | analyze-requirements | completed（2026-11-29） | `step-03-analyze-requirements/report.md`（6 条取证结论 + AC1–AC12 + 工作拆分 S1–S6 + 开放问题 O1–O5） |
| 04 | define-product-scope | completed（approved 2026-11-29） | `prd-crash-auto-resume/prd-crash-auto-resume.md` + `brief.md`「目标与产出」+ `tickets/`（1 个 epic：E80） |
| 05 | design-architecture | completed（2026-11-29） | `architecture-crash-auto-resume/architecture-crash-auto-resume.md`（7 AD / 7 INV / 接口形状 / 5 条刻意留开）；E80 `sources:` 已采纳 |
| 06 | refine-stories | completed（approved 2026-11-29） | `step-06-refine-stories/report.md` + E80 Requirements R1–R8 + `tickets/epic-80-crash-auto-resume/tickets/tickets.toml`（6 entry） |
| 07 | implement-story | in-progress（`pr-1` = 80.1 + 80.2 已 `built` 并收口；待 `pr-2` 80.3） | 两份 plan：`story-e80-s01-sweep-list-str-plan.md`、`story-e80-s02-enabled-mode-plan.md` |

## Epic 与 entry（Step 06 后维护，状态抄自 `tickets.py status`）

- E80 `epic-80-crash-auto-resume`：`counts {total: 6, built: 2, planned: 4}`（80.1 / 80.2 已 `built`）；epic 容器 `in-progress`、`refined: true`、`next_id: 7`
- `unpinned_after` / `undeclared_after` / `order_conflict` 全空，`problems` 无
- 批次：`pr-1` = 80.1 + 80.2（**已完成**）→ `pr-2` = 80.3 → `pr-3` = 80.4 → `pr-4` = 80.5 + 80.6（后者 `hitl: true`）

## 决策日志（追加式，只增不改）

- 2026-11-29 `new-goal` 建骨架（goal=`Goal-5`；脚本只接受小写 id，建后按 Goal-4 既有命名口径改名为 `docs/Goal-5`；`docs/current` 置 `Goal-5`）
- 2026-11-29 **宿主裁定（本 goal 的选题）**：`todo/solutions/引擎切换评估.md` 结论是「主循环与工作流编排两层都不换」，其唯一未立项的可执行项是「自研补齐建议」第一条 = 主循环崩溃后自动续跑 ⇒ 本 goal 主题定为「崩溃后续跑：run 自动恢复」，不做引擎迁移。
- 2026-11-29 Step 01 完成：子会话缺 `web_search`/`web_fetch`（实测 `web_search` 报「检索请求超时」），市场综述按 gap 返回；宿主用 `web_fetch` 抓 LangChain 文档站 `.md` 端点补外部出处（`langgraph/persistence.md`、`langgraph/checkpointers.md`，访问 2026-11-29），并逐条复核子会话给的代码行号：修正 1 处（陈旧收尾调用是 `run_lifecycle.py:171`，非 170），闭合 2 处缺口（`resume` 路径发 `run_started` 而非 `run_resumed`；`enable_file_locks` 默认 `True`）。报告 `## 需求总结` 已写进 `brief.md`。
- 2026-11-29 **用户裁决（原话）**「按推荐」⇒ Step 02 复合问题取 **A**（主循环新增默认关的可选自动续跑策略，不动编排层）、立场 `Creative Partner`、技法批次 Pre-mortem → 最小可行契约。
- 2026-11-29 Step 02 轮 1 完成（Pre-mortem 发散）：6 条方向 D1 收尾内部分支 / D2 收尾后二段扫 / D3 在途工具证据门 / D4 独立短阈值 / D5 只报不跑 / D6 run 级 claim；淘汰 4 类违约束想法（新增 kind、挪用 `run_resumed`、新增 `RunStatus` 值、快照加必填字段）；排序 `D2 > D3 > D5 > D6 > D1 > D4`。宿主复核 D6 的两条代码前提：`RunStore.list_runs` 只 glob `*.json`（`store.py:179`）、`prune` 现只覆盖 `*.json`/`*.json.lock`/产物目录/无主锁（`store.py:294-307`）。**停在此处等主追问答复**，不注册 cron。
- 2026-11-29 **用户裁决（原话）**「按默认」⇒ 主追问取保守一侧（省一次点击但必须可见），直接进收敛轮：短名单 S1 = D2+D3+D5、S2 = `report` 档；D1（engine→agent 注入缝）与 D4（短阈值）淘汰；契约 M1–M6 + 五不动 + 7 条默认处置定稿。
- 2026-11-29 Step 03 完成：首个 Step 03 子会话在取证阶段超迭代上限（`Exceeded 15 iterations`）未回报 ⇒ 宿主亲自核完 6 条代码事实（`close_stale_runs_once -> int`、收尾即清场、`session.save(base=None)` 覆盖、`run_id:call.id` 工具幂等缓存、唯一调用点、取消态不可判），再以「事实给定」的收窄任务重跑通过。产出 AC1–AC12 / S1–S6 / O1–O5。
- 2026-11-29 Step 04 完成：PRD 7 节 + 信封 `R1–R8` / Constraints 5 / Done when 5 / Boundaries 4 / Notes 6 条 `Decision:` + 单 epic `E80 epic-80-crash-auto-resume`（`refined: false`）。票树实测：`epics` 1 条、`counts.total=0`、`unpinned_after`/`undeclared_after`/`order_conflict` 全空、无 `problems`。
- 2026-11-29 **用户裁决（原话）**「同意」⇒ **Step 04 审批门放行**（PRD + 信封 R1–R8 + 单 epic E80 确认），并授权按「先呈报提交信息与文件清单、再提交票树」的流程入库。
- 2026-11-29 **用户裁决（原话）**「确认」⇒ 已提交 `06eb8c06 docs(goal-5): 立项主循环崩溃后续跑并落 PRD 与 E80 单 epic`（10 文件 / +679）。
- 2026-11-29 Step 05 完成：spine 落 `architecture-crash-auto-resume/`（AD-80-1…7 / INV-1…7 / 接口形状 / 5 条刻意留开），E80 `sources:` 已采纳。核心裁决 = 判定器与扫描器住 agent 层、engine 只改返回形态（守 `engine ↛ agent` 红线）。
- 2026-11-29 Step 06 完成（待审批）：E80 写定 Requirements `R1–R8`（与信封 1:1）+ `refined: true`；拆 6 条 entry（80.1–80.6），`counts {total: 6, planned: 6}`、`problems` 无、三项依赖检查全空。**踩坑**：entry 表名是 `[[entry]]`（不是 `[[ticket]]`）、`after` 取兄弟整数 id（不是 `80.1`），写错时 `status` 静默读回 0 条。
- 2026-11-29 Step 06 的五条本步裁决已写进 epic Notes：取消态旁路标记只读不写（`metadata["cancelled"]`）、不拆观测票、两配置键进白名单（`whitelist()` 56 → 58，`tests/test_config_catalog.py:384` 实测为 56）、契约守卫落新文件 `tests/test_auto_resume_contract.py`、拆 6 条。
- 2026-11-29 **用户裁决（原话）**「同意」⇒ **Step 06 规划审批门放行**（E80 Requirements R1–R8 + 6 条 entry 确认），按「先呈报提交信息与文件清单、再提交」的流程入库；下一步 Step 07 批次 `pr-1` 起跑。
- 2026-11-29 **用户裁决（原话）**「同意」（第二次）⇒ 已提交 `a2ff97e2 docs(goal-5): 落 E80 架构 spine 与 6 条 entry 细化`（6 文件 / +331 −13）。Step 01–06 全部落盘并入库，下一动作 = Step 07 `pr-1`。
- 2026-11-29 **Step 07 `pr-1` 收口（80.1）**：`close_stale_runs_once()` 返回 `list[str]`（短路/异常 `[]`、成功 `closed`，日志与 store 侧零改动）；判据 `tests/test_run_store_stale_running.py` 19 passed（用例数不变）。entry 级收口审查 R1 通过 + R2 四条注入反证全红（`return []` / 顺序反转 / 重复两次 / INFO 文案改写）；当轮落改 L1–L3：种子改「2 条陈旧 running + 1 条已 FAILED」+ `caplog` 钉汇总 INFO 文案 ⇒ 发现序/去重/不含历史 FAILED/文案逐字四条都有牙。M1（「另一进程仍得 `[]`」并发窗口 overclaim）不改冻结 Intent，去向 = 80.6 的两条 gap。
- 2026-11-29 **Step 07 `pr-1` 收口（80.2）**：`Settings` 增 `run_auto_resume_enabled=False` / `run_auto_resume_mode=Literal[off,report,resume]=off`；白名单加独立组 `auto_resume`（`whitelist()` 56 → 58）、`.env.example` 与 `docs/frame/config.md` 各补两行。判据 `tests/test_config_catalog.py` 61 passed（新增 1 例：两键可写 + 默认关 + `Literal` 派生 enum 写入口守卫）；R2 两条注入反证全红（计数 58 → 56、mode 默认改 `report`）。归一化（`enabled=False ⇒ off`）按 Step 06 派活留在 80.3，plan 已记三条下游约束（80.3 补 `effective_mode` 判据、锁定常数名 `AUTO_RESUME_MAX_PER_PROCESS`、80.6 顺手补 `run_stale_idle_hours` 进配置表）。

## 交接块（下一轮入口）

- 下一条：**80.3 E80-S03**（epic `epic-80-crash-auto-resume`，批次 `pr-2`）——可续判定器 + 扫描器 + 后台投递接线；`pr-1` 两条已 `built` 并提交
- 票树实测（2026-11-29）：E80 `counts {total: 6, built: 2, planned: 4}`；`unpinned_after` / `undeclared_after` / `order_conflict` 全空；`problems` 无；`longest_remaining_chain` = `80.3 → 80.4 → 80.5`
- 必读：`story-e80-s01-…-plan.md` 与 `story-e80-s02-…-plan.md`（两份都含「收口审查」段的注入反证表与下游约束）· epic 文件 · `architecture-crash-auto-resume/architecture-crash-auto-resume.md`（AD-80-1…7 / INV-1…7 / 接口形状）· `step-06-refine-stories/report.md`
- 未关闭的门：无（`pr-1` 无 checkpoint / hitl）；Step 08 放行门在全部 entry `built` 之后
- 本轮结论：① `close_stale_runs_once() -> list[str]`（80.3 直接消费清单）；② 配置面两键已落、默认关，归一化留 80.3 且必须补 `effective_mode(enabled=False, mode="resume") == "off"` 判据；③ 常数名锁定 `AUTO_RESUME_MAX_PER_PROCESS`；④ 判据基线：`test_run_store_stale_running.py` 19 passed、`test_config_catalog.py` 61 passed、`whitelist()` = 58
- 宿主上下文水位：**高**（判据：本会话已收口 2 条 entry + 已跑 ≥3 轮门禁 + 收到 2 份长审查回复 + 1 份并行实现回报；建议动作 = `/clear` 或另开会话后 `/loop next` 起 80.3，交接块已自足；但不停、不等）
