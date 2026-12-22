# Goal-7 多项目管理、执行可靠性与任务恢复

- 状态 `in-progress`
- 当前步骤 Step 06 · 92.2
- Initiative: docs/g7-multi-project/
- 目标目录 `docs/g7-multi-project/`

## 步骤状态

| 步骤 | 工作 | 状态 |
| --- | --- | --- |
| 01 | [首轮访谈](step-01-grill/grill.md) | completed |
| 02 | [调研](step-02-market-research/market-research.md) | completed |
| 02B | 发散构思 | skipped |
| 03 | [需求定稿](step-03-analyze-requirements/analyze-requirements.md) | approved |
| 04 | [架构设计](step-04-design-architecture/design-architecture.md) | approved |
| 05 | [切分与细化](step-05-define-scope-and-stories/define-scope-and-stories.md) | approved |
| 06 | 逐项实现 | in-progress |
| 07 | 评审 | in-progress |
| 08 | 集成验收 | pending |

## 决策日志

2026-12-21 由用户指令「loop 实现路线图的goal7」启动。仓库仅有归档版建档脚本，沿用其原始需求输入，按当前 loop 契约调整编号、步骤表和票树入口。已核对原文与首轮报告，Q1 用户原文「a」，选择 A。同项目运行名额已满时拒绝新请求，提示未受理并保留可编辑草稿，不排队、不新增运行。

2026-12-22 需求审批门 A 通过。用户原文「通过」。范围为简报与 PRD（R01 至 R13、AC01 至 AC05），合并 SHA-256 `842fb819889410840e58f742c954bb38b44c44aae0d18b9fc82042f182271608`。

2026-12-22 用户原文「auto」。目标内审批、检查点、验收通过后的放行及本地逐项提交已授权，外部操作除外。auto 模式自动放行（门 B，架构和核对报告 ec93af58fc635ff26f82fbb2006bbbbae38d85f962ee2b2e4e012964af35f627，保留现有协议）。

2026-12-22 用户再次指定「auto」。auto 模式自动放行（门 05a，E90 和 E91 边界，版本 3a63dd971f78c7e9e0bd0530460b4eb407c2d7520037643ee1345d54d90344ce）。复核两个薄 Epic、依赖和 13 项覆盖通过，解除上轮阻塞。

2026-12-22 用户原文「auto」。本轮沿用 G7 范围内内部审批、检查点、验收通过后放行和本地提交授权，外部操作除外。按 05a 放行记录续跑。

2026-12-22 续跑指令「auto」。授权范围为 G7 内部审批、检查点、验收通过后放行与本地提交。外部操作除外。05b 未放行。

2026-12-22 用户补充「把建议开发的功能都加到本次开发goal中, 原有不同goal 可以作为不同epic」。沿用 auto，旧范围的 A、B、05a 由本轮重审取代。auto 模式自动放行（门 A，brief.md 与 PRD 顺序拼接 SHA-256 `30cf866c0e146a591986b1ff8793287d4d6c0efb4e0c67f2d5aeda8e3a1ec3a6`，R01–R18、AC01–AC11）。

2026-12-22 auto 模式自动放行（门 B，架构和核对报告顺序拼接 SHA-256 `118bf88e2df42cf1b8b5e71d5200a5b47c102bd667ebe4cd48f74eb15124ece8`，新增 ADR-007 至 009，复用项目快照，恢复只读）。

2026-12-22 auto 模式自动放行（门 05a，E90–E93，epics.toml 和四份 Epic 按表序拼接 SHA-256 `be69e6e885880fada686a865dd3313b03a8fb858942f711ef7e72a34fb4ba168`）。保留原两项，新增两项薄文件，覆盖 18 条需求。

2026-12-22 用户原文「客户端的最终把他需要做的列出来就可以了.」。E91、E93 重切为[客户端开发清单](client-checklist.md)，撤销外仓源码及 Android 联调前置。此前审批版本仅供追溯，变更后的文档待复核。

2026-12-22 用户原文「auto」。本次仅在 G7 调整后的范围内授权内部审批、检查点、验收通过后放行及本地提交，不含外部操作。

2026-12-22 用户原文「auto」，G7 auto 模式自动放行（门 A，客户端只交清单，服务端和 CLI 实测，按下列顺序拼接 SHA-256 `c96d128cb9b4bbfd005d33da9c1431fc3e79b6b57b4259818e9546751969fd9c`）。`brief.md`、`prd-multi-project/prd-multi-project.md`。

