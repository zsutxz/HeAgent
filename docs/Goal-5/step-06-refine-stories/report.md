# Step 06 · 故事细化（refine-stories）

- goal：`Goal-5`；epic：`E80`（`docs/Goal-5/tickets/epic-80-crash-auto-resume/`）
- 执行角色：`bmad-agent-po`
- 状态：**已完成，停在 Step 06 规划审批门**（Requirements + 6 条 entry，等用户放行）
- 输入：`brief.md` 信封（R1–R8）、`architecture-crash-auto-resume/`（AD-80-1…7 / INV-1…7）、薄 epic

## Epic 细化

- 回读既有结论（不改）：① epic 已把范围收成「单条默认关闭策略 + 可见性」并逐条排除多进程 claim、工具幂等白名单、会话覆盖修复、编排层统一；② spine 固定 7 条 AD（三信号判定权归 engine / 判定器与扫描器住 agent / 触发点沿用 `run_lifecycle.py:171` 后台投递 / 在途证据默认拒 / 幂等靠既有缓存 / 单执行者只用进程内状态 / 可见性只走 `details` + `metadata` + 一条 WARNING）；③ spine 固定接口形状（`close_stale_runs_once -> list[str]`、`judge_auto_resume`、`AutoResumeScanner.scan_once/submit`、`_schedule_auto_resume`）；④ INV-1…7 已与 AC1–AC12 逐条对应，AC10 / AC11 标注「无法单测」；⑤ Outcome = 默认逐字等同今天 / `report` 看得见清单 / `resume` 续到最近轮边界且三处可对账。
- epic Requirements 写定（`R1…R8` 与信封 1:1 映射，正文见 epic 文件）：R1 默认零变化｜R2 三信号 + 无在途证据才续｜R3 只吃 sweep 产出｜R4 三处可见｜R5 契约零破坏｜R6 不复活 + 失败回落 + 1 次上限｜R7 进程内单执行者｜R8 `report` 零执行 / `off` 不构造 scanner。
- 回读 Outcome / Done when：5 条 Done when 全部能映射到 entry 的 `verify`；唯一要人参与的一条（真机 `report` 留一行 WARNING 且终态仍 FAILED）单独挂成 `hitl=true` 的 E80-S06，不稀释前五条的自动化判据。
- `Decision: 2026-11-29` 取消态旁路标记**只读不写**：判定只认 `RunContext.metadata["cancelled"]` 为真即跳过，缺失/假值视为「判不到、按不可续处理」；本 goal 不实现写入侧，落盘形态进 `open-items.md`。
- `Decision: 2026-11-29` **不拆观测票**：在途证据门命中率实测不立项，只进 `open-items.md`。
- `Decision: 2026-11-29` 两个新配置键**进 config 白名单**（`whitelist()` 计数 56 → 58，判据 `tests/test_config_catalog.py:384` 已实测为 56）；不加「二次确认」键，档位切换凭证就是 `mode` 本身。
- `Decision: 2026-11-29` 契约守卫落**新文件** `tests/test_auto_resume_contract.py`，**不改** `tests/test_architecture_contracts.py`（既有 `FORBIDDEN_RUNTIME_IMPORTS` 已覆盖 `engine → agent`；该文件是并行 lane 的固定互撞点）。
- `Decision: 2026-11-29` 拆 **6** 条：骨架第 5 条再劈成「契约判据 + 旧快照夹具」（E80-S05）与「文档 + 缺口 + 真机承兑」（E80-S06），`write_set` 不重叠故同批 `pr-4`。
- `Decision: 2026-11-29` 编号口径：epic `covers` 与信封都是 `R1–R8`；`brief.md` 前段那份 R1–R9 是 Step 01 的分析编号，entry 只引用信封编号。

## Story 拆分

