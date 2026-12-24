# Goal-7 多项目管理、执行可靠性与任务恢复

- 状态 `done`
- 当前步骤 Step 08 · G7 已放行（含 E94 追加范围）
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
| 06 | 逐项实现 | completed |
| 07 | 评审 | E90–E94 已收口 |
| 08 | [集成验收](step-08-system-integration-test/system-integration-test.md) | done |

## 决策日志

2026-12-23 Step 07 阻塞。规划提交 0656bcb4 后 git status 仍列 ?? docs/loop-workflow.md。三审委派要求只读、不跑命令，但三份返回均报告运行了额外命令。复查时该文件消失，ls 和 file_read 均确认不存在，git log 无历史，无法核定原因或恢复原文。按 loop 总则 10 副作用不明停，不把技能包 workflow.md 当原件写回。审查结果见 E94 评审增量，不采纳子会话测试数字。未改 CLI 实现、计划状态或外部系统。

2026-12-23 `auto` 模式自动放行（05b，用户「auto --goal g7-multi-project」，epics.toml 与各 entries.toml，E94 追加范围，核对结果见 Step 05 报告）。12 票已有实现，进入追加三审。
- LO-APPROVED 05b e5a0ac519001d734f42f61859c4d9242f35e6959df12c6d66a12b9511617673f auto 2026-12-23 G7 追加 R19、R20 现状复核，非历史补签

2026-12-23 `auto` 模式自动放行（05a，用户「auto --goal g7-multi-project」，epics.toml + tickets/e94-terminal-recovery/e94-terminal-recovery.md + Step 05 报告顺序 SHA256 `8ac4b0bbfc22779e6215cb1a8691dde2d061c4bcdea8f13582ebdf4ebed45591`，5 个 Epic 无票树问题，既有 E94 追加边界进入 05b）。

2026-12-23 `auto` 模式自动放行（门 B 复核，同上授权与范围，架构 ADR-010、011 澄清 CLI 交互循环，词表主循环专指模型与工具交替，行为不变）。
- LO-APPROVED B e92bb9bc4932ef7537ed5c4791f51d56419d987201ce99d541df373bae7e7a94 auto 2026-12-23 用户「auto --goal g7-multi-project」追加 CLI 术语复核

2026-12-23 用户原文「auto --goal g7-multi-project」。授权 G7 追加 CLI 两项内部审批、验收、本地提交和通过后的最终放行，不含外部操作。进程级 safe.directory 复验成功，门 A 摘要一致。`auto` 模式自动放行（门 B，architecture-multi-project/architecture-multi-project.md 的 ADR-010、011 与 Step 04 报告，AC12、AC13，进入 05a）。本次为已交付代码的范围复核，不追认 9bc1f53b 实现前已审批。图形剪贴板、真实终端兼容性需另验。
- LO-APPROVED B b03da4e6eac815963207319110c12dae2edf3e3708a9dc0e91de5a6e6d45be4c auto 2026-12-23 G7 R19、R20 按本轮 auto 复核

2026-12-23 追加范围 Step 04 首次委派超轮限，提供接口证据后重派成功。架构草案及核对报告已写。`scope_guard.py versions` 在首次 `git rev-parse --show-prefix` 因 dubious ownership 退出 128，脚本退出 1，未生成摘要或批准记录。依总则 10 停止。独立验证下列进程级 Git 配置可通过该前置检查，未修改全局配置。续跑先核对工作树，再执行 `GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=safe.directory GIT_CONFIG_VALUE_0=/workspace python -B "$HEAGENT_SKILL_ROOT/scripts/scope_guard.py" versions /workspace/docs/g7-multi-project`，按实际结果核对门 B。

2026-12-23 `auto` 模式自动放行（门 A：用户「auto」，R19、R20 与 AC12、AC13，brief.md + prd-multi-project/prd-multi-project.md 顺序 SHA256 `07e74502d6a53d481e25d2f757ea0781b4eeeec0a88448e875099b717c42662f`，无新增默认裁决）。

