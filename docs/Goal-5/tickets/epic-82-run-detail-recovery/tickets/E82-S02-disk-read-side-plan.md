---
ticket: 2
ref: 82.2
code: E82-S02
epic: epic-82-run-detail-recovery
risk: medium
hitl: false
covers: ["R2"]
baseline_revision: 3484ad0dbed49b30936dbcd8071c3613dd0f72af
status: built
---

# E82-S02 · 盘上回填两级读侧（live=false，不猜）

> **时点说明（E82-S05 落改后）**：共享判据文件现为 **21 例**（82.2 后 19 → 82.5 再加 2 例：名额 / 路由层 running、
> rollout 层软链），三份判据文件合计 **161 passed / 5 skipped**；本 plan 里的 19 例是 82.2 收口时的时点值。

## Tasks & Acceptance

映射到 epic 的 **R2**（← 信封 R16）：进程内无记录时按盘上产物回填 —— 先快照、再 rollout，标 `live=false`；
两处都读不出回 404 `unknown_run`，**绝不按 prompt / 时间戳模糊匹配**；`run_id` 拼路径前过
`_RUN_ID_PATTERN` + `is_relative_to` 双守卫。

- [x] **T1** `cli/run_history.py::load_run_detail(root, run_id)`（`:190`）：先读 `.heagent/runs/<id>.json`
      （走 `RunSnapshot.model_validate_json` ⇒ 字段漂移在此显性失败并记 WARNING，不把半个 dict 透给客户端）。
- [x] **T2** 快照读不出再退 `<id>/rollout.jsonl`（经 `load_run_history`，仅 `EVENTS_ROLLOUT_ENABLED=true` 时有产），
      只认最后一条终态事件（`_ROLLOUT_TERMINAL`）；非终态 ⇒ `None`。
- [x] **T3** 两级都读不出 ⇒ `None`（端点据此回 404 `unknown_run`）；**不猜**：不按 prompt / 时间戳挑「看起来像的那条」。
- [x] **T4** 两级都以 `live=False` 返回；`running` 快照不被美化成终态（`status` 原样透出、`answer` 空）。
- [x] **T5** `run_id` 双守卫：`_RUN_ID_PATTERN`（`:48`，`^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$`）先拒非法 id，
      两道读侧各自再判 `is_relative_to(base.resolve())`（`:91` / `:183`）。
- [x] **T6** `run_detail_source(root)`（`:237`）包成 `RunDetailSource`；装配点 `cli/http.py:468`
      `detail=run_detail_source(workspace.root)`；端点侧经 `asyncio.to_thread` 调用（读盘不占事件循环）。
- [x] **T7** **本 entry 当轮落改**：为 `is_relative_to` 补一条**独立判据**
      `test_a_symlinked_snapshot_pointing_outside_is_refused`（软链把「id 合法但解析后越界」这条路造出来）。

**边界**：不改端点 / 服务层（82.1 的面）；不改 `RunSnapshot` 格式与 `SCHEMA_VERSION`；不引入「模糊匹配」「按时间挑最近」这类兜底。

## Code Map

| 落点 | 作用 | 规模（`git show --numstat eb18418b`） |
| --- | --- | --- |
| `src/heagent/cli/run_history.py` | `load_run_detail` 两级读侧 + `run_detail_source` + 双守卫 | +114 / −0 |
| `src/heagent/cli/http.py` | 装配点注入 `detail=run_detail_source(workspace.root)` | +4 / −2 |
| `tests/network/test_run_detail_endpoint.py`（盘上读侧段） | 6 例（本轮 +1 软链例 = 7 例） | 并入该文件 +429（82.1）与 +30（82.2 新增例） |

## Verification

### 1. 主判据（整份文件；本 entry 面 7 例）

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/network/test_run_detail_endpoint.py -q
...................                                                      [100%]
19 passed in 1.77s
```

本 entry 点名的 6 例 + 本轮新增 1 例：`test_a_completed_snapshot_is_read_from_disk` /
`test_a_failed_snapshot_keeps_its_error_and_no_answer` / `test_a_running_snapshot_is_not_dressed_up_as_finished` /
`test_the_rollout_is_the_fallback_when_the_snapshot_is_gone` / `test_an_unsafe_run_id_never_reaches_the_filesystem` /
`test_neither_snapshot_nor_rollout_means_unknown` / **`test_a_symlinked_snapshot_pointing_outside_is_refused`**（新增）。

### 2. 注入反证（脚本 `.heagent/tmp/Goal-5/82.2/inject.py`，宿主亲自跑）

```
[baseline] exit=0  19 passed in 1.74s
A: 去掉快照读侧的 is_relative_to 守卫: RED (ok)  restored_identical=True  [1 failed, 18 passed in 3.33s]
    FAILED tests/network/test_run_detail_endpoint.py::test_a_symlinked_snapshot_pointing_outside_is_refused
    restored run: exit=0  19 passed in 1.71s
B: 两级都读不出时改按「随便挑一条快照」模糊匹配: RED (ok)  restored_identical=True  [3 failed, 16 passed in 3.16s]
    FAILED tests/network/test_run_detail_endpoint.py::test_an_unsafe_run_id_never_reaches_the_filesystem
    FAILED tests/network/test_run_detail_endpoint.py::test_neither_snapshot_nor_rollout_means_unknown
    FAILED tests/network/test_run_detail_endpoint.py::test_a_symlinked_snapshot_pointing_outside_is_refused
    restored run: exit=0  19 passed in 1.78s
