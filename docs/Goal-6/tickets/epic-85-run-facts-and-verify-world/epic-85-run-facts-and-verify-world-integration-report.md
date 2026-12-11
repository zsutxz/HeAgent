# E85 集成报告 · P6 run 事实 + P7 `verify_world` 骨架

- 被测面：85.1–85.5 五条 entry（85.5 为 epic 三审追加的落改）
- 被测 HEAD：`af23f5d5`

## 集成场景（跨 story）

| # | 场景（跨哪几条 story） | 命令 | 结果 |
| --- | --- | --- | --- |
| E85-I1 | 采集 → 起点基线 → 收尾补写：`vcs_state.collect_vcs_state`（85.2）与 `run_persist` 的起点 `current_head` / 收尾 `load→save`（85.3）串起来后，快照三字段齐全且旧快照仍可读（85.1） | `pytest tests/test_run_commits.py -q` | 19 passed（含旧七字段兼容 / 往返 / 非 git 0-spawn / 超时三档） |
| E85-I2 | `verify_world` 四子命令 + 三档退出码（85.4）+ `ledger --run` 列 run 事实（85.5）+ `cleanup` 围栏（85.5） | `pytest tests/test_verify_world.py -q` | 9 passed |
| E85-I3 | **跨 epic 端到端（与 E86 合跑，见 Step 08 报告 S1）**：真跑一条开了 P2 的 run → 快照 `structured_output` → `ledger --run` 三档 | `python .heagent/tmp/Goal-6/step08/e2e_p2_ledger.py` | **4/4 PASS**：CLEAN(0) / LEAK(1) 点名 / 无声明 ⇒ UNVERIFIABLE(2) |
| E85-I4 | 失败与恢复路径：没有快照 / 快照坏 / `HEAGENT_HOME` 未密封 ⇒ 一律 `UNVERIFIABLE(2)`，不退化 0 | `pytest tests/test_verify_world.py -q -k "unverifiable or missing"` | 含在 E85-I2 的 9 passed 里 |

合计：`pytest tests/test_run_commits.py tests/test_verify_world.py -q` = **28 passed in 6.50s**。

## 发现

- **Critical 0 / High 0 / Medium 0 / Low 0**（本步无新发现）。
- 证据缺口：`Done when` ③ 的「真容器人为留痕 ⇒ LEAK」需宿主 docker（A91）；本轮以 E85-I3 的
  「人为造出声明路径 ⇒ LEAK 1 且点名」承兑同一判据逻辑。
- epic `-review.md` 未闭合 0；三审记录计数一致。
