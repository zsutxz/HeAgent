---
type: integration-report
code: E80-I
epic: epic-80-crash-auto-resume
tested_at: 2026-11-29
head: ef1b97cf
verdict: 通过（1 条既有门禁红已修，2 条环境产物按 verify_baseline 判 environmental）
---

# E80 · 系统集成验证报告（主循环崩溃后自动续跑）

## 一、集成场景（跨 story，真代码路径）

| # | 场景 | 命令 | 观察结果 |
|---|---|---|---|
| I1 | **story 间协作主路径**：s01 收尾清单 → s03 扫描器判定/占位 → s04 三处可见性 → s10 清单日志 | `.heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_judge.py tests/test_auto_resume_scan.py tests/test_auto_resume_visibility.py tests/test_auto_resume_contract.py tests/test_run_store_stale_running.py -q` | **88 passed in 3.71s** |
| I2 | **配置面三档 + 归一化**（真 `Settings`，非替身） | `PYTHONPATH=src … effective_mode(Settings(...))` | 默认 `enabled=False / mode=off ⇒ effective=off`；`True+report ⇒ report`；`True+resume ⇒ resume`；`False+resume ⇒ off`（归一化生效） |
| I3 | **真机 `report` 档承兑证据复核** | `grep -ahE ' WARNING \[heagent\.agent\.auto_resume\] run_auto_resume ' logs/*.log \| wc -l` + 读 `.heagent/runs/92217cef….json` | **1 行**（`mode=report candidates=1 resumable=[92217cef…@2] skipped=[]`）；快照 `status=failed`、`updated_at=2026-11-27T18:48:08` 未被覆盖、`metadata.auto_resume` 为 `None`（失败/终态后已摘） |
| I4 | **契约面零漂移** | `… scripts/contract_snapshot.py --check`；`… pytest tests/test_events_jsonl.py tests/network/test_ws_event_contract.py -q` | 五份基线全 `[OK]`；**42 passed in 1.79s** |
| I5 | **文档 / 台账 / 安全口径面** | `… pytest tests/test_docs_links.py tests/test_frame_index_contract.py tests/test_deferred_id_registry.py tests/test_deferred_ledger.py tests/test_security_posture_contract.py tests/test_workflow_transition_reason.py tests/test_release_workflow_contract.py -q` | **107 passed / 1 skipped in 7.54s** |
| I6 | **失败路径与恢复路径**（真 `AgentLoop.run`，off 档 + 陈旧 run） | `… pytest tests/test_auto_resume_scan.py -q -k "off_mode_real_run or failure_before_the_run_loop"` | 见 Step 08 报告 I6 明细：off 档真 run 照常 start/finish 且零 scanner 构造；`resume()` 进 run 前失败 ⇒ 补 `auto-resume attempted:` 前缀并摘标记 |

**未涉及面（说明而非跳过）**：E80 的改动全部落在 `agent/` + 引擎返回形态 + 配置面，`network/` / `cli/` / `gui/` 零改动
（`git diff --stat 17f4ac5a..HEAD` 可核）⇒ HTTP / WS 端点面不需要新集成场景，由既有 `test_ws_event_contract.py` /
`test_architecture_contracts.py` 守（I4/I5 已跑）。

## 二、`Done when` 逐条承兑（epic 级）

| # | 判据 | 证据 |
|---|---|---|
| 1 | 默认配置下 `test_run_store_stale_running.py` 全绿、无 run 被续跑 | I1 中该文件 19 passed；`test_off_mode_real_run_keeps_starting_the_new_run` 证明 off 档零构造零日志 |
| 2 | 三信号组合表 + 在途证据例 | `test_auto_resume_judge.py` 19 例（含部分配对、结果先于调用、优先级） |
| 3 | 事件黄金 + ws 契约 + 旧快照夹具续跑 | I4 42 passed；`test_legacy_snapshot_resumes_through_the_manual_path` 走通 |
| 4 | `report` 档真机一行 WARNING + 终态 FAILED | I3（真机 `logs/heagent-20261129-145220.log:22`） |
| 5 | `trigger="auto"` / `resumed_from_iteration` / 失败前缀 / gap 进台账 | `test_auto_resume_visibility.py` 五例 + I1；台账 A79–A84 六条（`test_deferred_*` 见 I5） |

## 三、发现（交接给 `-review.md` 的落改清单）

- 本步**未发现**新的 Critical 集成缺陷。
- 发现 1 条**既有**门禁红（非 E80 引起，已在 `step-08-system-integration-test/report.md` 记录并修复）：
  `tests/test_architecture_contracts.py` 在 HEAD 上 `ruff format --check` 不过（最近改动 `af9ff980`，2026-11-28，
  早于 E80 区间），format-only 修复后 42 passed。
- `resume` 档的真机承兑（`trigger="auto"` 在真机出现）**仍未做**，证据等级 = 单测（`StubProvider`）。属已知取舍，
  上线门槛见 A79 / A82 / A83 / A84。

## 四、结论

E80 的 `report` 档（首期形态）在默认关与 report 档两态下**端到端可用且有真机证据**；`resume` 档行为由单测覆盖、
并发面风险已登记。集成面无未决 Critical ⇒ 可进 Step 08 放行。
