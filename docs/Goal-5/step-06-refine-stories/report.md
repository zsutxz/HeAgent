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
