---
ticket: 5
ref: 82.5
code: E82-S05
epic: epic-82-run-detail-recovery
risk: low
hitl: false
covers: ["R1", "R2"]
baseline_revision: 3484ad0dbed49b30936dbcd8071c3613dd0f72af
status: built
---

# E82-S05 · 名额 / 路由层 running / rollout 软链三条判据补齐

## Tasks & Acceptance

**立项来由（E82 收口三审镜头一 F2 / F3 / F5）**：epic `Done when` 有一句「`GET` 不占名额：已有在途 run 时
（`run_conflict` 窗口）详情端点照常 200」，但 `grep -n "in_flight\|inflight" tests/network/test_run_detail_endpoint.py`
**零命中**；`running` 三态只在 service 层有用例，路由层没有；rollout 读侧的 `is_relative_to` 也没有独立判据。
⇒ 把这三处补成可复跑用例（**不改生产代码**）。

- [x] **T1** 新增 `test_run_detail_takes_no_inflight_slot_and_reports_running_over_http`：服务配
      `max_inflight_runs=2`，第一条 run 挂起在途并占 1 枚名额 ⇒ GET 详情回 `200` + `status=running` +
      `live=true` + `answer` 为空，**随后再提交一条仍应 201**（GET 若吃掉一枚名额，这里会是 `run_conflict` 409）。
      一例同时补两条 Done when 条款。
- [x] **T2** 新增 `test_a_symlinked_rollout_dir_pointing_outside_is_refused`：`runs/<id>` **目录**软链到工作区外
      （里面有 `rollout.jsonl`）⇒ `load_run_detail` 回 `None`（第二级读侧的 `is_relative_to` 独立判据；
      平台不允许建软链则 `pytest.skip`）。
- [x] **T3** 注入反证三条真跑（脚本 `.heagent/tmp/Goal-5/82.5/inject.py`）：① 详情端点改成顺手 `start_run` 记账
      （占名额）⇒ T1 红；② 投影把 `live` 写死 `False` ⇒ T1 与其他两例红；③ 删 rollout 读侧 `is_relative_to` ⇒ T2 红。

**边界**：只动 `tests/network/test_run_detail_endpoint.py`；不改 `src/`（三次注入均逐字节复原）；
判据文件由 **19 → 21** 例。

## Code Map

| 落点 | 作用 | 规模 |
| --- | --- | --- |
| `tests/network/test_run_detail_endpoint.py` | 新增两例（名额/路由层 running、rollout 软链） | +50 / −1（含一条状态码订正） |

## Verification

### 1. 主判据

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/network/test_run_detail_endpoint.py -q
.....................                                                    [100%]
21 passed in 2.74s
```

### 2. 注入反证（宿主亲自跑）

```
[baseline] exit=0  21 passed in 2.48s
A: 详情端点顺手占一枚名额（改成 start_run 记账）: RED (ok)  restored_identical=True  [1 failed, 20 passed in 4.54s]
    FAILED tests/network/test_run_detail_endpoint.py::test_run_detail_takes_no_inflight_slot_and_reports_running_over_http
    restored run: exit=0  21 passed in 2.18s
B: 投影把 live 写死 False: RED (ok)  restored_identical=True  [3 failed, 18 passed in 3.72s]
    FAILED …::test_a_running_record_is_reported_without_an_answer
    FAILED …::test_a_completed_record_carries_the_final_answer
    FAILED …::test_run_detail_takes_no_inflight_slot_and_reports_running_over_http
    restored run: exit=0  21 passed in 2.24s
C: 删 rollout 读侧的 is_relative_to: RED (ok)  restored_identical=True  [1 failed, 20 passed in 4.16s]
    FAILED …::test_a_symlinked_rollout_dir_pointing_outside_is_refused
    restored run: exit=0  21 passed in 2.14s
VERDICT: all injections caught
```

- **A 是这条 entry 的核心**：它把「GET 不占名额」从叙述变成可观测 —— 注入让 GET 真占一枚名额，第二次提交
  立刻 409；此前这条约束**一条判据都没有**。
- **C** 与本 epic 82.2 的教训同源（删守卫不红）：现在第二级读侧也有自己的软链例。

### 3. 三份判据文件 + 静态门禁

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/network/test_endpoint_security.py \
    tests/test_web_api_console.py tests/network/test_run_detail_endpoint.py -q
161 passed, 5 skipped in 3.32s
$ .heagent/tmp/py311-venv-linux/bin/python -m ruff check tests/network/test_run_detail_endpoint.py
All checks passed!
$ .heagent/tmp/py311-venv-linux/bin/python -m ruff format --check tests/network/test_run_detail_endpoint.py
1 file already formatted
```

### 4. 写集自证

`git status --porcelain` 里本条只有 `tests/network/test_run_detail_endpoint.py` 与 plan；`src/` 零改动
（注入复原后 `sha256` 逐字节一致）。

## Implementation Notes

- **为什么名额设 2 而不是默认 1**：默认 1 时「GET 吃掉名额」与「第一条在途占着名额」不可区分 —— 两种情况下
  第二次提交都是 409。设 2 才有区分度：GET 不占 ⇒ 第二次 201；GET 占 ⇒ 第二次 409。
- **为什么先跑一次就红（201 vs 200）**：`POST /api/runs` 回 **201 Created**（不是 200），首版断言写 200 立刻失败 ⇒
  按实测订正。这类「状态码想当然」的错误在小用例里最容易被后续读者当成契约。
- **为什么软链例用目录而不是文件**：rollout 是 `<id>/rollout.jsonl`，越界路径必须由**目录**软链造出来；
  快照那条例用的是文件软链，两条正好覆盖两级读侧的不同形状。

## 收口审查（entry 级）

**审查方式**：`supervisor` 子会话无执行面 ⇒ 按 E80-S07 / E81-S05 先例**宿主直审** R1 / R2。

### R1 规格对账

| 票面要求 | 交付证据 | 结论 |
| --- | --- | --- |
| 名额 + 路由层 running 一例 | `test_run_detail_takes_no_inflight_slot_and_reports_running_over_http`；注入 A 转红 | 已交付 |
| rollout 软链一例 | `test_a_symlinked_rollout_dir_pointing_outside_is_refused`；注入 C 转红 | 已交付 |
| 三条注入全红 + 复原 | `## Verification` 第 2 段（`VERDICT: all injections caught`） | 已交付 |
| 不改生产代码 | `git status` 仅判据文件；注入复原 `sha256` 一致 | 已交付 |

### R2 守卫有牙

- 注入 A 只打红新例（其余 20 例绿）⇒ 名额条款有**专属**判据；注入 C 只打红 rollout 软链例 ⇒ 两级守卫各有牙。
- 注入 B 打红 3 例（含新例）说明 `live` 是横切语义，被多条用例共同咬住 —— 与「一条判据管一处」不同层级，
  不构成重复。

### 发现与去向

| # | 严重度 | 发现 | 去向 |
| --- | --- | --- | --- |
| L1 | Low | 首版把 `POST /api/runs` 的成功码写成 200（实为 201） | 当轮按实测订正（201），并在 `## Implementation Notes` 说明 |
| L2 | Low | 本条是三审升层追加的 entry（非 Step 06 原计划 4 条之一） | 已走 Step 06 重切（`[[entry]] id = 5`）+ epic Notes 记 Decision，`auto` 自动放行 |

**结论：通过**（Critical 0 / High 0 / Medium 0 / Low 2 均当轮处置）。
