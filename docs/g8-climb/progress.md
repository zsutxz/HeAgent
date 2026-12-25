# goal 进度：g8-climb

- 项目：HeAgent（`docs/project.md` 的 goal 表）
- 目标：climb
- Initiative: docs/g8-climb/
- Brainstorm: 未启用（`--brainstorm` 开启 Step 02B）
- 状态：active
- 当前步骤：step-06-implement-story · 95.1 待按新基线恢复

## 步骤状态

| 步骤 | 名称 | 状态 | 产物 |
|---|---|---|---|
| 01 | grill | completed | [Step 01 拷问定调](step-01-grill/grill.md) |
| 02 | market-research | completed | [Step 02 市场与代码现状调研](step-02-market-research/market-research.md) |
| 02B | brainstorm-options（可选） | skipped | |
| 03 | analyze-requirements | approved | [Step 03 需求定稿](step-03-analyze-requirements/analyze-requirements.md) |
| 04 | design-architecture | approved | [Step 04 架构设计](step-04-design-architecture/design-architecture.md) |
| 05 | define-scope-and-stories | approved | [规划](step-05-define-scope-and-stories/define-scope-and-stories.md) |
| 06 | implement-story | blocked | |
| 07 | epic-closeout（每个 epic 一次） | pending | |
| 08 | system-integration-test | pending | |

> Step 07 每收口一个 epic 记一行 `<E编号>：PASS / 未闭合 0`；Step 06 不在这里记 entry 状态（只从 `tickets.py status` 读）。

## Epic 与 entry（Step 05 后维护，状态抄自 `tickets.py status`）

E95–E99 共 16 条，95.1 在独立工作树中实现待验收。详见[依赖与清单](step-05-define-scope-and-stories/define-scope-and-stories.md)。

## 默认裁决账本（追加式，只增不改；Step 08 按「统一裁决表」逐行呈报）

- （空）每条四个字段：`A<n>` / 事项 / 默认值 / 替代方案与影响面；口径见 `references/approvals.md` 的「默认裁决与 goal 末统一裁决」。

## 决策日志（追加式，只增不改）

- 2026-12-25 `new-goal` 建骨架（goal=`g8-climb`）
- 2026-12-25 Step 01 第一轮，用户原话「按推荐」：确认目标、源码范围、失败策略、验收方式及后续优化边界。排除 loop、fetch_news 和 Git。
- 2026-12-25 Step 01 第二轮，用户原话「按默认」：确认安全隔离拒绝整个运行、运行级临时目录所有权、最小权限、Cron 冻结权限、默认不重叠、取消传播、分层资源控制、观测失败策略和兼容默认值。Step 01 收敛完成。
- 2026-12-25 Step 02 完成代码现状调研：已有 SandboxSession、Cron 租约、父子 run_id、角色工具白名单、事件脱敏和 HTTP 在途额度。Docker 不可用时回退 Passthrough，子代理路径授权、Cron 完整来源链、全局资源预算和跨层取消仍为缺口。两次子会话超迭代，宿主补齐可验证证据。
- 2026-12-25 Step 03 需求定稿已落盘：R01–R12、Constraints、Done when、Boundaries 与 PRD 完成。两次规格委派超迭代，宿主依据 Step 01/02 产物定稿。
- 2026-12-25 LO-APPROVED A 97b55936473170e21670cd58f042da71b290ddad7ad55adb622965137ed8d84c user：用户回复「批准」，批准 Step 03 需求基线 R01–R12、Constraints、Done when、Boundaries 及 PRD，进入 Step 04。
- 2026-12-25 Step 04 架构设计已落盘：AD-C01–AD-C08，覆盖运行上下文、隔离准入、运行目录、最小权限、Cron 权限快照、取消协调、分层资源和兼容事件。架构子会话超迭代，宿主依据批准需求和源码接缝定稿。审批门 B 待用户裁决。
- LO-APPROVED B d097719cfcab79bad6fdba913c2812b615dcab005a7eba407315d3308e2ad25e user 2026-12-25 用户原话「批准架构」，批准 architecture-climb/architecture-climb.md 的 AD-C01–AD-C08，进入 Step 05。

- 2026-12-25 门 05 呈报版本 `971461274b88a738d5865f56a5e1673261a83b899c791d904c17e58ddc0b7edb`，范围核对通过。auto 模式按授权自动放行 Step 05，覆盖 epic 边界、需求映射、任务、依赖、验收和写集。brief.md 仅在门 A 原文末尾追加切片 Notes，原始需求、R01–R12 和完成条件保持不变。
- LO-APPROVED 05 971461274b88a738d5865f56a5e1673261a83b899c791d904c17e58ddc0b7edb auto 2026-12-25 auto 模式自动放行任务规划门 05，规划版本与范围已核对，进入 Step 06。

