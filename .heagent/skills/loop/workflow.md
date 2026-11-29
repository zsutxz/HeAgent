# /loop 开发工作流（流程契约）

本文件连同同包 `references/` 下的章节文件是 `/loop` 的**完整可执行契约**与唯一真源（章节归属见「文件地图」）。
执行者是主会话 agent（下称**宿主**）：按本契约逐步驱动流程，每个步骤用一个**全新**子会话（`task_delegate`）执行；
没有 Python 状态机，状态全部由宿主按本契约落盘维护，任何步骤都不得跳过。

**BMAD v7 是规划与实现的唯一正本**：规划产物（信封段、epic 文件、`tickets.toml`、plan）与 entry 状态（plan frontmatter）
全部住 goal 目录的票树 `docs/<goal-id>/tickets/`，经 `.heagent/skills/bmad-agent-po/scripts/tickets.py` 带显式目录读写。
旧口径的 `epics.md` 与 `sprint-status.yaml` 已废弃：不写、也不作 entry 清单。

**产物落点**：持久性非代码产物（PRD、架构 spine、epic 文件、`tickets.toml`、plan、回顾、`brief.md`、`progress.md`、
`step-NN-*/report.md`）全部写进 goal 目录，目录布局见「状态与目录约定」；收口发现按「闭环标准」三层就近解决（本 story →
本 epic → 本 goal），出 goal 的三类例外（外部前置 / 待用户裁决 / 真实联调与证据缺口）才写 goal 的 `brief.md`「延期项」段，
临时证据写 `step-07-implement-story/<ref>/notes.md`。源码留在仓库既有位置；全部正文与产物用中文。

## 文件地图

正文以「章节名」引用时按下表定位；子会话需要哪一节，宿主就把该节全文并进任务正文。

| 文件 | 章节 |
|---|---|
| `workflow.md`（本文件） | 「宿主执行循环」「审批门与 checkpoint」「步骤纪律」、Step 01–08 |
| `references/tickets.md` | 「票树接口」「状态与目录约定」 |
| `references/parallel-batch.md` | 「epic 内并行批」 |
| `references/closeout.md` | 「entry 级收口审查」「epic 收口三审」「发现闭环门」「完成即自动提交」「上下文交接与续跑」 |
| `references/commands.md` | 「只读文档审查」 |
| `references/standards.md` | 「全局标准」 |

## 宿主执行循环

1. 读 `docs/current` 与 goal 的 `progress.md` 定状态与下一步；已绑定 initiative 时同时读 `tickets.py status` / `next`
   （entry 事实只认脚本）。
2. 取**最小序号的未完成步骤**；Step 07 按「epic 内并行批」组批。把该步契约全文 + 输入产物路径（含
   `find <goal 目录> <ref>` 给出的 entry / epic / plan 路径）作为任务正文交 `task_delegate`。子会话默认不写盘，
   唯一例外是 Step 07 的实现子会话（按 entry 的 `write_set` 写源码、测试与 plan）。
3. 子会话返回后按该步**验收核对**逐条核（`command:` 类亲自跑，含 `tickets.py` 与 plan 的 `## Verification`），
   最终回复存为该步报告、核对结果写进 `progress.md`；**先落盘再继续**，未过按该步处置，不得静默放行。
4. 停止条件：审批门 / Step 02 交互轮 / checkpoint / 步骤失败 / `waiting_user` / 全部完成。`auto` 下审批门与
   checkpoint 不停（自动放行并记决策日志），只剩 Step 02 交互轮、`hitl`、失败与 goal 完成四个停点。
   **除这些门之外不停**：有推荐项、或上一轮已呈报且未被反对的，按默认值继续并记「按默认值执行」
   （需写进 epic 的记成带日期的 `Decision:`）。
