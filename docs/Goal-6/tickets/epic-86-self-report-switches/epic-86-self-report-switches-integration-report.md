# E86 集成报告 · P2 输出契约 + P3 完成标记短路 + P4 无进展看门狗

- 被测面：86.1–86.6 六条 entry + epic 三审 6 条落改
- 被测 HEAD：`af23f5d5`

## 集成场景（跨 story）

| # | 场景（跨哪几条 story） | 命令 | 结果 |
| --- | --- | --- | --- |
| E86-I1 | 配置面 → 行为：四键（86.1）落到 `Settings` 后，P2/P3/P4 各自的关态零开销与开态各一例（86.3/86.5/86.6） | `pytest tests/test_config_catalog.py tests/test_output_contract.py tests/test_completion_signal.py tests/test_run_idle_watchdog.py -q` | **102 passed in 14.22s** |
| E86-I2 | 纯函数 → 收尾重问 → 快照：`output_contract`（86.2）→ `enforce_output_contract` + `_record_vcs_facts`（86.3）→ `ledger --run`（86.4） | `pytest tests/test_output_contract.py tests/test_verify_world.py -q` | 27 passed |
| E86-I3 | **跨 epic 端到端**：P2 开 → 快照落 `structured_output` → `ledger --run` CLEAN / LEAK / UNVERIFIABLE 三档 | `python .heagent/tmp/Goal-6/step08/e2e_p2_ledger.py` | **4/4 PASS** |
| E86-I4 | 两个入口同口径：P2 与 P3 在 `execute_run` / `stream_run` 都接线（三审 High 落改），流式面另有两条判据 | `pytest tests/test_completion_signal.py -q -k stream` | 2 passed（`stream_entry_short_circuits_on_marker` / `stream_entry_skips_requested_tool_calls`） |
| E86-I5 | P4 与既有两个兜底的独立性：看门狗击杀只写 `metadata["idle_timeout_seconds"]`，不改 `close_stale_running` 判据、不碰 ledger 租约；暂停 / 等输入不计静默 | `pytest tests/test_run_idle_watchdog.py -q` | 14 passed（含 `test_stale_idle_hours_judgement_is_untouched`） |

## 发现

- **Critical 0 / High 0 / Medium 0 / Low 0**（本步无新发现；三审的 3 High / 3 Medium 已在 `2af7afe2` 落改）。
- 已知边界成文：P4 击杀的 run 仍可被自动续跑（Info，靠 `already_resumed` 防循环）、P2 纠正轮与压缩摘要不 `touch()`
  （Info，与主循环同口径）、`stream_run` 的纠正轮不是流式产出（Info）。
- epic `-review.md` 未闭合 0；三审记录计数一致。
