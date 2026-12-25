# goal 进度：g8-climb

- 项目：HeAgent（`docs/project.md` 的 goal 表）
- 目标：climb
- Initiative: docs/g8-climb/
- Brainstorm: 未启用（`--brainstorm` 开启 Step 02B）
- 状态：active
- 当前步骤：step-06-implement-story · 首条 entry E95-S01 待实现

## 步骤状态

| 步骤 | 名称 | 状态 | 产物 |
|---|---|---|---|
| 01 | grill | completed | [Step 01 拷问定调](step-01-grill/grill.md) |
| 02 | market-research | completed | [Step 02 市场与代码现状调研](step-02-market-research/market-research.md) |
| 02B | brainstorm-options（可选） | skipped | |
| 03 | analyze-requirements | approved | [Step 03 需求定稿](step-03-analyze-requirements/analyze-requirements.md) |
| 04 | design-architecture | approved | [Step 04 架构设计](step-04-design-architecture/design-architecture.md) |
| 05 | define-scope-and-stories | approved | [规划](step-05-define-scope-and-stories/define-scope-and-stories.md) |
| 06 | implement-story | pending | |
| 07 | epic-closeout（每个 epic 一次） | pending | |
| 08 | system-integration-test | pending | |

> Step 07 每收口一个 epic 记一行 `<E编号>：PASS / 未闭合 0`；Step 06 不在这里记 entry 状态（只从 `tickets.py status` 读）。

## Epic 与 entry（Step 05 后维护，状态抄自 `tickets.py status`）

E95–E99 共 16 条，未开始实现。详见[依赖与清单](step-05-define-scope-and-stories/define-scope-and-stories.md)。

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

## 交接块（下一轮入口）

- 下一条：95.1 E95-S01（e95-run-isolation），修复写集门禁扫描后重试
- 票树实测：counts {'total': 16, 'planned': 16} / problems 空 / longest_remaining_chain ['95.1', '95.2', '95.3', '95.4', '96.1', '96.2', '96.3', '97.1', '97.2', '97.3', '98.1', '98.2', '98.4', '99.1', '99.2']
- 必读：`docs/g8-climb/step-05-define-scope-and-stories/define-scope-and-stories.md` · `docs/g8-climb/tickets/e95-run-isolation/entries.toml` · `/opt/heagent/skills/loop/references/implementation.md`
- 未关闭的门：Step 06 写集检查，工作区未跟踪目录权限和目录扫描异常
- 本轮结论：门 05 已放行并提交。E95-S01 尚未开工，正式 `scope_guard.py before` 失败，需修复扫描环境或门禁脚本后再实现。
- 宿主上下文水位：低（本轮收口 0 条，未压缩，完整门禁 0 轮，任何档位都不是停点，下一轮先复核阻断现场，不能绕过写集检查）

## 开放问题

无新增需求裁决。待核定参数见各 Epic 的 Notes。