5. **entry 收口链，epic 边界不是停点**：每条 entry 置 `built` 后即走「entry 级收口审查」，通过即提交该条、
   覆盖写交接块（含「宿主上下文水位」）、给清上下文指令，再跑同批下一条或用 `next` 取下一批
   ——**逐条交接，不攒到批末**。`auto` 下不停在 epic 边界：下一个 epic 的第一条照常执行；entry 停在
   `built`（`state = review`）不阻塞续跑，`done` 只在 Step 08 放行后逐条写。
6. **epic 全部 entry 完成后自动跑收口链**：触发、顺序与产物以「epic 收口三审」为准（判据只认 `tickets.py status`，
   报告里已写过的镜头不重跑）。下一个 epic 的 `after` 未满足时按 `next` 的 `blocked[].waiting_on` 报告并停。

## 审批门与 checkpoint

| 门 | 位置 | `auto` 下的处置 |
|---|---|---|
| 规划审批 | Step 04（epic 拆分）、Step 06（细化 + entry 拆分） | 自动放行，默认处置记决策日志 |
| 条目级 checkpoint | entry 的 `hitl` / `plan_checkpoint` / `done_checkpoint` | 前两者自动放行，`hitl` 仍停（要人真的操作） |
| 最终放行 | Step 08 报告核对通过后 | 自动放行：逐条 `mark done` + goal 置 `done` + 记一行 |

- **门要有产出**：`plan_checkpoint` 停在 `ready-for-dev` 呈报计划；`done_checkpoint` 在 `built` 后呈报；没人要求的门不要自行加。
- **自动放行只免「等人点头」**：不免验收核对、门禁与 `mark` 的写法；决策日志记
  「`auto` 模式自动放行（<哪道门>：<默认处置>）」。
- **用户一句话即放行**：以「继续 / 推进 / 按默认值 / `approve`」回应呈报即视为对该门的放行（Step 08 则逐条
  `mark done` + 状态置 `done`），并把答复原文记入决策日志；未表态就停在门前，`done` 永不自行写。
- **Step 02 交互轮不是审批门**：它只收敛方向、不产需批准的产物，停下只为拿用户输入，回一句就继续。
- **显性失败**：状态文件缺失或损坏、脚本非零退出、同一子会话任务连续两次失败 ⇒ 如实报告并停（状态置 `blocked`），
  不猜测、不伪造进度、不静默跳步。
- **并行纪律**：默认并行（组批与兜底见「epic 内并行批」）；`after` 只用于核对顺序合法——任何 entry 的依赖必须由
  构建顺序更靠前的 entry 或 epic 交付。

## 步骤纪律

- **只读步骤**：Step 01 / 02 不碰实现产物、不建票树。Step 01 唯一写操作是把分析结论写回 `brief.md`；
  Step 02 只写 `step-02-brainstorm-options/report.md` 与 `.heagent/tmp/` 下的 memlog。
- **规划步骤**：Step 04 是规划入口（PRD + epic 拆分），Step 06 细化 epic 并拆 entry；两者只规划、**不实现**，
  产出核对通过后停审批门（`auto` 下自动放行）。
- **实现步骤**：Step 07 逐 entry 完成计划、实现、测试与评审，是**唯一**允许创建实现产物、新增或修改测试的步骤；
  按各 epic `tickets.toml` 的**表序**、在 `after` 允许范围内推进，一个子会话只处理一条 entry。
- **验收步骤**：Step 08 只在全部 entry 完成后跑一次。v7 无 sprint：需要分批时用 `after` 与 `hitl` 表达，
  不引入 sprint 表或「Sprint 收口」。
- **执行角色**：每步的「执行角色」只**点名**方法论来源（`.heagent/skills/<role>/SKILL.md`，适配版正文已预渲染、
  无需再跑渲染器），宿主把要点并入子会话任务正文。`.claude/skills/` 是上游安装源，其 workflow 类 SKILL.md
  依赖 `uv` 渲染，子会话不可直接用。

## Step 01: market-research（市场调研）

