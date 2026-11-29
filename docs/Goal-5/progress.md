# goal 进度：Goal-5

- 目标：崩溃后续跑：run 自动恢复（引擎评估自研补齐项）
- Initiative：Goal-5（goal 目录本身即 initiative 根，Step 04 写定）
- 状态：in-progress（2026-11-29 E80 已 Step 08 放行并 10 条 entry 全 `done`；同日新开 E81 承接 `open-items` 的 A79 / A80 / A82 / A83 / A84）
- 当前步骤：**E81 立项完成、待开工**（E81 10 条 entry 全 `planned`；`ready_to_start` = 81.1 / 81.2）

## 步骤状态

| 步骤 | 名称 | 状态 | 产物 |
|---|---|---|---|
| 01 | market-research | completed（2026-11-29） | `step-01-market-research/report.md`；`brief.md` 的「总结的需求」已写入 |
| 02 | brainstorm-options | completed（2026-11-29，轮 0 → 轮 1 → 收敛轮均落盘；待答问题清零） | `step-02-brainstorm-options/report.md`（D1–D6 + 短名单 S1/S2 + 契约 M1–M6 + 默认口径表 + 交叉裁决点） |
| 03 | analyze-requirements | completed（2026-11-29） | `step-03-analyze-requirements/report.md`（6 条取证结论 + AC1–AC12 + 工作拆分 S1–S6 + 开放问题 O1–O5） |
| 04 | define-product-scope | completed（approved 2026-11-29） | `prd-crash-auto-resume/prd-crash-auto-resume.md` + `brief.md`「目标与产出」+ `tickets/`（1 个 epic：E80） |
| 05 | design-architecture | completed（2026-11-29） | `architecture-crash-auto-resume/architecture-crash-auto-resume.md`（7 AD / 7 INV / 接口形状 / 5 条刻意留开）；E80 `sources:` 已采纳 |
| 06 | refine-stories | completed（approved 2026-11-29） | `step-06-refine-stories/report.md` + E80 Requirements R1–R8 + `tickets/epic-80-crash-auto-resume/tickets/tickets.toml`（6 entry） |
| 07 | implement-story | completed（10 条 entry 全 `built` → 收口审查 → `done`） | 十份 plan：`story-e80-s01-…` … `story-e80-s10-report-plan.md` |
| 08 | system-integration-test | completed（2026-11-29 放行） | `step-08-system-integration-test/report.md` + `tickets/epic-80-crash-auto-resume/epic-80-crash-auto-resume-integration-report.md` |

## Epic 与 entry（Step 06 后维护，状态抄自 `tickets.py status`）

- E80 `epic-80-crash-auto-resume`：`counts {total: 10, done: 10}`；epic 容器 `done`、`refined: true`、`next_id: 11`
- E81 `epic-81-auto-resume-hardening`：`counts {total: 10, planned: 10}`；epic 容器 `in-progress`、`refined: true`、`next_id: 11`；批次 `pr-1` 81.1、`pr-2` 81.2、`pr-3` 81.3、`pr-4` 81.4、`pr-5` 81.5、`pr-6` 81.6、`pr-7` 81.7、`pr-8` 81.8、`pr-9` 81.9、`pr-10` 81.10（`hitl: true`，不进 `auto` 自动放行）
- `unpinned_after` / `undeclared_after` / `order_conflict` 全空，`problems` 无
- 批次：`pr-1` 80.1+80.2、`pr-2` 80.3、`pr-3` 80.4、`pr-4` 80.5、`pr-5` 80.6、`pr-6` 80.8、`pr-7` 80.9（**均已完成**）→ 剩 **80.7**（`hitl: true`，**需人操作**，不进批、不在 `auto` 自动放行之列）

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

