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