- 执行角色：`bmad-agent-analyst`
- 输入：用户意图、既有项目上下文
- 产出：市场综述、决策驱动因素、证据缺口，存 `step-01-market-research/report.md`
- 验收核对：最终回复含 `## 需求总结` 段；每条论断带来源、发布日期与访问日期；缺失证据一律报为 gap

以 **headless** 方式工作：不问候、不提问、不等待用户。先用 `web_search` 检索，再 `web_fetch` 抓取给出的或检索到的 URL；
仍无法举证的一律记为 **gap**，不得用训练数据「补上」；公开数据稀薄就如实报稀薄。

**初步分析：先把需求写清楚。** 这是全流程唯一允许写需求文档的步骤，按顺序收口：

1. `## 原始需求（Original Request）` 段是用户原话，**逐字冻结**——只读，不得改写、删减或美化；
2. 把初步分析后的**总结的需求**写进同文档的 `## 总结的需求（Derived Requirements）` 段：宿主以回复中的完整段落覆盖
   占位文本落盘，并逐字核对原始需求段未变。写成明确、可验证、无内部矛盾的需求陈述，区分事实与假设、标出开放问题，
   不得引入用户原话里没有的产品承诺；范围收敛与 epic 拆分留给后续步骤；
3. 最终回复给出 `## 需求总结` 章节，内容与写入文档的「总结的需求」一致。

## Step 02: brainstorm-options（发散构思）

- 执行角色：`bmad-brainstorming`
- 交互：默认**与用户交互**（见「交互轮」）；用户当轮说「你自己定 / 不用问我」时退化为一次成稿
- 输入：用户意图、市场综述、上一轮用户回复（若有）、`step-02-brainstorm-options/report.md` 的 `## 待回答的问题` 段
- 产出：选项空间、排序候选方向，存 `step-02-brainstorm-options/report.md`
- 验收核对：至少三条实质性不同的方向，每条带风险与仍需的证据；报告含 `## 用户输入`（逐字摘录原话，或写
  「未交互（原因）」）与 `## 待回答的问题`（无未答轮次写 `无`）

围绕目标与市场综述主持一次构思会。默认立场 **`Creative Partner`**（既提问也出主意）；用户当轮点名 `Facilitator`
（只问、不给主意）或 `Ideate for me`（全自动）时按点名走。越过显而易见的答案，至少切换两次技法，再收敛成排序短名单。

**交互轮（宿主代理往返）。** 子会话隔离、没有与用户对话的通道，往返由宿主承担：每轮开一个新子会话，把「用户本轮原话
（逐字）+ 已有 memlog 摘要 + 上轮方向」写进任务正文，取回方向与追问，再由宿主呈报给用户。

- **轮 0**：子会话给出一个复合问题（做什么、为什么）与立场、技法批次的推荐（只在这一处允许选项式）；宿主呈报后停下等回答；
- **轮 1–N**（默认 2 轮，用户点名可加到 5）：每轮 3–5 条新方向 + **一个**主追问（一条消息一个问题，不堆多选菜单）；
- **收敛轮**：用户说「够了 / 你来定」或轮数用尽后，出排序短名单与每条的风险、仍需的证据，宿主落盘报告并继续 Step 03。

**交互纪律。** 每轮结尾必须给「跳过（你来定）」出口，用户任一轮跳过即提前进收敛轮；用户原话逐字记 memlog
（`.heagent/tmp/brainstorm-<goal-id>/`，草稿态、不是持久产物），摘要与采纳／否决的方向写进报告 `## 用户输入`；
交互轮只写报告与 memlog（不建票树、不改 `brief.md` 冻结段、不碰实现），方向性裁决留到 Step 04 落成带日期的 `Decision:` 行；
未答轮次写进 `## 待回答的问题` 并把 `progress.md` 当前步骤记成「Step 02 交互轮 N 待用户回复」，此后**不注册任何自动 job**
（无人接手只会空转）——用户回复即在同一会话继续，或新会话 `/loop next` 读该段续跑（已答进下一轮，未答原样重报，不重开一轮）。

