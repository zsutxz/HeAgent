---
ticket: 3
ref: 82.3
code: E82-S03
epic: epic-82-run-detail-recovery
risk: high
hitl: false
covers: ["R3"]
baseline_revision: 3484ad0dbed49b30936dbcd8071c3613dd0f72af
status: built
---

# E82-S03 · run id 空间统一（ack 的 id 即盘上文件名）

> **时点说明（E82-S05 落改后）**：共享判据文件现为 **21 例**（本 entry 面仍 5 例），三份判据文件合计
> **161 passed / 5 skipped**；本 plan 里的 19 例是 82.3 收口时的时点值。

## Tasks & Acceptance

映射到 epic 的 **R3**（← 信封 R17）：ack 的 `run_id` 与 `.heagent/runs/<ack_id>.json` / `<ack_id>/rollout.jsonl`
是**同一个 id**；不传 `run_id` 时仍生成 uuid4，CLI / GUI / 子 Agent 行为逐字不变。

- [x] **T1** `EngineContainer.create_run_context(..., run_id=…)` 可**钉住**本次 id
      （`engine/container.py:463` 签名、`:512-515` 只在显式传键时覆盖；不传 ⇒ 仍走 `RunContext` 的
      `default_factory` 生成 uuid4）。
- [x] **T2** `_build_loop(..., run_context=…)` 把预置上下文透传给**主 loop**（`cli/composition.py:99` 形参、
      `:167` 透传；cron loop 一律不接）。
- [x] **T3** `HttpAgentHandler.new_loop(run_id=…)`（`cli/http_console.py:279`）用传输层记录 id 造上下文；
      `__call__` 传 `publisher.run_id`（`:339`，`RunEventPublisher.run_id` 由 82.1 交付）。
- [x] **T4** 不传 id 的三条路径行为不变：CLI 交互 / GUI / 子 Agent 仍各自生成 uuid4（判据
      `test_create_run_context_keeps_generating_ids_when_not_pinned`）。

**边界**：不改 WS 帧与命令集；不改 `RunSnapshot` 格式；不给 CLI / GUI 传 id（它们的 id 语义不变）。

## Code Map

| 落点 | 作用 | 规模（`git show --numstat eb18418b`） |
| --- | --- | --- |
| `src/heagent/engine/container.py` | `create_run_context(run_id=…)` 可钉 id（+ docstring 说明「不传键 ≠ 传 None」） | +25 / −0 |
| `src/heagent/cli/composition.py` | `_build_loop(run_context=…)` 形参与透传（cron loop 不接） | +7 / −0 |
| `src/heagent/cli/http_console.py` | `new_loop(run_id=…)` + `__call__` 传 `publisher.run_id` | +13 / −0 |

## Verification

### 1. 主判据（整份文件；本 entry 面 5 例）

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/network/test_run_detail_endpoint.py -q -k "engine_adopts or create_run_context or new_loop or build_loop or http_handler"
.....                                                                    [100%]
5 passed, 14 deselected in 1.56s
```

点名的 5 例全部在册：`test_the_engine_adopts_the_pinned_run_id` /
`test_create_run_context_keeps_generating_ids_when_not_pinned` / `test_new_loop_hands_a_pinned_context_to_build_loop` /
`test_build_loop_hands_the_preset_context_to_the_main_loop` / `test_the_http_handler_pins_the_loop_to_the_record_id`。

### 2. 相邻回归（agent loop 主路径不回归）

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_agent_loop.py -q
54 passed in 3.51s
```

### 3. 注入反证（脚本 `.heagent/tmp/Goal-5/82.3/inject.py`，宿主亲自跑）

```
[baseline] exit=0  19 passed in 1.78s
A: HttpAgentHandler.__call__ 改回无参 new_loop(): RED (ok)  restored_identical=True  [1 failed, 18 passed in 3.24s]
    FAILED tests/network/test_run_detail_endpoint.py::test_the_http_handler_pins_the_loop_to_the_record_id
    restored run: exit=0  19 passed in 1.93s
B: create_run_context 忽略钉住的 id（整段赋值改成 pass）: RED (ok)  restored_identical=True  [2 failed, 17 passed in 3.19s]
    FAILED tests/network/test_run_detail_endpoint.py::test_the_engine_adopts_the_pinned_run_id
    FAILED tests/network/test_run_detail_endpoint.py::test_new_loop_hands_a_pinned_context_to_build_loop
    restored run: exit=0  19 passed in 1.78s
VERDICT: all injections caught
```

