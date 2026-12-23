# 外部参考借鉴：sandcastle 采纳项落地（P1–P7）

## 原始需求（Original Request）

新开一个goal 处理e:\AI\HeAgent\todo\solutions\T-20261130-5_外部参考借鉴清单.md 这个文档的内容.

## 总结的需求（Derived Requirements）

「事实」与「假设」逐条标注；用户原话未作任何改写。

1. **R1（事实：需求来源）** 本 goal 的需求来源是用户原话指名的方案文档 `todo/solutions/T-20261130-5_外部参考借鉴清单.md`（更新于 2026-12-10）的**正文**；其末尾附录（首轮 dsh 对标研究，2026-11-30 已裁定「全归档、不启动」）不在本 goal 范围内。
2. **R2（范围）** 需处理的对象是正文的 7 条采纳项：**P1** `.git` 元数据只读挂载、**P2** 结构化输出、**P3** 完成信号短路、**P4** 空闲看门狗、**P5** 容器会话复用、**P6** run 级 commit/branch 记录、**P7** verify world（隔离世界 + 残留台账）。「处理」的验收含义是：每条要么按 R3/R4 落地并具备可执行判据，要么按 R7 留下书面取舍理由；不存在第三种终态。
3. **R3（判据先于实现）** 每条采纳项进入实现之前，必须先写定验收判据（一条命令或一条可断言行为），并说明该判据在「实现未生效」时会失败。判据先定、实现后补；不得先写实现再倒推判据。
4. **R4（判据质量）** 判据须能区分「生效」与「未生效」，且必须成对包含「旧行为不变」项：凡带默认关闭开关的采纳项（P2/P3/P4/P5 均属此型），须有一条「关闭档逐字/逐字节不变或零额外调用」的回归判据。
5. **R5（边界：11 条不重启）** 方案文档「不采纳」表的 11 条在本 goal 内**不得重启**：agent provider 抽象、多沙箱 provider（含云沙箱后端）、prompt 模板内联 shell 命令、branch strategy 三档 + worktree 生命周期、会话 fork、`.changeset` + `lint-shrink`、`.out-of-scope/` 每篇一裁决形态、新增生命周期 hooks、新的 run log 形态、容器 env 三源合并、provider 错误重试。实现中若发现某条必须触碰，须先回写该表并取得用户裁决。
6. **R6（边界：不动既有口径与执行链）** 任何采纳项都不得绕开固定工具执行链（`PolicyEngine.evaluate()` → `ToolExecutor` → `SafetyGuard.check()` → handler），不得在提示词里内联执行命令。P5 若被采纳，必须与 `docs/sandbox.md`「每条命令都是一台新的一次性容器」这条成文口径**同批**改文档；口径未同批更新的实现视为需求未满足。
7. **R7（假设：不预设全做）** 「P1–P7 一次全做」不是本 goal 的前置假设。排序与取舍（含方案文档建议的 `P1 → P6 → P3 → P2 → P4 → P5 → P7`）留待后续步骤裁定；裁掉的项必须留下理由与证据路径，不得静默消失。
8. **R8（须订正的事实错误）** 方案文档存在计数不一致，须在本 goal 内订正：正文三处写「八条 / 8 条采纳项」，而实列采纳项为 **P1–P7 共 7 条**；「规模」行的「S×3 / M×4 / L×1」与实表不符——实表为 S = P1/P3/P6（3 条）、M = P2/P4（2 条，P7 标 M–L）、L = P5（1 条）。订正目标为「7 条 + 实表规模」，且不得改动任何采纳项判据与任何不采纳裁决。
9. **R9（用户裁决前置项）** 三项属用户裁决、未定之前不得当作已确定范围：① P5 是否接受「同一 run 共享可写容器」的隔离弱化；② P7 是否允许真 provider 调用（key + 花费）；③ P2/P3 是否存在真实机器判定消费方（无消费方则按能力储备排序）。此外 P4 默认阈值依赖「最长合法静默」实测基准，取不到基准时不得硬编码猜测值。

## 目标与产出（信封：Step 04 写定，已批准后冻结）

### Requirements

R1–R9 与上文「总结的需求」同号同义（不在此重复正文）；本节新增 R10–R12 并给出信封的完整引用面。

