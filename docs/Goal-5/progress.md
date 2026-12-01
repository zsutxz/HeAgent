# goal 进度：Goal-5

- 目标：崩溃后续跑：run 自动恢复（引擎评估自研补齐项）
- Initiative：Goal-5（goal 目录本身即 initiative 根，Step 04 写定）
- 状态：**done**（E80 / E81 / E82 / E83 四轮 Step 08 均已放行；29 条 entry 全 `done`；2026-12-01 E82 / E83 收口）
- 当前步骤：**全部 8 步完成（2026-12-01 第三轮 Step 08 放行）**；票树 `counts {total: 29, done: 29}`、4 个 epic 全 `done`、`problems` 无、三项依赖检查全空；延期项 1 条（外部前置，真机双入口承兑）

## 步骤状态

| 步骤 | 名称 | 状态 | 产物 |
|---|---|---|---|
| 01 | market-research | completed（2026-11-29） | `step-01-market-research/report.md`；`brief.md` 的「总结的需求」已写入 |
| 02 | brainstorm-options | completed（2026-11-29，轮 0 → 轮 1 → 收敛轮均落盘；待答问题清零） | `step-02-brainstorm-options/report.md`（D1–D6 + 短名单 S1/S2 + 契约 M1–M6 + 默认口径表 + 交叉裁决点） |
| 03 | analyze-requirements | completed（2026-11-29） | `step-03-analyze-requirements/report.md`（6 条取证结论 + AC1–AC12 + 工作拆分 S1–S6 + 开放问题 O1–O5） |
| 04 | define-product-scope | completed（approved 2026-11-29；**2026-11-29 二次重切 = E81 增量 R9–R14 + Done when 增量 + 两条 Boundary 按新事实重写，approved（用户回「1」放行）**；**2026-12-01 三次重切 = 追加 E82 / E83 两 epic + 信封 `R15–R22`，approved（用户回「1:放行」）**） | `prd-crash-auto-resume/prd-crash-auto-resume.md` + `brief.md`「目标与产出」+ `tickets/`（2 个 epic：E80 / E81） |
| 05 | design-architecture | completed（2026-11-29） | `architecture-crash-auto-resume/architecture-crash-auto-resume.md`（7 AD / 7 INV / 接口形状 / 5 条刻意留开）；E80 `sources:` 已采纳 |
| 06 | refine-stories | completed（approved 2026-11-29；**2026-11-29 二次重切 = E81-S05 的 `verify` 路径回写为 `tests/test_cli_http_lifecycle.py`，approved（用户回「1」放行）**） | `step-06-refine-stories/report.md` + E80 Requirements R1–R8 + `tickets/epic-80-crash-auto-resume/tickets/tickets.toml`（6 entry）+ `tickets/epic-81-auto-resume-hardening/tickets/tickets.toml`（11 entry）+ E82（4 entry）/ E83（2 entry）；**2026-12-01 三次重切 approved（用户回「1:放行」）** |
| 07 | implement-story | completed（E80 10 条 + E81 11 条全部 `built` → 收口审查 → 收口三审） | E80 十份 plan + E81 十一份 plan；E81 三审报告 `tickets/epic-81-auto-resume-hardening/epic-81-auto-resume-hardening-review.md` + 回顾 |
| 08 | system-integration-test | completed（E80 轮 2026-11-29；E81 轮同日；**E82 / E83 轮 2026-12-01 放行**） | `step-08-system-integration-test/report.md`（含第二轮 E81）+ `tickets/epic-80-…/epic-80-…-integration-report.md` + `tickets/epic-81-…/epic-81-…-integration-report.md` |

## Epic 与 entry（Step 06 后维护，状态抄自 `tickets.py status`）

- E80 `epic-80-crash-auto-resume`：`counts {total: 10, done: 10}`；epic 容器 `done`、`refined: true`、`next_id: 11`
- E81 `epic-81-auto-resume-hardening`：`counts {total: 11, done: 11}`；epic 容器 `done`、`refined: true`、`next_id: 12`；81.10 已由真机 `hitl` 重切为机器承兑
- `unpinned_after` / `undeclared_after` / `order_conflict` 全空，`problems` 无
- 批次：`pr-1` 80.1+80.2、`pr-2` 80.3、`pr-3` 80.4、`pr-4` 80.5、`pr-5` 80.6、`pr-6` 80.8、`pr-7` 80.9（**均已完成**）→ 剩 **80.7**（`hitl: true`，**需人操作**，不进批、不在 `auto` 自动放行之列）

## 决策日志（追加式，只增不改）

- 2026-11-29 `new-goal` 建骨架（goal=`Goal-5`；脚本只接受小写 id，建后按 Goal-4 既有命名口径改名为 `docs/Goal-5`；`docs/current` 置 `Goal-5`）
- 2026-11-29 **宿主裁定（本 goal 的选题）**：`todo/solutions/T-20261130-7_引擎切换评估.md` 结论是「主循环与工作流编排两层都不换」，其唯一未立项的可执行项是「自研补齐建议」第一条 = 主循环崩溃后自动续跑 ⇒ 本 goal 主题定为「崩溃后续跑：run 自动恢复」，不做引擎迁移。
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


- 2026-11-29 **Step 07 收口（81.5 · A82② 退出 drain）**：`run_lifecycle.drain_auto_resume_tasks(timeout=5.0) -> int`（物化清单 → 逐个 cancel → `asyncio.wait` 有界 → 返回未完成数，>0 一条 WARNING；空集合/off 档零 await 零日志零 task）+ `cli/http.py::_drain_auto_resume_tasks`（延迟导入 + fail-safe 包装，`CancelledError` 传播、其它异常记 WARNING 返 0）+ 两处调用点（`_serve_web` finally、`EmbeddedHttpService.close()`，均在 listener close 之后）。判据 `pytest tests/test_auto_resume_drain.py tests/test_cli_http_lifecycle.py -q` = **29 passed**（新 6 例：判据①②③ + 两个调用点 + fail-safe）；相邻回归 188 passed；`ruff`/`format`/`mypy` 全绿。**注入反证三次全红**（去 `task.cancel()` / 去 close 的 drain / 去 `_serve_web` 的 drain）且逐字节复原——其中 C 首版锚点没删到调用行、跑出假绿，已在 plan 如实记录（注入报绿先疑注入）。**票面 `verify` 路径订正**：`tests/cli/test_http_embed.py` 不存在 ⇒ 改跑 `tests/test_cli_http_lifecycle.py` 并把它补进 `write_set`（宿主裁定，epic Notes 记 Decision）。entry 级收口审查 = **通过**（C0/H0/M1/L2/Info1）：**M1 = GUI 退出路径未覆盖**（`heagent gui` 同样派生续跑任务却既不经过 `close()` 也不经过 `_serve_web`）⇒ 按闭环标准在 epic 层追加 **E81-S11**（`after=[5]`、`pr-11`），不靠登记收场。提交 `05a0c52f`（重切）+ `351f4983`（entry）。
- 2026-11-29 **Step 07 收口（81.6 · A79 上半 跨进程唯一执行者）**：`_claim_lock_path(run_id)` = **按 run** 一文件的跨进程锁（`.heagent/auto_resume-<run_id>.lock`，锁根 cwd 锚定、超时 5s）；`_resume_all` 临界区扩成「抢锁 → 锁内二次确认 → 标记 → 公告 → `resume()`」整段；新增 `_confirm_under_lock`（**用 `judge_closed_auto_resume` 而非 `judge_auto_resume`**——后者靠「不在 sweep 清单里」承载三信号、不读盘上痕迹，实测因此把同一 run 续了两遍）；新增 `REASON_CROSS_PROCESS_CLAIMED` 并同批进 `docs/frame/agent.md` 枚举；`OSError` 按「锁是否已拿到」分流（`cross_process_claimed` vs `resume_failed`，善后抽成 `_record_resume_failure`）；取消分支加 `if not held: raise`（连锁都没拿到时不记 `cancelled_by_shutdown`）。判据 `tests/test_auto_resume_claim.py` **4 passed**（被持锁挡下 / 锁内二次确认 / 锁按 run 分文件 / **两进程真并发**：`subprocess` × 2 + 共享锁根，`executions.log` 恰一行），相邻回归 **206 passed**。**注入反证三次全红**（去文件锁 / 二次确认换陈旧判定 / 锁改整批一把）且逐字节复原。entry 级收口审查 = **通过**（C0/H0/M0/L0/Info3）：`resumable` 与 `skipped` 两栏并存属 81.2 既有口径（只在 lock 路径摘会让口径分叉）⇒ 保留并在注释与判据里钉住。


