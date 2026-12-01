# Step 04 · 产品范围定义（define-product-scope）

- goal：`Goal-5`
- 执行角色：`bmad-agent-pm`（PRD）→ `bmad-agent-po`（epic 切片）
- 状态：**已完成，停在 Step 04 审批门**（等用户放行；放行后再提交票树）
- 输入：`brief.md`（原始需求 + 总结的需求）、`step-03-analyze-requirements/report.md`（AC1–AC12 / S1–S6 / O1–O5）

## 产物

- PRD：`docs/Goal-5/prd-crash-auto-resume/prd-crash-auto-resume.md`（7 节：背景 / 假设 / 优先级 P0–P2 / 非目标 / Requirements P-R1–P-R8 / 未决产品决策 / 验收基线）
- 信封段：`docs/Goal-5/brief.md` 的 `## 目标与产出`（Requirements R1–R8 / Constraints 5 条 / Done when 5 条 / Boundaries 4 条 / Notes 6 条 `Decision:`）
- 票树：`docs/Goal-5/tickets/tickets.toml` 的 `[[epic]]`（1 条）+ 薄 epic `tickets/epic-80-crash-auto-resume/epic-80-crash-auto-resume.md`（`refined: false`、无 Requirements）

## 票树实测（`tickets.py --project-root docs/Goal-5/tickets status docs/Goal-5/tickets`）

- `epics` = 1 条：`epic-80-crash-auto-resume`（`id: 80`、`status: in-progress`、`refined: false`、`next_id: 1`）
- `counts.total = 0`（Step 06 才建 entry）；`unpinned_after` / `undeclared_after` / `order_conflict` 全空；无 `problems`
- 坑：epic frontmatter 的 `status` 只接受 `in-progress | done | dropped`（写 `planned` 会被脚本直接拒），本步已改 `in-progress`。

## epic 切片

- `id = 80`、`code = "E80"`、`slug = "epic-80-crash-auto-resume"`、`title = "E80 · 主循环崩溃后自动续跑（默认关 / 首期 report）"`、`covers = R1–R8` 全量、`after = []`。
- 只切 1 个 epic 的理由：8 条 Requirement 共用同一触发点（`src/heagent/agent/run_lifecycle.py:171`）与同一份扫描器，切开只造出「判定器 / 执行器」互相等待的边；范围外三块（多进程 claim、工具级幂等白名单、resume 会话覆盖根治）已被 `brief.md` 非目标与 Step 03 的 O3/O5 逐条排除，没有可独立成 epic 的剩余面。

## Step 04 切片决定（`Decision:` 已写进 `brief.md` Notes）

- `Decision: 2026-11-29` 不切第二个 epic：8 条 Requirement 同源同触发点，切开只增等待边。
- `Decision: 2026-11-29` 首期只做 `report` 档：默认关 + 只报不跑是唯一零副作用形态，`resume` 由用户二次显式切换。
- `Decision: 2026-11-29` 两条 gap（多进程双跑、resume 会话整份覆盖）不立项：前者靠既有文件锁 + 心跳，后者触碰 `context/session.py` 的 `base is None` 语义与工具事务截断不变量，均超 1–2 人日预算。
- `Decision: 2026-11-29` 拒 `/api/runs` 增可续字段：会动 HTTP/WS 契约快照，超「三处改动」预算，记「后续增强」。
- `Decision: 2026-11-29` 返回值拓宽为 `list[str]`（O1-A），否掉「注入回调」。
- `Decision: 2026-11-29` epic 内 story 顺序：S2（返回形态，判据面最硬）与 S1（配置面）并行首批，S3 → S4 → S5 后置，S6 串行收口。

## 待审批

- 待用户放行：PRD + 信封 R1–R8 + 单个 epic（E80）。
- 放行后由宿主先呈报提交信息与文件清单，再提交票树（`docs/Goal-5/` 全量 + `docs/current`）。

## 附：E82–E83 追加切片（2026-12-01）