- 2026-11-29 **`auto` 续跑第三轮（起手先补两条欠账）**：① 80.6 已 `built` 且过 entry 级收口审查但**从未提交** ⇒ 按「完成即自动提交」补两次提交：`f6c41110` 票树重切（80.6 拆 80.7 / 追加 80.8 + 三条 Decision）、`e54b35b3 docs(e80-s06)`（`docs/frame/{agent,engine,config}.md` + `tests/fixtures/README.md` + `_bmad-output` 三件 + plan）。② 票树实测 `counts {total: 8, review: 6, planned: 2}`、`ready_to_start = 80.7(hitl) + 80.8`、`problems` 空 ⇒ `auto` 跳过带门的 80.7、先跑 80.8。
- 2026-11-29 **Step 07 收口（80.8 · 跨文档枚举与夹具域契约补齐）**：`docs/framework.md:506` 的 frame 索引摘要补「自动续跑」（`--unified=0` 实测只有该 1 个 hunk，§4.18 / §八 / S-3 块零改动）；`tests/test_fixtures_contract.py` 白名单三域 → 五域（+ `tls` / `run_snapshots`）并新增**双向**判据 `test_disk_data_domains_match_whitelist`（磁盘域集合 ⇄ `_DATA_DOMAINS`），README 判据收紧到**表格行**。判据：5 文件 verify **86 passed**、`mkdocs build --strict` exit 0 / 0 WARNING、`ruff`/`format`/`mypy` 全绿。entry 级收口审查**通过**（C0/H0/M0/L5）：4 条 Low 当轮落改（① 删 `_disk_data_domains()` 的 `startswith(".")` 排除——注入 `tests/fixtures/.legacy_domain/` 原本静默通过 ② README 判据原为全文子串、散文提一句即假通过（审读沙箱实测）⇒ 只认表格行 ③ plan 行数笔误 60 → 55），第 5 条（`docs/decisions/adr-0002-…` 与 `docs/decisions/README.md` 仍写「三条可执行判据」+ 三域）越出冻结写集 ⇒ 按闭环标准**追加 80.9**。注入反证三条（删白名单域 / 建点前缀域目录 / 删 README 表格行改散文）全部转红且逐字节复原（README sha256 `15b89a89…494e6f` 不变）。提交 `14a6e3b6 docs(e80-s08)`、重切提交 `6dd0eae2`。
- 2026-11-29 **Step 07 收口（80.9 · ADR-002 判据口径补齐）**：ADR-002 的 Decision 段改为不写死条数的口径（「Epic 63 立项时三条，E80-S08 起四条，见文末 Amendment」），文末追加 `**Amendment（E80-S08，2026-11-29）**`（判据增至四条 + 点名双向判据与「README 只认表格行」/ 数据域三域 → 五域 + 理由「`tls/` 长期在 README 之外而旧判据仍全绿 ⇒ 单向子串判据对该域不设防」）；`docs/decisions/README.md` 的 ADR-002 行摘要改「四条可执行判据」。Context / Why / 状态行 / 来源 commit `b75075a` 逐字未动。判据：`grep -c '三条可执行判据'` 两文件 **0/0**、`grep -c 'Amendment（E80-S08'` **1**、`pytest tests/test_docs_links.py tests/test_frame_index_contract.py tests/test_fixtures_contract.py -q` **12 passed**、`mkdocs build --strict` exit 0 / 0 WARNING。entry 级收口审查**通过**（C0/H0/M0/L1/Info2，三条全部「无需处置」，reviewer 另做了「旧句 + 删 Amendment」的注入反证：两条 grep 判据都判红）。
- 2026-11-29 **`auto` 命中唯一剩余真门**：`tickets.py next` 现测 `ready_to_start = [80.7 (hitl=true)]`、`blocked` 空 ⇒ 按「`hitl` 不在自动放行之列」停在此门，未做任何自动推进；epic 收口三审的前置（该 epic 全部 entry 达 built/in-review/done）**未满足**（80.7 仍 planned）⇒ 三审不触发。

