---
title: "E86-S03 · run 内重问接线 + `structured_output` 落快照"
ticket: 3
status: built
baseline_revision: "5fa386b4"
---

# E86-S03 · run 内重问接线 + `structured_output` 落快照

## Intent

**问题**：S02 给了纯函数，但没有任何调用点——`output_tag` 开着也只会被忽略；而 `RunSnapshot` 还没有
`structured_output` 字段可落。

**做法**：① 给 `RunSnapshot` 加 `structured_output: dict | None`（默认 `None` ⇒ 旧快照与关闭档原样可读）；
② `run_lifecycle.enforce_output_contract()` 在**收尾前**校验，不合规就在同一 run 内追加一条 user 纠正消息重问
（预算 `output_max_retries`），成功返回 payload、耗尽 `None` + WARNING 且 run 仍 COMPLETED；③ 非流式
（`execute_run`）与流式（`stream_runtime.stream_run`）**两个入口都调**同一个函数；④ `finish_run` 收
`structured_output` 并交给 `_record_vcs_facts` 补写快照（不新增 `checkpoint` 参数，沿用 S03 的既定口径）。

## Boundaries & Constraints

**Always**

- 关闭档（`output_tag` 空）**零额外 provider 调用、零追加消息、零契约日志行**（R3 的成对回归，测试钉住）。
- 重问**不推进 `iteration`**：格式纠正不算新一轮，否则迭代预算会被格式问题吃掉（有用例钉住）。
- 重问用普通 `_call_provider`（哪怕外层是流式入口）：纠正轮不面向用户展示，不必再走流式管道。
- 耗尽 ⇒ `structured_output=None` + WARNING（logger 名沿用 `heagent.agent.run_lifecycle`），run 仍 COMPLETED。
- `structured_output` 与「VCS 事实是否采到」互不牵连：非 git 项目里照样要落盘。
- 不改 `RunStore.checkpoint` 签名（沿用「收尾 load → 赋值 → save」的既定口径）。

**Never**

- 不用 provider `response_format`（P2 的票面明确排除）；不做 session resume。
- 不改 `stream_runtime` 的流式语义（只在收尾前插入同一条收口）。
- 不动 `output_max_retries` 的预算语义（0 = 不重问）。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
| --- | --- | --- | --- |
| 首次即合规 | 回答带 `<result>{…}</result>` | payload 落 `structured_output`，provider 调用 1 次 | 无 |
| 首次不合规、预算 1 | 首次无标签、二次合规 | provider 调用 2 次；第二次请求里带纠正消息；`iteration` 仍为 1 | 无 |
| 预算 0 / 耗尽 | 一直不合规 | `structured_output=None` + WARNING，run COMPLETED | 不抛 |
| 关闭档 | `output_tag=""` | 1 次调用、无纠正消息、无契约日志 | 无 |
| 非 git 工作区 + 开着 P2 | 采集为空但有 payload | payload 仍落盘（`commits` 保持默认） | 无 |
| 快照缺失 | `load` 返 `None` | 不改任何东西 | 静默 return |

## Code Map

- `src/heagent/engine/store.py` —— `RunSnapshot.structured_output`（默认 `None`）+ `Any` 导入。
- `src/heagent/agent/run_lifecycle.py` —— `_OUTPUT_CONTRACT_HINT` + `enforce_output_contract()`；`execute_run` 在
  `finish_run` 前调用并把 payload 传下去。
- `src/heagent/agent/stream_runtime.py` —— 同一函数、同一收口（流式入口不漏）。
- `src/heagent/agent/run_persist.py` —— `finish_run(..., structured_output=)`；`_record_vcs_facts` 把「VCS 事实」
  与「输出契约结果」解耦（前者非 git 时为空，后者照样写）。
- `tests/test_output_contract.py` —— 三条接线用例（重试成功 / 耗尽 / 关闭档零开销）。
- `tests/test_run_commits.py` —— `_FACT_FIELDS` 扩到四项（新字段会让「旧七字段」夹具断言变红，属必然触达面）。

## Tasks & Acceptance