| id | type | title | covers | after | risk | parallel_group | hitl |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | story | E80-S01 sweep 返回形态改为收尾清单（`list[str]`） | R1, R3 | — | medium | pr-1 | false |
| 2 | story | E80-S02 自动续跑配置面（enabled + mode，默认关） | R1, R8 | — | low | pr-1 | false |
| 3 | story | E80-S03 可续判定器 + 扫描器 + 后台投递接线 | R2, R3, R7, R8 | 1, 2 | high | pr-2 | false |
| 4 | story | E80-S04 重放起点可见性与失败回落 | R4, R6 | 3 | medium | pr-3 | false |
| 5 | story | E80-S05 契约零破坏判据 + 旧快照夹具 | R5 | 4 | low | pr-4 | false |
| 6 | story | E80-S06 文档同步、两条 gap 登记与真机 report 承兑 | R1, R8 | 4 | low | pr-4 | true |

逐条 `verify`（全清单见 `tickets/tickets.toml`）：

- S01 `pytest tests/test_run_store_stale_running.py -q` 全绿（4 处断言改清单形态，用例数不变）。
- S02 `pytest tests/test_config_catalog.py -q` 全绿（`whitelist()` 58、默认 `False` / `"off"`）。
- S03 `pytest tests/test_auto_resume_judge.py tests/test_auto_resume_scan.py -q` 全绿。
- S04 `pytest tests/test_auto_resume_visibility.py -q` 全绿。
- S05 `pytest tests/test_auto_resume_contract.py tests/test_events_jsonl.py tests/network/test_ws_event_contract.py -q` 全绿。
- S06 可观察：真机 `grep -h run_auto_resume logs/*.log` ≥1 行且快照 `status=failed`；同批 `mkdocs build --strict` 0 warning。

## 依赖与并行批

- 第 1 批：`1`、`2`（`pr-1`，可并行）。
- 第 2 批：`3`（`pr-2`）。
- 第 3 批：`4`（`pr-3`）。
- 第 4 批：`5`、`6`（`pr-4`，可并行）。
- 真前置理由：`3 after 1` —— `scan_once(candidate_ids)` 的入参就是 run_id 清单，改名之前返回 `int`，物理上拿不到 id；`3 after 2` —— `effective_mode` 由两键求值，键不存在时无法区分 `off`/`report`/`resume`，`off` 分支无法断言「不构造 scanner」；`4 after 3` —— 三处可见性全落在 `3` 的投递路径与 scanner 内部，且共用 `agent/auto_resume.py` / `agent/run_lifecycle.py`，必须串行；`5 after 4` —— 契约判据断言的是 `4` 定稿的字段名与日志文案；`6 after 4` —— 文档要写最终语义、真机承兑要看 `4` 实装后的日志行。

## 验收核对（宿主实跑）

- `tickets.py --project-root docs/Goal-5/tickets status docs/Goal-5/tickets`：
  - `counts = {total: 6, planned: 6}`
  - `unpinned_after` / `undeclared_after` / `order_conflict` 全空，`problems` 无
  - epic `refined: true`、`next_id: 1`、`status: in-progress`
- 踩坑：entry 表的表名是 `[[entry]]`（不是 `[[ticket]]`）、`after` 取**兄弟整数 id**（不是 `80.1`）；写错时 `status` 读回 0 条且不报错。
- `unknown` 全空：6 条 entry 的待裁决点均已在 spine AD 与本步 `Decision:` 里定死（键名、默认值、判据形态、取消标记键名、夹具形态）。

## 待审批

- 待用户放行：E80 的 Requirements R1–R8 + 6 条 entry（含 1 条 `hitl=true`）。
- 放行后即进 Step 07：按 `pr-1` → `pr-2` → `pr-3` → `pr-4` 批次实现，每 entry 一条 plan、`built` 后逐条收口。

---

## 附：E81 追加细化（2026-11-29）

