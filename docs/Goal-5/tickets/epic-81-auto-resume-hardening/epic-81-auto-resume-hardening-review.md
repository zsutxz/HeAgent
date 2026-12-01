---
type: review
code: E81
epic: epic-81-auto-resume-hardening
review_loop_iteration: 1
reviewed_snapshot: 5ef4b292
date: 2026-11-29
---

# E81 收口三审（单文档三镜头）

## 范围

- **评审对象**：E81 全部 11 条 entry 的交付面 —— `git diff b852adda..5ef4b292`（47 文件 / +6330 −93；其中
  `src/` 9 个文件、`tests/` 13 个、`docs/frame/` 4 个、票树与 plan 21 个）。
- **快照**：`5ef4b292`（三镜头在同一份已提交快照上审读；工作树 clean）。
- **判据来源**：epic 文件 `epic-81-auto-resume-hardening.md` 的 Requirements R1–R6 / Outcome / 已知的 Done when /
  Notes 的 17 条 `Decision:`；11 份 plan 的 `<frozen-after-approval>` 与 `## Verification`；
  `tickets/tickets.toml` 的 `verify` / `write_set`；`docs/frame/{agent,engine,cli,layout}.md`。
- **本轮技能名**：`bmad-code-review`（镜头一）、宿主直审（镜头二）、`code_review`（镜头三）。
  镜头一首次派单因通读 11 份 plan 超 60 次迭代未回报 ⇒ 收紧到「只读 epic + 票面 verify + 2 份 plan」重跑通过。
- **并行形态**：三镜头 `task_parallel` 同时只读审读 → 宿主合并去重 → 串行跑待核验命令与注入反证 → 统一落改。

### 实跑命令表（宿主串行核验）

| 命令 | 结果 |
|------|------|
| `git status --porcelain` / `git log --oneline -1` | clean / `5ef4b292` |
| `tickets.py status docs/Goal-5` / `next docs/Goal-5` | `counts {total: 21, done: 10, review: 11}` / `ready_to_start` 空 |
| `pytest tests/test_auto_resume_{claim,scan,visibility,cancel,drain,end_to_end,workspace,contract}.py tests/test_agent_loop.py tests/test_run_store_stale_running.py tests/test_gui_auto_resume_drain.py tests/test_cli_http_lifecycle.py tests/cli/test_runs_cmd.py tests/test_config_catalog.py tests/test_architecture_contracts.py -q` | **299 passed** |
| 逐判据复跑（落改后） | **196 passed**（13 文件） |
| `pytest tests/test_deferred_id_registry.py tests/test_deferred_ledger.py -q` | **16 passed** |
| `pytest tests/test_docs_links.py tests/test_frame_index_contract.py tests/test_ci_gate_parity.py tests/test_quality_gate.py tests/test_release_workflow_contract.py -q` | **31 passed / 1 skipped** |
| `ruff check src tests scripts` / `ruff format --check src tests scripts` | `All checks passed!` / `559 files already formatted` |
| `mypy src/heagent/agent/auto_resume.py src/heagent/agent/run_lifecycle.py src/heagent/gui/app.py src/heagent/cli/http.py src/heagent/cli/runs_cmd.py` | `Success: no issues found in 5 source files` |
| `scripts/contract_snapshot.py --check` | 五份 `[OK]` |
| `mkdocs build --strict` | exit 0 / 0 WARNING |

注：`ruff check .` 会把 `.heagent/tmp/py311-venv-linux` 一起扫进来（2490 条噪声）⇒ 门禁口径是
`src tests scripts` 三段。

---

## 镜头一 · 规格对账

### 逐 R 结论