- 2026-12-25 用户原话「auto」，授权 G8 既定范围的内部审批与最终放行，仍须通过验收。Step 05 首次检查受 Git 工作区所有权阻挡，已按仓库既有 `.heagent/local/git-tan` 入口复核。
- 2026-12-25 Step 06 E95-S01：写集门禁 `scope_guard.py before` 失败。扫描工作区未跟踪目录时出现权限错误，并在 `.test-workdirs/all-pytest/test_filter_by_path2/repo` 目录上出现 `IsADirectoryError`。未创建 plan、未修改源码、未提交，条目保持未开工并记录为阻塞。
- 2026-12-25 `auto` 续跑 95.1。B、05 版本匹配，未闭合变更 0。上轮一次、本轮两次 `before` 均在快照阶段失败，累计三次正式门禁失败，未进入实现。Git 列出 42 个目录项并报告 4 处权限不足，检查器以文件方式打开 `test_git_diff_output_truncated0/repo`、`test_clamps_min_count_to_10/repo`。尝试修改环境脚本被只读挂载拒绝，随后同一命令继续执行了第二次检查。没有生成基线和 plan，未改票。其余 15 条均依赖 95.1。

- 2026-12-25 用户原话「auto」，沿用 G8 已批范围。独立工作树 `.heagent/tmp/g8-climb/95.1/work` 基于 bb43eb8e，B、05 匹配，before 与 after 通过，扫描阻塞解除。首次角色参数无效未启动，改用 coder，首次实现超迭代后核对写集并续完。宿主实测身份 12 通过、Ruff、mypy 四文件、MkDocs 严格构建和 diff --check 通过。委派与运行树基线 21 通过，现 20 通过 1 失败，tests/test_agent_delegation.py:136 传入未登记 parent-1。需回 Step 05 审批夹具写集，保留无效父级拒绝。
- 2026-12-25 正式 tickets.py mark 95.1 blocked 失败，提示 exists already and is not the plan for 1。独立树把 ticket: 1 的草稿另列为 id=null 的 backlog，未改状态、未提交。保留基线和草稿，先核对计划关联规则，禁止从主树重复派发。

- 2026-12-25 用户原话「auto」，授权限 G8 既定范围内审批与验收后放行。复核上次 mark 失败，无重试。独立树草稿第 3 行 `type: story` 命中 `ticketing/folder.py:153` 的叶票分支。只读对照 `PYTHONPATH=/opt/heagent/skills/loop/scripts python -B .heagent/tmp/g8-climb/95.1/inspect_plan_binding.py` 在内存中改用模板 `type: feature` 后，E95 从 5 行恢复为 4 行，id 1 正确关联 draft。按总则 10 和票树三条禁令保留原文件。需先恢复计划关联，再回 Step 05 审批委派夹具写集。

- 2026-12-25 用户原话「auto」。独立树原计划完整保存在 `.heagent/tmp/g8-climb/95.1/original-95.1.md`。用票树包 edit_frontmatter 在副本按模板恢复 feature，逐字节核对仅类型变化，find 关联成功，mark blocked 返回 created=false，after 通过。旧实现和冻结段保留，未改夹具。
- 2026-12-25 规划委派首次角色无效未启动，planner 首轮超限，缩小读取范围后返回差异，宿主补核契约、夹具和完整清单。门 05 重切仅增加 95.1 委派测试写集和验证，5 Epic、16 条覆盖 R01–R12，status/next 无异常，依赖及并行不变。
- LO-APPROVED 05 376408e79de8e056962ebf86bff8078d36ca1df98130606822848758a788fbcf auto 2026-12-25 用户原话「auto」，auto 模式自动放行门 05，范围为 G8 全清单及 95.1 夹具重切。待人工确认规划提交，再按新基线恢复实现。

- 2026-12-25 规划验证通过。MkDocs 严格构建成功，test_docs_links 与 test_docs_single_source 共 6 通过，diff --check、check-handoff 通过。resume 检出清单未提交，提交后须复核 B 和 05。

- 2026-12-25 用户原话「批准提交,继续auto」，明确授权五份门 05 规划文件本地提交及 G8 既定范围内自动推进。复核版本匹配，文档测试文件 Ruff、mypy 通过。

## 交接块（下一轮入口）

- 下一条：95.1 E95-S01（e95-run-isolation），先确认并提交门 05 规划，再接续独立树实现。
- 票树实测：counts {'total': 16, 'planned': 16} / problems 空 / longest_remaining_chain ['95.1', '95.2', '95.3', '95.4', '96.1', '96.2', '96.3', '97.1', '97.2', '97.3', '98.1', '98.2', '98.4', '99.1', '99.2']
- 必读：`tickets/e95-run-isolation/tickets/story-e95-s01-plan.md` · `tickets/e95-run-isolation/e95-run-isolation.md` · `tests/test_agent_delegation.py`（均在独立树）
- 未关闭的门：规划提交待明确同意。95.1 委派夹具回归待修复和复验。
- 本轮结论：主树统计如上。独立树 `.heagent/tmp/g8-climb/95.1/work` 共 16 条，planned 15、in-progress 1，next 显示 95.1 blocked。保留旧树和基线，提交规划后用干净树过 before 再迁移复核。
- 宿主上下文水位：低（收口 0 条，未压缩，全量门禁 0 轮，任何档位都不是停点，下一轮先重读交接块并核对规划提交授权）

## 开放问题

无新增需求裁决。待核定参数见各 Epic 的 Notes。