- goal：`Goal-5`；epic：`E81`（`docs/Goal-5/tickets/epic-81-auto-resume-hardening/`）
- 触发：用户指令「在 goal5 中新开一个 epic，解决 A79 后的 open items」⇒ 需求源是 `_bmad-output/open-items.md` 的**活动台账项**本身，不走新 PRD / new spine（复用 E80 的 spine 与 frame 页）。产物已提交 `eaade6be`。
- 范围判定：纳入 A79 / A80 / A82 / A83 / A84；**排除** A81（`frozen` + 裁定指针「写入侧不做」）与 A55 / A65 / A67（序号在 A79 之前）。

### Epic 细化（E81）

- Requirements `R1–R6`（正文见 epic 文件）：R1 跨进程唯一执行者｜R2 workspace 互斥｜R3 续跑会话落盘语义｜R4 取消与退出面｜R5 可见性与可重算清单｜R6 sweep/prune 顺序。A79 拆上下两半（R1/R2），A82 与 A83 各含两半但共一条 R（其两半在 entry 层拆开）。
- Outcome / Done when 回读：5 条 Done when 分别映射到 81.1（顺序）、81.2（汇总行）、81.3（取消）、81.4（重算）、81.5（drain）、81.6（跨进程）、81.7（workspace）的 `verify`；真机面单独挂 `hitl=true` 的 81.10。
- `Decision: 2026-11-29` 不新写 PRD / architecture：E81 的需求与判据直接由台账 A 项的「闭合动作 + 判据」转写，`sources:` 指 open-items + E80 三审报告 + `docs/frame/{agent,engine}.md`。
- `Decision: 2026-11-29` A80 先复核再择形态（实测：`resume()` 不传 `session_id` ⇒ 默认路径不写会话，台账原「整份覆盖」描述不可复现）⇒ 81.8 的 `verify` 写成二形态择一，A80 台账口径改写归 81.9。
- `Decision: 2026-11-29` 跨进程互斥只复用 `heagent.pub.persist.file_lock`（`goal/mutex.py` 为范式），不引入新依赖；取消清理必须 `asyncio.shield`。

### Story 拆分（E81）

| id | type | title | covers | after | risk | parallel_group | hitl |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | story | E81-S01 陈旧收尾提前到 run prune 之前（A84） | R6 | — | medium | pr-1 | false |
| 2 | story | E81-S02 resume 档被拒候选补一条汇总 WARNING（A83①） | R5 | — | low | pr-2 | false |
| 3 | story | E81-S03 取消路径 shield 摘标记（A82①） | R4 | 2 | high | pr-3 | false |
| 4 | story | E81-S04 可续清单只读重算入口（A83②） | R5 | 2 | medium | pr-4 | false |
| 5 | story | E81-S05 退出前有界 drain 后台续跑任务（A82②） | R4 | 3 | high | pr-5 | false |
| 6 | story | E81-S06 跨进程续跑唯一执行者（A79 上半） | R1 | 3 | high | pr-6 | false |
| 7 | story | E81-S07 续跑与前台 run 的 workspace 互斥（A79 下半） | R2 | 6 | high | pr-7 | false |
| 8 | story | E81-S08 续跑会话落盘语义复核与实施（A80） | R3 | 5 | high | pr-8 | false |
| 9 | story | E81-S09 文档同步与五条台账闭合 | R1–R6 | 4, 6, 7, 8 | low | pr-9 | false |
| 10 | story | E81-S10 真机双进程承兑 | R1, R2 | 9 | low | pr-10 | **true** |

- 树检查（`tickets.py status docs/Goal-5/tickets`）：E81 `counts {total: 10, planned: 10}`、容器 `in-progress` / `refined: true`；`problems` 无；`unpinned_after` / `undeclared_after` / `order_conflict` 全空；`next` 的 `ready_to_start = ['81.1', '81.2']`。
- 并行声明：每条 entry 都带 `parallel_group` 与 `write_set`；首批 81.1（`run_lifecycle.py` + `test_run_store_stale_running.py`）与 81.2（`auto_resume.py` + `test_auto_resume_visibility.py`）写集不相交 ⇒ 成批并行；其余按表序串行（同文件 `auto_resume.py` 被 81.2/81.3/81.6/81.7 依次改）。
- `unknown` 全空。