VERDICT: all injections caught
```

**第一次跑 A 时是绿的，如实记录**：票面写「① 删 `is_relative_to` 守卫 ⇒ 穿越例红」，实测
`GREEN (NO TEETH!)  18 passed` —— 因为穿越型 id（`../etc/passwd` / `a/b` / 空串 / `.hidden`）早在
`_RUN_ID_PATTERN` 那一步就被拒了，`is_relative_to` 在这批输入下**根本没被触发**。⇒ 当轮落改：新增软链例
（`runs/<id>.json` 指向工作区外的真文件），把「id 合法、解析后越界」这条路径造出来；补完之后同一个注入转红，
且复原逐字节一致。**票面 `verify` 的 ① 口径同批回写**（Step 06 重切，见 epic Notes 的
`Decision: 2026-12-01`（Step 07 落改））。

### 3. 相邻回归与静态门禁

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/network/test_run_detail_endpoint.py \
    tests/network/test_endpoint_security.py -q
111 passed in 2.09s
$ .heagent/tmp/py311-venv-linux/bin/python -m ruff check src/heagent/cli/run_history.py tests/network/test_run_detail_endpoint.py
All checks passed!
$ .heagent/tmp/py311-venv-linux/bin/python -m ruff format --check src/heagent/cli/run_history.py tests/network/test_run_detail_endpoint.py
2 files already formatted
```

### 4. 写集自证

`git status --porcelain` 里本 entry 的改动只有 `tests/network/test_run_detail_endpoint.py`（+30 行新例）；
`src/heagent/cli/run_history.py` 与 `src/heagent/cli/http.py` 零改动（实现已在 `eb18418b`）。

## Implementation Notes

- **为什么先快照后 rollout**：快照是「结论 + 答案 + 失败原因」的完整投影；rollout 只有事件流，答案是最后一条
  终态事件里捞出来的，且需要 `EVENTS_ROLLOUT_ENABLED=true` 才有产。先精确后粗粒度，能少一次读盘。
- **为什么快照走 `RunSnapshot.model_validate_json` 而不是 `json.loads`**：快照是**跨进程产物**（上一进程写的），
  字段漂移必须在这里显性失败并记 WARNING，而不是把半个 dict 塞进 `RunDetailResponse` 让客户端看到空答案。
- **为什么 `is_relative_to` 要单独判据**：`_RUN_ID_PATTERN` 只挡「id 里带 `/` 或 `.`」，挡不住「runs/ 里有一条
  指向外部的软链」—— 后者才是 `resolve()` + `is_relative_to` 存在的理由。没有软链例，这道守卫可以被整段删掉
  而全仓仍绿（实测）。
- **为什么不按 prompt / 时间戳匹配**：宁可让客户端重发一条 run，也不要把「另一条 run 的答案」当成它的答案 ——
  这是 epic Boundaries 里写死的一条。

## 收口审查（entry 级）

**审查方式**：`supervisor` 子会话无执行面（只吐未执行的 `<shell>` 伪块），按 E80-S07 / E81-S05 先例**宿主直审**
R1 / R2；取证即上面 `## Verification` 的实测原文。

### R1 规格对账

| 票面要求 | 交付证据 | 结论 |
| --- | --- | --- |
| 先快照后 rollout、两级 `live=false` | `run_history.py:190-235`；用例 `test_a_completed_snapshot_is_read_from_disk` / `test_the_rollout_is_the_fallback_when_the_snapshot_is_gone`（均断言 `live is False`） | 已交付 |
| 快照走 `RunSnapshot` 校验、失败记 WARNING | `run_history.py:206-214`（`model_validate_json` + `except (OSError, ValueError)` + `safe_log` WARNING） | 已交付 |
| 两处都读不出 ⇒ `None` | `test_neither_snapshot_nor_rollout_means_unknown`（注入 B 转红） | 已交付 |
| `running` 不被美化成终态 | `test_a_running_snapshot_is_not_dressed_up_as_finished` | 已交付 |
| 双守卫（正则 + `is_relative_to`） | `:48` / `:91` / `:183`；`test_an_unsafe_run_id_never_reaches_the_filesystem` + **新增软链例** | 已交付（软链例为本轮补） |
| 装配点注入 + `to_thread` | `cli/http.py:468`；`endpoints_run.py:120-127` | 已交付 |

### R2 守卫有牙

- 注入 A 首跑**没牙**（18 passed），落改补软链例后转红 ⇒ 这是「先信注入、再信判据」这条纪律的又一次实证。
- 注入 B 打红 3 例（含软链例）—— 与 A 不串红：A 只红软链例、B 红三例，说明「不猜」与「不越界」是两条独立不变量。

### 发现与去向

| # | 严重度 | 发现 | 去向 |
| --- | --- | --- | --- |
| M1 | Medium | 票面 verify 的注入反证 ①（「删 `is_relative_to` ⇒ 穿越例红」）在交付代码上**不成立** | 当轮落改：新增 `test_a_symlinked_snapshot_pointing_outside_is_refused` 给该守卫独立判据；票面 `verify` 同批回写（Step 06 重切 + epic Notes 记 Decision） |
| L1 | Low | 共享判据文件例数由 18 → 19，82.1 / 82.3 / 82.4 票面写死的例数随之漂移 | 当轮落改：四条 entry 的 `verify` 例数改为「时点 + 现数」（82.4 的 158 → 159），判据语义与点名用例未变 |

**结论：通过**（Critical 0 / High 0 / Medium 1 已落改 / Low 1 已落改）。