**退化（不交互）路径。** 用户当轮说「你自己定 / 不用问我」时不走交互轮：按 `Ideate for me` 一次成稿，报告 `## 用户输入`
写「未交互（原因）」并记 `Assumption:`；用户中途说「先别问了」同样立即转收敛轮，不算跳步。

## Step 03: analyze-requirements（需求分析）

- 执行角色：`bmad-agent-analyst`
- 输入：用户意图、市场综述、选项空间、既有项目上下文
- 产出：需求简报与 story 粒度的工作拆分建议，存 `step-03-analyze-requirements/report.md`
- 验收核对：需求有证据支撑且可验证

分析意图，区分事实与假设，识别干系人，产出带验收标准的**需求简报**与工作拆分建议（Step 04 / 06 的输入，不落票树）。
仍存在互相竞争的解释时，把竞争解释与各自的默认处置写进报告的开放问题清单，交宿主按审批门规则处理。

## Step 04: define-product-scope（产品范围定义）

- 执行角色：`bmad-agent-pm`（PRD）→ `bmad-agent-po`（epic 切片）
- 输入：需求简报、市场综述、`brief.md`
- 产出：已验证 PRD（`prd-<slug>/prd-<slug>.md`）、信封段并入 `brief.md`（`## 目标与产出`）、epic 拆分
  （`tickets/tickets.toml` 的 `[[epic]]` + 每个 epic 的薄文件），存 `step-04-define-product-scope/report.md`
- 验收核对：产品价值、范围、非目标与决策都是显式的；`tickets.py status <goal 目录>` 能读出全部 epic 且 `problems` 为空；
  新 epic 文件带 `refined: false` 且**尚无** Requirements

先按 `bmad-agent-pm` 把需求简报变成**已验证 PRD**：记录假设、优先级、非目标与未决的产品决策。**不在这里拆 story**。

再按 `bmad-agent-po` 的「Initiative into epics」切片（`references/slice.md`）：

- **initiative**：goal 与既有 initiative 相关就复用（`progress.md` 的 `- Initiative:` 行写既有 slug）；无关或没有时把信封段
  写进 goal 的 `brief.md` 并建 `tickets/`；**不产**独立 `initiative-<slug>.md`，**不要**写 `[core] active_initiative` 或任何
  BMad 配置文件（本契约靠显式目录定位票树，写配置无效且误导后续步骤）；
- **Requirements** 用稳定 `R<n>` id、一行一条，写明来源（PRD 章节或 brief）；`Done when` 写可观察的完成状态；PRD 记进 `sources:`；
- **`[[epic]]`** 写 `id` / `slug` / `title` / `description`（完成时是什么状态）/ `covers`（信封的 `R<n>`）/ 需要时 `after`，
  表顺序即构建顺序；标题式正文不进 `tickets.toml`；
- **薄 epic 文件** 落 `tickets/<E编号>-<slug>/`：Description、Outcome、Boundaries、已知的 `Done when`、`parent:` 指向 `brief`、
  `covers`、`after`、`refined: false`，**不写** Requirements；
- 共享决策若不走 `bmad-architecture`，落成 opening epic 里一条 `hitl = true` 的 entry（Step 06 写），并给每个采用它的 epic 加 `after`；
- 每个切片决定（含被否掉的建议）记成带日期的 `Decision:` 行写进信封 Notes。

把 PRD 与有序 epic 提案作为最终回复返回；审批通过后由宿主提交票树（先呈报提交信息与文件清单）。

## Step 05: design-architecture（架构设计）

- 执行角色：`bmad-architecture`
- 输入：已验证 PRD、信封的 Requirements 与 Constraints
- 产出：架构 spine（`architecture-<slug>/architecture-<slug>.md`，决策带稳定 id 并列出刻意留开的项），存
  `step-05-design-architecture/report.md`
- 验收核对：边界、接口、依赖、不变量与失败处理都是显式的；spine 已被相关 epic 作为 companion/References 采用