- 2026-11-29 **80.7 开工前的阻断发现（`scan_once` 零日志）**：核实现时发现 `src/heagent/agent/auto_resume.py` 全文件只有三处 `logger.*`（`:262` 判定器降级 / `:322` resume 公告 / `:333` resume 失败），`scan_once()` 只把结果写进内存 `last_report` ⇒ `report` 档**零日志 / 零落盘 / 零事件**，epic `Done when` 的「`report` 档在真机留下一行 `run_auto_resume` WARNING 与可续清单」未交付 ⇒ 80.7 的精确 grep 判据在现实现下**恒不可达**，真机承兑无法执行。按闭环标准在本 epic 追加 **80.10**（`hitl=false`、`after=[9]`、`pr-8`）。
- 2026-11-29 **Step 07 收口（80.10 · report 档可见性出口）**：`scan_once()` 在 `last_report = report` 之后按 `if report.candidate_ids` 打**一条** `WARNING run_auto_resume mode=report candidates=<n> resumable=[<run_id>@<iter>] skipped=[<run_id>:<reason>]`（空清单不记、`off` 档仍零构造零日志、`resume` 档三处可见性逐字未动）；`docs/frame/agent.md` 的「三处可见性」改为「`resume` 档三处可见性」+ 新增「`report` 档一条清单日志」小节。判据：4 文件 verify **48 passed**、visibility 单跑 **15 passed**（新增 3 例）、`mkdocs build --strict` exit 0 / 0 WARNING、`ruff`/`format`/`mypy` 全绿；注入反证 `warning → debug` ⇒ **2 failed**，逐字节复原（`auto_resume.py` sha256 `063b4faa…56a4369` 不变）⇒ 15 passed。**异常**：实现子会话中途超迭代上限（`Exceeded 25 iterations`）留在 `logger.debug` 注入态 + 未写 plan ⇒ 宿主接手改回 `warning`、删掉多拼的 `in_flight=<bool>` 后缀、补 plan 并亲自跑全部门禁。
- 2026-11-29 **80.10 entry 级收口审查 = 有条件通过**（C0/H0/M1/L4+1 观察）：M1 = 票面 description 与 plan Intent 仍写 `in_flight=<tool>` 栏（`ResumeCandidate.in_flight_tool` 是 bool、在途候选必落 `skipped`、工具 id 已由 `reason=in_flight_tool:<call_id>` 携带）⇒ **已落改**：epic Notes 记规格修订 Decision + 票面与 plan Intent 同步；L1–L4 四条（调用点归属说明 / `judge_error` 与汇总行并存 / `<call_id>` 命名统一 / 断言钉字面 `@4`）当轮落改；L5（两栏无长度上限）按「每进程至多一行」判无需处置。
- 2026-11-29 **运行配置已按 80.7 要求置位并实测解析**：项目级环境文件末尾新增一节 `RUN_AUTO_RESUME_ENABLED=true` + `RUN_AUTO_RESUME_MODE=report`（该文件原有 `^RUN_` 键计数 = 0）；`PYTHONPATH=src python -c "…effective_mode…"` 实测 `enabled=True | mode=report | effective=report`、`run_stale_idle_hours=6.0`（行号 84/85）。**待用户重启 daemon 后**才能承兑 80.7。

- 2026-11-29 **Step 07 收口（80.7 · 真机 `report` 档承兑，`hitl`）**：真机 daemon 14:52:20 重启（report 姿态），14:52:33 一条新 run 触发 `close_stale_runs_once()` 收尾种子快照 `92217cefa3484b66adc2cb3ee0f83d90`（idle 44.1h、无心跳），14:52:34 产出 `WARNING [heagent.agent.auto_resume] run_auto_resume mode=report candidates=1 resumable=[92217cefa3484b66adc2cb3ee0f83d90@2] skipped=[]`；该快照 `status=failed`、`updated_at` 保持 2026-11-27T18:48:08、`.alive` 已删。精确判据实测 **1 行**、两次 grep 不自增；`.env` 两行已注释回默认关（`enabled=False | mode=off | effective=off`）。回归面 `tests/test_auto_resume_{scan,visibility,contract}.py` + `test_config_catalog.py` = **104 passed**。entry 级收口审查（无代码改动，宿主直审三镜头 R1/R2/R3）**通过**：C0/H0/M0/L1（种子快照留在真实运行目录、被 `runtime_stats` 计一次失败 run ⇒ 覆盖在 80.6 登记的同族 gap，不另立 entry）。