| R | 结论 | 证据 |
|---|------|------|
| R1 任意进程最多一个执行者 | **真交付** | claim 锁包住「二次判定 → 标记 → `resume()`」整段（`auto_resume.py` 的 `_resume_candidates`）；被挡方落 `cross_process_claimed` 并进收尾汇总行；判据 `tests/test_auto_resume_claim.py` 真两进程例 |
| R2 workspace 不并发 | **真交付** | 形态 B：`init_new_run` 只挂起、`execute_run` / `stream_run` 的 `finally` 里「落盘 → 释放锁 → 投递」；闸门 `workspace_busy` + `requeue` 回灌；前台非阻塞 |
| R3 续跑不整份覆盖会话 | **真交付** | `mask_session_id_on_resume` 双入口接线 + 克隆 `session=None`；判据 `tests/test_agent_loop.py::TestResumeOwnsNoSessionFile` |
| R4 取消与退出面 | **部分交付 → 已订正** | 执行面齐（shield 摘标记 + 三入口 drain）；epic 字面「退出中途不留 RUNNING」与 drain-only 形态矛盾（见 L1，已按 Notes 的 S11 Decision 订正） |
| R5 可见性 + 只读重算 | **真交付** | `resume` 档收尾汇总行 + `heagent runs auto-resume`（零写盘零执行）；判据 `test_auto_resume_visibility.py` / `tests/cli/test_runs_cmd.py` |
| R6 sweep 先于 prune | **真交付** | `close_stale_runs_once()` 提前；判据 `test_run_store_stale_running.py::test_sweep_before_prune_keeps_the_snapshot_alive`（走真 `AgentLoop.run()`） |

### Done when 五条对照

| # | Done when | 判定 |
|---|-----------|------|
| 1 | 两进程只续一次 / 另一留 `reason`；`off` 档逐字一致 | 主句有判据（真两进程）；`off` 半句由 `off` 早退 + `test_auto_resume_scan.py` 间接守，无独立例（Low，已在本轮新增「额度不白烧」例时顺带覆盖相邻面） |
| 2 | 取消后无标记无前缀；drain 无 pending | 有判据（cancel 4 例 / drain / GUI drain 4 例）；「退出不留 RUNNING」按 L1 订正为「不留 pending + 不二次执行」 |
| 3 | `resume` 档恰一条汇总行；只读重算同清单 | 有判据（visibility / runs_cmd）；**但只读自证的指纹恒真**（M2，已落改） |
| 4 | 陈旧 + 超保留期 running 进清单、下次 prune 回收 | 有判据（真启动路径 + prune 次数断言） |
| 5 | `pytest tests/test_auto_resume_*.py … -q` 全绿 | 本轮实测 196 passed（13 文件） |

### 镜头一发现

- **L1（Low，已落改）** epic Outcome / R4 写「退出中途不留 RUNNING」，与 Notes 的 S11 收口 Decision 自相矛盾 ⇒
  统一为「不留 pending 续跑任务 + 不产生第二次执行」。
- **L2（Low，已落改）** 「取消过的 run 此后不再自动续」（摘标记但保留 `resumed_from_iteration` ⇒ 盘面判
  `already_resumed`）未见成文 ⇒ 补进 `docs/frame/agent.md` 已知缺口段。
- **L3（Low，已落改）** `_deliver_pending_auto_resume` 的「档位在投递那一刻现求」未写明（切到 `off`/`report`
  会让整批候选静默丢弃）⇒ 补进 docstring。
- **L4（Low，已判定非缺陷）** 三处汇总行格式串各一份：三行的字段集**确实不同**（`resumable=` / `executed=` /
  `executed=[]`+闸门 / `cancelled=true`），抽一个带 4 个开关的 helper 会把三档语义折成一个万能分支；口径真源由
  `_executed_entries` 与两处 docstring 承担。

---

## 镜头二 · 不变量与守卫反脆弱

### 安全与不变量发现表