产出精简的技术架构与决策记录，保持模块归属清晰，并记录安全、可靠性、迁移与验证路径。spine 只固定「各自独立构建会
不一致」的决策；采纳方式是由 epic 文件把它记进 `sources:`/References（或 `companions:`），不另建架构文档树。

## Step 06: refine-stories（故事细化）

- 执行角色：`bmad-agent-po`
- 输入：已验证 PRD、epic 拆分、架构 spine
- 产出：细化的 epic（Requirements + `refined: true`）、每个 epic 的 entry 清单
  （`tickets/<E编号>-<slug>/tickets/tickets.toml`），存 `step-06-refine-stories/report.md`
- 验收核对：最终回复含 `## Epic 细化` 与 `## Story 拆分` 两章（缺任一章即未通过）；`tickets.py status <goal 目录>` 的
  `problems` / `unpinned_after` / `undeclared_after` / `order_conflict` 全空；每条 entry 单一目标、`verify` 可判定、
  `after` 由更早工作交付、`covers` 指向所属 epic 的 `R<n>`，且无 `unknown`

这是**规划步骤**，不实现任何改动。

**第一步：细化 epic。** 对每个 `refined: false` 的 epic，说清 epic、initiative 与 companion 已为它的 story 定了什么，
把仍开放的点逐条给出处置建议（现在定 / 先做 spike / 留给 story），再写 Requirements（`R<n>`，引用父级 id）、回读 Outcome
与 `Done when`、置 `refined: true`。open 项的裁决记成带日期的 `Decision:` 行写进 epic Notes。

**编号规则（人读标识）。** epic = `E<n>`、entry = `E<n>-S<mm>`，`n`/`m` 取 `tickets.py status` 的 `epics[].id` / `tickets[].id`
（整数，永不复用）；字母**大写**、场次**两位补零**。编号写三处：`tickets.toml` 的 `code`、`title` 前缀（`<E编号> · …` /
`<E编号>-S<mm> · …`）、epic 文件 frontmatter 的 `code:`。工具仍以整数 `id` 生成 `ref`（`1.1`），编号只是人读别名。

- **文件与目录同样带编号**：`tickets/<e编号>-<slug>/<e编号>-<slug>.md`（**目录名小写**，`code` / `title` 仍大写）；
  目录名即该 epic 的 `slug`，`tickets.toml` 的 `slug` 与 epic frontmatter 的 `slug:` 必须与目录名逐字一致。
  用编号开头的目录依赖票树脚本的 `EPIC_RE` / `epic_folders()` / `tickets_dir()` 三处本仓补丁，重装角色包会覆盖
  （症状：epic 目录不被识别、`status` 读出 0 条，或误报「earlier layout」）。
- **续编，不重起**：`n` 取「仓库既有最大 `<E编号>` + 1」（既有 = 冻结历史用过的编号与各 goal 已落盘的 `code`），
  entry 在 epic 内从 `S01` 起两位编号，跨 goal 共用同一序列，已用编号**永不复用**。plan 用
  `<E编号>-S<mm>-<kebab 摘要>-plan.md`；`tickets.py` 新生成的 `<type>-<小写 slug>-plan.md` 建好后改名即可
  （工具按 plan frontmatter 的 `ticket` 关联 entry，文件名只要 `-plan.md` 结尾）。

**第二步：排 entry。** 读 epic 文件与 `Done when`，把工作拆成 entry 写进 `<epic>/tickets/tickets.toml`，每条至少含：

- `type`（story / spike / bug）、`id`（从 1 起连续、永不复用）、`title`；
- `description`：完成时是什么状态（不是「我想要」句）；`verify`：一条可跑或可观察的检查，实现者能自证达成；
- `covers`：所属 epic 的 `R<n>`；`after`：仅前置（`<epic id>.<entry id>` 或 `<E编号>-<slug>`），顺序靠表序表达；
- `hitl`（需人操作）、`risk`（low/medium/high）；用户要求「先看计划」或 epic 要无人值守构建时加
  `plan_checkpoint` / `done_checkpoint`；`refine = true` 只在用户要求时加；