- **R1** 需求来源 = 方案文档正文；dsh 附录（已裁定归档）不在范围内。
- **R2** 范围 = P1–P7 共 7 条，「处理」= 落地并有判据，或留下书面取舍与证据；无第三种终态。
- **R3** 判据先于实现：每条先写定可执行判据，并说明判据在「实现未生效」时会红。
- **R4** 判据质量：默认关闭型（P2/P3/P4）必须有「关闭档不变 / 零额外调用」的成对回归判据。
- **R5** 边界：方案的 11 条不采纳不得重启，触碰须先回写并取得用户裁决。
- **R6** 不动执行链与既有口径：不得绕开 `PolicyEngine.evaluate()` → `ToolExecutor` → `SafetyGuard.check()` → handler；改隔离口径须三处文档同批。
- **R7** 取舍留痕：排序与取舍必须有理由与证据路径（R7 的「不预设全做」已由 2026-12-10 用户裁决 `a` 收敛为「7 条全做」）。
- **R8** 计数订正：源文档「八条 / S×3·M×4·L×1」订正为「7 条 / S=3·M=2·M–L=1·L=1」，PRD / brief / 源文档三处一致。
- **R9** 三项用户裁决前置已由 2026-12-10 `你来定` 裁定：P5 不做共享容器、P7 不跑真 provider、P2 消费方 = `ledger` / P3 不接线。
- **R10（新增）** 执行序与构建序：**P1 → P6 → P7 骨架 → P2 → P3 → P4 → P5 取舍**；epic 顺序 E84 → E85 → E86 → E87 依此。
- **R11（新增）** 消费方前置：P6 必须有用户可见面（`heagent runs` / `GET /api/runs/{id}` 读得到 `commits` / `dirty_files`）；P2 的消费方 = `scripts/verify_world.py` 的 `ledger`；P3 不接线，只作能力储备。
- **R12（新增）** P5 取舍形态：**不做** `per_run` 共享容器；产出 = 派生镜像实测记录 + 书面取舍（含再评估条件）+ 反向断言（docker argv 逐字节不变、无新档位参数）。

### Constraints

- **C1** 架构契约绿：`tests/test_architecture_contracts.py`；新增 `agent/output_contract.py` 与 `scripts/verify_world.py` 不需改 `cli/*.py` 白名单，若新增 `cli/*.py` 必须同步白名单。
- **C2** 依赖方向 `pub → config → providers/tools/context → engine → agent → cli/gui/goal`；`engine/store.py` 的新字段不得反向依赖 `agent/`。
- **C3** 跨模块数据用 Pydantic（`pub/types.py`），禁原始 dict；单文件 ≤ 1000 行。
- **C4** `docs/` 内相对链接必须有效（`tests/test_docs_links.py`），`mkdocs build --strict` 须绿。
- **C5** 容器内无 docker CLI ⇒ 真容器判据（P1 只读挂载实测、P5 派生镜像实测、P7 残留判读）只能在宿主跑；容器内绿跑只作快速自检。

### Done when

- **D-1** P1–P4、P6、P7 全部落地且 AC1–AC16 可达；P5 产出取舍文档 + 实测记录 + 反向断言。
- **D-2** 计数口径三处一致为「7 条 / S=3·M=2·M–L=1·L=1」，无「八条」「M×4」残留。
- **D-3** 三个默认关开关（P2/P3/P4）关态行为逐字不变，配置键五处落点齐备（`config/__init__.py`、`catalog/groups.py`、`catalog/guards.py`、`.env.example`、`docs/frame/config.md`）+ `tests/test_config_catalog.py` 字面同步。
- **D-4** `scripts/verify_world.py` 四子命令可用；无 key 场景输出 `UNVERIFIABLE` 且 exit 2。
- **D-5** 宿主侧门禁：`pytest -m "not integration and not benchmark"` / `ruff check src tests scripts` / `mypy src` / `mkdocs build --strict` 全绿，`tickets.py status docs/Goal-6` 无 `problems`。

### Boundaries

- **B1** 不重启 R5 的 11 条与 SG1/SG2 两条减法；要重启写进新 goal。
- **B2** 不加新沙箱后端、不改 `docs/sandbox.md` 的「每条命令都是一台新的一次性容器」口径。
- **B3** 不为 P2 引入 provider `response_format` / 结构化输出参数。
- **B4** 不新增 BMad 配置文件、不产 `epics.md` / `sprint-status.yaml` / 独立 `initiative-<slug>.md`。
- **B5** P1 必须第一、P5 必须最后；不得插入使该顺序失效的新需求。

### Notes