- 2026-11-29 **Step 07 `81.7` 置 `blocked`（真门：需用户裁决形态，无代码提交）**：按票面实现到判据时发现**规格自相矛盾** —— 续跑的唯一触发点是前台 run 的 `init_new_run`，此刻该前台 run 必然在执行中 ⇒「前台 run 已在同一 workspace 执行则不并发进入」这条闸门在**每一次真实触发**上都会命中，`resume` 档变成永远 `workspace_busy`、一条都不续（实测 `test_auto_resume_contract.py::test_auto_resume_failure_does_not_disturb_the_new_run` 转红 = 后台续跑根本没跑起来；另 `test_two_processes_resume_the_run_exactly_once` 的败者由 `cross_process_claimed` 变 `workspace_busy`，证明该闸门在最外层且挡住了本该执行的那次）。**源码改动已全部 `git checkout` 回退**（工作树 = `42e41128` 干净态，`pytest tests/test_auto_resume_claim.py tests/test_auto_resume_contract.py tests/test_auto_resume_cancel.py tests/test_auto_resume_drain.py -q` = **27 passed**），只留 `mark blocked` 与 plan 的两种形态分析。两选项：**A** 豁免触发这次 sweep 的那个 run（改动小、R2 字面仍被违背）；**B** 续跑排到触发 run 结束之后（真正串行，需重切 `write_set` 到 `run_lifecycle.py` 终结三处与可能的 `loop.py`）。连带：81.9 的 `after` 含 81.7 ⇒ 81.9/81.10 不可达；**81.8 与 81.11 不受影响，可先做**。


- 2026-11-29 **Step 07 收口（81.8 · A80 会话语义）**：复核证实 `resume()` / `resume_stream()` 调 `run(...)` **不传** `session_id` ⇒ 默认路径 `SessionStore.save` **零调用**、会话文件逐字节不变（台账原描述的「`save(base=None)` 整份覆盖」不可复现）；残存风险只剩「调用方同时给 `session_id` 与 `_resume`」（实测该组合确整份覆写、既有轮次消失）。**形态裁定 = ②「续跑不拥有会话文件」+ 入口唯一 fail-closed 屏蔽**：新增 `run_lifecycle.mask_session_id_on_resume()`，`AgentLoop.run()` / `run_stream()` 对称接线（屏蔽并存并留一条 WARNING），`persist_and_cache` 在续跑路径永远拿不到 `session_id` ⇒ 覆写结构上不可达；克隆 `session=None` 作第二道。判据 `TestResumeOwnsNoSessionFile` 三例 + `test_auto_resume_owns_no_session_file`；宿主收口轮实测 174 passed、`mkdocs build --strict` exit 0 / 0 WARNING、`ruff`/`format`/`mypy` 全绿。**越界裁定**（epic Notes 两条 Decision）：`auto_resume.py`（仅注释）与 `docs/frame/agent.md`（「续跑内容的落点」段 + clone 行 + 已知缺口 A80 句）补进 81.8 `write_set`，81.9 只做一致性复核 + 台账 A80 改写（其 description 已补 A80 口径）。**entry 级收口审查** C0/H0/M3/L3/Info2，M-1…L-3 **全部当轮落改**、Info 两条不处置，未闭合 0。
- 2026-11-29 **81.8 的宿主落改三条**：① 新用例改走 `.heagent/tmp` 的 run store（原写法往真实 `.heagent/runs` 每次写两条快照，实测 12447 → 12447 已归零）；② 补「默认续跑零屏蔽 WARNING」与 `snapshot.final_answer` 两条断言（注入 `if resume is None:` 与删 `run_stream` 屏蔽行均实测 1 failed，复原后 sha256 逐字节一致）；③ `test_auto_resume_owns_no_session_file` 的 docstring 订正为「层 1 = 牙，层 2 = 结构性兜底取证、不独立成立」。

- 2026-11-29 **Step 07 收口（81.11 · GUI 退出 drain）**：`gui/app.py` 新增模块级 `_drain_auto_resume_tasks`（与 `cli/http.py` 同形的延迟导入 + fail-safe，刻意重复不提取）+ `action_quit()`（`super()` 之前）与 `on_unmount()` 两处钩子；`on_unmount` 在 Textual 1.0 被 **await**（`textual/app.py:3416` 的 `await self._dispatch_message(events.Unmount())`）已由探针实测四条退出路径确认。判据 `tests/test_gui_auto_resume_drain.py` 4 例（drain 到终态含 GC 双断言 / 无任务静默幂等 / `App.exit()` 由 `on_unmount` 兜住且 spy `calls == ["drain"]` / drain 抛错不阻断退出）；宿主收口轮 `pytest` **61 passed**、`ruff`/`format`/`mypy` 全绿。三条注入反证全红后逐字节复原（删 `action_quit` 的 drain ⇒ 2 failed；`except Exception: raise` ⇒ 1 failed；`on_unmount` 改名 ⇒ 1 failed）。entry 级收口审查 C0/H0/M3/L4/Info2：M1 落 plan 未覆盖面、**M2（A82 口径只能写「不留 pending + 不二次执行」，快照仍 RUNNING）与 M3（81.9 点名三个 drain 入口）升层**，均已写进 81.9 的 `after=[4,6,7,8,11]` 与 description；L1–L4/I2 记 plan 未覆盖面，未闭合 0。
- 2026-11-29 **新缺口交用户裁决（M1 升层）**：GUI 的手动续跑 `gui/screens/runs.py:140`（`_pending_resume`）与前台 `gui/screens/chat.py:188/244`（`_pending_submit`）都不进 `_AUTO_RESUME_TASKS` ⇒ 退出时不被 drain（R4 字面只覆盖后台续跑任务）。`bridge.cancel()` 已取消前台 task 但不 await，后果与崩溃同形、由下一进程 sweep + 跨进程 claim 兜底 ⇒ 「GUI 退出是否应等前台 run 收尾」属设计裁决，81.9 在台账开新 A 号（全局最大号 + 1）承接，**待用户表态**。

- 2026-11-29 **用户裁决（原话「1 b. 其他按你」）** ⇒ ① 81.7 取**形态 B（真正 run 串行）**；② GUI 前台/手动续跑缺口由宿主裁定：**不扩 drain 面**（`bridge.cancel()` 只取消不 await，退出与崩溃同形，靠下一进程 sweep + 跨进程 claim 兜底），台账由 81.9 开新 A 号登记为已知缺口。
- 2026-11-29 **Step 07 收口（81.7 · 形态 B）**：`mode=resume` 下 `init_new_run` 的 sweep 只挂起（`loop._pending_auto_resume`），投递点移到 `execute_run` / `stream_run` 的 `finally`（**落盘 → 释放 workspace 锁 → 投递** 固定顺序）；workspace 闸门 = `auto_resume.workspace_lock_path()`（`.heagent/workspace-<sha256(root)[:16]>.lock`，唯一推导点），前台非阻塞持有、续跑整批非阻塞尝试（`workspace_busy`，并**回灌**候选到挂起清单）。新常量 `REASON_WORKSPACE_BUSY` + `docs/frame/agent.md` 枚举/新段同批。判据 `tests/test_auto_resume_workspace.py` **6 例**（时序 / 整批 workspace_busy + 回灌 / 不同 root 互不阻塞 / report·off 零行为 / 投递晚于释放锁 / 流式同口径）；宿主实测 `pytest -k "auto_resume or agent_loop or session_resume or hooks or run_store or story_loop"` = **268 passed / 2 skipped**、`ruff`/`format`/`mypy` 全绿、`mkdocs build --strict` exit 0 / 0 WARNING。注入反证四条全红后复原（投递点挪回 init_new_run / 锁键去掉 workspace 分量 / 释放与投递调序 / 删流式入口投递）；其中「调序」首轮**假绿**（投递只 `create_task`，任务跑到时锁已放），补确定性判据（记录型替身量「投递那一刻锁是否已关」）后才红。
- 2026-11-29 **81.7 entry 级收口审查** C0/H2/M4/L2/Info1（H2 均当轮落改）：H1 闸门忙候选永久丢失 ⇒ 增 `requeue` 回灌；H2 取锁在 `try` 之外（取消落在抢锁 await 上会跳过 finally 三步）⇒ 取锁移进 `try`；M1 流式入口零判据 ⇒ 补 `test_stream_run_delivers_after_release_too`；M2 锁根 cwd 锚定边界与 M4 互斥**单向**已写成文；M3 测试 settings 单例 ⇒ 加 `clean_settings`；L1/L2 措辞与空操作注释订正；Info-2 已闭合项（不自投递 / 不重复投递 / flock 同进程互斥 / clone 不共享挂起清单）。**残余缺口（升层 81.9）**：单次 `heagent run` 进程收尾会取消刚投递的批次 ⇒ 自动续跑在单次入口不生效（长生命周期进程不受影响），登记为已知缺口，且 **81.10 的真机承兑不得用单次 `heagent run` 触发**（票面已改）。
- 2026-11-29 **实现子会话超限**：81.7 的实现子会话在写出源码后超 60 次迭代无最终回报 ⇒ 宿主接手补齐测试（6 例）、文档、plan 与全部门禁；这也是「调序注入首轮假绿」被发现的原因（子会话未跑到判据校对）。