- 2026-11-29 **票树全绿**：`counts {total: 10, review: 10}`，`ready_to_start` 空、`blocked` 空、`problems` 无、三项依赖检查全空 ⇒ 触发 **epic 收口三审**（总则 13）。

- 2026-11-29 **E80 epic 收口三审（单文档三镜头，`task_parallel` 并行审读 → 宿主串行核验）**：报告
`docs/Goal-5/tickets/epic-80-crash-auto-resume/epic-80-crash-auto-resume-review.md`，回顾
`…-retrospective.md`（含 `## 三审记录`，未闭合 **0**）。计数 = Critical 0 / **High 2（均当轮落改）** / Medium 16 / Low 25。
两条 High 都出在「E80 让续跑与前台 run 同进程并发」这条新面上：① 克隆共享 `engine` ⇒ 后台续跑继承 CLI 的
`ConsoleApprovalHandler`，会在用户正交互的终端抢 stdin 且提示无 run 标识；② 克隆共享 `session` ⇒ `resume` 的
`save(base=None)` 整份覆写写掉前台**正在进行**的会话（A80 从「事后回看才发现」升级为当场丢）。修法各一行级：
engine 浅投影 + `approval_handler=None`（fail-closed 阻断）、`session=None`（续跑不拥有会话文件）。
- 2026-11-29 **收口轮落改 13 处**（全部带判据或台账去向）：档位单真源（分派/日志统一按 `scanner.mode`）、
`_exc_brief` 截断逐 run 行异常原文（200 字符）、`_record_failed_before_start`（R6 前缀在「进 `run()` 前失败」也成立 + 摘标记）、
AST 导入守卫展开 `from heagent import agent`、`AUTO_RESUME_MODES` ↔ `Settings` Literal 跨域判据、文档拒绝面 ↔ `REASON_*`
跨产物判据、`_judge_into` 的 `load` 挪进 `try`、conftest 清 `_AUTO_RESUME_TASKS`、三处 docstring 口径（`submit` 占位语义 /
克隆三项刻意不随迁 / `resumed_from_iteration` 对外含义）、两份 plan 追加「三审复核」行。
**8 条注入反证**全「红 → 逐字节复原 → 绿」。台账同步：新增 **A82**（取消/退出面的标记残留 + 无 shutdown 取消）、
**A83**（`resume` 档被拒候选零日志 + `report` 档清单不可重算）、**A84**（`sweep` 与 `prune_runs` 顺序），
扩写 A79（+同进程 workspace 无互斥）与 A81（两个旁路标记均无写侧）；活动项 6 → **9 条**，四处计数同步。
- 2026-11-29 收口轮门禁实测：`pytest`（14 个判据文件）**260 passed**、焦点集 **50 passed**、台账两守卫 **16 passed**、
`ruff check` / `format --check` / `mypy`（两源文件）全绿、`mkdocs build --strict` exit 0 / 0 WARNING、
`contract_snapshot --check` 五份 `[OK]`。

- 2026-11-29 **Step 08 系统集成及测试（放行）**：报告 `docs/Goal-5/step-08-system-integration-test/report.md` + 逐 epic
`epic-80-crash-auto-resume-integration-report.md`。七个集成场景全过：I1 story 间主路径 **88 passed**、I2 配置三档 + 归一化
（真 `Settings`）、I3 真机承兑证据复核（精确 grep **1 行** + 快照 `failed` + 标记已摘）、I4 契约面（五份 `[OK]` + events/ws
**42 passed**）、I5 文档/台账/安全口径 **107 passed / 1 skipped**、I6 失败与恢复路径 **2 passed**、I7 架构契约 + 格式
（**42 passed** + 563 files formatted）。
- 2026-11-29 **质量门禁实测**：全量 `pytest -m "not integration and not benchmark"`（node 已进 PATH）= **6093 passed / 2 failed /
  18 skipped / 30 deselected / 1 xfailed in 351.25s**；两条红 = `tests/test_epic35.py::TestWebFetchGuardContent` 两例，
  `scripts/verify_baseline.py` 判 **environmental**（工作树与 HEAD 副本同谱 2 failed，根因 = 容器无 DNS）；`ruff check`
  `All checks passed!`、`ruff format --check` 563 files formatted、`mypy src` 仅既有 `winjob.py:91` 平台噪声、`bandit -r src/ -ll`
  0 High / 0 Medium、`mkdocs build --strict` exit 0 / 0 WARNING。
