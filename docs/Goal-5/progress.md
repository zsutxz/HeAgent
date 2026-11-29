# goal 进度：Goal-5

- 目标：崩溃后续跑：run 自动恢复（引擎评估自研补齐项）
- Initiative：Goal-5（goal 目录本身即 initiative 根，Step 04 写定）
- 状态：in-progress
- 当前步骤：step-07-implement-story（`pr-1` = 80.1/80.2、`pr-2` = 80.3 均已 `built` 并提交；下一批 `pr-3` = 80.4）

## 步骤状态

| 步骤 | 名称 | 状态 | 产物 |
|---|---|---|---|
| 01 | market-research | completed（2026-11-29） | `step-01-market-research/report.md`；`brief.md` 的「总结的需求」已写入 |
| 02 | brainstorm-options | completed（2026-11-29，轮 0 → 轮 1 → 收敛轮均落盘；待答问题清零） | `step-02-brainstorm-options/report.md`（D1–D6 + 短名单 S1/S2 + 契约 M1–M6 + 默认口径表 + 交叉裁决点） |
| 03 | analyze-requirements | completed（2026-11-29） | `step-03-analyze-requirements/report.md`（6 条取证结论 + AC1–AC12 + 工作拆分 S1–S6 + 开放问题 O1–O5） |
| 04 | define-product-scope | completed（approved 2026-11-29） | `prd-crash-auto-resume/prd-crash-auto-resume.md` + `brief.md`「目标与产出」+ `tickets/`（1 个 epic：E80） |
| 05 | design-architecture | completed（2026-11-29） | `architecture-crash-auto-resume/architecture-crash-auto-resume.md`（7 AD / 7 INV / 接口形状 / 5 条刻意留开）；E80 `sources:` 已采纳 |
| 06 | refine-stories | completed（approved 2026-11-29） | `step-06-refine-stories/report.md` + E80 Requirements R1–R8 + `tickets/epic-80-crash-auto-resume/tickets/tickets.toml`（6 entry） |
| 07 | implement-story | in-progress（`pr-1` 80.1+80.2、`pr-2` 80.3 已 `built` 并收口；待 `pr-3` 80.4） | 三份 plan：`story-e80-s01-…`、`story-e80-s02-…`、`story-e80-s03-auto-resume-scanner-plan.md` |

## Epic 与 entry（Step 06 后维护，状态抄自 `tickets.py status`）

- E80 `epic-80-crash-auto-resume`：`counts {total: 6, built: 3, planned: 3}`（80.1 / 80.2 / 80.3 已 `built`）；epic 容器 `in-progress`、`refined: true`、`next_id: 7`
- `unpinned_after` / `undeclared_after` / `order_conflict` 全空，`problems` 无
- 批次：`pr-1` = 80.1 + 80.2（**已完成**）→ `pr-2` = 80.3（**已完成**）→ `pr-3` = 80.4 → `pr-4` = 80.5 + 80.6（后者 `hitl: true`）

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
- 2026-11-29 **Step 07 `pr-2` 收口（80.3）**：新增 `agent/auto_resume.py`（`effective_mode` / `judge_auto_resume` 纯函数 / `AutoResumeScanner` 两入口 / `AUTO_RESUME_MAX_PER_PROCESS=1` / `clone_loop_for_resume`）+ `pub/types.py` 三模型 + `init_new_run` 后台投递接线（`_schedule_auto_resume` 同步、不 await、异常降级）。判据 34 passed（judge 19 + scan 15）、架构/agent loop/契约基线 153 passed、`contract_snapshot --check` 五份 `[OK]`。entry 级收口审查「有条件通过」，三项当轮落改：① 补接线正面判据（原 32 例下把 `mode` 写死 `off` 仍全绿）② 补同轮多 call 部分配对在途例 ③ **订正 epic Notes 的取消态 Decision**（原文「缺失/假值按不可续」会让 R2/R8 恒不触发；订正为「真值即拒、缺失/假值即放行」，与 R6/80.4 一致）。顺手补 `clone_loop_for_resume` 的 `delegation_depth` / `subagent_announcer`。注入反证 3 条全红、复原逐字节相同。越界一项已接受：`tests/fixtures/contract_baselines/exception_types.json` 由机器派生重生成（新增类必插一条）。

## 交接块（下一轮入口）

- 下一条：**80.4 E80-S04**（epic `epic-80-crash-auto-resume`，批次 `pr-3`）——重放起点可见性与失败回落
- 票树实测（2026-11-29）：E80 `counts {total: 6, built: 3, planned: 3}`；`unpinned_after` / `undeclared_after` / `order_conflict` 全空；`problems` 无；`longest_remaining_chain` = `80.4 → 80.5`
- 必读：`story-e80-s03-auto-resume-scanner-plan.md`（含「收口审查」段的注入反证表 + **留给 80.4 的接线点清单**）· epic 文件（含 80.3 订正的取消态 Decision）· spine AD-80-7 / INV-5
- 未关闭的门：无；Step 08 放行门在全部 entry `built` 之后
- 本轮结论：① 判定/扫描住 `agent/auto_resume.py`，续跑资格只认 sweep 清单（无二次扫盘）；② 生效档位唯一求值点 `effective_mode(config)`（`enabled=False ⇒ off`，坏值 ⇒ off）；③ 进程内已续集合是**模块级** `_ATTEMPTED_RUN_IDS`，`tests/conftest.py` 有 autouse 逐例清理；④ 80.4 待接线点：`run_lifecycle.py:168` 的 `resume_details` 加 `trigger="auto"`、`resume_runtime.build_resume_state` 写 `metadata["resumed_from_iteration"]`、`auto_resume._resume_all` 成功分支补 `run_auto_resume` WARNING、失败分支 `error` 前缀 `auto-resume attempted:`、`superseded_by` 真算落点在 `scan_once` 之前（守 INV-3，只作否决信号）
- 宿主上下文水位：**高**（判据：本会话已收口 3 条 entry + 已跑 ≥5 轮门禁 + 3 份长审查回复；建议动作 = 提交后 `/clear` 或另开会话再 `/loop next` 起 80.4；不停、不等）