- 2026-11-29 **Step 07 收口（81.9 · 文档同步与五条台账闭合）**：`docs/frame/agent.md` 补 `resume` 档收尾汇总行（含「按 `candidates=` 分流两类日志行」的承兑口径）+ 取消路径摘标记（三件事 / `shield` 理由 / 覆盖面窗口 / 三例判据）+ 已知缺口段按五条闭合重述 + 常数表补锁根与超时；`docs/frame/engine.md` 新增「全新 run 启动时的三段维护顺序」段（A84）；台账 A79/A80/A82/A83/A84 从活动表与速读节移入 `retrospective-all-cycles.md` §三「本轮闭合」（每条带 origin + entry ref + 判据指针，并写死三条防误读口径：A80 原描述已被证伪 / A82 的 drain 不保证「不留 RUNNING」/ A79 两条残余边界仍写明接受）；**新开 A85**（`frozen`，类别 = 已知缺口）承接 S11 的 GUI 前台/手动续跑不进 drain；`epic-overview.md` 新增「1.5 Goal-5 epic 登记（E80 / E81）」并改两处计数；`_bmad-output/README.md` 导航行同步。四处计数 **9 条 → 5 条**（frozen 3：A65/A81/A85；active 2：A55/A67），A 号按「全台账最大号 A84 + 1」取证。判据 `pytest` 六守卫 + `security_posture` = **107 passed**、`mkdocs build --strict` exit 0 / 0 WARNING；两条注入反证（速读节删 A67 / 活动表删 A55）全红后 `sha256` 逐字节复原。
- 2026-11-29 **81.9 的实现子会话同样超限**（60 次迭代无最终回报）⇒ 宿主接手补 plan、注入反证与门禁复跑；台账与文档改动由子会话落盘、宿主逐处复核。
- 2026-11-29 **`auto` 停在唯一剩余真门**：81.10 是 `hitl`（真机双进程承兑，须人操作），不在自动放行之列；epic 收口三审的前置「全部 entry 达 built/in-review/done」未满足（81.10 仍 `planned`）⇒ 三审不触发、Step 08 未开跑。

- 2026-11-29 **`auto` 第四轮起手取证（命中同一 `hitl` 真门，未做任何自动推进）**：`tickets.py status docs/Goal-5/tickets` 实测 `counts {total: 21, done: 10, review: 10, planned: 1}`、`ready_to_start = [81.10]`、`blocked` 空、`problems` 无、`unpinned_after` / `undeclared_after` / `order_conflict` 全空；工作树 clean、HEAD `8932d81c`。**调用口径订正**：`--project-root` 必须是仓库根（或省略让脚本从 cwd 上溯找 `_bmad/`），指 `docs/Goal-5/tickets` 现报 `cannot read the BMad config: …/_bmad/scripts/config_utils.py is missing`。本次新增三项取证：① 精确判据 `grep -ahE ' WARNING \[heagent\.agent\.auto_resume\] run_auto_resume '` 命中 **4 行**、全部 `mode=report`（较 80.7 那轮多出 3 行：17:23:28 `candidates=5`、18:05:15 `candidates=2`、18:11:56 `candidates=2`），`mode=resume` 全局 **0 行** ⇒ 81.10 的真机承兑从未执行；② 项目 `.env` 现为默认关姿态（`RUN_AUTO_RESUME_ENABLED` / `RUN_AUTO_RESUME_MODE` 两行均注释，有效键 0 条）；③ `.heagent/runs/` 现存 **6743** 份快照（completed 5690 / failed 1016 / **running 37**）、`.alive` 心跳 **0** 个 ⇒ 陈旧候选现成、无需另行制造（running 的 `updated_at` 10:18–14:07；容器时钟 11:45Z ≈ 本地 19:45 ⇒ 早于 13:45 者已过 `run_stale_idle_hours=6.0`）。epic 收口三审前置未满足（81.10 仍 `planned`）⇒ 不触发。

- 2026-11-29 **`auto` 第五轮起手取证（命中同一 `hitl` 真门，未做任何自动推进）**：`tickets.py status|next docs/Goal-5` 实测仍为 `counts {total: 21, done: 10, review: 10, planned: 1}`、`ready_to_start = [81.10]`、`blocked` 空、`problems` 无、三项依赖检查全空；工作树 clean、HEAD `8b48c2fc`。三项新取证：① 精确判据 `grep -ahE ' WARNING \[heagent\.agent\.auto_resume\] run_auto_resume '` 命中仍 **4 行、全部 `mode=report`**，`mode=resume` 全局 **0 行** ⇒ 人工半场仍未执行；② 项目 `.env` 仍是默认关（`RUN_AUTO_RESUME_ENABLED` / `RUN_AUTO_RESUME_MODE` 两行注释，有效键 0 条）；③ **第四轮记的「37 条现成种子」已失效** —— `.heagent/runs/` 现 6747 份快照里 `running` 只剩 **2** 条（completed 5694 / failed 1051），因为 `close_stale_runs_once()` 在每个新 run 启动时都在扫，陈旧 running 已被陆续收尾成 failed；仅存的 `33c361dd…` 的 `updated_at` = 14:07（约 5.9h，刚好在 6.0h 阈值边缘），另一条是当轮新起的 ⇒ **种子不可再靠「现成的」**，已在交接块改写并交付造种脚本。
- 2026-11-29 **交付人工半场的造种/清理工具（未执行、不改变任何目标状态）**：`hitl` 条目 81.10 需要「第二条 sweep 那一刻恰有一个已知陈旧候选」，故提供 stdlib-only 的 `.heagent/tmp/seed-stale-run.py`（gitignored，默认 dry-run，`--apply` 才写盘；`--cleanup <run_id>` 清配套 `.json/.lock/.alive`）。已用 `.heagent/tmp/seedtest/`（临时副本，非真实 runs 目录）实测三轮：dry-run 不写盘 → `--apply` 写出 `updated_at = now-7h` 的 running 快照 → 用真实 `RunStore.close_stale_running(max_idle_hours=6.0)` 判据得 `closed = [<种子>]`、快照转 `failed`、日志 `idle 7.0h`（`updated_at` 按不变量保持末次真实活动时刻）。临时副本与校验脚本已删，真实 runs 目录零写入。

- 2026-11-29 **`auto` 第六轮起手取证（命中同一 `hitl` 真门，未做任何自动推进）**：`tickets.py next docs/Goal-5` 实测 `ready_to_start = [('81.10', hitl=True)]`、`in_progress` 10 条、`blocked` 空、三项依赖检查全空；工作树 clean、HEAD `7ccdb58d`。判据复核：精确 grep 仅 **4 行 `mode=report`**、`mode=resume` **0 行**；`.env:85-86` 两行注释、有效键 0 条 ⇒ 人工半场仍未执行。
- 2026-11-29 **造种脚本升级为「确定可续」，修掉三处会让人工半场白跑一次的隐患**（`.heagent/tmp/seed-stale-run.py`，gitignored，全部实测在临时副本上进行、真实 runs 零写入）：
  - ① **在途工具模板会被判 `in_flight_tool` 而只落 skipped、不续跑** ⇒ 新增 `--from-resumable`：按 `_in_flight_tool_id` 口径（复刻 `agent/auto_resume.py:176`，AD-80-4）过滤模板，并优先最短 prompt（续跑最快结束）。实测真实 runs 有 **974** 条 failed+干净 / **77** 条 failed+在途；复刻与生产一致（`0bcccc8a…` 被判在途 `1`，而 17:23 那条真 `run_auto_resume mode=report` 日志里该 run 正是 `in_flight_tool:1`）。负向反证：把在途样例排最前，脚本仍排除它。
  - ② **`--verify` 用错判据**（本轮当场发现）：`judge_closed_auto_resume` 要求快照已收尾，对 `running` 种子报 `not_closed` ⇒ 改为模拟**两道真实闸门**：`judge_auto_resume`（sweep 当场判、刻意不看 status）+ 内存翻成 `failed` 后的 `judge_closed_auto_resume`（锁内二次确认），两关实测均 `resumable=True reason=ok`。端到端再验一次：真实 `close_stale_running(max_idle_hours=6.0)` 收尾该种子（日志 `idle 8.0h`）→ 判定器 `reason=ok`。
  - ③ **`AUTO_RESUME_MAX_PER_PROCESS=1` 的竞争面**：`close_stale_runs_once()` 返回**升序** run_id、每进程只续**第一条**，其余落 `max_per_process` ⇒ 随机 uuid4 种子在有第二个陈旧 run 时约 50% 会输。改为**低序 id**（前置 6 个 0，被压过概率 ~1/16M），并新增 `--check-stale [--seed-id]` 列出竞争面。
  - 附带修：`--check-stale` 起初算出 `idle=-8.00h` —— 快照 `updated_at` 是**本地时间**而容器 `datetime.now()` 是 UTC ⇒ 新增 `_effective_now()`（最新快照时刻为参考，宿主机上行为不变）；判陈阈值与造种余量拆开（`--threshold` 默认 6.0 = 真实配置，造种 `--idle-hours` 默认 7.0 留余量）。
  - **实测竞争事实**：现存的 `33c361dd4ed641b6ac965d8294483831` 已 5.96h，约 2 分钟后越 6.0h ⇒ 人工半场触发时它会与种子竞争，靠低序 id 压过（`000000…` < `33c3…`），`--check-stale --seed-id` 显示「✓ 种子的 run_id 排在所有陈旧候选之前」。