- 2026-11-29 **本步发现并修复 1 条既有门禁红（非 E80 引起）**：`tests/test_architecture_contracts.py` 在 HEAD 上
  `ruff format --check` 不过（最近改动 `af9ff980` 2026-11-28，不在 `17f4ac5a..HEAD` 区间）⇒ 做 **format-only** 修复，
  修复后 42 passed、格式门全绿。
- 2026-11-29 **放行**：逐条 `mark done`（80.1–80.10 共 10 条，`counts {total: 10, done: 10}`、`problems` 空、`blocked` 空）、
  epic 容器置 `done`、goal 状态置 `done`。放行前复核三项：① 各 epic `-review.md` 每条发现带层内去向且**未闭合 0**；
  ② `brief.md` **无「延期项」段** ⇒ 出 goal 三类 0 条；③ `tickets.py status` 无 `blocked` / `unknown` / `problems`。

- 2026-11-29 **新开 E81（用户指令「在 goal5 中新开一个 epic，解决 A79 后的 open items」）**：范围 = `_bmad-output/open-items.md` 活动中 A79 / A80 / A82 / A83 / A84 五条（A81 `frozen` + 裁定指针明确「写入侧不做」，不纳入；A55 / A65 / A67 在 A79 之前，不纳入）。落 `tickets/epic-81-auto-resume-hardening/`：epic 主文件（Requirements R1–R6，一 A 项对一条、A79 拆上下两半）+ `tickets/tickets.toml` 10 条 entry（9 代码/文档票 + 1 条 `hitl` 真机双进程承兑），`tickets.toml` 顶层增 `[[epic]] id=81`。**未新写 PRD / architecture**：本 epic 的需求源是台账活动项本身（`sources:` 指 open-items + E80 三审报告 + frame 页），Requirements 直接由 A 项的「闭合动作 + 判据」转写。
- 2026-11-29 **E81 立项时的 A80 现状复核实测**（`.heagent/tmp` 一次性探针，已删；真实 runs 目录写入的那条 `hello` FAILED 快照与配套 `.lock` 已按 run_id 定向删除）：`resume()` → `self.run(prompt, system=..., _resume=...)` **不传 `session_id`** ⇒ `persist_and_cache` 的 `if loop.session and session_id` 为假 ⇒ 续跑**不写**会话文件（实测：会话内容 `['older-turn','old-ans','hello']` 在 `resume()` 前后逐条不变；快照 `status=failed` 正常被续跑成功）。⇒ 台账 A80 原描述的「`session.save(base=None)` 整份覆盖」在默认路径**已不可复现**，但「有调用方给 `resume` 传 `session_id`」时仍是 `base=None` 整份覆盖（`AgentState.session_base` 默认 `None`）。该结论已写进 E81 的 R3 与 81.8（先复核再择形态），A80 台账口径的改写归 81.9。
- 2026-11-29 **E81 票树实测**（`tickets.py status|next docs/Goal-5` + `…/epic-81-auto-resume-hardening`）：E81 `counts {total: 10, planned: 10}`、epic 容器 `in-progress` / `refined: true`；`ready_to_start = ['81.1', '81.2']`、`blocked` 其余 8 条（表序依赖）；`problems` 无、`unpinned_after` / `undeclared_after` / `order_conflict` 全空。`pytest tests/test_docs_links.py tests/test_frame_index_contract.py -q` = **8 passed**。

