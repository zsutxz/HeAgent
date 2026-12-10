---
title: "E86-S05 · 完成信号短路接线"
ticket: 5
status: built
baseline_revision: "56b72387"
---

# E86-S05 · 完成信号短路接线

## Intent

**问题**：S02 交付了 `detect_marker`（只看结尾 200 字符的纯函数），但没人调它——`completion_signal` 配了也不生效，
run 仍会跑满 `max_iterations`。P3 只是「摆在货架上的函数」。

**做法**：`agent/run_lifecycle.py` 在每轮迭代「回复已落上下文 + 已 checkpoint」之后问一次 `marker_short_circuits`：
`completion_signal` 非空且最后一条 assistant 文本结尾命中 ⇒ 写 `RunContext.metadata["completion_signal"]`、
置 `shortcut` 并跳出内层，**工具与 follow-up 都不再跑**，直接走既有 `finish_run`（不新造收尾路径）。
默认空 ⇒ 一次都不调用 `detect_marker`（零扫描、零日志行），行为逐字旧基线。

## Boundaries & Constraints

**Always**

- 短路后**只走既有 `finish_run`**：不新造收尾分支，`structured_output`（P2）仍按既有顺序在收尾前校验。
- 命中即写 `metadata["completion_signal"] = <marker>`：证据留在 run 快照里，事后能证明「它是被标记停下的」。
- 只看结尾 200 字符（复用 S02 的 `detect_marker`）：中段的同名提及不算。
- 命中那轮若**同时也请求了工具**，补一条显式「未执行」结果（`record_skipped_tool_calls`）。

**Never**

- 不接线到默认 prompt 面（epic 边界「不接线 P3」）：不给模型提示存在这个标记、不改系统提示。
- 不改 `stream_run` 的循环（本 entry 的 `write_set` 不含 `stream_runtime.py`）；流式面沿用旧行为。
- 不因短路跳过 P2 校验 / 不跳过 `finish_run` 的持久化与锁释放。
- 关闭档不得多一次 provider 调用、多一条日志行、多一轮迭代。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
| --- | --- | --- | --- |
| 命中即停 | `completion_signal=DONE`，第 2 轮结尾 `\nDONE`，follow-up 还可续 | 第 2 轮后短路：provider 调用 2 次、`_inject_follow_up` 恰 1 次、`metadata["completion_signal"]=="DONE"` | run 正常 COMPLETED |
| 中段提及 | 结尾 200 字符内无标记，标记在更早处 | 不短路：照常进入 follow-up（调用 2 次）、metadata 无该键 | — |
| 命中 + 请求工具 | 该轮 `tool_calls` 非空且文本结尾带标记 | 工具 handler 一次都不执行；转录补 `tool_call_id` 配对的 `role=tool`「not executed: completion signal observed」 | 不留无配对 `tool_call` |
| 关闭档 | `completion_signal` 空 / 纯空白 | 零 `detect_marker` 调用、零 `completion_signal` 日志行、不写 metadata | 逐迭代行为与旧基线一致（3 轮跑满 3 轮） |

## Code Map

- `src/heagent/agent/run_lifecycle.py`
  - `COMPLETION_SIGNAL_METADATA_KEY = "completion_signal"`（键名单处定义，测试按它断言）。
  - `marker_short_circuits(loop, run_context, response)` — 空 marker 早退（不 import `detect_marker` 前就返回，
    关闭档连 `output_contract` 模块都不 import）；命中写 metadata + 打 `INFO completion_signal hit; short-circuiting remaining iterations`。
  - `record_skipped_tool_calls(loop, state, response)` — 为每个 `tool_call` 补一条 `ToolResult(is_error=False)`。
  - `execute_run` — 内层循环里置 `shortcut`；外层 `if shortcut or not await loop._inject_follow_up(state)`。
- `tests/test_completion_signal.py` — 7 例（4 例票面要求 + 命中带工具占位 + 空白 marker 两档参数化）。

## Tasks & Acceptance

| 任务 | 验收 |
| --- | --- |
| 命中即停（写 metadata、不注入 follow-up） | `test_marker_at_the_tail_short_circuits`：`len(provider.calls)==2`、`follow_up.calls==1` |
| 中段提及不触发 | `test_marker_in_the_middle_does_not_trigger`：2 轮 + 2 次 follow-up + metadata 无键 |
| 关闭时不扫描 | `test_disabled_scans_nothing`：`caplog` 内 `heagent.agent.run_lifecycle` 零 `completion_signal` 行 |
| 关闭档逐迭代与旧基线一致 | `test_disabled_keeps_every_iteration`：3 轮跑满 |
| 命中轮的工具不执行、转录仍合法 | `test_marker_hit_skips_requested_tool_calls`：`executed==[]`、`role=tool` 消息 `tool_call_id=="call-1"` |
| 空白 marker 等同关闭 | `test_blank_marker_is_treated_as_disabled`（`""` / `"   "` 两档） |

## Verification

基线（改前 `56b72387`）：`python -m pytest tests/test_completion_signal.py -q` = 文件不存在（新文件）。

改后实测：

- `python -m pytest tests/test_completion_signal.py -q` = **7 passed**
- `python -m pytest tests/test_agent_loop.py tests/test_completion_signal.py tests/test_auto_resume_contract.py tests/test_run_status_contract.py tests/test_session_history_window.py -q` = **93 passed**；
  收口审查后（去掉 `marker_short_circuits` 未用的 `loop` 形参）复跑 `tests/test_agent_loop.py tests/test_completion_signal.py tests/test_auto_resume_contract.py` = **95 passed**
- `python -m pytest tests/test_output_contract.py -q` = 绿（P2 收尾顺序未被打乱）
- `python -m ruff check src tests` / `python -m ruff format --check src/heagent/agent/run_lifecycle.py tests/test_completion_signal.py` = 通过
- `python -m mypy src` = `Success: no issues found in 250 source files`
- `python -m pytest tests/test_docs_links.py -q` = 5 passed
- `wc -l src/heagent/agent/run_lifecycle.py` = 900（单文件上限 1000）

## Triage Log

| 注入 | 判据 | 结果 |
| --- | --- | --- |
| A `detect_marker` 结果置 `None`（永不短路） | 命中类两例应红 | RED `2 failed, 5 passed` |
| B 改扫全文（`marker in text`） | 中段提及应红 | RED `1 failed, 6 passed` |
| C 不发 metadata | 命中类两例应红 | RED `2 failed, 5 passed` |
| D 不补未执行占位 | 带工具那例应红 | RED `1 failed, 6 passed` |
| 还原 | 全绿 | `7 passed` |

**收口审查（entry 级三镜）**：① 规格 —— R4 逐项对上（结尾 200 字符 / 写 metadata / 走既有 `finish_run` / 默认空不扫描），epic 边界「不接线 P3」未破（无 prompt 面改动）；② 代码质量 —— 发现 `marker_short_circuits` 的 `loop` 形参未使用，已删除并复跑判据；`record_skipped_tool_calls` 的 `loop` 确有用（调 `_append_tool_result`）；③ 测试 —— 四例票面要求 + 工具占位 + 空白 marker，四处注入全红、还原全绿。

**已知边界**：`stream_run` 未接同一判定（票面 `write_set` 不含 `stream_runtime.py`），流式入口下
`completion_signal` 目前无效——属「能力储备」范围内的一致缺口，不是回归；`shortcut` 只影响 follow-up 与后续迭代，
收尾仍走两入口共用的 `finish_run`。