- 2026-11-29 **`/loop next` 第七轮起手取证（命中同一 `hitl` 真门，未做任何自动推进）**：`next docs/Goal-5` 实测 `ready_to_start = [{ref: 81.10, hitl: true}]`、`in_progress` 10 条、`blocked` 空、三项依赖检查全空；全树 `counts {total: 21, done: 10, review: 10, planned: 1}`；工作树 clean、HEAD `f3f2ee4a`。三项判据复核：① 精确判据 `grep -ahE ' WARNING \[heagent\.agent\.auto_resume\] run_auto_resume '` 命中仍 **4 行、全 `mode=report`**（14:52 / 17:23 / 18:05 / 18:11），`mode=resume` 全局 **0 行** ⇒ 人工半场仍未执行；② `.env:85-86` 两行仍注释、`^RUN_AUTO_RESUME` 有效键 **0** 条 ⇒ 仍是默认关姿态；③ `.heagent/runs/` 现 **6750** 份快照（completed 5697 / failed 1051 / running 2、`.alive` 0 个），`--check-stale` 判陈 **1** 条 = `33c361dd…`（`idle=6.02h`，已越 6.0h），另一条 `d0e04998…` 是本轮会话自己的 run（`updated_at` 20:09、随轮刷新）⇒ 「现成种子」彻底失效。造种脚本两次 dry-run 复跑正常、真实 runs 零写入：`--from-resumable` 选模板 `e8bb3952…`（prompt 1 字符）、拟写低序 id `000000af738345cb9503e85366f64b9b`、`updated_at = now-7.0h`（974 条干净 failed / 77 条在途被排除）；`--check-stale` 输出与阈值口径一致。epic 收口三审前置（全部 entry 达 built/in-review/done）未满足 ⇒ 不触发。

- 2026-11-29 **`/loop auto` 第八轮起手取证（命中同一 `hitl` 真门，未做任何自动推进）**：三项判据与第七轮逐项同值 —— 精确 grep 仍 **4 行、全 `mode=report`**、`mode=resume` **0 行**；`.env:85-86` 两行注释（有效键 **0**）；`next` 仍 `ready_to_start = [81.10 (hitl=True)]`、全树 `counts {total: 21, done: 10, review: 10, planned: 1}`、`blocked` 空；HEAD `f3f2ee4a`。**本轮补充取证**：81.10 的 plan **尚不存在**（`find docs/Goal-5 81.10` 返回 `file: null` / `status: ""`，预期路径 `…/tickets/story-e81-s10-hitl-plan.md`）⇒ 人工半场的 runbook 只能由交接块承载；且承兑判据「另有且仅有 `cross_process_claimed` / `workspace_busy` 一条」**要求第二条 sweep 来自第二个长生命周期入口**（daemon + `heagent gui`，或两个 daemon），单进程只跑一次 sweep 只能拿到续跑公告、拿不到争用行。

- 2026-11-29 **用户裁决「2」⇒ 81.10 重切为机器可承兑形态（Step 06 重切 + 当轮实现 + entry 级收口审查）**：原票面是真机 `hitl`（需宿主写 `.env`、重启 daemon、两个长生命周期入口的人工时序），连续两轮取证都停在门前 ⇒ 重切为 `tests/test_auto_resume_end_to_end.py`（`hitl=false`、`write_set` 只含该文件、`verify` 换六例 + 五条注入）。判据面划分：本票 = 真配置 + 真 `AgentLoop.run()` 全链路（公告 / 汇总行 / 终态 / 标记摘除 / 不为续跑另开 run）+ 两个真子进程「后起零续跑、全局恰一条公告」+ `report`/`off` 两档零执行 + **E 闸门忙经生产 `requeue` 闭包回灌后下一次投递真续** + **F 前台 run 抛错时 `finally` 仍投递**；争用 reason（`cross_process_claimed`/`workspace_busy`）仍住 `test_auto_resume_claim.py`/`test_auto_resume_workspace.py`；真机双入口承兑转 `brief.md`「延期项」（外部前置）。实测：本票 **6 passed**、9 文件相邻回归 **96 passed**、文档与台账守卫 **66 passed**、`ruff` 全绿；注入反证 **5 条全红**（不投递 4 failed / 投递挪回 init 2 failed / report 走 submit 1 failed / off 也挂起 1 failed / requeue 空转 1 failed），复原后 `src/` 零残留（两次撞 9p `Errno 22`，用 `git checkout --` 归位）。**entry 级收口审查 = 有条件通过（C0/H0/M5/L6）**，五条 Medium 当轮落改：① A 例等待顺序（公告在 `resume()` 之前、汇总行在收尾）、② 票面 verify 的 off 半句事实错误、③ plan 把竞态注入写成确定性红、④ 生产 `requeue` 闭包无判据（补 E 例）、⑤ 失败路径投递无判据（补 F 例）；L1–L3/L5/L6 全部落改，L4（真实重放起点）声明不由本票覆盖。
- 2026-11-29 **E81 epic 收口三审（单文档三镜头：`task_parallel` 三路只读审读 → 宿主串行核验 → 统一落改）**：报告
`tickets/epic-81-auto-resume-hardening/epic-81-auto-resume-hardening-review.md`，回顾 `…-retrospective.md`（含 `## 三审记录`，
未闭合 **0**）。合并后计数 = Critical **0** / High **2** / Medium **7** / Low **15**。两条 High：① 额度按「占位」而非
「真开跑」计数 ⇒ 一条被别进程占住的 run 白烧本进程唯一额度、后续候选全 `max_per_process` 且不回灌（`cross_process_claimed`
→ 候选永久丢失）；② `tests/cli/test_runs_cmd.py::_fingerprint` 的 `glob("*")` 对 `tmp_path/runs/*.json` 恒返回 `{}`
⇒「只读不写盘」自证恒真（A83 的闭合证据链因此断过）。镜头一首次派单因通读 11 份 plan 超 60 次迭代未回报，收紧到
「epic + 票面 verify + 2 份 plan」重跑通过。
- 2026-11-29 **收口轮落改 19 处（全部带判据或文档指针，未闭合 0）**：
  ① `_RESUMED_RUN_IDS` 与 `_ATTEMPTED_RUN_IDS` 拆开（额度只记真开跑）+ 判据 `test_a_claimed_run_does_not_burn_the_process_budget`；
  ② 盘面过滤下沉到扫描层 `_downgrade_when_trace_present`（`report` / `resume` 两档同源，判定器本身未改）+ 判据
  `test_report_and_resume_modes_agree_on_a_traced_run`（连带订正 visibility 的期望 reason：`already_attempted` → `already_resumed`）；
  ③ `_fingerprint` 改 `rglob` + 相对路径键；④ `_snapshot_paths` 每份快照只 `stat` 一次 + 判据 `test_each_snapshot_is_stated_exactly_once`；
  ⑤ `EmbeddedHttpService.close()` / `_serve_web` 的 drain 进 `finally` + 判据 `test_drain_runs_even_when_a_listener_close_raises`；
  ⑥ 补 `OSError`「锁已拿到」分支判据（`resume_failed` + 摘标记 + 前缀，不记成 `cross_process_claimed`）；⑦ `coverage` job 装
  `.[dev,gui,http]`（GUI 4 例原在 CI 恒 skip）；⑧ 台账新增 **A86**（短命入口不适用，`active`）+ 四处计数 5 → 6；
  ⑨ epic Outcome / R4 字面按 S11 Decision 订正（「不留 pending + 不产生第二次执行」）；⑩ frame 已知缺口段补 A86 与「取消过
  的 run 此后不再自动续」；其余为 docstring / 注释 / 死配置 / None 防御等 Low 项（明细见报告的「落改清单」）。
  **注入反证 5 条实跑**（额度 / 盘面过滤 / drain `finally` / 单次 stat / 只读自证双跑对照：新指纹红、旧 `glob` 指纹绿），
  全部「红 → 逐字节复原 → 绿」。
- 2026-11-29 **收口轮门禁实测**：判据面 **299 passed**（15 文件）、落改后复跑 **196 passed**（13 文件）、台账两守卫
  **16 passed**、文档/CI/发版守卫 **31 passed / 1 skipped**、`ruff check` / `format --check`（`src tests scripts`）全绿、
  `mypy` 五个改动源文件无 issue、`contract_snapshot --check` 五份 `[OK]`、`mkdocs build --strict` exit 0 / 0 WARNING。
  **口径提醒**：`ruff check .` 会把 `.heagent/tmp/py311-venv-linux` 扫进来（2490 条噪声）⇒ 门禁三段写 `src tests scripts`。

- 2026-11-29 **Step 08 系统集成及测试（E81 轮，放行）**：`step-08-system-integration-test/report.md` 追加「第二轮 · E81」
三节（评审发现 / 质量门禁 / 系统集成结论）；逐 epic 报告
`tickets/epic-81-auto-resume-hardening/epic-81-auto-resume-hardening-integration-report.md` 记 I1–I7 七个集成场景与确切计数：
I1 主路径 **6 passed**、I2 争用与闸门 **12 passed**、I3 取消与退出 **38 passed**、I4 可见性与只读重算 **30 passed**、
I5 契约面 **119 passed** + 五份 `[OK]`、I6 文档与台账 **47 passed / 1 skipped**、I7 跨 epic 端到端 **196 passed** +
真机 `heagent runs auto-resume` 在 **7030** 份快照上 `resumable=0 skipped=3 scanned=3/7030`（exit 0、零写盘）。
**质量门禁实测**：全量 `pytest -m "not integration and not benchmark"`（node 在 PATH）= **6146 passed / 2 failed / 18 skipped /
30 deselected / 1 xfailed**（502s）；两条红经 `scripts/verify_baseline.py "tests/test_epic35.py::TestWebFetchGuardContent"`
判 **environmental**（工作树与 HEAD 副本同谱，容器无 DNS）；`ruff check`/`format --check`（`src tests scripts`）全绿、
`mypy src` 仅既有 `winjob.py:91` 平台噪声（244 文件）、`bandit -r src/ -ll` 0 High / 0 Medium、`mkdocs build --strict`
exit 0 / 0 WARNING、`contract_snapshot --check` 五份 `[OK]`。
- 2026-11-29 **放行**：逐条 `mark done`（81.1–81.11，其中 81.2/81.3 首跑撞 9p `Errno 22`，重跑即成功）、epic 容器置 `done`、
goal 状态置 `done`；放行前复核三项：① `-review.md` 每条发现带层内去向且**未闭合 0**；② `brief.md`「延期项」仅 1 条
（类别 = 外部前置：真机双入口承兑）；③ `tickets.py status` 无 `blocked` / `unknown` / `problems`，三项依赖检查全空。

