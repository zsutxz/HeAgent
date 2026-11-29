# goal 进度：Goal-5

- 目标：崩溃后续跑：run 自动恢复（引擎评估自研补齐项）
- Initiative：Goal-5（goal 目录本身即 initiative 根，Step 04 写定）
- 状态：in-progress
- 当前步骤：step-07-implement-story（80.1–80.6 已 `built`；**80.7 带 `hitl`，需人操作真机承兑** ⇒ 停在门前；80.8 待开工）

## 步骤状态

| 步骤 | 名称 | 状态 | 产物 |
|---|---|---|---|
| 01 | market-research | completed（2026-11-29） | `step-01-market-research/report.md`；`brief.md` 的「总结的需求」已写入 |
| 02 | brainstorm-options | completed（2026-11-29，轮 0 → 轮 1 → 收敛轮均落盘；待答问题清零） | `step-02-brainstorm-options/report.md`（D1–D6 + 短名单 S1/S2 + 契约 M1–M6 + 默认口径表 + 交叉裁决点） |
| 03 | analyze-requirements | completed（2026-11-29） | `step-03-analyze-requirements/report.md`（6 条取证结论 + AC1–AC12 + 工作拆分 S1–S6 + 开放问题 O1–O5） |
| 04 | define-product-scope | completed（approved 2026-11-29） | `prd-crash-auto-resume/prd-crash-auto-resume.md` + `brief.md`「目标与产出」+ `tickets/`（1 个 epic：E80） |
| 05 | design-architecture | completed（2026-11-29） | `architecture-crash-auto-resume/architecture-crash-auto-resume.md`（7 AD / 7 INV / 接口形状 / 5 条刻意留开）；E80 `sources:` 已采纳 |
| 06 | refine-stories | completed（approved 2026-11-29） | `step-06-refine-stories/report.md` + E80 Requirements R1–R8 + `tickets/epic-80-crash-auto-resume/tickets/tickets.toml`（6 entry） |
| 07 | implement-story | in-progress（80.1–80.6 已 `built` 并收口；**80.7 `hitl` 待人工真机承兑**；80.8 已追加待开工） | 六份 plan：`story-e80-s01-…` … `-s06-doc-sync-gap-registry-plan.md` |

## Epic 与 entry（Step 06 后维护，状态抄自 `tickets.py status`）