| 任务 | 验收 |
| --- | --- |
| `RunSnapshot.structured_output` 默认 `None`、旧快照仍可读 | `pytest tests/test_auto_resume_contract.py tests/test_run_commits.py -q` 绿 |
| 重问一次成功 + 纠正消息真的发出去 | `test_output_contract_retries_once_then_persists`（provider 调用 2 次、payload 落快照、`iteration == 1`） |
| 耗尽仍 COMPLETED + WARNING | `test_output_contract_exhausted_keeps_the_run_completed` |
| 关闭档零开销 | `test_output_contract_disabled_costs_nothing`（1 次调用 / 无纠正消息 / 无契约日志） |
| 流式入口不漏 | 同一函数在 `stream_run` 收尾前调用（`tests/test_agent_loop.py` 的流式用例全绿） |

## Verification

基线（改前 `5fa386b4`）：`tests/test_output_contract.py` = 15 passed；`RunSnapshot` 无 `structured_output`。

| 命令 | 结果 |
| --- | --- |
| `python -m pytest tests/test_output_contract.py -q` | `18 passed in 1.48s`（15 → 18） |
| `python -m pytest tests/test_run_commits.py tests/test_output_contract.py tests/test_auto_resume_contract.py -q` | `53 passed in 2.57s` |
| `python -m pytest tests/test_session_history_window.py tests/test_auto_resume_end_to_end.py tests/test_architecture_contracts.py -q` | `57 passed in 20.65s` |
| `python -m pytest tests/test_agent_loop.py -q` | `54 passed in 44.39s`（含流式入口） |
| `python -m ruff check src tests` | `All checks passed!`（修掉两处 import 位置 / 一处 UP031） |
| `python -m ruff format --check src tests` | `558 files already formatted` |
| `python -m mypy src` | `Success: no issues found in 250 source files` |

## Implementation Notes

**为什么重问不 ++iteration。** `iteration` 是「模型轮次预算」的计量（`max_iterations` 判据）；格式纠正不是新
思路，只是同一轮的排版返工。把它算成一轮会让「开了 P2 的 run 少跑一轮」，且失败预算被格式问题偷走。

**为什么两个入口都要调。** `finish_run` 有两个调用方（非流式 `execute_run` / 流式 `stream_run`）。只在一边接线
会让「开了 `output_tag` 的流式 run 静默不校验」——这正是 S03 重切（第六次）把 `stream_runtime.py` 拉进
`write_set` 的理由。

**为什么 `_record_vcs_facts` 同时写两类数据。** 收尾只允许一次 load + save（写只读契约），把「VCS 事实」和
「输出契约结果」分成两次会白读一遍快照。两者**互不牵连**：非 git 项目里 VCS 三字段保持默认，但
`structured_output` 照样要落盘（否则开了 P2 的 run 在非 git 项目里永远读不到自己的结构化输出）。

**`_FACT_FIELDS` 扩到四项。** `tests/test_run_commits.py` 的 `_legacy_payload()` 会「按现行模型造一份再剥掉新键」
并断言键集 == 原七字段；不把 `structured_output` 列进去，这条判据立刻红（85.1 的判例重演）。

## Review Triage Log

**entry 级收口审查（宿主自做）。** `R1`：票面四条（重问预算 / 落快照 / 耗尽仍 COMPLETED / 关闭档零额外调用）
逐条对上三条用例 + 两个入口；`verify` 的两条命令实测（18 passed / 53 passed）。
`R2` 守卫有牙（脚本 `.heagent/tmp/Goal-6/86.3/injections.py`，三注三红、复原转绿）：

| 注入 | 预期红判据 | 实测 |
| --- | --- | --- |
| 合规时返回 `None`（重问白做） | `test_output_contract_retries_once_then_persists` | `1 failed, 17 passed` |
| 重问时不追加纠正消息 | 同上（纠正消息断言） | `1 failed, 17 passed` |
| 收尾不写 `structured_output` | 同上（落盘断言） | `1 failed, 17 passed` |
| 复原 | — | `18 passed` |

**Info**：流式入口的**纠正轮**不是流式产出的（用户看不到中间那段）——这是刻意取舍（纠正轮是内部返工），
若将来要让用户看见，应在 `stream_run` 里改成 `provider.stream` 消费并下推事件。