| ID | 严重度 | 位置 | 发现 |
|----|--------|------|------|
| M4（A-1） | Medium | `src/heagent/cli/http.py` 的 `EmbeddedHttpService.close()` / `_serve_web` | drain 排在关停链末尾、`_closed` 已先置真 ⇒ 前置任一步抛错既跳过 drain、二次 close 又早退 ⇒ 半截续跑被硬杀 |
| M5（A-2） | Medium | `src/heagent/agent/auto_resume.py` `except OSError` 的 `if held:` 分支 | 「锁已拿到」那条善后（摘标记 + 加前缀）零判据；把分流写死成全落 `cross_process_claimed` 仍全绿 ⇒ 盘上留带标记坏档 |
| M6（A-3） | Medium | `src/heagent/cli/runs_cmd.py` `_snapshot_paths` | 排序键 `p.stat()` 未保护：prune 在 glob 与排序之间删档 ⇒ traceback + 退出码 1，破坏「只有 0/2」契约 |
| M9（A-10） | Medium | `docs/Goal-5/progress.md` / `_bmad-output/epic-overview.md` | 仍写「81.10 `planned`，hitl」而票树实测 11/11 `built` ⇒ 下一轮 `status` 会误判停在真门 |
| M2（#11） | **High** | `tests/cli/test_runs_cmd.py::_fingerprint` | `glob("*")` + `is_file()` 对 `tmp_path/runs/*.json` 恒返回 `{}` ⇒ 「只读不写盘」自证**恒真**，A83 的闭合证据链因此断过 |
| L5（A-4） | Low | `auto_resume.py::_claim_lock_path` docstring | 称「由 `RunStore` 校验为单段标识」为假（`RunContext.run_id` 无 `pattern`、`store` 不校验）⇒ 真实保证只来自 `list_runs()` 取文件名 stem |
| L6（A-5） | Low | `run_lifecycle.py` 任务级两行 | `auto-resume task failed` / `auto-resume scheduling failed` 直落异常原文，未过 `_exc_brief` |
| L7（A-6） | Low | 三个 drain 调用点 | 返回的未完成数无人消费（只有 WARNING） |
| L8（A-7） | Low | `auto_resume.py` 取 workspace 锁处 | 取消落在取锁 await 上时整批零日志（作者已在 docstring 写明覆盖面） |
| L9（A-8） | Low | `run_lifecycle._hold_workspace_lock` | 自动续跑自身的 run 会撞父批次持有的同一把锁 ⇒ 每次一条 `debug`「lock busy」噪声（fail-open 语义正确） |
| L10（A-9） | Low | `run_lifecycle._deliver_pending_auto_resume` | 「先 clear 后投递」：投递期异常（`_build_scanner` 抛错）会让候选从唯一副本里消失 |
| L19（B#5） | Low | `tests/test_auto_resume_claim.py` 两进程例 | 依赖 1.0s 超时 vs 2.0s 持锁的时序窗口（2 倍余量）⇒ 重负载下是 flake 面 |

**已核清白（要点）**：新增日志行只含 `run_id` / 计数 / `reason`，`file_lock` 的 `OSError` 文案不含路径 ⇒ 不泄
提示词与 token；`CancelledError`（BaseException）排在 `except Exception` 之前，shield 用法正确；`REASON_*` 14 个常量
↔ `docs/frame/agent.md` 枚举**双向相等**；`AUTO_RESUME_MODES` ↔ `Settings` 的 `Literal` 同域；常数表与代码值
（锁根 `.heagent`、超时 5.0）逐字一致；文档四句口径（`not_closed` / 单向互斥 / cwd 锚定 / `report` 档一行）逐条为真。

### 注入反证表（宿主逐条实跑）