- 2026-11-29 **`/loop auto` 第九轮起手取证（goal 已完成，停在 goal 完成停点，未做任何状态推进）**：`docs/current` = `Goal-5`；
  `tickets.py status docs/Goal-5` ⇒ `counts {total: 21, done: 21}`、两个 epic 容器均 `done`、`problems` 无、
  `unpinned_after` / `undeclared_after` / `order_conflict` 全空；`next` ⇒ `ready_to_refine` / `ready_to_start` / `in_progress` /
  `blocked` 四项全空；工作树 clean、HEAD `f0a7f793`（Step 08 放行，E81 收口为 done）。延期项复核：`brief.md` 仅 1 条，
  类别 = 外部前置（真机双入口承兑），符合「出 goal 三类」⇒ Step 08 放行与 goal 置 `done` 均已完成，`auto` 无下一步可驱动。

- 2026-11-29 **用户裁决（原话「都改」）⇒ A86 按形态①实施并闭合（不转 frozen）**：新增
  `run_lifecycle.settle_auto_resume_tasks()`（不取消、不超时，只 `asyncio.wait` 到批次自然跑完），调用点接在
  `cli/interactive.py::_run_single` 的 `finally`（活动回顾 / `end_run` 之后、内嵌服务关闭之前）⇒ 单次入口不再把刚投递的
  续跑批次带走；daemon / GUI / `http-server` 的 `drain`（先 `cancel()`）语义**不变**。判据：`tests/test_auto_resume_drain.py`
  新增 3 例（等自然完成且不取消 / 已结束不计数且空集合静默 / 批次抛错不打断退出）+ 新文件
  `tests/test_auto_resume_single_entry.py` 3 例（正常路径等到 / 失败路径 `finally` 也等到 / 无批次纯 no-op）。
  注入反证 2 条：删 `_run_single` 的 settle 调用 ⇒ 2 failed；把 settle 写成先 `cancel()` ⇒ 4 failed（含 drain 两例），
  复原后 9 passed 逐字绿。门禁：`ruff check` / `format --check`（`src tests scripts`）全绿、`mypy` 两源文件无 issue、
  相邻回归 **213 passed**、台账与文档守卫 **82 passed**、`mkdocs build --strict` exit 0。台账：A86 从活动表与速读节迁入
  `retrospective-all-cycles.md` §三「本轮闭合」，四处计数 **6 → 5**；`docs/frame/agent.md` 的 A86 条改为「已闭合」并新增
  「短命入口的 settle」段。**口径**：本条**没有真机证据**（容器无外网、跑不了真实 provider），机器侧走完整 `_run_single`
  收尾路径承兑，与 E81-S10「真机 hitl 重切为机器承兑」同一取舍。

- 2026-11-29 **只读 `/loop review`（用户回「1」，审查 Goal-5 全部状态与产物，零改动）**：结论 = **通过**（Critical 0 / High 0 /
  Medium 1 / Low 5）。M1 = goal 信封未随 E81 追加重切 —— `brief.md` 的 Requirements 只到 `R1–R8`（E80 口径），Boundaries
  仍写「不做跨进程 claim/租约」「不修 resume 的会话整份覆盖缺陷（只登记）」，而 E81-S06 已交付按 run 的跨进程 claim、
  E81-S08 已交付「续跑不拥有会话文件」⇒ 两处与已交付事实相反。L1 = 81.5 票面 `verify` 仍指不存在的
  `tests/cli/test_http_embed.py`（订正留痕在 plan:41 与 `epic-81-…md:99`）；L2 = 两份 plan 的 `baseline_revision` 是 8 位短 SHA；
  L3 = Step 08 报告的 E81 轮三节用 `###`（按 `## 评审发现` 抽取只命中第一轮）；L4 = `E81-S09-plan.md` 无 entry 级
  收口审查结论段；L5 = `epic-overview.md:52` 指向不存在的 `docs/frame.md`。实测：票树 `counts {total: 21, done: 21}`、
  `next` 四项全空、声称的用例数复核 **39 passed**、台账与文档守卫 **91 passed / 1 skipped**。
- 2026-11-29 **用户裁决（原话「1 2 3」）** ⇒ 按编号顺序执行：① 修 L2–L5（不动冻结段）；② `brief.md` 追加 `Decision:` 行覆盖
  M1（不重切 Requirements）；③ 走 Step 04 重切信封（补 E81 段 `R9–R14` + `Done when` 增量 + 两条 Boundary 取代注记），
  停在审批门等放行。
- 2026-11-29 **落改（L2–L5 + M1 信封重切，共 6 文件 / +51 −8）**：`brief.md` +33（`Requirements · E81 增量（R9–R14）`、
  `Done when · E81 增量`、两条 Boundary 加「自 E81 起部分取代」注记、Notes 两条 Decision）；`progress.md` 步骤表 04 行标注
  「二次重切待审批」+ 本三条日志；`step-08-…/report.md` 的 E81 轮三节 `###` → `##` 并加轮次后缀（`## 第二轮 · E81` 改为
  一行加粗说明，避免空章节）；`E81-S09-plan.md` 的 `baseline_revision` 补全 40 位 + 新增「entry 级收口审查（口径订正）」
  段（如实写「由 epic 三审覆盖、不补造计数」）；`E81-S10-plan.md` 的 `baseline_revision` 补全 40 位；
  `epic-overview.md:52` 的 `docs/frame.md` 订正为 `docs/framework.md` §五。**L1 未改**（改票面属 Step 06 重切口径）。
  门禁实测：`pytest` 六守卫 **91 passed / 1 skipped**、`mkdocs build --strict` **rc=0 / 0 WARNING**、`tickets.py status` 仍
  `counts {total: 21, done: 21}` / `problems` 无 / 三项依赖检查全空（信封重切不触碰票面，故票树零变化）。

- 2026-11-29 **用户裁决（原话「3 4」）** ⇒ ① **先不提交**，并把两条 Boundary 的「取代注记」改成**直接重写旧句**（更彻底）；
  ② 顺带处理 L1：走 Step 06 重切把 81.5 票面 `verify` 的路径回写为 `tests/test_cli_http_lifecycle.py`。
- 2026-11-29 **落改（第二轮）**：`brief.md` 的 Boundaries 两条旧句删除并按新事实重写（「不做跨进程 claim/租约」→「不做 run 级
  租约，跨进程互斥只做按 run 的 flock（`R9`）、串行按 `R10`」；「不修 resume 会话覆盖（只登记）」→「`R11` 定稿，不再列为待修
  缺陷」），对应 Notes 的两条 Decision 同步改写；`tickets.toml` 的 81.5 `verify` 路径回写（三条编号判据与
  `description`/`covers`/`after`/`write_set` 逐字未动）；`epic-81-…md` Notes 追加「Step 06 重切回写票面」Decision；
  `E81-S05-drain-a822-plan.md` 补一句「票面已回写、无悬空路径」；步骤表 04/06 行与交接块同步。门禁实测：
  `pytest tests/test_auto_resume_drain.py tests/test_cli_http_lifecycle.py -q` = **33 passed**（= 票面 verify 原文）、
  `tickets.py status docs/Goal-5` 仍 `counts {total: 21, done: 21}` / `problems` 无 / 三项依赖检查空、
  `tickets.toml` 内 `test_http_embed` 命中 **0**、文档/台账守卫 **96 passed / 1 skipped**、`mkdocs build --strict` rc=0 / 0 WARNING。
  **两道审批门仍开着、本轮未提交。**
- 2026-11-29 **用户裁决（原话「1」）⇒ 两道重切审批门同时放行**：Step 04（`brief.md` 的 `Requirements · E81 增量
  （R9–R14）` + `Done when · E81 增量` + 两条 Boundary 按新事实重写）与 Step 06（81.5 票面 `verify` 路径回写 +
  epic-81 Notes 的 Decision）均置 approved；同时授权按呈报的提交信息与 9 文件清单入库。放行前复核：文档/台账守卫
  96 passed / 1 skipped、`mkdocs --strict` rc=0 / 0 WARNING、票树 `counts {total: 21, done: 21}` / `problems` 无。

- 2026-11-30 **第二轮只读 `/loop review`（HEAD `3d8a62c9`）**：发现 M1（代码提交 `3d8a62c9` 把单次入口改成「先 `close` 再
  `settle`」并给 `close()` 加 `drain_auto_resume` 开关，但 `docs/frame/agent.md` 两处、`retrospective` A86 条与上一条 A86 记录仍写
  「内嵌服务关闭之前 ⇒ close 的 drain 再见到时集合已空」，且新形参在文档面零命中）+ L1（`settle` 不在 `close()` 的异常兜底内，
  无判据）+ L2（信封 `R12` 写「CLI/HTTP/GUI 退出均有界 drain」，与单次入口的 settle 语义冲突）+ L3（`epic-overview.md` 还有
  `:16` / `:123` 两处指向不存在的 `docs/frame.md`）+ L4（本文件头部未反映 review 轮）。