- E80 `epic-80-crash-auto-resume`：`counts {total: 8, review: 6, planned: 2}`（80.1–80.6 已 `built`；剩 80.7 `hitl` 与 80.8）；epic 容器 `in-progress`、`refined: true`、`next_id: 9`
- `unpinned_after` / `undeclared_after` / `order_conflict` 全空，`problems` 无
- 批次：`pr-1` 80.1+80.2、`pr-2` 80.3、`pr-3` 80.4、`pr-4` 80.5、`pr-5` 80.6（**均已完成**）→ 剩 **80.7**（`hitl: true`，**需人操作**，不进批）与 **80.8**（`pr-6`，可 `auto` 跑）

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
- 2026-11-29 **Step 07 `pr-3` 收口（80.4）**：三处可见性落地 —— resume 分支 `run_started.details.trigger="auto"`（既有 `resume: true` 并存）、快照 `metadata["resumed_from_iteration"]`、一条 `run_auto_resume` WARNING；`on_run_failed` 按同一标记加 `error` 前缀 `auto-resume attempted:`（唯一落点，默认关逐字不变）。判据 `tests/test_auto_resume_visibility.py` 12 passed（三件套 + 架构 + agent loop + session resume + stale = 164 passed）。entry 级收口审查「有条件通过」：① 修掉标记持久污染（终态 checkpoint 前 `_clear_auto_resume_mark`，保留 `resumed_from_iteration`）② 补 `save` vs `checkpoint` 判据（写标记只能动两条 metadata、`error` 仍 `interrupted:`、心跳仍缺）③ `superseded_by` 写入侧裁定不做（按时间推断在触发时刻恒真 ⇒ 必误杀），R6「被取代」半边标未覆盖，Decision 已入 epic Notes、A 号归 80.6。注入反证 3 条全红（`save→checkpoint` / 不摘标记 / 前缀无条件加）、复原逐字节相同。**插曲**：新 helper 漏导入 `AUTO_RESUME_METADATA_KEY`，被 `mark_terminal` 的 fail-loud 立刻暴露并已修。
- 2026-11-29 **Step 07 `pr-4` 收口（80.5）**：新增 `tests/test_auto_resume_contract.py`（13 例，钉 `RunEventKind` 7 档 / `KNOWN_KINDS` 登记表 / `RunStatus` 三档 / `SCHEMA_VERSION=="2"` / `RunSnapshot` 必填集 == {context, prompt} 且每字段有默认 / `engine/` AST 导入面与记号面 / 旧快照夹具走通手工 `resume()`）+ 夹具 `tests/fixtures/run_snapshots/snapshot-v2-legacy.json`（现行 v2 字段集、无 80.x 新 metadata）。verify 55 passed（+ 架构/夹具/黄金样本 100 passed）。entry 级收口审查「有条件通过」：补事件面**上界**（原例只断言「发了 run_started」，追加未登记事件全绿 —— 注入 `auto_resume_step` 现已红）、plan 数字订正（86 → 40）、details 精确键集、`metadata`/`Message` 字段对账、`glob → rglob`。`mypy src` 只剩既有 `winjob.py:91 WinDLL` 平台噪声（243 文件）。
- 2026-11-29 **`auto` 续跑复核（80.6 仍 `hitl`，不动实现）**：命中真门停在门前，未做任何自动推进。实测发现 80.6 的 `verify` 判据已被日志污染 —— `grep -h run_auto_resume logs/*.log` 现有 **55 行命中，全部是 `INFO [heagent.engine.observability] engine event=tool_call_started|completed` 的 `target=` 回显**（本 goal 自己的工具调用命令串），真 WARNING（logger `heagent.agent.auto_resume`，落点 `src/heagent/agent/auto_resume.py:262` 判定器降级 / `:322` 续跑公告 / `:333` 续跑失败）**0 行** ⇒ 原判据恒假绿。可用判据 = `grep -ahE ' WARNING \[heagent\.agent\.auto_resume\] run_auto_resume ' logs/*.log`。`verify` 属已批准 entry 内容，改它要走 Step 06 重切 ⇒ 交用户裁决（沿用手工精确 grep / 重切 entry）。
- 2026-11-29 **`auto` 二次续跑复核（80.6 仍 `hitl`，仍不动实现）**：命中同一真门，未做任何自动推进。新增三项实测证据：① `.env` 里 `^RUN_AUTO_RESUME` 计数 = **0**（键名与默认值只在 `.env.example:187/190/193/194`）⇒ 本机是真·默认关姿态，`report` 档从未生效；② 80.6 尚无 plan 文件（该 epic 的 `tickets/` 下只有 s01–s05 五份 plan）⇒ entry 未开工；③ 字面判据污染**自增**：`grep -ah "run_auto_resume" logs/*.log` 由 55 → **59** 行，新增行全部是本轮 shell 工具调用把命令串写进 `tool_call_started|completed` 的 `target=` 回显（每 grep 一次就多几行，判据越用越脏）；精确判据 `grep -ahE ' WARNING \[heagent\.agent\.auto_resume\] run_auto_resume '` 两轮均 **0 行**，且模式内带反斜杠转义 ⇒ 不会自匹配，可作为最终承兑判据。

- 2026-11-29 **用户裁决（原话）「2 3」** ⇒ 按编号顺序执行：② 先做 80.6 的非人工半场（文档同步 + 三条 gap 登记，含授权「hitl 条目的非人工部分先做」），③ 再重切 80.6（字面 grep 判据 → 精确判据，并拆成「文档票 / 真机票」）。
- 2026-11-29 **Step 07 收口（80.6 · 文档同步与三条 gap 登记）**：`docs/frame/agent.md` 新增 `### auto_resume.py — 崩溃后自动续跑（E80，默认关）`（+37 行：组件表 / 触发链 `run_lifecycle.py:240-242` / 三处可见性 / 在途信标与取消路径残留 / 9 个拒绝 reason）；`docs/frame/engine.md` +10（两种崩溃语义并存 + `close_stale_runs_once()` 清单口径）；`docs/frame/config.md` +1（`run_stale_idle_hours` 默认 6.0、0=禁用）；`tests/fixtures/README.md` +2（`run_snapshots/` 与补登的 `tls/`）；`_bmad-output/open-items.md` 新增三条 gap 并同步四处计数（3 条 → 6 条）。**A 号撞号事故**：首轮取 A68–A70 被 `test_real_ledgers_are_conserved` 当场判红（A68 已退役、A69/A70 已闭合）⇒ 按历史最大号 A78 + 1 改取 **A79/A80/A81**。判据：台账四件套 **24 passed**、加 `test_frame_index_contract.py` 后 **27 passed**、`mkdocs build --strict` exit 0 且 0 WARNING；注入反证三条（A79→A68 撞号 / 速读删 A80 / 计数 6→5）全红，复原后 `open-items.md` sha256 逐字节一致。entry 级只读审查（R1+R2）= 有条件通过，Critical 0 / High 0 / Medium 2 / Low 7，**全部当轮落改或升层**（见 plan 的「收口审查」表）。
- 2026-11-29 **80.6 重切（用户裁决 ③）**：拆成 **80.6 文档同步与三条 gap 登记（`hitl=false`，判据 = 台账/文档守卫 + `mkdocs build --strict`）** 与 **80.7 真机 `report` 档承兑（`hitl=true`，判据改为带转义的精确 grep）**，同批 `pr-5`、`80.7.after=[6]` 只表达表序；另按闭环标准追加 **80.8 跨文档枚举与夹具域契约补齐**（framework frame 索引摘要 + `test_fixtures_contract.py` 数据域白名单三域 → 五域，`pr-6`）。三条 Decision 已写进 epic Notes（现 10 条）。