- `Decision: 2026-12-10 用户裁决「a」—— P1–P7 七条全做，不砍项、不并项。`
- `Decision: 2026-12-10 用户裁决「你来定」① P5 不做共享容器，改「派生镜像实测 + 书面取舍」（SG1）。`
- `Decision: 2026-12-10 用户裁决「你来定」② P7 不跑真 provider：骨架 + 无 key 时 UNVERIFIABLE + exit 2（SG2）。`
- `Decision: 2026-12-10 用户裁决「你来定」③ P2 消费方 = scripts/verify_world.py 的 ledger；P3 = 能力储备、不接线（R11 由此固定）。`
- `Decision: 2026-12-10 执行序把 P7 骨架提到 P2 之前 —— P7 的 ledger 是 P2 的唯一消费方，先有可核的 run 事实审计面，P2 的契约校验才有落点；代价只是 P2 收益晚一个 epic。`
- `Decision: 2026-12-10 Epic 编号取 E84–E87（承接 Goal-5 的 E80–E83，跨 goal 共用序列、永不复用）；epic 目录沿用本仓票树脚本 EPIC_RE 要求的 epic-<编号>-<slug> 形态。`

### 延期项（出 goal 三类例外）

> 只有「外部前置 / 待用户裁决 / 真实联调与证据缺口」三类可留在 goal 外；其余发现一律按闭环标准在 story / epic / goal 内解决。
> 每条带日期、类别、来源与判据；仓库的未闭合项索引（`_bmad-output/open-items.md`）同步登记。

- **2026-12-23 · 真实联调与证据缺口 · A93** · 用户决定暂时延期 G6 尚未完成的真实环境验证。来源为 [E88-S13](tickets/epic-88-audit-remediation/tickets/E88-S13-project-cwd-plan.md)（R31）和 E88 三审。环境就绪后，在 Windows CMD / WinJob、真实 Docker 和 Firejail、真实子代理跨项目 Shell 中核对工作目录、Git 提交与读写归属。部署重启后，Android 新会话和含错误历史的旧会话均执行 A → `@B` → 追问 → `@A` → `@默认项目`，逐轮记录执行项目、绑定目录、工具输出和回答依据，保留旧回答并核对更正。证据回填 E88 集成报告后再关闭。A92 继续按原判据延期。
- **2026-12-16 · 真实联调与证据缺口 · A92** · 来源为 E88 三审 R3 第 4、5、7、8 项。当前无 Docker CLI、套接字或真实 Actions 运行。需在干净镜像验证单次及交互入口、重建后读取双卷数据、核对 OCI 版本标签，并在 Actions 验证跨运行下载和超阈值失败，四项齐备后关闭。禁止为验证触发发布。
- **2026-12-10 · 待用户裁决 · A89** · `source_plan` = `tickets/epic-84-container-git-metadata/tickets/E84-S07-rename-immunity-plan.md`
  （`dropped`）+ 同目录 `-review.md` 的 F3 · `summary` = 「按文件 ro 覆盖」只锁「已存在路径的就地写入」，`.git` 目录本身
  可被改名 / 替换后重建 ⇒ 宿主下一次 git 仍可能执行容器写的 hook；实现期已证实**整目录只读**不可行（git 在 `.git/` 根
  创建 `index.lock` / `config.lock` / `HEAD.lock` 再 rename ⇒ 容器内 `git add` / `commit` 必失败；bind mount 没有
  overlay 语义）。`-v` 形态的另外两坑（宿主路径含 `:`、源路径消失时 docker 在宿主建目录）同源 · `evidence` = 台账 A89
  的裁定指针、判据 26e（全量片段口径：容器目标路径恰为 `/workspace/.git` 即红）、`docs/sandbox.md` §3 的六条覆盖面边界
  · `判据` = 用户裁定「引入 overlayfs / FUSE 等可写上层机制」后重切 `E84-S07`（`mv .git .git.bak` 期望 `EBUSY` +
  干净仓库上 `git add` 仍成功双判据）；裁定「维持现形态」则 A89 转退役（`retired`，5 字段齐备）并把边界固定在文档里。