## 附：E81-S10 二次重切（2026-11-29，用户裁决「2」）

**触发**：`/loop next` 与 `/loop auto` 连续两轮起手取证都停在 81.10 的真机 `hitl` 门上（`.env` 有效键 0 条、
`mode=resume` 公告 0 行 ⇒ 人工半场从未执行）。用户裁决「重切为机器可承兑形态」。

**改动**（只动 81.10 一条，表序与 `after=[9]` 不变）：

| 字段 | 原 | 新 |
| --- | --- | --- |
| `title` | `E81-S10 · 真机双进程承兑（hitl）` | `E81-S10 · 端到端承兑（单进程真链路 + 双真进程唯一性）` |
| `hitl` | `true` | `false` |
| `verify` | 真机 `grep` 公告唯一 + 争用行 | `pytest tests/test_auto_resume_end_to_end.py -q` 4 例 + 三条注入反证 |
| `write_set` | `[".env"]` | `["tests/test_auto_resume_end_to_end.py"]` |
| `risk` / `covers` / `parallel_group` / `after` | — | 不变（`low` / `R1`·`R2` / `pr-10` / `[9]`） |

**判据面划分**（避免与既有票重复、也避免 flaky）：

- 本票：真配置 → 真 `AgentLoop.run()` 全链路（公告 / 汇总行 / 终态 / 标记摘除 / 不为续跑另开 run）+
  两个真子进程「后起零续跑、全局恰一条公告」+ `report`·`off` 两档零执行。
- 仍在既有票：`cross_process_claimed`（`test_auto_resume_claim.py`，含真两进程 + 文件锁）与
  `workspace_busy`（`test_auto_resume_workspace.py`，含时序断言）。
- 出 goal：真机双入口承兑（`.env` + daemon 重启 + 双入口人工时序）→ `brief.md`「延期项」，类别 = 外部前置。

**决策记录**：epic Notes 已追加 `Decision: 2026-11-29`（含降级理由与判据面划分）；`tickets.py status docs/Goal-5`
实测 `counts {total: 21, done: 10, review: 10, planned: 1}` 不变（81.10 仍 `planned`），`problems` 空、
三项依赖检查全空。

---

## 附：E82–E83 追加细化（2026-12-01）

- goal：`Goal-5`；epic：`E82`（`tickets/epic-82-run-detail-recovery/`）、`E83`（`tickets/epic-83-resume-teardown-closeout/`）
- 触发：用户 2026-12-01 两处裁决 ——「并入goal5」（工作树里未提交的只读详情端点 + run id 空间统一 ⇒ E82）、
  「新开」（四个已提交但 goal 侧零记账的 `fix(e81)` 提交 ⇒ E83）。信封已同批重切出 `R15–R22`（`Decision: 2026-12-01` 两条）。
- 编号：epic = `E82` / `E83`（全仓最大 `E81` + 1 / +2）；entry 每个 epic 内从 `S01` 起两位补零，`ref` = `82.1` / `83.1`…；
  `tickets.toml` 表名 `[[entry]]`，`after` 取兄弟整数 id。

### Epic 细化（E82 / E83）

- **E82 Requirements `R1–R4`**（= 信封 `R15–R18`）：R1 只读详情端点与纯读投影｜R2 盘上回填两级读侧、不猜、404 而非 500｜
  R3 run id 空间统一｜R4 契约基线与文档 / 前端同批。
- **E82 Outcome / Done when 回读**：`Outcome`（一次 GET 判「还要不要等 + 答案是什么」、`live=false` 明示回填、两 id 空间合并）
  与 `Boundaries` 无需改；「已知的 Done when」5 条全部映射到 entry —— 三态可判 ⇒ 82.1 + 82.2；穿越 / 非法 id 各一例 ⇒ 82.2；
  ack 的 id 可读 `.heagent/runs/<ack_id>.json` ⇒ 82.3；GET 不占名额 ⇒ 82.1；三文件全绿 + 三份基线 `--check` OK ⇒ 82.4。
  无 `hitl` 面。Outcome 里「省掉建连→收终态→关连这一圈」属客户端行为，不单独立判据、不另立 entry。