## 交接块（下一轮入口）

- 下一条：**80.8 E80-S08（`hitl=false`，`pr-6`）** —— `docs/framework.md` 的 frame 索引摘要补「自动续跑」+ `tests/test_fixtures_contract.py` 数据域白名单三域 → 五域；`auto` 可直接跑。真机票 **80.7（`hitl: true`）** 仍卡在人上。
- 票树实测（2026-11-29 第三轮，`tickets.py status|next docs/Goal-5`）：E80 `counts {"total": 8, "review": 6, "planned": 2}`（`review` 6 = 80.1–80.6 全 `built`）；`ready_to_start` = **80.7（`hitl`）+ 80.8**；`unpinned_after` / `undeclared_after` / `order_conflict` 全空；epic 容器 `in-progress` / `refined: true` / `next_id: 9`；`blocked` 空
- 必读：`story-e80-s06-doc-sync-gap-registry-plan.md`（「收口审查」十行落改表 + 注入反证三条）· epic 文件（10 条 `Decision:`）· `docs/frame/agent.md` 的 `auto_resume.py` 小节 · `tests/test_fixtures_contract.py`（数据域白名单硬编码三域 = 80.8 的落改点）· `src/heagent/agent/auto_resume.py:262/322/333`（三条 `run_auto_resume` WARNING 落点，真机承兑要认这三处）
- 未关闭的门：**80.7 的 `hitl`**。人工四步（真机、非容器）：① `.env` 置 `RUN_AUTO_RESUME_ENABLED=true` + `RUN_AUTO_RESUME_MODE=report` → ② 重启 daemon → ③ 造一个陈旧 running run（`RUN_STALE_IDLE_HOURS` 默认 6h 到期）→ ④ **精确判据** `grep -ahE ' WARNING \[heagent\.agent\.auto_resume\] run_auto_resume ' logs/*.log` ≥1 行且该 run 快照 `status=failed`，随后把 `.env` 复原为默认关。字面判据 `grep -h run_auto_resume` 已从票面移除（会被 `tool_call_started|completed` 的 `target=` 回显污染且自增，实测 55 → 59），**不要写回**
- 本轮结论：① 80.6 交付的是**文档面**（`docs/frame/{agent,engine,config}.md` + `tests/fixtures/README.md`）与**台账三条 gap**（A79 跨进程 claim / A80 `resume` 会话整份覆盖 / A81 `superseded_by` 写入侧缺失，仅 A81 `frozen`）；② **A 号取值规则 = 全部台账（活动 + §三 闭合/退役 + `epics/*/deferred-work.md`）最大号 + 1**（现为 A81，下一次 A82）——只看活动表会撞号；③ `test_fixtures_contract.py` 的数据域白名单未含 `run_snapshots` / `tls` ⇒ 该守卫对这两个域**不设防**（80.8 修）；④ 本轮全部改动**仍未提交**（待用户裁决）
- 宿主上下文水位：**中**（判据：本会话已收口 1 条 entry / 未发生上下文压缩 / 已跑 3 轮文档-台账守卫 + 2 次 `mkdocs --strict` ⇒ 取最高 = 中。实际对话已较长，若要继续跑 80.8 建议先 `/clear` 再 `/loop next`，交接块已自足）