- **2026-12-10 · 真实联调与证据缺口 · A91** · `source_plan` = `tickets/epic-84-container-git-metadata/tickets/E84-S04-docker-integration-plan.md`
  · `summary` = E84 的 `Done when` 第一条要求「宿主跑的 docker 判据显示危险元数据为只读」，本仓所有门禁都在容器沙箱内执行
  （`docker` CLI 与 socket 均不可用）⇒ 只能取到 `1 skipped`，`1 passed` 必须在装了 docker daemon 的宿主取
  · `evidence` = 判据用例 `tests/test_sandbox_docker_integration.py::test_real_git_metadata_mounts_are_read_only` 已就绪；
  判据**逻辑**由离线单测 `tests/test_sandbox_git_metadata_probe.py`（12 例）覆盖，缺的只是「真 daemon 下这条命令串真能跑通」
  · `判据` = 宿主执行 `pytest -m integration tests/test_sandbox_docker_integration.py -q -k git_metadata -rs` 取 `1 passed`
  （E84-S07 交付后为 `2 passed`），并把输出摘要回填 A91 与本文件。
  **2026-12-11（E87 追加，同一根因）**：`docs/sandbox.md` §3.3 的派生镜像三项（`docker build` 时间 / 层数 / 容器冷启动中位）
  同样只能在宿主取数；四条可粘命令已写在 §3.3，取到后回填那张表并顺带闭合本行。P5 的结论（不做 `per_run` 共享容器）
  不依赖这三个数字，它们只用于校准「再评估条件」的三项阈值。
  **2026-12-11 成本半场已取（A91 仍 `active`）**：宿主实测 `heagent-sandbox:3.11-gates` = 728 MB / 19 层 /
  warm 强制重建 3.97 s / 冷启动 ×5 中位 356.6 ms，已回填 `docs/sandbox.md` §3.3 两张表；阈值判定 ①② 未触发
  （③ 仅前半达标）⇒ P5 结论不变。**2026-12-11 两半场均取到 ⇒ 本条闭合（A91 已迁 `retrospective-all-cycles.md` §三「本轮闭合」）**：① 宿主跑
  `pytest -m integration tests/test_sandbox_docker_integration.py -q -k git_metadata -rs -m integration` ⇒
  **`1 passed, 7 deselected in 1.78s`**（E84 半场：三段探针 + 四 key `*_rc=` + 宿主侧三条独立断言，容器内
  `git add` / `git commit` 仍可用）；② `.heagent/tmp/Goal-6/e85-real-container-leak.py` 宿主跑出 `E85-LEAK: PASS`
  （E85 半场：段 0/1/2 `CLEAN` → 真容器 `in_container=yes` 经 workspace 挂载写入 → `ledger` `LEAK(1)` 点名 →
  清痕后 `CLEAN(0)`；`in_container=yes` 双断言防 `DockerRunner` 回退 `PassthroughRunner` 的假绿）。

## 用户补充（User Responses）

<工作流中记录的补充决策或用户回答；裁决原文一并写进 `progress.md` 的决策日志>

2026-12-16 用户追加需求原文 `loop 在goal6中,新开epic, 处理e:\AI\HeAgent\docs\audit-2026-12-16.md`

## 目标与产出（E88 增量，Step 04 已批准）

### Requirements（增量）

- **R13** 同一执行键只有一个持有者。来源为审查报告 P1-01，验收见增量 PRD R13。
- **R14** 一次性任务跨分钟不重复执行。来源为审查报告 P1-02，验收见增量 PRD R14。
- **R15** 容器默认 CLI 能独立启动。来源为审查报告 P1-03，验收见增量 PRD R15。
- **R16** Compose 持久化覆盖双根。来源为审查报告 P1-04，验收见增量 PRD R16。
- **R17** 创建与运行使用一致的 Cron 语法。来源为审查报告 P2-01，验收见增量 PRD R17。
- **R18** 重叠运行时可辨认活动任务与最近结果。来源为审查报告 P2-02，验收见增量 PRD R18。
- **R19** CI 可获取历史性能基线。来源为审查报告 P2-03，验收见增量 PRD R19。
- **R20** 手动测试与发布意图分离。来源为审查报告 P2-04，验收见增量 PRD R20。
- **R21** Cron 空字段符合解析契约。来源为审查报告 P3-01，验收见增量 PRD R21。
- **R22** 镜像版本可追溯。来源为审查报告 P3-02，验收见增量 PRD R22。

### Constraints 与 Boundaries（增量）

保持原交付和审查基线，沿用双根模型与既有测试门禁。禁止实际发布。真实环境证据单列。

### Done when（增量）

