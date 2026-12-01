---
type: integration-report
epic: epic-82-run-detail-recovery
code: E82
date: 2026-12-01
---

# E82 · 系统集成报告（单 run 只读详情 + run id 空间统一）

## 集成场景（逐条：命令 + 观察结果）

### I1 主路径 · 提交 → 详情三态 → 终态答案

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/network/test_run_detail_endpoint.py -q
.....................                                                    [100%]
21 passed in 2.74s
```

覆盖：进程内 `running` ⇒ `live=true` + `answer=""`（含路由层一条新例）/ `completed` ⇒ 截断后的 `answer` /
`cancelled` ⇒ 原因在 `error` / 无记录无来源 ⇒ 404 `unknown_run`。

### I2 盘上回填两级（快照 → rollout）+ 双守卫

```
$ … -m pytest tests/network/test_run_detail_endpoint.py -q -k "snapshot or rollout or unsafe or neither"
9 passed, 12 deselected
```

观察：快照优先（`live=false`）；快照被清后 roll out 兜底；`running` 快照不被美化成终态；
非法 id 4 例 + **快照文件软链** + **rollout 目录软链** 各一例，两级读侧都拒绝越界。

### I3 id 空间统一（ack id ≡ `.heagent/runs/<id>.json`）

```
$ … -m pytest tests/network/test_run_detail_endpoint.py -q -k "engine_adopts or create_run_context or new_loop or build_loop or http_handler"
5 passed, 16 deselected
$ … -m pytest tests/test_agent_loop.py -q
54 passed in 3.51s
```

观察：`test_the_engine_adopts_the_pinned_run_id` 真跑 `AgentLoop.run` ⇒ `runs/pinned-run-id.json` 落盘；
不传 id 仍 uuid4（32 位）；主路径 54 例不回归。

### I4 契约与前端面

```
$ … -m pytest tests/network/test_endpoint_security.py tests/test_web_api_console.py tests/network/test_run_detail_endpoint.py -q
161 passed, 5 skipped in 3.32s
$ … scripts/contract_snapshot.py --check
[OK] public / routes / exceptions / transport_errors / error_codes
```

`route_count` = 29；覆盖表与基线路由集合**双向相等**；`PRESETS` 22 且三条判据（字面路径 / 集合相等 / 计数）齐全。

### I5 失败与恢复路径

| 场景 | 期望 | 实测 |
| --- | --- | --- |
| 未知 id（无记录、盘上也无） | 404 `unknown_run` | 通过（`test_an_unknown_run_is_a_404_without_a_disk_source`） |
| 非法 / 穿越型 id | 404，不触盘 | 通过（正则 4 例 + 两级软链各 1 例） |
| 坏快照（JSON 损坏） | WARNING 后退 rollout，不 500 | 通过（`except (OSError, ValueError)` + `safe_log`） |
| 名额满（`run_conflict` 窗口） | 详情仍 200 | 通过（E82-S05 名额例，名额设 2） |

## 本 epic 的集成缺陷与修复

| # | 级别 | 现象 | 根因 | 处置 |
| --- | --- | --- | --- | --- |
| X1 | **High（已修）** | `tests/test_web_api_console.py::TestApiConsoleProbe::test_presets_only_fill_the_form` 在 node 可用时红：`assert 22 == 21` | `eb18418b` 把 `PRESETS` 21 → 22，只同步了 `test_preset_count_is_pinned`（22）**没有**同步这条探针用例（仍钉 21）；票面 82.4 写「`tests/test_web_api_console.py` 的计数同批」但没说有两处 | 已修：`tests/test_web_api_console.py:363` 21 → 22（该断言自带的提示就是「改动须同步两条用例」）；`pytest tests/test_web_api_console.py -q` ⇒ **53 passed** |
| X2 | Low（不修） | `test_auto_resume_claim.py::test_two_processes_resume_the_run_exactly_once` 在全量并发下偶发红 | 双真子进程 + 共享锁根的时序；单跑与 `verify_baseline` 均 `clean（两边全绿）` ⇒ 非回归 | 记入 Step 08 报告的「已知偶发」；不改测试 |

## 结论

E82 五个集成场景全部通过；一条 High 级集成缺陷（前端预设计数两处只改了一处）**已在本步修复并复跑**；
判据面 21 例 / 三文件 161 passed / 5 skipped；契约五份 `[OK]`；`route_count = 29`。