| # | 守卫 | 注入 | 结果 | 复原 |
|---|------|------|------|------|
| 1 | 额度只按「真开跑」计数 | `_claim` 的 `len(_RESUMED_RUN_IDS)` → `len(_ATTEMPTED_RUN_IDS)` | `test_a_claimed_run_does_not_burn_the_process_budget` **1 failed**（`skipped` 变 `[cross_process_claimed, max_per_process]`） | 复原后 6 passed |
| 2 | 盘面过滤（两档同源） | `_judge_into` 删 `_downgrade_when_trace_present` 调用 | `test_report_and_resume_modes_agree_on_a_traced_run` **1 failed**（`report` 报 `resumable=[…@2]`） | 复原后 20 passed |
| 3 | drain 在 `finally` 里 | `close()` 的 `finally` 改 `pass`、drain 提到 `try/finally` 之后 | `test_drain_runs_even_when_a_listener_close_raises` **1 failed**（任务未 cancelled） | 复原后 4 passed |
| 4 | 每份快照只 `stat` 一次 | 排序键改回 `entry[2].stat().st_mtime` | `test_each_snapshot_is_stated_exactly_once` **1 failed**（`counts == 2`） | 复原后 12 passed |
| 5 | 只读自证有牙（双跑对照） | `_snapshot_paths` 里对每份快照 `touch()`（改 mtime） | 新 `rglob` 指纹 ⇒ `test_second_run_is_byte_identical_and_writes_nothing` **1 failed**；旧 `glob` 指纹 ⇒ **1 passed**（证明旧守卫恒真） | 复原后 12 passed |
| 6 | 生产 `requeue` 闭包（81.7 既有） | 见 `E81-S10-plan.md` 的注入表（本轮未重跑，报告里已记）| — | — |

---

## 镜头三 · 三镜头对抗

| ID | 级别 | 位置 | 发现 |
|----|------|------|------|
| M1（F1） | **high** | `auto_resume.py` `_claim` / `_resume_candidates` | `_claim` 在抢锁**之前**把 run 加进集合，而配额读同一集合 ⇒ 被 `cross_process_claimed` / 锁内 `already_resumed` / `not_closed` 挡下的候选**一次都没续跑却白烧掉唯一额度**，后续候选全 `max_per_process` 且不回灌（回灌只挂 `workspace_busy`）⇒ 这批候选永久丢失（快照已 FAILED，下一进程 sweep 只收 RUNNING） |
| M3（F3） | medium | `judge_auto_resume` vs `judge_closed_auto_resume` | 外层不读盘上痕迹、内层读 ⇒ 「已续跑被杀再收尾」的 run 在 `report` 档报 `resumable`、在 `resume` 档判 `already_resumed`，两档结论相反 |
| M6（F2） | medium | `runs_cmd.py:99` | 同 M6/镜头二 |
| M7（F5） | medium | `.github/workflows/ci.yml` | `test` / `coverage` 都只装 `.[dev,http]` ⇒ `tests/test_gui_auto_resume_drain.py` 的 `importorskip("textual")` 让 GUI 半边判据在 CI **恒 skip** |
| M8（F6） | medium | `_bmad-output/open-items.md` / `docs/frame/agent.md` | S07 收口 Decision 承诺「短命入口缺口登记为已知缺口」，但台账与 frame 页 0 命中 ⇒ 承诺落空 |
| L11（F7） | low | `auto_resume.py` 取消分支 | `held` 在 `async with` 进入即置真 ⇒ 取消落在 `_confirm_under_lock` 上也会记 `cancelled_by_shutdown`（此时标记未落盘），与 docstring 的覆盖面枚举不一致 |
| L12（F8） | low | `judge_closed_auto_resume` 判序 | `already_resumed` 排在 `not_closed` 之后 ⇒ 另一进程正在续跑时先报 `not_closed`，排障会去找 sweep |
| L13（F9） | low | `.heagent/auto_resume-*.lock` | 每条被占位过的 run 永久留一个空锁文件（`RunStore.prune` 只收 `.heagent/runs/*`），无回收路径 |
| L14（F10） | low | `_resume_all` | 交互密集时批次可能长期抢不到 workspace 锁，只有同形 `workspace_busy` 行，无回灌次数计数或升级告警 |
| L15（F11） | low | `tests/test_auto_resume_claim.py` 子进程 env | `AUTO_RESUME_LOCK_DIR` 是模块常量、不读环境变量 ⇒ 那行 env 是死配置，误导「锁根可配」 |
| L16（F12） | low | `runs_cmd` | `--limit` 帮助说 newest first，输出按文件名重排（选取确按 mtime） |
| L17（F13） | low | `auto_resume._superseded_by` | 唯一不做 `metadata or {}` 防御的分支（同文件其它三处都做了） |
| L18（F14） | low | `tests/cli/test_runs_cmd.py` | 「只读命令不写 `logs/`」靠「测试没测到」而非被测住（rglob 修复后 cwd 整树指纹已覆盖） |

