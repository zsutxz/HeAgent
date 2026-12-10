---
title: "E86-S04 · `ledger` 消费 `structured_output`"
ticket: 4
status: built
baseline_revision: "39bd31e7"
---

# E86-S04 · `ledger` 消费 `structured_output`

## Intent

**问题**：S03 把 P2 的结构化输出落进了快照，但没人读它——`verify_world.py ledger --run` 仍然只列事实，
`payload.declared_paths`（模型自报「这次打算碰哪些路径」）没有消费方，P2 就只是「写了一份没人看的 JSON」。

**做法**：`ledger --run` 在列出 run 事实后，用 `structured_output.payload.declared_paths` 当**声明写集**逐个探活：
全不在 ⇒ `CLEAN(0)`；有残留 ⇒ `LEAK(1)` 且点名；**没有** `structured_output`（P2 关闭 / 校验耗尽）⇒
`UNVERIFIABLE(2)`——「没声明」不等于「干净」，这正是 P2 作为 ledger 消费方的意义。

## Boundaries & Constraints

**Always**

- 三档语义不变：`0 CLEAN` / `1 LEAK` / `2 UNVERIFIABLE`；缺失与形状不合法都走 `2`。
- `declared_paths` 缺键（`payload` 里没有它）⇒ 视为「没有要判的写集」，仍按 CLEAN（不是 UNVERIFIABLE）。
- `declared_paths` **形状不合法**（非字符串列表）⇒ `2`（形状坏了没法判，不能假装干净）。
- 输出保持稳定行：`ledger: leak=<path>`、`ledger: declared=N leaked=M`、`[verify-world] VERDICT: …`。

**Never**

- 不改 world 面（`ledger --world`）的判定；不改 `cleanup` 的围栏。
- 不在这里替模型「补」声明写集（没有就是没有，判 UNVERIFIABLE 逼调用方开 P2 或改用 world 面）。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
| --- | --- | --- | --- |
| 声明写集全不在 | `declared_paths=[<不存在目录>]` | `ledger: declared=1 leaked=0` + CLEAN | 退出码 0 |
| 声明写集有残留 | 声明目录被创建 | `ledger: leak=<path>` + LEAK | 退出码 1 |
| 无 `structured_output` | 快照缺该键 / 为 null | `VERDICT: UNVERIFIABLE`（不判 LEAK） | 退出码 2 |
| `declared_paths` 形状坏 | `"a,b"`（字符串） | `VERDICT: UNVERIFIABLE` | 退出码 2 |
| `payload` 无 `declared_paths` | `{"tag": "done", "payload": {}}` | `declared=0 leaked=0` + CLEAN | 退出码 0 |

## Code Map

- `scripts/verify_world.py` —— `_STRUCTURED_OUTPUT_KEY` / `_DECLARED_PATHS_KEY` 常量 + `_structured_declared_paths()`；
  `_cmd_run_facts` 在打印事实后按声明写集判定。
- `tests/test_verify_world.py` —— 85.5 的「列 run 事实」夹具补 `structured_output`（新语义下缺它会判 2）；
  新增两例（声明写集 CLEAN→LEAK 转换 / 无 `structured_output` 与形状坏 ⇒ 2）。

## Tasks & Acceptance

| 任务 | 验收 |
| --- | --- |
| 声明写集比对 | `test_ledger_run_uses_the_declared_write_set`（同一快照，先 CLEAN 后 LEAK 并点名） |
| 缺失 / 形状坏 ⇒ 2 | `test_ledger_run_without_structured_output_is_unverifiable`（两档） |
| 既有 85.5 用例随新语义更新 | `pytest tests/test_verify_world.py -q` = 9 passed |

## Verification

基线（改前 `39bd31e7`）：`pytest tests/test_verify_world.py -q` = 7 passed。

| 命令 | 结果 |
| --- | --- |
| `python -m pytest tests/test_verify_world.py -q` | `9 passed in 6.15s`（7 → 9） |
| `python -m ruff check scripts tests` | `All checks passed!` |
| `python -m ruff format --check scripts/verify_world.py` | already formatted |
| `python -m mypy src` | `Success: no issues found in 250 source files` |

## Implementation Notes

**为什么「缺 `declared_paths` 键」是 CLEAN 而「`structured_output` 缺失」是 UNVERIFIABLE。** 前者是「模型开了 P2
但没打算碰任何具体路径」——没有可判的写集，硬判 2 会逼所有 P2 使用者都写 `declared_paths`；后者是「P2 根本没跑」，
此时 world 面的结论无从谈起，必须显式说「没法判」。

**为什么形状坏要判 2 而不是「当作空」。** 形状坏说明模型自报的结构不可信；当作空会让「声明了却写坏」变成
「干净」的假象（85.5 的 `cleanup` 教训同一类：把「没验」读成「干净」是最贵的错）。

## Review Triage Log

**entry 级收口审查（宿主自做）。** `R1`：票面两条（有声明写集 ⇒ 按实判 CLEAN/LEAK；无 ⇒ UNVERIFIABLE）逐条对上
两例 + 一处既有用例更新。`R2` 有牙（`.heagent/tmp/Goal-6/86.4/injections.py`）：

| 注入 | 预期红判据 | 实测 |
| --- | --- | --- |
| 无 `structured_output` 当空写集（2 → 0） | 无声明用例 | `1 failed, 8 passed` |
| 声明写集有残留也返 0 | 写集转换用例 | `1 failed, 8 passed` |
| 复原 | — | `9 passed` |

**Info**：`ledger --run` 现在**同时**列出事实与判声明写集——两件事共用一条命令，是因为它们读的是同一份快照；
若将来要拆，`--facts-only` / `--world-only` 比新增子命令更省。