- 2026-11-30 **用户裁决（原话「1 3」）** ⇒ ① 修 M1 + L3 + L4（纯文档面）；③ 修 M1 + L1（含一例新判据）。**L2 未纳入本轮**，仍开着。
- 2026-11-30 **落改（M1 + L1 + L3 + L4）**：`cli/interactive.py::_run_single` 的两条收尾改 `try/finally`（`close()` 抛错也跑到
  `settle`，原异常照常传播）；`tests/test_auto_resume_single_entry.py` 新增判据 5「close 抛错仍 settle」（文件头判据表与注入
  反证段同批补）；`docs/frame/agent.md` 的 drain 入口表 `close()` 行补 `drain_auto_resume` 说明、短命入口段按**先 close 再
  settle** 重写（两个理由 + 二次 close 早退 + try/finally）；`retrospective-all-cycles.md` 的 A86 条补 2026-11-30 订正句与判据
  五例；`epic-overview.md` 两处 `docs/frame.md` 订正；本文件头部（L4）与本条日志。**订正上一条 A86 记录**：其「内嵌服务关闭
  之前」与「close 的 drain 再见到时集合已空」自 `3d8a62c9` 起作废（现由 close 的 `drain_auto_resume=False` 显式移交 settle），
  按「决策日志只增不改」在此留痕、不改写原文。门禁：单文件 **5 passed**、三文件 **39 passed**、注入反证（拆掉 try/finally）
  ⇒ 新例 **1 failed**、复原后 5 passed；`ruff` / `mypy` 与八守卫 + `mkdocs --strict` 见提交前实测。
- 2026-11-30 **用户裁决（原话「2」）** ⇒ 先修 L2（信封 `R12` 措辞：把「CLI/HTTP/GUI 退出均有界 drain」拆成
  「daemon / GUI / `http-server` 走有界 drain；单次 `heagent run` 走 settle」，来源补 A86），并与本轮改动一起提交。
  L2 只改措辞、口径未变，E81 的 `R4` 原文与 `tickets.toml` 逐字未动；`Decision: 2026-11-30` 已写进 `brief.md` 的 Notes。
  至此第二轮 review 的 M1 / L1 / L2 / L3 / L4 **全部闭合**。

- 2026-12-01 **第三轮只读 `/loop review`（HEAD `3ac93982`）**：结论 = 通过但有保留（Critical 0 / **High 2** / Medium 1 / Low 2）。
  H1 = 工作树 25 项未提交改动（新公开端点 `GET /api/runs/{run_id}` + run id 空间统一 + 三份契约基线 + 五处文档 + 新增
  `tests/network/test_run_detail_endpoint.py`）在 Goal-5 票树 / `progress.md` / 台账**零落脚**，而本文件仍写「下一条 none」；
  H2 = 放行后四个 `fix(e81)` 提交（`b5f0066a` / `b214d2ab` / `fc6ac862` / `0b084d63`）改了 E81 已 `done` 的收尾链并同步
  `docs/frame/agent.md`，但 goal 侧零记载，且本文件把落改形态记成 `try/finally`（现行代码已是 `settle_after_close`）、
  `tests/test_auto_resume_single_entry.py` 已从 5 例涨到 **14 例**；M1 = 本文件头部与决策日志末条自相矛盾（第二轮 review
  「落改中」vs「全部闭合」）；L1 = 21 份 plan 只有 4 份符合 Step 06 的 `<E编号>-S<mm>-<kebab>-plan.md` 命名口径；
  L2 = 交接块的 HEAD / 水位已过期。已核通过项：票树 21/21、`next` 四项全空、21 份 plan 全 `status: done` 且两个
  必备章节齐、票面 `verify` 提到的 27 个测试路径全部存在、`brief.md` 延期项只 1 条外部前置、台账三处计数 5 条一致、
  台账/文档/发版守卫 33 passed / 1 skipped、`mkdocs build --strict` rc=0。
- 2026-12-01 **用户裁决（原话「1 并入goal5. 2:新开. 3 统一改.」）** ⇒ ① H1 并入 Goal-5（追加 E82）；② H2 按新工作
  **新开** epic 承接（追加 E83，不重开已放行的 E81）；③ M1 / L1 / L2 一并落改（含 17 份 plan 改名统一）。
- 2026-12-01 **Step 04 重切落盘（E82 / E83 追加切片）**：`tickets/tickets.toml` 追加两段 `[[epic]]`（`id = 82` / `83`，
  `code = "E82"` / `"E83"`，`covers` = epic 本地 R1–R4，`after = []`，`status: in-progress`——脚本的
  `CONTAINER_STATUSES` 不含 `planned`，写它会让整棵树 `load_container` 失败）；两个薄 epic 文件 `refined: false` +
  **无 Requirements**；`brief.md` 追加 `Requirements · E82–E83 增量（R15–R22，2026-12-01 重切）`（首行写编号映射
  `R15–R18 ≡ E82 R1–R4`、`R19–R22 ≡ E83 R1–R4`）+ `Done when · E82–E83 增量` + `Boundaries` 两条 + `Notes` 两条
  `Decision: 2026-12-01`；`step-04-define-product-scope/report.md` 追加「附：E82–E83 追加切片」。既有
  `## 原始需求` / `R1–R14` / 既有 Boundaries / 既有 Done when 逐字未动。
- 2026-12-01 **Step 06 细化落盘（6 条 entry）**：E82 写定 `R1–R4`（← 信封 R15–R18）+ 4 条串行 entry（82.1 端点与纯读投影 /
  82.2 盘上回填两级读侧 / 82.3 run id 空间统一 / 82.4 契约基线与文档同步，`after` 链 1→2→3→4，**不设 `parallel_group`**
  ——`tests/network/test_run_detail_endpoint.py` 是前三条的共享写集）；E83 写定 `R1–R4`（← 信封 R19–R22）+ 2 条并行
  entry（83.1 `progress.md` 记账补齐 / 83.2 四份规划产物指针，`parallel_group = "pr-e83"`、写集不相交）；
  两个 epic 的 `refined: false → true`，`## Requirements` 与 `## Notes` 同批写入；`step-06-refine-stories/report.md`
  追加「附：E82–E83 追加细化」。票树实测：`counts {total: 27, done: 21, planned: 6}`、`ready_to_start = [82.1, 83.1, 83.2]`、
  `unpinned_after` / `undeclared_after` / `order_conflict` 全空、`problems` 无。
- 2026-12-01 **L1 / M1 落改（纯文档面）**：17 份 plan 按 Step 06 口径改名 `<E编号>-S<mm>-<kebab>-plan.md`（E80 全 10 份 +
  E81 的 S05–S11 共 7 份；S01–S04 原本已合规），全仓引用替换 10 处、残留 0；`tickets.py find` 复测仍能按 frontmatter
  `ticket` 关联到新文件名。本文件头部「状态 / 当前步骤」按实情订正（M1）。**四个 `fix(e81)` 提交的补记不在本轮做**
  —— 那正是 E83-S01 的交付内容（避免先做后票）。

- 2026-12-01 **用户裁决（原话「1:放行.2:按顺序提交.3补」）** ⇒ ① **Step 04 与 Step 06 两道审批门同时放行**（E82 / E83 两 epic
  切片 + 信封 `R15–R22` + 6 条 entry）；② 提交**按顺序**：先规划产物（票树 / 信封 / 进度 / 两份 step 报告 / 台账登记），
  再由宿主呈报 E82 那批代码改动；③ `_bmad-output/epic-overview.md` 的 **1.5 节补 E82 / E83 两行**（原只登记 E80 / E81），
  顺带把该节的 `tickets.py --project-root docs/Goal-5/tickets` 订正为省略 `--project-root` 的现行用法（原文那条会报
  「读不到 BMad 配置」）。放行后下一步 = Step 07：E82 按 `82.1 → 82.4` 串行、E83 两条 `pr-e83` 并行。

- 2026-12-01 **按顺序提交（用户回「确认」）**：① 规划产物 `781cfdeb docs(goal-5): 追加 E82/E83 两切片与 6 条 entry，plan 命名统一`
  （29 文件 / +581 −30：E82 / E83 两 epic + 6 条 entry + 信封 `R15–R22` + 17 份 plan 改名 + `epic-overview` 登记 + 头部与交接块刷新）；
  ② 产品改动 `eb18418b feat(http): 新增 GET /api/runs/{run_id} 只读详情并统一 run id 空间`（23 文件 / +719 −28：传输层端点 +
  盘上回填 + id 空间统一 + 三份契约基线 + README / frame 文档）。提交后复跑：票树 `counts {total: 27, done: 21, planned: 6}`、
  4 epic（E82 / E83 `in-progress` + `refined: true`）、三项依赖检查全空；判据 `test_run_detail_endpoint` + `test_endpoint_security` +
  `test_web_api_console` + `test_auto_resume_single_entry` = **172 passed / 5 skipped**。`todo/todo.md` 与
  `todo/solutions/T-20261130-8_…` 两处改动按裁决**不提交**（另属一题）。