- **E83 Requirements `R1–R4`**（= 信封 `R19–R22`）：R1 收尾序唯一真源 `settle_after_close`｜R2 四条失败路径显性化｜
  R3 settle 追新批次 + close 早退按旗标补收｜R4 Goal-5 侧记账补齐。
- **E83 Outcome / Done when 回读**：`Outcome`（记账面与代码同形）与 `Boundaries`（生产代码零改动、不重开 E81）无需改；
  5 条 Done when 映射为 —— `progress.md` 三件齐备 ⇒ 83.1；四份产物各补指针 ⇒ 83.2；三文件 50 passed / 14 例 ⇒ 83.1 入账；
  两条 `grep` 可对账「现行 vs 历史」⇒ 83.1；`mkdocs --strict` 0 warning ⇒ 83.1 + 83.2。R2 / R3 在本 epic 的语义 =
  记账成文 + 既有判据（生产代码零改动），不另立 entry。
- **Decisions（已写进两个 epic 的 `## Notes`）**：E82 四条串行、不设 `parallel_group`（共享
  `tests/network/test_run_detail_endpoint.py`）/ E82 代码已在工作树未提交 ⇒ 交付 = 按 `write_set` 分四次提交 + 判据实跑 /
  boundary 探针必须换未注册方法（实装取 `PUT`）/ `RunDetailSource` 与 `RunHistorySource` 同形态且只在无进程内记录时
  `asyncio.to_thread`；E83 两条并行（`pr-e83`、写集不相交）/ 四份既有产物只加指针不改结论 / `progress.md` 决策日志只增不改 /
  不追加判据用例。

### Story 拆分（E82 / E83）

| epic | id | title | covers | after | risk | parallel_group | hitl |
| --- | --- | --- | --- | --- | --- | --- | --- |
| E82 | 1 | E82-S01 GET /api/runs/{run_id} 端点与纯读投影 | R1 | — | medium | （无，串行） | false |
| E82 | 2 | E82-S02 盘上回填两级读侧（live=false，不猜） | R2 | 1 | medium | （无，串行） | false |
| E82 | 3 | E82-S03 run id 空间统一（ack 的 id 即盘上文件名） | R3 | 2 | high | （无，串行） | false |
| E82 | 4 | E82-S04 契约基线与文档 / 前端同批同步 | R4 | 1, 2, 3 | low | （无，串行） | false |
| E83 | 1 | E83-S01 progress.md 记账补齐（四提交 + 现行收尾序） | R1–R4 | — | low | pr-e83 | false |
| E83 | 2 | E83-S02 四份规划产物的指针（只加指针、不改结论） | R4 | — | low | pr-e83 | false |

逐条 `verify`（全文在各自 `tickets/tickets.toml`）：

- 82.1 `pytest tests/network/test_run_detail_endpoint.py -q`（18 例）中端点 / 投影面 7 例（running / completed / cancelled /
  无源 404 / 盘上源不被活记录调用 / 不建订阅）；注入反证：`run_detail` 建订阅或回写 `record.status` ⇒ 红。
- 82.2 同文件盘上读侧面 6 例（快照完整 / 失败带 error / running 不被美化 / rollout 回退 / 穿越 id / 双无 ⇒ unknown）；
  注入反证：删 `is_relative_to` ⇒ 穿越例红；`None` 分支改模糊匹配 ⇒ 「双无 ⇒ unknown」红。
- 82.3 同文件 id 空间面 5 例（引擎采用钉住 id / 不传仍生成 uuid4 / `new_loop` 传预置上下文 / `_build_loop` 透传 /
  HTTP handler 用记录 id）+ `tests/test_agent_loop.py` 不回归；注入反证：`__call__` 改回无参 `new_loop()` ⇒ 红。
