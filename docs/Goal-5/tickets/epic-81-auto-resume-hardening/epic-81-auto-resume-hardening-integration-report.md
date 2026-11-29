---
type: integration-report
code: E81
epic: epic-81-auto-resume-hardening
date: 2026-11-29
---

# E81 · 系统集成报告（自动续跑残余风险闭合）

## 一、范围

11 条 entry 全部 `built` 后跑一次，验证的是**跨 story 的接缝**（单条判据各自已有 plan 级覆盖）。E81 的接缝共四条：
「sweep 清单 → 挂起 → 终结侧投递」（81.1 × 81.7）、「claim 锁 × 判定器 × 额度」（81.6 × 81.4）、
「取消 / 退出 × 各入口 drain」（81.3 × 81.5 × 81.11）、「可见性出口 × 只读重算」（81.2 × 81.4 × 81.9）。

## 二、集成场景与确切结果

| # | 场景 | 命令 | 结果 |
|---|------|------|------|
| I1 | **主路径跨 story**：陈旧 running → 真 sweep 收尾 → 形态 B 挂起 → `execute_run` `finally` 投递 → claim → `resume()` → 公告 / 汇总行 / 终态 / 标记摘除 | `pytest tests/test_auto_resume_end_to_end.py -q` | **6 passed** |
| I2 | **争用与闸门**：按 run 跨进程锁（被持锁挡下 / 锁内二次确认 / 两真进程恰一次）、workspace 闸门（时序 / 整批 busy + 回灌 / 不同 root 互不阻塞 / 投递晚于释放锁 / 流式同口径） | `pytest tests/test_auto_resume_claim.py tests/test_auto_resume_workspace.py -q` | **12 passed** |
| I3 | **取消与退出**：shield 摘标记（含二次取消）、三入口有界 drain、GUI 退出路径 4 例、listener close 抛错仍 drain | `pytest tests/test_auto_resume_cancel.py tests/test_auto_resume_drain.py tests/test_gui_auto_resume_drain.py tests/test_cli_http_lifecycle.py -q` | **38 passed** |
| I4 | **可见性与只读重算**：`resume` 档收尾汇总行、`report` 档一行清单、两档同源、`heagent runs auto-resume` 12 例 | `pytest tests/test_auto_resume_visibility.py tests/cli/test_runs_cmd.py -q` | **30 passed** |
| I5 | **契约面**：事件 / 快照 / 拒绝面枚举 / 导入面 / 夹具旧快照、五份基线快照 | `pytest tests/test_auto_resume_contract.py tests/test_architecture_contracts.py tests/test_config_catalog.py -q` + `scripts/contract_snapshot.py --check` | **119 passed** + 五份 `[OK]` |
| I6 | **文档与台账**：frame 索引 / 链接与锚点 / 台账双向相等与计数 / CI 门禁一致性 / 发版契约 | `pytest tests/test_docs_links.py tests/test_frame_index_contract.py tests/test_deferred_id_registry.py tests/test_deferred_ledger.py tests/test_ci_gate_parity.py tests/test_quality_gate.py tests/test_release_workflow_contract.py -q` | **47 passed / 1 skipped** |
| I7 | **跨 epic 端到端（E80 × E81）**：E80 的判定口径 + E81 的 claim / 形态 B / 盘面过滤同一链路；真机只读入口 | `pytest`（13 个判据文件：8 个 `test_auto_resume_*` + `agent_loop` / `run_store_stale_running` / `gui_auto_resume_drain` / `cli_http_lifecycle` / `runs_cmd`）与 `heagent runs auto-resume --runs-dir .heagent/runs --limit 3` | **196 passed**；CLI 在 **7030** 份真实快照上 `resumable=0 skipped=3 scanned=3/7030`、exit 0、零写盘 |

失败路径与恢复路径都在 I1–I3 内：`resume()` 失败（前缀 + 摘标记 + 不重试）、抢锁失败（`cross_process_claimed`）、
闸门忙（`workspace_busy` + 回灌后下一次真续）、取消（`cancelled_by_shutdown` + 摘标记 + 不写终态）、
进程退出（有界 drain）、进程被杀（下一进程 sweep + 盘面 `already_resumed`）。

## 三、质量门禁（仓库自己的验证入口）

| 门 | 结果 |
|----|------|
| 全量回归 `pytest -m "not integration and not benchmark"`（node 在 PATH） | **6146 passed / 2 failed / 18 skipped / 30 deselected / 1 xfailed**（502s） |
| 两条红的分类 `scripts/verify_baseline.py "tests/test_epic35.py::TestWebFetchGuardContent"` | `environmental`（与 HEAD 副本同谱；容器无 DNS） |
| `ruff check src tests scripts` / `format --check` | 全绿 / 559 files formatted |
| `mypy src` | 仅既有 `winjob.py:91 WinDLL` 平台噪声 |
| `bandit -r src/ -ll` | 0 High / 0 Medium |
| `mkdocs build --strict` | exit 0 / 0 WARNING |

## 四、结论

- 本步**未发现**需要修复的 Critical 集成缺陷；Medium / Low 面已在 E81 收口三审里带层内去向闭合（未闭合 0）。
- E81 的六条 Requirement 与 11 条 entry 的 `verify` 全部有可复跑判据；`tickets.toml` 与已冻结 Requirements 未改。
- 放行：逐条 `mark done`（81.1–81.11）、epic 容器置 `done`；goal 保持 `done`（E80 放行时已置），延期项 1 条
  （外部前置）记在 `brief.md`。