- **A** 只红「入口有没有把 id 传下去」这一例；**B** 红「容器是否接受钉 id」的两例 ⇒ 两层接线各有独立判据，互不串红。
- **如实记录一次注入自身的失败**：B 的首版写成 `fields.setdefault("run_id", run_id)`，跑出 `GREEN (NO TEETH!)  19 passed`
  —— 那是**等价改写**（`setdefault` 在键缺失时同样赋值），注入根本没改变行为。改成 `pass  # injected` 后才转红。
  ⇒ 注入报绿先怀疑注入，再怀疑判据。

### 4. 静态门禁

```
$ .heagent/tmp/py311-venv-linux/bin/python -m ruff check src/heagent/engine/container.py src/heagent/cli/composition.py src/heagent/cli/http_console.py
All checks passed!
$ .heagent/tmp/py311-venv-linux/bin/python -m ruff format --check <同上三文件>
3 files already formatted
$ .heagent/tmp/py311-venv-linux/bin/python -m mypy src/heagent/engine/container.py src/heagent/cli/composition.py src/heagent/cli/http_console.py
Success: no issues found in 3 source files
```

### 5. 写集自证

本 entry 的四个路径在 `git status --porcelain` 里零改动（实现全在 `eb18418b`）；本条交付 = 对账 + 实跑 + 本 plan。

## Implementation Notes

- **为什么用「传键与否」而不是「传 None 与否」区分**：`RunContext.run_id` 是 `str`（不接受 `None`），
  所以「不传」只能用「键不出现」表达 —— `create_run_context` 因此在 `run_id is not None` 时才写键，
  否则交给 `default_factory`。`test_create_run_context_keeps_generating_ids_when_not_pinned` 钉的就是这条。
- **为什么 `run_context` 只给主 loop**：cron loop 是常驻的、没有每 run 的传输层记录，给它钉 id 只会让
  「一个 id 对应多次 run」这类歧义重新出现。
- **为什么这是 risk=high**：改的是**所有 HTTP 提交**的 id 归属。判据面因此分三层：容器接受钉 id（B 注入）、
  入口把 id 传下去（A 注入）、以及「不传时行为不变」（uuid4 例）。

## 收口审查（entry 级）

**审查方式**：`supervisor` 子会话无执行面 ⇒ 按 E80-S07 / E81-S05 先例**宿主直审** R1 / R2，取证即上面实测原文。

### R1 规格对账

| 票面要求 | 交付证据 | 结论 |
| --- | --- | --- |
| 钉 id 能力 | `container.py:512-515`；`test_the_engine_adopts_the_pinned_run_id`（注入 B 转红） | 已交付 |
| 不传仍生成 uuid4 | `test_create_run_context_keeps_generating_ids_when_not_pinned`（注入 B 下仍绿 ⇒ 该例守的是「无 id 时」） | 已交付 |
| `_build_loop` 透传、cron 不接 | `composition.py:99/167`；`test_build_loop_hands_the_preset_context_to_the_main_loop` | 已交付 |
| `new_loop(run_id=…)` + `__call__` 传 `publisher.run_id` | `http_console.py:279/339`；`test_new_loop_hands_a_pinned_context_to_build_loop` / `test_the_http_handler_pins_the_loop_to_the_record_id`（注入 A 转红） | 已交付 |
| 主路径不回归 | `tests/test_agent_loop.py` 54 passed | 已交付 |

### R2 守卫有牙

- 两条注入分别打红**不同层**的用例（A → 入口传参；B → 容器接受），且 B 下「无 id 时 uuid4」那例保持绿
  ⇒ 三个用例各守一条语义，没有「一条断言管全部」的假覆盖。
- B 首版是等价改写（setdefault）→ 假绿；这条记录本身是判据纪律的证据：注入必须真的改变行为。

### 发现与去向

| # | 严重度 | 发现 | 去向 |
| --- | --- | --- | --- |
| L1 | Low | 注入 B 首版写成等价改写（`setdefault`），跑出假绿 | 当轮落改：改成 `pass  # injected` 并重跑（2 failed），已在 `## Verification` 第 3 段如实记录 |

**结论：通过**（Critical 0 / High 0 / Medium 0 / Low 1 已落改）。