- 2026-11-29 **Step 07 `pr-1` 收口（81.1 · A84）**：`init_new_run` 顺序改为 `prune_ledger_once` → `close_stale_runs_once`（拿到清单即投递）→ `prune_runs_once`，并加 A84 理由注释。新用例 `TestCloseStaleRunsOnce::test_sweep_before_prune_keeps_the_snapshot_alive` 走 `AgentLoop.run()` 真实启动路径（手调 `*_once` 对顺序不敏感，首版因此反证不红）。判据 `pytest tests/test_run_store_stale_running.py tests/test_auto_resume_scan.py -q` = **39 passed**。entry 级收口审查 = 有条件通过，当轮落改 4 条（补 `store.prune` spy + 调用序断言、补两条前提自检、plan 行数订正、注释指代），复验注入「删 prune 调用」⇒ **1 failed**（初版此注入仍绿）。提交 `3b07f89d`。
- 2026-11-29 **Step 07 `pr-2` 收口（81.2 · A83①）**：`_resume_all` 收尾补一条与 `report` 档同形汇总 WARNING（`mode/candidates/executed=[id@iter]/skipped=[id:reason]`）+ `_executed_entries` 渲染重放起点；收尾顺序与 `scan_once` 对齐。判据 4 文件 = **71 passed**（新增 2 例、改 1 例）。entry 级收口审查 = 有条件通过，落改 4 条（补「整批全被拒仍产汇总」一例、helper docstring 订正、收尾顺序对称化、skipped 保持逐项断言并记明理由）。注入反证：`if report.executed` ⇒ **1 failed**、删汇总块 ⇒ **3 failed**、复原 `sha256` 一致。epic Notes 记 2 条 Decision（取消批次汇总去向归 81.3 裁定；81.10 真机判据按 `candidates=` 分流）。提交 `6f74f938`。
- 2026-11-29 Step 07 前的规划补章：`step-06-refine-stories/report.md` 追加「E81 追加细化」两章（Epic 细化 / Story 拆分）+ 3 条 Decision，提交 `d701cc95`。

- 2026-11-29 **Step 07 `pr-3` 收口（81.3 · A82①）**：`_resume_all` 取消分支三步走 —— 当前候选记 `cancelled_by_shutdown`、同步打一条 `cancelled=true` 汇总、`await asyncio.shield(self._clear_auto_resume_mark(run_id))` 后 `raise`；新增 `_clear_auto_resume_mark`（只 pop 标记再 save，`Exception` 只记 `cleanup_cancelled`、`CancelledError` 仍传播）；不写终态、不加 `auto-resume attempted:` 前缀。**宿主裁定（覆盖子会话初版）**：常量改名 `REASON_CANCELLED_BY_SHUTDOWN` 并同批在 `docs/frame/agent.md:131` 补枚举一项 —— 初版为躲跨产物守卫用了非 `REASON_*` 前缀，那等于给「所有 reason 必须进文档」开口子；该一行文档越界由宿主裁定，权限归 81.3（81.9 不再重复补）。判据 `pytest` 5 文件 = **75 passed**。entry 级收口审查 = 有条件通过，落改 5 条（补「取消汇总恰一条」断言、新增判据 4「清理写盘失败保持取消语义」、plan 三处同步、`tickets.toml` write_set 补文档越界、清残留备份）；注入反证：去 shield ⇒ 1 failed、删汇总 ⇒ 2 failed、`except → raise` ⇒ 1 failed，复原 sha256 一致。提交 `2e3c5a81`。