---

## 落改清单

### 已落改（19 处，全部带判据或文档指针）

| # | 发现 | 落点 | 判据 |
|---|------|------|------|
| 1 | M1 额度白烧 | `auto_resume.py`：新增 `_RESUMED_RUN_IDS` + `resumed_run_ids()`，`_claim` 配额改读它，`resume()` 调用前计数 | `test_a_claimed_run_does_not_burn_the_process_budget`（注入 ① 红） |
| 2 | M3 两档不同源 | `auto_resume.py::_downgrade_when_trace_present` + `_judge_into` 调用 | `test_report_and_resume_modes_agree_on_a_traced_run`（注入 ② 红）；连带订正 `test_auto_resume_visibility.py` 的期望 reason |
| 3 | M2 指纹恒真 | `tests/cli/test_runs_cmd.py::_fingerprint` 改 `rglob` + 相对路径键 | 注入 ⑤ 双跑对照（新红/旧绿） |
| 4 | M6 排序二次 stat | `runs_cmd._snapshot_paths`：单趟取 `(mtime, name, path)` | `test_each_snapshot_is_stated_exactly_once`（注入 ④ 红） |
| 5 | M4 drain 可被跳过 | `cli/http.py::EmbeddedHttpService.close()` 与 `_serve_web`：drain 进 `finally` | `test_drain_runs_even_when_a_listener_close_raises`（注入 ③ 红） |
| 6 | M5 OSError 无判据 | `tests/test_auto_resume_claim.py::test_a_failing_resume_is_not_reported_as_a_lock_conflict` | 该例（含「失败仍计额度」断言） |
| 7 | M7 CI 缺 gui | `.github/workflows/ci.yml` 的 `coverage` job 装 `.[dev,gui,http]` | `tests/test_ci_gate_parity.py` 31 passed / 1 skipped |
| 8 | M8 短命入口未登记 | `_bmad-output/open-items.md` 新增 **A86**（`active`）+ 速读节 + 四处计数 5 → 6；`docs/frame/agent.md` 已知缺口段 | `tests/test_deferred_{id_registry,ledger}.py` 16 passed |
| 9 | M9 台账漂移 | `_bmad-output/epic-overview.md` 的 E81 行改「11/11 `built`」；`progress.md` 本轮同步 | 同上 + `tickets.py status` 实测 |
| 10 | L1 epic 字面 | epic 的 Outcome / R4 改为「不留 pending 任务 + 不产生第二次执行」 | 无代码影响（口径订正，记 Decision） |
| 11 | L2 取消后不再续 | `docs/frame/agent.md` 已知缺口段新增一条 | 文档守卫 |
| 12 | L3 投递期档位现求 | `_deliver_pending_auto_resume` docstring | — |
| 13 | L5 claim 锁前提 | `_claim_lock_path` docstring 改为「真实保证来自 `list_runs()` 的 stem + 接入用户可控 id 前须校验」 | — |
| 14 | L6 任务级两行 | `run_lifecycle.py` 两处改 `_exc_brief(exc)` | 该文件判据 196 passed 覆盖 |
| 15 | L11 `held` 边界 | `_resume_candidates` 取消分支注释补边界说明 | — |
| 16 | L12 判序说明 | `judge_closed_auto_resume` docstring 补「另一进程正在续跑时先命中 `not_closed`」 | — |
| 17 | L15 死配置 | `tests/test_auto_resume_claim.py` 删 `AUTO_RESUME_LOCK_DIR=""` env | `test_auto_resume_claim.py` 6 passed |
| 18 | L17 None 防御 | `_superseded_by` 改 `(… or {}).get(…)` | `tests/cli/test_runs_cmd.py` / scan 判据 |
| 19 | L18 只读自证 | 与 #3 同一处修复（`monkeypatch.chdir(tmp_path)` + rglob ⇒ cwd 新建 `logs/` 也会被认出来） | 注入 ⑤ |