- 82.4 `pytest tests/network/test_endpoint_security.py tests/test_web_api_console.py tests/network/test_run_detail_endpoint.py -q`
  （实测 **158 passed / 5 skipped**）+ `scripts/contract_snapshot.py --check`（五份 `[OK]`，`route_count` = 29）；
  注入反证：删 `_HTTP_CASES` 的 GET 条目 / boundary 换回 `GET` / PRESETS 加条不改计数 ⇒ 各自红。
- 83.1 `grep -n '2026-12-01' docs/Goal-5/progress.md` 的记录含四短 sha + `settle_after_close` + `历史留痕`；
  `grep -n 'try/finally' docs/Goal-5/progress.md` 命中全落在旧条内；`pytest tests/test_auto_resume_single_entry.py
  tests/test_cli_http_lifecycle.py tests/test_auto_resume_drain.py -q` = **50 passed**；`mkdocs --strict` 0 warning。
- 83.2 四个路径 `grep -rn '2026-12-01'` 各命中 ≥1；`pytest tests/test_docs_links.py -q` 全绿；`mkdocs --strict` 0 warning；
  `git diff --stat` 只增行。
- 并行声明：E82 四条**全部串行**（`tests/network/test_run_detail_endpoint.py` 是 82.1 / 82.2 / 82.3 的共享写集，且三条判据
  都跑整份文件）⇒ 表里 `parallel_group` 一律省略，`after` 链 1 → 2 → 3 → 4；E83 两条同属 `pr-e83`、写集不相交 ⇒ 同时 ready。

### 验收核对（宿主实跑）

- `tickets.py status docs/Goal-5` ⇒ `counts {total: 27, done: 21, planned: 6}`；4 个 epic（E82 / E83 `in-progress` +
  `refined: true`）；`unpinned_after` / `undeclared_after` / `order_conflict` 全空、`problems` 无。
- `tickets.py next docs/Goal-5` ⇒ `ready_to_start = [82.1, 83.1, 83.2]`，`blocked` = 82.2 / 82.3 / 82.4（`waiting_on` 依次
  1 / 2 / 1,2,3），`in_progress` 空。
- `pytest tests/network/test_run_detail_endpoint.py tests/network/test_endpoint_security.py tests/test_web_api_console.py -q`
  ⇒ **158 passed / 5 skipped**；`pytest tests/test_auto_resume_single_entry.py tests/test_cli_http_lifecycle.py
  tests/test_auto_resume_drain.py -q` ⇒ **50 passed**。
- `scripts/contract_snapshot.py --check` ⇒ 五份 `[OK]`（`route_count` = 29）。
- `pytest tests/test_deferred_id_registry.py tests/test_deferred_ledger.py tests/test_docs_links.py
  tests/test_frame_index_contract.py tests/test_release_workflow_contract.py -q` ⇒ **33 passed / 1 skipped**；
  `mkdocs build --strict` ⇒ rc=0 / 0 WARNING。
- 落盘踩坑（沿用 E80 / E81 两轮实测）：entry 表名是 `[[entry]]`（写 `[[ticket]]` 读回 0 条且不报错）、`after` 取兄弟整数 id、
  epic frontmatter 的 `status` 只能取 `in-progress` / `done` / `dropped`（写 `planned` 会让整棵树加载失败）。

### 待审批

- 待用户放行：E82 的 `R1–R4` + 4 条串行 entry；E83 的 `R1–R4` + 2 条并行 entry；两个 epic 的 `refined: false → true`；
  信封 `R15–R22` 与新增两条 Boundary。
- 放行后进 Step 07：E82 按 `82.1 → 82.2 → 82.3 → 82.4` 串行（代码已在工作树，交付 = 按 `write_set` 分次提交 + 判据收口）；
  E83 两条同批（`83.1` + `83.2`）。
- 未纳入本轮（待裁决）：是否给 `_bmad-output/epic-overview.md` 补 E82 / E83 两行登记。