2026-12-23 用户原文「auto」。限 9bc1f53b 已追加的 CLI 两项，重新核对 R19、R20 的内部审批、验收、本地提交和最终放行，不含外部操作。原 Step 08 对应 15f7c590 的 10 条，保留其范围与结论。首次需求委派超轮限，改为提供完整输入摘要后成功。
2026-12-23 用户原话「auto」，`auto` 模式自动放行（Step 08：G7 E90–E94，代码 15f7c590，step-08-system-integration-test/system-integration-test.md SHA256 f22e832fa75b009ca9d9ea9c6ba2c361df0db431b735305e2a7f4c1832a330b6，账本 2 条按默认值放行）。原 9 票已 done，本次关闭 94.1。
2026-12-23 全量首轮 4 失败 1 错误，兼容和台账修复后独立工作树复测 7043 通过，集成子集 128 通过，静态及文档通过。
2026-12-23 E94 三审 c050951f，9 项全部解决。计划命令 59 通过，扩大回归初次 1055 通过 1 失败，校正多根夹具后 1056 通过。写侧归属反证 2 红，复原 2 绿。
2026-12-23 94.1 已 built，独立审查 R1、R2 通过，转 E94 三审。
2026-12-23 `auto` 模式自动放行（05b：E94 文件、entries.toml、bug 叶文件串联 SHA256 29aa5bf49dbb80baee237c2e628f3c0a43426f0aad5f7468989707646573d06f，单条 94.1，写集和依赖已核，按默认值执行）。首次 pull 缺少目录，补齐后脚本生成细化文件，status 与 next 确认就绪。
2026-12-23 用户「auto」恢复 G7 两项整改，授权内部审批、本地提交与最终放行。`auto` 模式自动放行（05a：E94 薄文件 SHA256 019cbae2e12c531aaba4e0cbd37a447e44079143983190876243fee9273aa478，五个 Epic 可读，R15、17、18 对齐，无冲突，按默认值细化）。
2026-12-23 Step 05a 初次 status 与 next 非零。新 Epic 草案误用了 draft，已改为 in-progress。依 loop 显性失败条款停止，未放行。
2026-12-23 用户原话「auto」，授权 G7-R1、G7-R2 内部审批、逐条本地提交和最终放行，不含外部动作。首次规划子会话无法读取包资源，宿主提供阶段正文后重派成功。
2026-12-22 用户原文「auto」。`auto` 模式自动放行（Step 08 最终放行，G7 E90–E93，基线 cce32cb5，step-08-system-integration-test/system-integration-test.md SHA-256 6bee2f7b4b110cf3ebf70b003b333dc180dac383cac9926c9f4595da341fcd9e）。账本 2 条按默认值放行，逐条 mark done。
2026-12-22 E93 三审快照 719882af，2、6、30 项逐条处置，复核未闭合 0。网络 71 通过，四次变异均被识别。
2026-12-22 再次收到「auto」，限 G7 内部验收、检查点与最终放行，不含外部操作。93.1 无单独 checkpoint。
2026-12-22 用户原文「auto」，恢复 93.1。仅授权 G7 既定范围内验收通过后的内部审批、检查点、本地提交和最终放行，不含外部操作。
2026-12-22 E92 三审 e20bf25e，14 项处置，联合 128、全量 7000、静态通过。前序 Ruff 注解和格式报错均修正复验。
用户原文「auto」授权 G7 范围内通过验收后的内部审批、检查点与最终放行，不含外部操作。92.2 已提交 e20bf25e，进入 E92 三审。
2026-12-22 `auto` 模式自动放行（92.2 entry 收口）：版本为当前工作树修复，范围为 92.2 计划、源码与测试。只读审查 PASS，新增读后替换反证通过，联合回归 102 通过、全量 6973 通过。真实 Windows 验证仍无证据，作为已披露的平台限制保留。
2026-12-22 用户原文「loop auto」。授权限于 G7 既定范围内验收通过后的内部审批、检查点和放行。复验仍失败，未放行。
2026-12-22 用户原文「auto」。授权仅限 G7 既定范围内验收通过后的内部审批、检查点与最终放行，不含外部动作。入口核对确认 92.2 仍有显性失败，未放行。
2026-12-22 用户原文「auto」。仅授权 G7 范围内验收通过后的内部审批、检查点、本地提交与最终放行。恢复 92.2 夹具核验，不含外部动作。
2026-12-22 本轮用户原文「auto」，仅授权 G7 既定范围内验收通过后的内部审批、检查点和最终放行。先复验 92.2，未放行。
2026-12-22 本轮用户原文「auto」，仅授权 G7 既定范围内验收通过后的内部审批、检查点与最终放行。本次复验失败，未放行。
2026-12-22 用户原文「auto」，恢复 92.2 状态目录验证，授权仅限 G7 既定范围内验收通过后的内部审批和最终放行。
2026-12-22 再次收到「auto」，限 G7 既定目标，内部审批及最终放行均须先验收，恢复 92.2。
2026-12-22 用户原文「auto」授权 G7 既定范围内的内部审批、检查点及验收通过后的最终放行，保留外部操作与人工验证限制。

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