- `unknown`（一句话用户问题）写仍需人裁决的点——**构建前必须清零**，否则 `next` 把它列进 `blocked`。

**并行声明（义务）。** 并行是 Step 07 的默认形态：每条 entry 默认声明 `parallel_group`（非空组名，能同批的进同组）与
`write_set`（该 entry 会改的仓库相对路径全清单，含新建文件与测试文件）。不声明的 entry 单条串行兜底，且须在 plan 写明
不能并行的原因（带门 / 依赖并发中的 entry / 单条已满负荷）。`tickets.py` 不读这两个键，它们是 `/loop` 的组批门控输入。

**不要**为 entry 预写 leaf 文件（`story.md`）：只有评审、细化或发布时才 `tickets.py pull <epic 目录> <entry id>`。
**不要**引入 sprint；需要可演示切片时，在 `## Story 拆分` 里说明每条 epic 收口可演示什么。

**排序与树检查。** 表序即执行顺序，按将构建的顺序写，不留空号、不重复编号；收尾跑 `tickets.py status <goal 目录>`，
把 `problems` 逐条修掉再提交审批。最终回复必须含 `## Epic 细化`（每个 epic 的 Requirements、Outcome 与 `Done when` 回读结论、
遗留决策）与 `## Story 拆分`（逐 entry 的 `verify` / `after` / `risk` / checkpoint）。

禁止：实现改动；重新规划 initiative 或 epic 边界（属 Step 04 重切）；写 `epics.md` 或 `sprint-status.yaml`；留空号、重复 id
或与表序矛盾的 entry；写出无法验证的 `verify`；留 `unknown` 未裁决；手写 leaf 文件。

## Step 07: implement-story（实现故事）

- 执行角色：`bmad-build`（本契约唯一的实现角色——全程有人在场，没有无人值守档）
- 输入：`find <goal 目录> <ref>` 给出的 entry（或其 leaf 文件）、epic 文件、plan 路径、`brief.md`
- 产出（每条 entry）：plan 文件（路径取 `find` 的 `plan`，与 `tickets.toml` 同级），frontmatter 的 `status` 沿
  `draft → ready-for-dev → in-progress → in-review → built` 推进；该 epic 全部 entry 完成后追加
  `<E编号>-<slug>-retrospective.md`
- 验收核对（每条 entry）：plan 含 `## Tasks & Acceptance`、`## Verification` 与实现/评审结论；宿主亲自跑完
  `## Verification` 的记录命令且结果写入 `progress.md`；无遗留 Critical 发现

**按批执行（默认并行）**：组批与兜底见「epic 内并行批」。每个子会话只处理一条 entry，按表序取 `tickets.py next` 的
`ready_to_start`（整批按声明序，或仅首行），或按用户点名的 `<ref>`。宿主在任务正文给出该 entry 全文、epic 文件全文、
`find` 返回的 plan 路径与 `brief.md` 路径，并附 `after` 所指 entry 的 plan 中 Code Map / Design Notes / Plan Change Log
作为连续性上下文。开始前核对：无 `unknown`、无未裁决的核心 `Ask First`、无竞争方案；发现即
`mark <goal 目录> <ref> blocked --blocked <原因>`，停止并报告。

**产物形态**：每条 entry 只产 **plan**（临时证据可按需落 `step-07-implement-story/<ref>/notes.md`），不再产旧口径的
`story.md` / `implementation.md` / `test-report.md` / `verify-report.md`；命令进 plan 的 `## Verification`，结果与结论进
`progress.md`。

**状态与证据**：plan 的 `ticket` 必须等于 entry 的 `id`，`baseline_revision` 是改动前从版本控制直接取得的完整规范 id；
状态只经 `tickets.py mark` 推进，不手改 frontmatter。