2026-12-22 用户原文「auto」，G7 auto 模式自动放行（门 B，客户端只交清单，服务端和 CLI 实测，按下列顺序拼接 SHA-256 `653693048225e109c9bfddf1670d3b4bee6c801a2255d0e0fded30118b1094c2`）。`architecture-multi-project/architecture-multi-project.md`、`step-04-design-architecture/design-architecture.md`。

2026-12-22 用户原文「auto」，G7 auto 模式自动放行（门 05a，客户端只交清单，服务端和 CLI 实测，按下列顺序拼接 SHA-256 `9def41ccbb66c238feb15d9e0730fbf3245e82fb6b192e9e4af54a70aa522671`）。`epics.toml`、`tickets/e90-project-runtime/e90-project-runtime.md`、`tickets/e91-mobile-projects/e91-mobile-projects.md`、`tickets/e92-project-runs/e92-project-runs.md`、`tickets/e93-mobile-run-recovery/e93-mobile-run-recovery.md`。

2026-12-22 用户原文「auto」，G7 auto 模式自动放行（门 05b，客户端只交清单，服务端和 CLI 实测，按下列顺序拼接 SHA-256 `c6813ede71cf2c724ceeca403c687e4a0a42fe93d7513786a8bbfa0671b7f3ca`）。`tickets/e90-project-runtime/entries.toml`、`tickets/e91-mobile-projects/entries.toml`、`tickets/e92-project-runs/entries.toml`、`tickets/e93-mobile-run-recovery/entries.toml`、`step-05-define-scope-and-stories/define-scope-and-stories.md`、`client-checklist.md`。

2026-12-22 用户原文「auto」。G7 内部审批、检查点、验收后放行与本地提交获授权，不含外部动作。核实 d233f24c 已提交 90.3，另含 session.py 和路线图，未改写历史。索引锁已解除。

2026-12-22 E90 Step 07 复审确认 F1–F4 全部修复，定向 192、全量 6933 通过。按 tickets.py 的容器状态登记 Epic 收口，计划保留 built。

2026-12-22 用户原文「auto」。沿用 G7 内部审批、检查点、验收后放行与本地提交授权，不含外部操作。复核 bd4d17b3，备份无持有者的空锁，重跑 E90 定向 192 项、Ruff 和 mypy 通过。

2026-12-22 E91 三审 3ce973bb，四项修复，计划复验通过，四次反证判红，未闭合 0。

2026-12-22 用户原文「auto」。续跑 G7，授权内部审批、检查点、验收后放行和本地提交，外部操作除外。

## 默认裁决账本

Assumption: A1｜协议关联｜按默认值执行，单连接只等待一个命令回执｜替代为扩展双端帧格式，需重审 ADR-003。

Assumption: A2｜范围｜按默认值执行，采用当前路线图全部十项，新增五项 P0｜若另含独立待办则需另核需求和验收。

## 验收核对

- 扩围 Step 04 已核对九项决策、接口、失败边界、迁移和十一项验收映射。

- 扩围 Step 03 保留原始段，18 条需求全部映射到验收。首次提取多计表格分隔行，修正后核实新增六个场景。隔离的需求基线 status 为零 Epic，活动树原有两份 Epic 保留，未在需求步切票。

- Step 01 一轮收敛，用户原文已记录。
- Step 02 三项待查事实逐项核对，相关基线 220 项通过，外部缺口单列。
- Step 03 原始需求未变，13 条需求均关联验收场景，票树为空。
- Step 04 已核对六条共享决策、接口边界、失败处理及五类验证路径。尚未切分 Epic。
- Step 05a 首次运行 `status` 退出 1。TOML 的 `after` 需要依赖表，Markdown 的 `after` 需要目录名。修正后 status 与 next 均退出 0，E90、E91 可见，依赖检查为空，覆盖简报 13 项。遵循 loop 总则 10，本轮不放行 05a。
- Step 05a 复核，依次拼接 epics.toml、E90、E91 原薄文件的 SHA-256 与放行版本一致。
- Step 05b 两份 Requirements 已细化。E90 票据覆盖 R04 至 R13，同组写集不交叠。status、next 退出 0，依赖检查无异常。临时 JSON 在跨命令复核时不可用，已直接重跑脚本读取结果。E91 缺客户端源码，无法核准实现与测试文件，尚缺 entries.toml。05b 未放行，禁止开始实现。
- Step 05b 续跑复核。status 与 next 退出 0。未找到客户端工程。评估先做 E91-S01 接入核查、随后回 05b 补齐实现写集的子任务连续失败。首次 292c045d0c884001bf0b768110ee9191 超过 15 轮未返回结论，重试 913103c275834c0e8e0f7c7c5def285c 返回 server_busy。按总则 10 保持 blocked，不推定核查方案通过或不可行。
- 扩围 Step 05a 核对四个 Epic 与 18 项需求相符。Step 05b 已核对 10 个来源编号、11 个验收场景、架构引用与规划文档链接。status、next 退出 0，依赖、漂移及未决检查无异常。E91、E93 缺少外仓文件清单，尚未放行。
- 客户端范围调整后，10 项待办已列出，票树共 9 条，依赖核对无异常。未执行客户端开发或真机测试。