2026-12-22 E92 三审基线 6efdc301。92.2 提交前未完成全量及修复后复审。全量失败，撤回草稿通过结论，按显性失败停。

2026-12-24 用户原文「auto --goal g7-multi-project」。授权范围为 G7 内部审批、验证、逐条本地提交和通过后的放行。工作区与 0656bcb4 核对，未跟踪文件消失原因未明，无 Git 历史，G7 除日志外无引用。保留现场，隔离实现，未重建该文件。已排除 G7 票树、架构与 CLI 代码受损。旧日志逆序导致最后一条门 B 指向术语修订前版本，按现有 ADR-010、011 和 AC12、13 重核，`auto` 模式自动放行（门 B、05b，架构无改动，仅追加 94.4，清单无异常）。
- LO-APPROVED B e92bb9bc4932ef7537ed5c4791f51d56419d987201ce99d541df373bae7e7a94 auto 2026-12-24 G7 术语修订后版本复核，本轮 auto
- LO-APPROVED 05b c1f389ac13df8b106b72e4da3526c9404e92d3409b989046f2dc5caec3139bda auto 2026-12-24 G7 94.4 复核，本轮 auto

## 默认裁决账本

Assumption: A1｜协议关联｜按默认值执行，单连接只等待一个命令回执｜替代为扩展双端帧格式，需重审 ADR-003。

Assumption: A2｜范围｜按默认值执行，采用当前路线图全部十项，新增五项 P0｜若另含独立待办则需另核需求和验收。

## 验收核对
2026-12-23 94.1 实现子会话误用上游渲染器，改用预渲染要点。实现写盘后达到工具上限，宿主复核并执行其补测脚本。计划命令初版 42、补测后 51 通过，初版网络等 944 通过。格式化修复长行后 5 文件 Ruff 及格式通过，mypy 257 文件通过，Bandit 退出 0。旧标记反证 1 红 5 绿，复原 6 绿。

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
- 92.2 计划补齐并实现 `runs show`，29 项定向测试、全树 Ruff、mypy、Bandit 和 diff check 通过。R1 通过，R2 发现的检查读取竞态已用 O_NOFOLLOW + fstat 修复并复验。

- E92 修复后定向 48 通过，静态通过。全量退出 1，263 通过、1 失败、13557 错误、31 未选、2 预期失败。详见 step-06-implement-story/92.2/notes.md。

- 92.2 默认临时目录复测控制台用例通过，全量 6968 通过、1 失败、73 跳过、31 未选、1 预期失败。架构守卫命中 runs_cmd.py:188，按总则 10 保持 blocked。

- 92.2 宿主复验旧版 4 红、当前 4 绿。CLI 与架构联合检查 100 通过、1 失败，状态目录替换未触发。依总则 10 保持 blocked。

- 92.2 两次委派均未交付。首次误调用 uv，第二次自动安全审查拦截。夹具已有未验收修改，未获新测试结论。依总则 10 停止。

- 92.2 宿主入口联合复验退出 1，100 通过、1 失败。False-state_dir 已执行替换，随后打开 swap.json 报 Errno 6。按总则 10 保持 blocked，详见 step-06-implement-story/92.2/notes.md。

- 92.2 入口复验 host-entry-kFsmMV，CLI 与架构联合 pytest 退出 1，100 通过、1 失败。False-state_dir 在 tests/cli/test_runs_cmd.py:629 再现 Errno 6。依总则 10 保持 blocked，未放行。

- 92.2 调整夹具后联合 pytest 退出 1，99 通过、2 失败。两个 state_dir 分支打开叶文件后移动 runs 返回 Errno 13。依总则 10 停止，未放行。