[增量 PRD](prd-audit-remediation/prd-audit-remediation.md) 的十项判据逐条提供结果、验证方式及证据。旧 Step 08 结论仅覆盖 E84–E87。

### Notes（增量）

Decision: 2026-12-16 按用户指定在 Goal-6 追加单一 `epic-88-audit-remediation`，不另建 Goal、不按子系统分成多个 Epic。保留原始需求和前四个 Epic 的冻结内容。技术共识交 Step 05，细化交 Step 06。

## Goal-6 增量 E89 · Rules

用户要求在 Goal-6 增加一个 Epic，覆盖此前讨论的常驻规则与按路径加载两期能力。[E89 验收细则](tickets/epic-89-context-rules/epic-89-context-rules.md)沿用已有上下文开关和字节预算。

### Requirements（E89）

- **R23** 发现两个目录的规则。
- **R24** 稳定合并并隔离异常文件。
- **R25** 常驻规则按预算自动刷新。
- **R26** 用 /rules 核对实际状态。
- **R27** 解析 paths 并按文件操作激活。
- **R28** 在同一请求内动态注入。
- **R29** 控制单条规则并解释冲突。
- **R30** 端到端验证与用户文档。

### Done when（E89）

R23–R30 均有通过的回归证据，使用文档与实际命令一致，原 E84–E88 验收记录保留。

## 总结的需求（E89 增量）

用户可以跨项目复用 Markdown 规则，在项目中覆盖同路径规则，并通过 `/rules` 核对模型实际收到哪些规则。第一期 R23–R26 覆盖常驻规则与诊断，第二期 R27–R30 覆盖条件激活、逐条启停及双项目验证。两期各项均为交付必需。

上述范围已记录在 E89。减少重复输入属于假设。未决细节见 [PRD](prd-context-rules/prd-context-rules.md)。

## E89 信封来源

- R23 发现两个目录的规则。来源为 [PRD R23](prd-context-rules/prd-context-rules.md#r23)，对应 E89 R1。
- R24 稳定合并并隔离异常文件。来源为 [PRD R24](prd-context-rules/prd-context-rules.md#r24)，对应 E89 R2。
- R25 常驻规则按预算自动刷新。来源为 [PRD R25](prd-context-rules/prd-context-rules.md#r25)，对应 E89 R3。
- R26 用 /rules 核对实际状态。来源为 [PRD R26](prd-context-rules/prd-context-rules.md#r26)，对应 E89 R4。
- R27 解析 paths 并按文件操作激活。来源为 [PRD R27](prd-context-rules/prd-context-rules.md#r27)，对应 E89 R5。
- R28 在同一请求内动态注入。来源为 [PRD R28](prd-context-rules/prd-context-rules.md#r28)，对应 E89 R6。
- R29 控制单条规则并解释冲突。来源为 [PRD R29](prd-context-rules/prd-context-rules.md#r29)，对应 E89 R7。
- R30 端到端验证与用户文档。来源为 [PRD R30](prd-context-rules/prd-context-rules.md#r30)，对应 E89 R8。

## Constraints

系统规则默认关闭，项目规则随上下文开关生效。按渲染后的 UTF-8 字节分配预算。

## Done when

沿用上文 E89 完成条件，逐项核对 PRD 中的八项可观察结果。

## Boundaries

保留原有分层上下文顺序及预算。规则不授予工具权限，不执行 YAML 标签，不读取根外目标，不改写用户规则，不推断自然语言语义冲突。

## E89 决策记录

- Decision: 2026-12-19 沿用 R23–R30 与两期范围，保留 G6 历史编号与原验收条件。旧调研不作为 E89 专项证据。
- Decision: 2026-12-19 同请求重复命中只注入一次。诊断展示相对路径，默认隐藏正文与用户绝对路径。两项均沿用 E89 既有要求。

### Notes（E89 切分）

Decision: 2026-12-19 保留单一 E89，两期均须交付。按来源拆分会割裂覆盖验证，按阶段或模块拆分会分散同一请求的预算、诊断和状态管理。启停、安全、联调和使用文档随 E89 验收。

## E88 追加修复

- **R31** Shell 相对路径读写跟随当前运行绑定的项目，并发运行互不干扰，目标目录不可用时明确失败。来源为[客户端审计](../audit/audit-2026-12-20-fromclient-heagent-project-cwd.md)，对应 E88 R11、88.13。
- **R32** 客户端能独立识别上游 AI 服务调用失败，且不接收原始异常。对应 E88 R12、88.14。