- 变更复核完成。原始段未改，18 项需求、11 个场景、9 条架构决策和 4 个 Epic 核对通过。首轮规划子会话超时，重试收到意见，已将查询与续订实测补入 90.2。宿主复核全部 9 票的验收、依赖、覆盖和同组写集，status 与 next 无异常。

- E90-S01 计划命令 53 通过。旧版反证移除、删除和替换三例失败，当前版均通过。首次格式检查一处换行已修复。全量首次超时，重跑 pytest 6890 通过、73 跳过、31 未选、1 预期失败。Ruff 检查、格式、mypy src、Bandit -ll 通过。独立 R1、R2 审查通过。

- E90-S02 计划命令分别通过 2 和 47 项。临时游标置零触发首帧重复，复原两例通过。修正两个类型导入，Ruff、格式、mypy、Bandit 通过。全量 6892 通过、73 跳过、31 未选、1 预期失败。R1 和 R2 独立审查通过。

- E90-S03 计划命令 38 通过。首次反证过滤器未命中，改为旧 process 模块后捕获删除和替换两例错误启动，复原通过。首审补 Docker 和 Firejail 映射及 12 例替身测试，复审更新记录。Ruff、格式、mypy 和 Bandit 通过，全量 6915 通过、73 跳过、31 未选、1 预期失败。真实后端、Windows 及完整模型委派待验证。

- 90.3 收口脚本 entry.py 退出 1。git add 因 .git/index.lock 已存在退出 128，未提交，暂存区为空。遵循 loop 总则 10 停止。保留 built，恢复时先验明锁占用、核对范围和证据，按显式路径提交，不重复追加审查结论。

- 90.4 仅补回归。计划命令 82 通过，优先级、提前建档、自动重发三项变异均判红，复原 82 通过。R1 通过，R2 已补齐两项证据。根目录 Ruff 包含外部技能与历史报告，按 CI 的 src tests scripts examples 重跑检查和格式通过，mypy src、Bandit -ll 通过。全量 6916 通过、73 跳过、31 未选、1 预期失败。

- 90.5 初测 7 项，全量 6923。清空快照三例判红。首审发现用户级同名误排除，改按来源索引记录，复测 9 通过，Ruff 检查与格式、mypy、Bandit 通过，全量 6925 通过、73 跳过、31 未选、1 预期失败。独立复审 R1、R2 通过。

- E90 Step 07 收口命令在 git add 创建 .git/index.lock 时退出 128，暂存区为空。按 loop 总则 10 保留现场并停止，未启动后续条目。

- 91.1 首次子会话无法读取技能库，重派时提供完整契约。按计划复核六项操作、四项自测与 E93 哈希，定向去除全局限额码判红、原文通过，独立 R1、R2 通过。未做 Android 联调。

- 92.1 运行 `python3 -m ruff check src/heagent/cli/runs_cmd.py tests/cli/test_runs_cmd.py --output-format concise` 退出 1，PLR2004。计划验证 21 通过。未执行全量、反证和收口审查。按总则 10 置 blocked。

- 92.1 恢复后计划 23 通过，摘要边界变异 1 失败复原 3 通过。Ruff、格式、mypy src、Bandit -ll 通过，全量 6944 通过、73 跳过、31 未选、1 预期失败。独立 R1 和 R2 通过。

## 交接块（下一轮入口）

- 下一条：ready_to_start 为空，先恢复 92.1 E92-S01（e92-project-runs）。
- 票树实测：counts {"total":9,"review":6,"in-progress":1,"planned":2} / problems 空 / longest_remaining_chain ["90.1","90.2"]
- 必读：tickets/e92-project-runs/tickets/story-e92-s01-plan.md、tickets/e92-project-runs/e92-project-runs.md、tickets/e91-mobile-projects/E91-mobile-projects-retrospective.md。
- 未关闭的门：92.1 Ruff PLR2004，src/heagent/cli/runs_cmd.py:227。下一轮将摘要长度 80 提取成命名常量，截断点用上限减一，重跑验证及审查。
- 本轮结论：HEAD 9396ef95。92.1 的源码、测试和计划未提交。计划命令 21 通过，尚未放行。
- 宿主上下文水位：低（0 条、0 轮全量、无压缩，先重读交接块）。