- 92.2 入口复验 entry-check-a7VsUa，联合 pytest 退出 1，99 通过、2 失败。四组独立对照中，仅持有目录描述符可移动 runs，持有叶文件时移动失败。依总则 10 维持 blocked。

- 92.2 `/loop next` 入口复验 `next-2BMSFS`，CLI 与架构联合 pytest 退出 1，99 通过、2 失败，31.55 秒。两个 state_dir 分支均因移动 runs 被拒绝而中止，未执行拒显断言。依总则 10 维持 blocked。

- 92.2 修复前在工作区复现两个 Errno 13。改为先移动未打开的快照，按新路径真实打开，再将空状态目录替换成符号链接。原文件、打开的描述符和链接解析后的文件身份一致，单链接与拒显断言通过。工作区联合回归 101 通过，默认临时目录路径替换 12 通过。Ruff 检查与格式、mypy src、Bandit -ll 通过。全量首次超时，重跑 6973 通过、73 跳过、31 未选、1 预期失败、1 警告。证据见 `.heagent/tmp/g7-multi-project/92.2/fix-QsKU0D/`。

- 93.1 首次 mark draft 返回 Errno 2，缺 tickets 子目录。已补目录并经 mark blocked 建档，status 与 next 核实。依显性失败条款停。E92 本地提交前删除了数小时前的空 index.lock，ps 不可用，未能确认进程归属。

- 93.1 已提交 719882af。计划五项实测通过，首次辅助 grep 未启用扩展表达式误报 0，改用 AWK 实测四操作及四行自测各唯一。首次只读审查早于 built，已在 built 快照复核。

- Step 08 复跑跨项目 4、运行时 225、CLI 与架构 128、网络接口 71 项通过。E91 历史写集按 E93 开工前提交验证，当前清单六项及四项操作均通过。全量 7000 通过、73 跳过、31 未选、1 预期失败、1 警告。Ruff、格式、mypy、Bandit 和 MkDocs 严格构建通过。手机仅验清单，Windows 未实测。详见[系统集成报告](step-08-system-integration-test/system-integration-test.md)。

2026-12-24 Step 06 94.4 blocked。用户原文「auto」，授权 G7 内部审批、本地提交与验收通过后的放行。独立工作树 `.heagent/tmp/g7-multi-project/94.4/work` 基线 873168fade111623a90dfe2a054ae9ebc130fa32。首次角色名未识别，核实无派发后使用 coder。实现子会话迭代超限，续派完成计划核对。按计划五文件 87 通过，Ruff 五文件和 mypy 两模块通过。对照旧源码六项失败，18 通过。scope_guard before 与 after 通过。tickets.py mark 94.4 built 拒绝覆盖 bug-e94-s04-plan.md。脚本第 355 行优先识别 type: bug 为叶票，计划被当作无编号票。按总则 10 停，未重试、未改票面状态、未提交。恢复时保留原缺陷票类型，核对计划头与脚本兼容性并复查票树。

2026-12-24 用户原文「auto」。继续 G7 内部审批、验收、本地提交及验证后的放行。按同目录计划删除重复的叶票类型，缺陷票仍为 bug，恢复 13 票，94.4 已标 built。首轮 87 通过，补 Esc 前缀、大写命令与独立期望后 93 通过，再修带参数的未知序列后 95 通过。单条复审通过，Ruff 检查和格式、mypy、Bandit 通过。此前阻塞解除。

2026-12-24 Step 07 两项独立复现转 Step 05b。辅助重定向通配符失败，确认仅 entries.toml 已追加，改为明确路径补齐报告。规划子会话未读到独立树，宿主复核需求、叶票及范围。`auto` 模式自动放行（05b，用户原文「auto」，E94 追加 94.5、94.6，架构版本不变，无其他默认裁决）。
- LO-APPROVED 05b c58cb18ff1b83b8ac57a10663e8a4804df4b05e3e60c3d785ef38568a7254e35 auto 2026-12-24 G7 E94 追加两项维护与输入回归