### 已判定为非缺陷（给理由，不计未闭合）

| 发现 | 理由 |
|------|------|
| L4 三处汇总行格式串各一份 | 三行字段集不同（`resumable` / `executed` / `executed=[]`+闸门 / `cancelled=true`），抽 helper 会把三档语义折成万能分支 |
| L7 drain 未完成数无人消费 | 三个调用点都在退出路径，返回值无处可去；「>0 未完成」已有 WARNING，进退出码会让「正常退出」变「退出报错」 |
| L8 取锁处取消零日志 | docstring 已写明覆盖面限定在「标记已落盘 → `resume()` 未返回」；扩到循环外层属形态变更（记 L14 同类） |
| L9 自动续跑自身撞闸门 | 语义正确（fail-open，前台不受影响），噪声只在 `debug` 级 |
| L10 先清后投递 | `_schedule_auto_resume` 设计为恒不抛，`_build_scanner` 抛错已有一条 WARNING；改「先投递后清」会引入重复投递 |
| L13 锁文件不回收 | 刻意不删（`file_lock` / `goal_mutex` 的 unlink 竞态论证），体量与 runs 同阶且为 0 字节；要回收须先解决 unlink 竞态 |
| L14 连续 `workspace_busy` 无升级告警 | 记未覆盖面：属产品口径（要不要「连续 k 次 busy 就告警」），本 epic 不改 |
| L16 `runs_cmd` 输出顺序 | 选取按 mtime、输出按名排序是「连跑两次逐字相同」的要求，docstring 已写明 |
| L19 两进程时序窗口 | 1.0s 超时 vs 2.0s 持锁，2 倍余量；改为确定性窗口要新造时钟注入缝，收益不匹配 |

---

## 结论

| 镜头 | 结论 | Critical | High | Medium | Low | 落改去向 | 未闭合 |
|------|------|----------|------|--------|-----|----------|--------|
| 一 · 规格对账 | 有条件的通过（R4 字面已订正） | 0 | 0 | 0 | 4 | 3 已落改 / 1 判定非缺陷 | **0** |
| 二 · 不变量与守卫 | 通过（1 High + 4 Medium 全当轮落改） | 0 | 1 | 4 | 7 | 5 已落改 / 1 已落改（同 #3）/ 6 判定非缺陷 | **0** |
| 三 · 三镜头对抗 | 通过（1 high + 4 medium 全当轮落改） | 0 | 1 | 4 | 9 | 6 已落改 / 2 已落改（文档）/ 5 判定非缺陷或未覆盖面 | **0** |

**合并去重后**：Critical **0** / High **2**（额度白烧、只读自证恒真）/ Medium **7** / Low **15**，
全部带层内去向，**未闭合 0**。

**总体结论：E81 可进入 Step 08。** 两条 High 都出在「判据面与额度面」而非主路径：① 一条被别进程占住的 run 会把
本进程的续跑额度白烧掉（R1 主场景的确定后果，修法 = 占位与额度拆成两份状态）；② 只读重算命令的「不写盘」自证
恒真（索引落在子目录被 `glob` 滤掉）。两者都已落改并有注入反证。epic 的六条 Requirement 全部真交付，`off` /
`report` 两档零行为变化未破。延期项只剩 `brief.md` 的一条（真机双入口承兑 = 外部前置）。

## 后续加固（2026-12-01）

> 单次入口的收尾链已由 `run_lifecycle.settle_after_close()` 统一（`close(drain_auto_resume=False)` →
> `announce` → `settle_auto_resume_tasks()` → 打断兜底），四个 `fix(e81)` 提交（`b5f0066a` /
> `b214d2ab` / `fc6ac862` / `0b084d63`）的逐条记账见 `docs/Goal-5/progress.md` 的 **2026-12-01 记录 · 83.1**
> （同日另有 8 条 2026-12-01 记录，按 `83.1` 认这一条）。

本节只记指针，镜头一/二/三的结论与计数逐字未动。