只读 `/loop review` 发现两批改动未进票树，用户裁决后按 Step 04 重切：**裁决「并入goal5」⇒ 追加 E82**、
**裁决「新开」⇒ 追加 E83**。本轮只做切片，不动既有 E80 / E81 的任何字段与 entry 状态。

### epic 切片

- **E82**（`id = 82`、`code = "E82"`、`slug = epic-82-run-detail-recovery`、`covers = R1–R4`、`after = []`、
  `risk = medium`）：单 run 只读详情端点 `GET /api/runs/{run_id}` + 盘上回填 + run id 空间统一 + 同批契约/文档同步。
- **E83**（`id = 83`、`code = "E83"`、`slug = epic-83-resume-teardown-closeout`、`covers = R1–R4`、`after = []`、
  `risk = low`）：四个 `fix(e81)` 提交（`b5f0066a` / `b214d2ab` / `fc6ac862` / `0b084d63`）的 goal 侧补记与判据重整，
  生产代码零改动。
- 信封增量：`Requirements · E82–E83 增量（R15–R22）`（8 条，首行写编号映射 `R15–R18 ≡ E82 R1–R4`、
  `R19–R22 ≡ E83 R1–R4`）+ `Done when · E82–E83 增量`（5 条）+ `Boundaries` 两条 + `Notes` 两条 `Decision: 2026-12-01`。
- 两 epic 的 `refined: false`、epic 文件**不写 Requirements**（留 Step 06 写）；entry 编号留到 Step 06（`S01` 起）。
- 编排实测：`tickets.py status docs/Goal-5` 读出 4 个 epic（E80 / E81 `done`，E82 / E83 `in-progress` / `refined: false`），
  `counts {total: 21, done: 21}` 不变、`unpinned_after` / `undeclared_after` / `order_conflict` 全空、`problems` 无。

### 切片决定

- `Decision: 2026-12-01` 不把未提交改动塞进 E81：E81 是 `done` 容器，追加 entry 会让「已闭合」与「可改」同时成立，
  且 E81 的 `covers` 已锁定 R9–R14（信封编号）⇒ 新需求面单开 epic 才能给出独立验收基线。
- `Decision: 2026-12-01` E82 与 E83 **互不依赖**（`after = []` 双向空）：E82 动传输层 / 入口层，E83 只动
  `docs/Goal-5/` 规划产物，`write_set` 不相交，可并行推进。
- `Decision: 2026-12-01` E83 判 `risk: low`：生产代码已合入主线，本 epic 的交付是记账 + 判据复核，
  没有新行为面；失败模式只是「文档仍与代码不同形」，不影响运行。
- `Decision: 2026-12-01` E82 判 `risk: medium`：新增一条对外的 HTTP 路由 ⇒ 牵动契约基线三份、端点安全覆盖表、
  前端预置与五处文档；路由集合守卫与「双向严格相等」的覆盖表是硬失败面。
- `Decision: 2026-12-01` 两 epic 的 `covers` 都写 **epic 本地 R 编号**（R1–R4），与 E81 的先例一致；
  与信封 `R15–R22` 是两套编号空间，映射只写在信封那一段的首行。
- `Decision: 2026-12-01` epic frontmatter 的 `status` 写 `in-progress` 而非 `planned`：脚本的
  `CONTAINER_STATUSES = ("in-progress", "done", "dropped")`（`tickets.py:58`、`:263`）不含 `planned`，
  写 `planned` 会让整棵票树 `load_container` 失败（不是单条报错）⇒ 沿用本 goal Step 04 的既有先例。

### 待审批

- 待用户放行：E82 / E83 两个 epic 切片与其 epic 文件（Step 06 细化在放行后落盘）。
- 待用户裁决一项：E82 的代码改动仍在工作树**未提交** ⇒ 放行顺序建议「先放行切片并提交票树，再由宿主呈报 E82
  代码提交」，或「代码与票树同批提交」，需明确。
- 放行后由宿主先呈报提交信息与文件清单，再提交（`docs/Goal-5/` 票树与信封）。