2026-12-24 Step 06 批次 94.5、94.6 blocked，撤销本 epic 并行授权。宿主 before 指向独立工作树 d3eb5de06776023718ea6ab041800b6ac9605e74，after 为空。两个子会话未遵守指定根与 HEAD，在原工作区 873168fa 写入 src/heagent/engine/store.py、src/heagent/cli/chat_input.py、tests/network/test_terminal_recovery.py、tests/test_chat_input.py 和 E94 tickets 下 bug-e94-s05-plan.md、bug-e94-s06-plan.md。后两份错误自标 done。核对前后状态，四项跟踪差异合计新增 92 行、删除 9 行，两计划未跟踪，未暂存。子会话的测试结果及状态均不采信。依据 parallel-batch 第 3 条保留现场，禁止直接提交或覆盖。恢复先核对两树差异和基线，按 implementation.md 归档旧批前核清每项，隔离错误计划，串行逐条重新验收。

2026-12-24 用户原文「auto」。原并行批已停止。核清 store.py 及终态测试、chat_input.py 及编辑测试合计新增 92 删除 9。原工作区六个误写文件已备份到独立树旁 recovery，逐文件反向核对补丁后撤回，旧计划隔离，原有六项无关改动保留。独立树仅有宿主进度。归档旧基线，按票串行重做计划、复红与验收。

2026-12-24 94.5 旧实现两项失败，缺字段时取消详情返回 404，仅有 state_root 时写入错误工作区。修复后 88 项通过，Ruff、格式与源码 mypy 通过。 单条审查通过。

2026-12-24 94.6 旧实现循环链接触发 RuntimeError，正常对照通过。修复后 97 项通过，Ruff、格式与源码 mypy 通过。 单条审查通过。

2026-12-24 Step 07 E94 复审通过。联合回归 185 项通过，隔离变异 3 红，原实现 4 绿，未闭合 0。

2026-12-24 Step 08 blocked，用户原文「auto」。5e61c430 仓库 Ruff lint 通过，格式门禁失败。唯一文件 src/heagent/cli/slash.py 来自 9bc1f53b，空行和两处切片空格，详见系统集成报告。按总则 10 停，未改代码，未放行。

2026-12-24 用户原文「auto」。沿用 G7 内部审批、本地提交和验收后放行授权。94.2 在原写集内恢复格式，Ruff 检查及格式 641 文件通过，计划两组回归 83、336 通过，复审无逻辑差异。解除格式阻塞。

2026-12-24 Step 06 94.2 写集复核失败。基线 546a5fb88ee1b02edc27ce3b4e7926caef3c34fb，首轮 after 仅 slash.py。83 项结束于 03:06:17 UTC，336 项结束于 03:09:01 UTC，期间 03:06:47 新增 logs/heagent-20261224-030647.log（550 字节，.gitignore 第 24 行）。第二次 after 拒绝越集，未暂存、未提交。按总则 10 保留日志及改动。恢复时先核实来源并隔离产物，沿用 94.2 基线，后续会写日志的测试在独立验证副本中运行，不扩大写集。

2026-12-24 用户原文「auto」。续用原基线 546a5fb8。日志只含两次启动与停止记录，时间与 CLI 回归吻合，550 字节原件移至独立树旁 recovery。原写集不变，后续验证另建副本。

2026-12-24 Step 08 全量门禁失败。2647f07d 静态、构建、跨项目 284 项及运行态检查通过，7077 通过、3 失败。Git 作者变量已从临时验证环境移除，待复验。另有 94.2 的 S603 注释缺对应 B603。原工作区新见 cn24.tmp、fin24.tsv，来源未确认，未动。按总则 10 保留现场，未放行。

2026-12-24 用户原文「auto」。授权 G7 本地提交、内部审批与验收通过后放行。测试进程不继承提交身份，两项 Git 用例通过。94.2 补齐固定参数调用的 B603 说明，定向 5、83、336 项通过，复审无行为变化。

2026-12-24 `auto` 模式自动放行（Step 08，5d327bb3，G7 全部 15 票，用户原文「auto」，账本 2 条按默认值放行）。全量 7080 通过、零失败，跨项目 284 通过。详见系统集成报告末节。

## 交接块（下一轮入口）

- 下一条：无，G7 已完成
- 票树实测：15 条全部 done，problems 空，longest_remaining_chain []
- 必读：step-08-system-integration-test/system-integration-test.md 最终复验与 E94 集成报告
- 未关闭的门：无
- 本轮结论：5d327bb3 验收通过，已按 auto 放行。手机仅核清单，未验设备详见报告。
- 宿主上下文水位：低（本轮 1 条、全量 1 轮，任何档位都不是停点，下一轮先重读交接块）