- 2026-12-01 **Step 07 收口（82.1 · E82-S01 端点与纯读投影）**：本条代码已随 `eb18418b` 合入 ⇒ 交付形态 = 按
  `write_set` 逐处对账 + 实跑判据 + 落 plan（提交 `3484ad0d docs(e82-s01)`，1 文件 / +188）。判据
  `pytest tests/network/test_run_detail_endpoint.py -q` = **18 passed**；注入反证 2 条真跑（A 让 `run_detail` 建订阅 ⇒
  订阅例红；B 投影回写 `record.status` ⇒ running + cancelled 两例红），两次均 `restored_identical=True` 且复原后各跑一次
  仍 18 passed（阳性控制）；相邻回归 `test_endpoint_security` + `test_architecture_contracts` = **134 passed**；
  `ruff check` / `format --check` / `mypy` 全绿。**票面笔误如实记录不改**：`verify` 写「本 entry 面 9 例」实为 7 条点名
  用例（18 = 端点 7 + 盘上 6 + id 空间 5）。**两条子会话通道本轮都不可用**：实现子会话 `Exceeded 25 iterations`、
  只读审查子会话（`supervisor`）无执行面（`iterations=1` 只吐未执行的 `<shell>` 伪块）⇒ 按 E80-S07 先例改**宿主直审**
  R1/R2（C0/H0/M0/L2 均当轮处置）。**容器 git 身份缺失**（`Author identity unknown`）⇒ 提交用
  `-c user.name=tan -c user.email=tanxz_gz@163.com` 逐条传参，不写全局 config。

- 2026-12-01 **Step 07 收口（83.1 · E83-S01 记账补齐：四个 `fix(e81)` 提交与现行收尾序）**：E81 放行之后单次入口的
  收尾链在四个提交里被连续加固，**改的是 E81 已 `done` 的实现**，现行形态已由 `agent/run_lifecycle.py:205` 的
  `settle_after_close()` 单点承载（入口层不再自己拼收尾步骤）。四个提交各干什么：① `b5f0066a` 单次入口收尾兜底与显性
  失败收口 —— close 抛错仍要 settle（批次收尾优先于报告面）、settle 成功才上抛 close 的原异常、双抛时先落 ERROR；
  ② `b214d2ab` 收尾链健壮性五项收口 —— 调用点与 `cli/http.py` 对齐，`docs/frame/agent.md` 同批，`test_cli_http_lifecycle.py`
  追用例；③ `fc6ac862` announce 兜底与 close 失败主因归属五项收口 —— announce 只做知会面（自身抛错记 WARNING 不拦收尾、
  计数为 0 不调用），已有异常在途时主因归属不动；④ `0b084d63` settle 追新批次、close 早退按旗标补收 ——
  `settle_auto_resume_tasks()` 每轮 `asyncio.wait` 后重取快照（续跑自身派生的新批次也被等到），`EmbeddedHttpService.close()`
  早退按 `drain_auto_resume` 旗标决定是否补收。
  **现行收尾序**（唯一真源 `run_lifecycle.settle_after_close`）= `close(drain_auto_resume=False)` → `announce` →
  `settle_auto_resume_tasks()` → 打断兜底（裸 `KeyboardInterrupt` / `SystemExit`、以及 settle 自身被打断，各走一次有界
  drain 后原样上抛）。**2026-11-30 那条「`cli/interactive.py::_run_single` 的两条收尾」记录是历史留痕**：按「决策日志
  只增不改」原文保留、不作订正，它描述的形态自 `b5f0066a` 起已被 `settle_after_close` 取代（读本文件复述收尾链时以本
  条为准）。判据面实测：`tests/test_auto_resume_single_entry.py` **14 例**；连同 `tests/test_cli_http_lifecycle.py`、
  `tests/test_auto_resume_drain.py` 三文件 = **50 passed**（9.62s）。
  - **记账披露**：本条提交 `33d6da50` 对 `progress.md` 的 numstat 是 **+43 / −13** —— 13 行删除**全部**是
    「交接块整段覆盖写」（本契约要求每轮覆盖、不留历史），决策日志与既有记录**零删除**；本条记录正文 +16 行。
  - **指针锚点（反向可达）**：四份已放行产物（`E81-S05-drain-a822-plan.md` / `E81-S10-plan.md` /
    `epic-81-auto-resume-hardening-review.md` / `step-08-system-integration-test/report.md`）各有一条指针写作
    `2026-12-01 记录 · 83.1`，指的就是本条（`2026-12-01` 同日另有 8 条记录，按 `83.1` 认）。

- 2026-12-01 **Step 07 收口（83.3 · E83-S03 记账面交叉引用与收尾序单点守卫）**：三审镜头二 H1 / 镜头三 M2 实测
  「记账存在」零自动化守卫（把本文件 83.1 记录整条删掉后 `single_entry` 14 passed / `docs_links` 5 passed 全绿、
  四份指针静默悬空；`grep -rn settle_after_close tests/` 当时 **0 命中**）⇒ 走 Step 04（epic Boundaries 追加一项）+
  Step 06（`[[entry]] id = 3`）重切，新增 `tests/test_goal5_bookkeeping_contract.py` **7 例**：四份指针各带锚点
  `2026-12-01 记录 · 83.1`、锚点不悬空（记录头 + 段内锚点）、记录带四短 sha 与唯一真源、`settle_after_close` 可导入
  且 `cli/interactive.py` 调用点恰一处。注入反证两条真跑（脚本 `.heagent/tmp/Goal-5/83.3/inject.py`）：A 删 83.1 记录段 ⇒
  **2 failed**（锚点悬空 + 记录内容缺失）；B 追加第二个 `settle_after_close(...)` 调用点 ⇒ **1 failed**；两次
  `restored_identical=True` 且复原后各跑一次 7 passed。门禁：本条 + `docs_links` 12 passed、五文件 62 passed、
  `ruff` / `format` 全绿（首版 `POINTERS` 折行被 format 判需重排，已落改）、`mkdocs --strict` 0 WARNING。

- 2026-12-01 **E83 epic 收口三审（三镜头并行 → 宿主串行核验 → 统一落改）**：报告
  `tickets/epic-83-resume-teardown-closeout/epic-83-resume-teardown-closeout-review.md`，回顾
  `…-retrospective.md`（含 `## 三审记录`，**未闭合 0**）。合并后计数 = Critical **0** / High **5** / Medium **5** /
  Low **6** / Info **3**。五条 High：① 记账零守卫（→ 追加 **83.3**）；② 票树已 `built` 而交接块刷新停在工作树；
  ③ `33d6da50` 对 `progress.md` 的 13 行删除（交接块覆盖写）未披露；④ `E83-S01` plan 的 Code Map 数字（+16/−0）
  与 numstat（43/13）不符；⑤ `E81-S05` 指针夹带结论级订正却自称「不改写原文任何既有结论」（同文件两套结论）。
  **落改 9 处**：① 追加 83.3；② 记录补「记账披露」（+43/−13 拆分，13 行删除全在交接块段内，实测 `grep '^-'` 全命中）；
  ③ plan 数字按 numstat 订正；④ `E81-S05` 指针重写（原文不删不改 + 现行口径以记录为准）；⑤ 指针锚点统一为
  `2026-12-01 记录 · 83.1`（同日 9 条记录不再歧义，5 处命中）；⑥ 票面 `E83-S01` 的 `try/finally` 判据按实测收窄
  （Step 06 重切，期望 4 处并点名行号，其余判据逐字未动）；⑦ 两份指针加「判据数字属放行时快照，现行计数以记录为准」
  （冻结 plan 的 3 例 vs 现 6 例不再被当现行）；⑧ 记录新增「指针锚点（反向可达）」条；⑨ 信封 `R19` 的
  `close(drain=False)` 订正为 `drain_auto_resume=False`（Step 04 重切，Notes 记 Decision）。**不采纳 2 条**（四份产物
  承载形式不统一 / frame「判据十五条」措辞）—— 均给理由，见报告「落改清单」。**code_review 技能不可用**（`skill_list`
  无此项）⇒ 镜头三按同形手工执行并在报告里记 gap，不伪造结论。收口门禁实测：文档/台账/守卫四文件 **28 passed**、
  `mkdocs --strict` 0 WARNING、票树 `counts {total: 28}` / `problems` 无 / 三项依赖检查全空。

- 2026-12-01 **Step 07 收口（82.2 · E82-S02 盘上回填两级读侧）**：实现已在 `eb18418b`（`cli/run_history.py` +114、
  `cli/http.py:468` 装配 `detail=run_detail_source(workspace.root)`）⇒ 交付 = 对账 + 实跑 + plan。**当轮落改一条**：
  票面 `verify` 的注入反证 ①「删 `is_relative_to` 守卫 ⇒ 穿越例红」**实测不成立**（首跑 `GREEN (NO TEETH!)  18 passed`
  —— 穿越型 id 早在 `_RUN_ID_PATTERN` 那步被拒，守卫根本没被触发）⇒ 新增软链例
  `test_a_symlinked_snapshot_pointing_outside_is_refused`（`runs/<id>.json` 指向工作区外的真文件）补上独立判据，
  注入随即转红且复原逐字节一致。连带重切：共享判据文件 18 → **19** 例，四条 E82 entry 的 `verify` 例数改为
  「时点 + 现数」（82.4 的 158 → **159 passed / 5 skipped**），epic Notes 记 `Decision: 2026-12-01`（Step 07 落改）。
  判据实测：整份 **19 passed**、`run_detail_endpoint` + `endpoint_security` **111 passed**、注入两条全红后复原、
  `ruff` / `format` 全绿、`contract_snapshot --check` 五份 `[OK]`。