- 2026-11-29 **Step 07 `pr-4` 收口（81.4 · A83②）**：新增 `heagent runs auto-resume [--runs-dir] [--limit] [--json]`（`src/heagent/cli/runs_cmd.py`，只读：直读 `*.json` + 调纯函数，零写盘零执行不走日志系统）+ 纯函数 `judge_closed_auto_resume`（FAILED 口径六项；`judge_auto_resume` 与既有 6 条 `REASON_*` 逐字未动）+ 新 `REASON_ALREADY_RESUMED` / `REASON_NOT_CLOSED` 并同批进 `docs/frame/agent.md` 枚举 + `test_cli_package_layout_is_pinned` 白名单加 `runs_cmd` + `docs/frame/{cli,layout}.md` 子模块表各一行。判据 6 文件 = **95 passed**（`tests/cli/test_runs_cmd.py` 11 例）。entry 级收口审查 = 有条件通过，落改 6 条：**静默截断**（真 runs 目录 6034 份，默认 `--limit 50` 把 916 条可续报成 4 条 ⇒ 汇总行加 `scanned=n/total` + 超限 stderr 提示）、**stat 竞态**（并发 prune 删档 ⇒ 只跳过该份，保住 0/2 退出码）、只读取证面扩到 `tmp_path` 整树 + `caplog` 零 WARNING、补 `--limit` / stat 竞态 / 坏档三条用例、`_row_lines` 过滤 `[runs] ` 诊断行。注入反证：去 stat 保护 ⇒ 1 failed、去截断提示 ⇒ 1 failed。宿主裁定并把 `docs/frame/agent.md` 补进 81.4 的 `write_set`，epic Notes 记 Decision「拒绝面词表 6 → 8」。提交 `0071bd67`。

## 交接块（下一轮入口）

- 下一条：`81.5`（E81-S05 · 退出前有界 drain 后台续跑任务，`epic-81-auto-resume-hardening`）——`next` 会给 `81.5 + 81.6 + 81.7`，但 81.6/81.7 都改 `auto_resume.py`、81.5 改 `run_lifecycle.py` + `cli/http.py` ⇒ 先跑 81.5（与 81.6 可并行：写集不相交）
- 票树实测（2026-11-29 第十二轮，`tickets.py status|next docs/Goal-5`）：E80 `{total: 10, done: 10}` 容器 `done`；E81 `{total: 10, review: 4, planned: 6}`、容器 `in-progress`；`problems` 无；`unpinned_after` / `undeclared_after` / `order_conflict` 全空
- 必读：`tickets.toml` 的 id=5（`run_lifecycle.py` + `cli/http.py` 的新 `drain_auto_resume_tasks`）· `src/heagent/agent/run_lifecycle.py` 的 `_AUTO_RESUME_TASKS` / `_on_auto_resume_done`（:43-50）· `src/heagent/cli/http.py::EmbeddedHttpService.close`（:309-318）与 `_serve_web` 的 finally（:149-153）· epic `## Notes` 三条 Decision
- 未关闭的门：**81.10**（`hitl` 真机双进程承兑）· **81.8 的设计门**（A80 先复核再择形态，结论须进 epic Notes）· **81.6/81.7 的锁形态**（跨进程文件锁粒度按 run 还是整批，须在 81.6 的 plan 里择一并写理由）
- 本轮结论：① 四条 entry（81.1 A84 顺序 / 81.2 A83① 汇总行 / 81.3 A82① 取消摘标记 / 81.4 A83② 只读重算）已 `built` 且各一次提交（`3b07f89d` / `6f74f938` / `2e3c5a81` / `0071bd67`）；② `run_auto_resume` 现有五类行：逐 run 公告（`run_id=`）、正常收尾汇总与取消汇总（`candidates=`，取消版带 `cancelled=true`）、`reason=` 三族（`judge_error` / `resume_failed` / `cleanup_cancelled`）、`report` 档清单行、CLI 的 `auto-resume report:` 汇总行（不写日志）；③ 拒绝面词表 6 → 8（+`cancelled_by_shutdown` / `already_resumed` / `not_closed` 三个已文档化，`judge_auto_resume` 逐字未动）
- 宿主上下文水位：**高**（① 本会话已收口 4 条 entry + 立项 + 规划补章；② 未发生压缩；③ 定点门禁多轮）⇒ 建议 `/clear` 或另开会话后发 `/loop next`；不换会话也可继续，agent 不停