**收口与 checkpoint**：entry 置 `built` 后做「entry 级收口审查」（结论记 plan 的 `## Implementation Notes`，不另建报告），
通过即按「完成即自动提交」提交该条，再覆盖写交接块（每条约一次，不攒到批末）；epic 全部 entry 完成后按
「epic 收口三审」跑收口链。`plan_checkpoint` 与
`done_checkpoint` 在 `auto` 下自动放行，`hitl` 仍停。本步发现的越界问题按「闭环标准」升层：先在本 epic 追加 entry（回 Step 06
重切并重新审批），本 epic 追不下才在同一 goal 追加 epic；出 goal 的三类例外才写 `brief.md`「延期项」段，不靠「顺手登记」收场。

**验证工作区约定**：需要临时副本或夹具（例如变异测试）时在 `.heagent/tmp/<goal-id>/<ref>/` 下创建并读写（并行批内各条用
各自 `<ref>`，天然互不踩踏）。**不要**用 shell 把项目拷到工作区外（`%TEMP%` 等会被路径围栏拦下）。要跑脚本就先落盘成文件再
执行——内联 `python -c` / `node -e` 难以审查与复跑。

**开发阶段变更规则**：发现冻结方案无法满足需求时，① `mark <goal 目录> <ref> blocked --blocked <原因>` 停受影响 entry，
不用临时方案替代已选方案；② 报告影响范围与需重新决策的事项；③ 回 Step 04 或 Step 06 由 `bmad-agent-po` 重切（必要时先补
`bmad-architecture` 决策），`Decision:` 记入 epic Notes；④ 经用户重新审批后 `mark ready-for-dev`（或 `in-progress`）才恢复实现。
不得靠改 `tickets.toml`、放宽 `verify`、手改 epic Requirements 或口头选型绕过审批。

## Step 08: system-integration-test（系统集成及测试）

- 执行角色：`bmad-qa-generate-e2e-tests`
- 输入：全部 entry 的 plan（`## Verification`、结果、评审发现）、epic 的 `Done when`、架构 spine、`tickets.py status` 现状
- 产出：系统集成报告 `step-08-system-integration-test/report.md`；逐 epic 报告落
  `tickets/<E编号>-<slug>/<E编号>-<slug>-integration-report.md`
- 验收核对：最终回复含 `## 评审发现`、`## 质量门禁`、`## 系统集成结论` 三段；逐 epic 集成场景与跨 epic 端到端场景都记录
  确切命令与观察结果，且不存在未决 Critical；构建前 `tickets.py status` 无 `blocked`、无 `unknown`；各 epic 的 `-review.md`
  每条发现都带层内去向且「未闭合 0」；goal `brief.md`「延期项」只剩出 goal 三类（外部前置 / 待用户裁决 / 真实联调与证据缺口）

全部 entry 完成后只执行一次：逐 epic 验证跨 story 集成场景，并验证跨 epic 主路径、失败路径与恢复路径。质量门禁用
**仓库自己的验证入口**（单元测试、构建、静态检查、设备/集成测试四类，或仓库自己的一键脚本），逐 entry 另以 plan 的
`## Verification` 为准；**不要照搬其他仓库的命令**。只允许修复本步发现的 Critical 集成缺陷：修完重跑受影响命令并把证据补记到
该 epic 的 plan 或 integration-report；Medium / Low 按「闭环标准」升层（追加 entry / epic），出 goal 三类才记 `brief.md`
「延期项」。`tickets.toml` 与已冻结的 epic Requirements 保持只读。

**放行顺序固定**：报告核对通过（含「发现闭环门」与「延期项只剩三类」两项）→ 停在放行门（`auto` 下自动放行）→ 逐条
`mark <goal 目录> <ref> done` 并把 goal 状态置 `done`、决策日志记一行。没拿到放行之前任何 entry 都不得置 `done`；发现
未闭合就回对应的 entry / epic 追，不带着未闭合项放行。