- 2026-12-01 **Step 07 收口（82.3 · E82-S03 run id 空间统一）**：实现已在 `eb18418b`（`engine/container.py` +25 可钉 id、
  `cli/composition.py` +7 透传 `run_context`、`cli/http_console.py` +13 用 `publisher.run_id`）⇒ 交付 = 对账 + 实跑 + plan。
  判据：本 entry 面 **5 passed**（`-k` 点名五例）、`tests/test_agent_loop.py` **54 passed**（主路径不回归）、
  注入反证两条全红后逐字节复原（A `__call__` 改回无参 `new_loop()` ⇒ 入口例红；B 容器忽略钉 id ⇒ 容器两例红）。
  **如实记一次注入自身的失败**：B 首版写成 `fields.setdefault("run_id", run_id)` = 等价改写 ⇒ 假绿 19 passed，
  改成 `pass  # injected` 才转红（「注入报绿先怀疑注入」）。`ruff` / `format` / `mypy` 三文件全绿。

- 2026-12-01 **Step 07 收口（82.4 · E82-S04 契约基线与文档 / 前端同步）**：改动全在 `eb18418b` ⇒ 交付 = 对账 + 实跑 + plan。
  判据：三份文件 **159 passed / 5 skipped**、`contract_snapshot --check` 五份 `[OK]`、`route_count` 实测 **29**；
  注入反证三条全红后逐字节复原（A 删覆盖表条目 ⇒ 双向相等例红；B boundary 探针换回 `GET` ⇒ 授权边界例红；
  C `PRESETS` 加一条不改计数 ⇒ 前端三条判据同时红）。文档五处逐处 grep 命中（`README.md` /
  `docs/frame/network.md:33` / `docs/frame/call-chains.md` / `docs/framework.md:469` / `docs/errors.md:87`）。
  ⇒ **E82 四条 entry 全部 `built`**，触发该 epic 收口三审。

- 2026-12-01 **Step 07 收口（82.5 · E82-S05 名额 / 路由层 running / rollout 软链判据补齐）**：三审镜头一发现
  `Done when` 的「GET 不占名额」**零用例**（`grep in_flight` 在判据文件 0 命中）、路由层无 `running` 三态例、
  rollout 侧 `is_relative_to` 无独立判据 ⇒ 走 Step 06 重切追加本条（`[[entry]] id = 5`，epic Notes 记 Decision），
  生产代码零改动。新增两例：`test_run_detail_takes_no_inflight_slot_and_reports_running_over_http`（**名额设 2**
  才有区分度：GET 后仍能再提交一条，若 GET 吃掉一枚则 409）与 `test_a_symlinked_rollout_dir_pointing_outside_is_refused`。
  判据：判据文件 **21 passed**、三份文件 **161 passed / 5 skipped**；注入三条全红后逐字节复原（A GET 占名额 ⇒ 名额例红、
  B `live` 写死 `False` ⇒ 三例红、C 删 rollout 侧守卫 ⇒ 软链例红）；`ruff` / `format` 全绿。
  **如实记一条**：首版把 `POST /api/runs` 的成功码写成 200（实为 201 Created），当场按实测订正。

- 2026-12-01 **E82 epic 收口三审（三镜头 → 宿主串行核验 → 统一落改）**：报告
  `tickets/epic-82-run-detail-recovery/epic-82-run-detail-recovery-review.md`，回顾 `…-retrospective.md`
  （含 `## 三审记录`，**未闭合 0**）。计数 = Critical **0** / High **0** / Medium **1** / Low **5** / Info **3**。
  **镜头一子会话成功**（R1–R4 与 Done when 逐条对账、独立复跑 21 / 161 / 29 / 22 全中），**镜头二 / 三子会话均
  `Exceeded 25 iterations` 未回报** ⇒ 宿主手工同形执行两镜头并记 gap（`code_review` 技能不可用亦记 gap）。
  **落改 6 处**：① 追加 **82.5**（唯一 Medium：名额条款零用例）② epic 正文两处 `158 passed` → **161** ③ 三处行号指针
  改为按形参 / 函数名指路 ④ rollout 无终态行报 `cancelled` 的口径写进 Notes Decision ⑤ 两份旧 plan 补「时点说明」
  （19 → 21 例、159 → 161）⑥ 82.1 plan 补例数时点说明。**不采纳 1 条**：`get_run` 未兜 `to_thread` 非预期异常
  （→ 500）—— 500 比伪装 404 诚实。11 条注入反证全部「红 → 逐字节复原 → 绿」。

- 2026-12-01 **Step 08 系统集成及测试（E82 / E83 轮，放行）**：`step-08-system-integration-test/report.md` 追加
  「第三轮 · E82 / E83」三节（`## 评审发现` / `## 质量门禁` / `## 系统集成结论`）+ 两份逐 epic 集成报告
  （`tickets/epic-82-…/epic-82-…-integration-report.md`、`tickets/epic-83-…/epic-83-…-integration-report.md`）。
  **全量门禁实测**：`pytest -m "not integration and not benchmark" -q`（node 在 PATH）= **6195 passed / 4 failed /
  18 skipped / 30 deselected / 1 xfailed**（468.54s）；四条红逐条分诊 —— ① `epic35` 两例 = **environmental**（容器无 DNS）；
  ② `test_auto_resume_claim` 的双进程例 `verify_baseline` 判 **clean（两边全绿）** ⇒ 全量负载下的偶发；
  ③ **真缺陷 X1**：`tests/test_web_api_console.py::TestApiConsoleProbe::test_presets_only_fill_the_form` 仍钉 21
  （`eb18418b` 只同步了 `test_preset_count_is_pinned` 那条）⇒ 本步修为 22，`test_web_api_console.py` **53 passed**。
  **X3 既有格式门禁红**：`run_lifecycle.py:242` / `interactive.py:323` 两个 `fix(e81)` 留下的长行 ⇒ format-only 修复，
  `ruff format --check src tests scripts` = **562 files already formatted**。其余：`ruff check` 全绿、`mypy src` 仅既有
  `winjob.py:91` 平台噪声、`bandit -r src/ -ll` **0 Medium / 0 High**、`contract_snapshot --check` 五份 `[OK]`、
  `mkdocs --strict` 0 WARNING。
  **跨 epic 端到端**（脚本 `.heagent/tmp/Goal-5/step-08/cross_epic.py`，真 `AgentLoop` + 真 `RunStore` +
  真 `settle_after_close`）：钉住的 id 落快照 → 按同一 id 读盘上详情 `status=completed live=False` → 收尾链无批次时
  只 `close`（announce 0 不调用）→ 有 1 个批次时 `settled=1` 且集合清空 ⇒ `VERDICT: cross-epic path OK`。
  **放行**：逐条 `mark done`（82.1–82.5、83.1–83.3 共 8 条，`counts {total: 29, done: 29}`、`problems` 无、无 `blocked` /
  `unknown`）、E82 / E83 容器置 `done`、goal 置 `done`。放行前复核三项：① 两份 `-review.md` 每条发现带层内去向且
  **未闭合 0**；② `brief.md`「延期项」只剩 **1 条**（外部前置：真机双入口承兑）；③ 三项依赖检查全空。

## 交接块（下一轮入口）

- 下一条：**none（goal 已完成，四轮 Step 08 全部放行）**
- 票树实测（2026-12-01 放行后）：`tickets.py status docs/Goal-5` ⇒ `counts {total: 29, done: 29}`；4 个 epic 全 `done`；
  `problems` 无、`unpinned_after` / `undeclared_after` / `order_conflict` 全空、无 `blocked` / `unknown`
- 必读：`docs/Goal-5/step-08-system-integration-test/report.md`（三轮集成结论）·
  `docs/Goal-5/tickets/epic-82-run-detail-recovery/epic-82-run-detail-recovery-review.md`（E82 三审）·
  `docs/Goal-5/tickets/epic-83-resume-teardown-closeout/epic-83-resume-teardown-closeout-review.md`（E83 三审）
- 未关闭的门：**无**；唯一「待用户裁决 / 外部前置」= `brief.md`「延期项」1 条（真机双入口承兑）
- 本轮结论（E82 + E83，2026-12-01）：① 新增 `GET /api/runs/{run_id}` 只读详情 + run id 空间统一（实现 `eb18418b`，
  5 条 entry 全部对账 + 实跑收口，11 条注入反证有牙）；② E83 把四个 `fix(e81)` 提交与现行收尾序补进记账面，并把
  「记账存在」从人肉 grep 升级为判据（`tests/test_goal5_bookkeeping_contract.py` 7 例）；③ Step 08 修 2 条真缺陷
  （前端预设计数 21→22、两个长行的 format），1 条偶发已分诊为环境；④ goal 置 `done`
- 宿主上下文水位：**高**（本会话：8 条 entry 收口 + 2 轮 epic 三审 + 全量门禁；下一步若要动新目标，先 `/clear`）
