---
type: review
epic: epic-82-run-detail-recovery
code: E82
date: 2026-12-01
review_loop_iteration: 1
---

# E82 · 收口三审（单 run 只读详情端点与 run id 空间统一）

## 范围

- **改动面**：实现全在 `eb18418b`（23 文件 / +719 −28）；本轮 Step 07 的交付是四份 plan + 一条升层 entry（82.5）。
- **判据来源**：epic `R1–R4` / `Outcome` / `Boundaries` / `Done when`；四份 plan 的 `## Verification`；票面 `verify`。
- **技能名**：`R1` = `bmad-code-review` 轴（子会话执行成功）；`R2` / `R3` = 子会话两次 `Exceeded 25 iterations`
  **未回报** ⇒ 宿主按同形手工执行（不伪造结论，gap 如实记录）；`R3` 的 `code_review` 技能在 `skill_list` 中
  **不存在**（只有 `bmad-code-review`），按契约记 gap 并手工三镜头执行。
- **实跑命令**（宿主与 R1 子会话各自跑过，数字一致）：

| # | 命令 | 结果 |
| --- | --- | --- |
| 1 | `pytest tests/network/test_run_detail_endpoint.py -q` | **21 passed**（S05 后） |
| 2 | `pytest tests/network/test_endpoint_security.py tests/test_web_api_console.py tests/network/test_run_detail_endpoint.py -q` | **161 passed / 5 skipped** |
| 3 | `pytest tests/test_agent_loop.py -q` | **54 passed** |
| 4 | `scripts/contract_snapshot.py --check` | 五份 `[OK]`；`route_count = 29` |
| 5 | 注入反证（`.heagent/tmp/Goal-5/{82.1,82.2,82.3,82.4,82.5}/inject.py`） | 11 条注入全部 `RED (ok)` + 逐字节复原 |

## 镜头一 · 规格对账

| Epic 要求 | 代码 | 用例 | 结论 |
| --- | --- | --- | --- |
| **R1** 端点 + 五键模型（`extra="forbid"`） | `http_protocol.py:276-297`、`__all__:712`、路由 `app.py:233` | 端点族 7 例 | 真交付 |
| R1-a 不建订阅 | `service.py:171-198`（纯内存读） | `test_run_detail_does_not_create_a_subscriber`；注入（82.1 B）转红 | 真交付 |
| R1-b **不占名额 / running 路由三态** | 实现成立 | **原无用例** ⇒ **82.5 补** `test_run_detail_takes_no_inflight_slot_and_reports_running_over_http`（注入 A 转红） | 已补齐 |
| R1-c `answer` 仅 completed、原因从终态事件取 | `service.py:196` / `:200-205` | cancelled / running 两例 | 真交付 |
| **R2** 两级回填 `live=false` / 404 `unknown_run` / 不猜 | `cli/run_history.py:190-235`、`endpoints_run.py:118-127` | 盘上读侧 7 例（含两条软链） | 真交付 |
| R2-a 双守卫（正则 + `is_relative_to`，两级各一） | `:48` / `:91` / `:183` | 正则 1 例 + 快照软链 1 例 + **82.5 补** rollout 软链 1 例 | 已补齐 |
| **R3** ack id ≡ 盘上文件名；不传仍 uuid4 | `container.py:463-515`、`composition.py:99/167`、`http_console.py:279/339` | id 空间 5 例（含真跑 `AgentLoop.run` 落快照） | 真交付 |
| **R4** 三基线 + 覆盖表 + PRESETS + 五处文档 | `transport_routes.json:61`=29、`_HTTP_CASES`、`api-console.js:24-27` | 覆盖表双向相等 + 预设三条 + `contract_snapshot --check` | 真交付 |
| Done when · 三态可判 | — | running（82.5 路由层） / 终态 / 盘上 `live=false` / 404 四态齐 | 真交付 |
| Done when · GET 不占名额 | — | 82.5 名额例（名额 2：GET 后仍能再提交） | 已补齐 |
| Done when · 三份测试全绿 + `--check` | — | 161 passed / 5 skipped、五份 `[OK]`、`route_count=29` | 真交付 |

**plan 数字 vs 实跑**：四份 plan 的 19 / 159 / 29 / 22 与实跑**逐项一致**；唯一不一致的是 **epic 正文字面**
（两处 `158 passed`）⇒ 已订正为 161（F1）。

## 镜头二 · 不变量与守卫反脆弱

**只读不变量**（`service.py:171-198`）：`_runs.get` → `outcome` / `error_message` / `events` 三处纯读，无
`try_add_subscriber`、无名额计数、无 `write_text`、无 `record.status =`。注入（82.1 A/B）分别咬住「建订阅」
「改状态」。

**泄露面**：`RunDetailResponse` 五键 + `extra="forbid"`（`http_protocol.py:294`）；投影只填
`run_id` / `status`（由 `clip_text` 截断的 `answer` / `error`）/ `live`，**不含 prompt 原文、工具输出、绝对路径**
（`service.py:188-194`）；盘上回填侧同样只取 `final_answer` / `error` / 终态事件文案。

**404 / 500 边界**：非法与穿越型 id ⇒ `_RUN_ID_PATTERN` / `is_relative_to` ⇒ `None` ⇒ 404 `unknown_run`
（实测 `test_an_unsafe_run_id_never_reaches_the_filesystem`）；坏快照 ⇒ `except (OSError, ValueError)` + WARNING
再退 rollout；rollout 读失败 ⇒ `except OSError` + WARNING 返 `None`。
**唯一未兜的点**：`endpoints_run.get_run` 的 `await asyncio.to_thread(detail, run_id)` **没有 try/except**，
`detail` 抛非 `OSError/ValueError` 异常时会 500。判定 **Low 不采纳**：那属「入口层自己写的来源出错」，
500 比伪装成 404 更诚实；把未知异常吞成「run 不存在」会让客户端重发一条已经存在的 run。

**契约面双向性**（贴原文）：

```python
def test_coverage_table_equals_the_transport_route_baseline() -> None:
    """覆盖表与基线路由集合**相等**：新增路由不补用例即红（缺一即红，多一也红）。"""
    covered = set(_HTTP_CASES) | set(_WS_CASES)
    assert covered == _baseline_route_keys()
```

⇒ 是**集合相等**（双向），不是子集；注入 A（82.4 删条目）实测转红。

**恒真断言扫描**：逐条看过新增/改动的用例，没有「只断言 200」或「只断言字段存在」的守卫 —— 每条都钉了
`live` / `status` / `answer` / `error` 的具体值或集合关系（`calls == []`、`subscriber_count == 0`、
`covered == baseline`）。

**注入反证表（11 条，全红且逐字节复原）**：

| entry | 注入 | 红点 |
| --- | --- | --- |
| 82.1 | A 投影建订阅 / B 回写 `record.status` | 订阅例 / running + cancelled 例 |
| 82.2 | A 删快照侧 `is_relative_to` / B 改模糊匹配 | 软链例（补例后）/ 三例 |
| 82.3 | A `__call__` 改回无参 `new_loop()` / B 容器忽略钉 id | 入口例 / 容器两例 |
| 82.4 | A 删覆盖表条目 / B boundary 探针换回 `GET` / C PRESETS 加条不改计数 | 双向相等 / 授权边界 / 预设三例 |
| 82.5 | A GET 占名额 / B `live` 写死 `False` / C 删 rollout 侧 `is_relative_to` | 名额例 / 三例 / rollout 软链例 |

## 镜头三 · 三镜头对抗（手工，`code_review` 技能不可用 ⇒ gap 已记）

至少 10 条怀疑面逐条查证：

| # | 怀疑面 | 结论 | 严重度 |
| --- | --- | --- | --- |
| S3-1 | 同一 `run_id` 两次提交会冲突？ | 不会：id 取自**本次记录的** `run_id`，每次提交新记录；`new_loop(run_id=…)` 全仓只有一个调用点（`http_console.py:339`） | 无问题 |
| S3-2 | 子 Agent 继承父 engine，会不会被父 `run_id` 污染？ | 不会：钉 id 只在 HTTP 入口；子 Agent 走 `create_run_context(parent_run_id=…)`，不传 `run_id` ⇒ 仍 uuid4（`test_create_run_context_keeps_generating_ids_when_not_pinned`） | 无问题 |
| S3-3 | `to_thread` 里抛异常 → 500 | 成立，但属诚实失败（见镜头二）；**不采纳** | Low |
| S3-4 | 坏快照被静默成 404，误导客户端 | 有 WARNING（`run detail: unreadable snapshot`），客户端看到 `unknown_run` = 「服务端没有这条」；与「盘上也没有」不可区分 —— 属**已知折衷**，记 Info | Info |
| S3-5 | 契约基线跟着代码一起改 ⇒ 守卫空转 | 有 `test_assembled_http_app_registers_the_baseline_routes`（装配面 == 基线）+ 双向相等；但基线由 `--write` 派生 ⇒ 只能防「少补用例」，防不了「一起改」。记 Info（本仓既有形态） | Info |
| S3-6 | 前端 PRESETS 的 `{run_id}` 会被原样发出去？ | 不会：`applyPreset` 只**填路径**，遇到未消费占位符会提示「请把 {run_id} 换成真实 id 再发送」（`api-console.js:196-200`） | 无问题 |
| S3-7 | 老快照（v2 无新字段）仍可读？ | 可：`RunSnapshot` 字段有默认，`load_run_detail` 只取 `final_answer` / `error`；`test_a_completed_snapshot_is_read_from_disk` 用的就是最小快照 | 无问题 |
| S3-8 | rollout 无终态行 ⇒ 详情面报什么？ | `load_run_history` 合成一条 `CANCELLED`（文案自证），详情面因此报 `cancelled` 而非 404 ⇒ 已在 epic Notes 记 `Decision`（F4） | Low（已落改文档） |
| S3-9 | 详情端点与 SSE 订阅争名额？ | 不争：详情不建订阅（82.1 注入）+ 不占 in-flight（82.5 注入） | 无问题 |
| S3-10 | 文档与代码不一致？ | `network.md:33`（不建订阅/不占名额/`live=false`/404）、`errors.md:87`（`unknown_run` 三种来源）、`README.md` 均与实现一致 | 无问题 |
| S3-11 | epic 正文的判据数字 / 行号指针陈旧 | 两处 `158` vs 实测 161、三处行号漂移（`composition.py:96`→形参、`http.py:466`→`detail=`、`records.py:215`→访问器）⇒ 已订正 | Low（已落改） |

## 落改清单

| # | 严重度 | 发现 | 去向 |
| --- | --- | --- | --- |
| F1 | Low | epic 正文两处 `158 passed / 5 skipped`（实测 161） | 已落改：订正为 161 |
| F2 | **Medium** | `Done when` 的「GET 不占名额」**零用例**（`grep in_flight` 0 命中）⇒ 改坏不会被任何判据拦住 | **追加 entry E82-S05**（Step 06 重切 + epic Notes Decision）：名额例 + 路由层 running 例，注入 A 转红 |
| F3 | Low | 路由层没有 `running` 三态用例（只在 service 层） | 并入 F2 同一条用例（一次 200 = `status=running` + `live=true` + 空答案） |
| F4 | Low | rollout 无终态行时详情面报 `cancelled`（合成事件），epic 未写明口径 | 已落改：epic Notes 记 `Decision: 2026-12-01`（R2「只认终态事件」按此细化） |
| F5 | Low | rollout 读侧 `is_relative_to` 无用例（与 82.2 同源教训） | 已落改：E82-S05 的第二条用例（目录软链），注入 C 转红 |
| F6 | Info | epic Description 三处行号指针漂移 | 已落改：改为按形参 / 函数名指路 |
| F7 | Low | `get_run` 未兜 `to_thread` 的非预期异常（→ 500） | **不采纳**：500 比伪装 404 诚实；`load_run_detail` 已兜 `OSError` / `ValueError` / rollout 读失败 |
| F8 | Info | 契约基线由脚本 `--write` 派生 ⇒ 防不了「代码与基线一起改」 | 不处置：本仓既有形态，已有装配面 == 基线 + 双向相等两道网 |
| F9 | Info | `code_review` 技能不可用 ⇒ 镜头三手工执行 | 已记 gap（本报告「范围」段） |

## 结论

| 镜头 | 结论 | 发现计数 | 落改去向 | 未闭合 |
| --- | --- | --- | --- | --- |
| 镜头一 · 规格对账 | 通过（R1–R4 全部真交付；两条判据空白已由 S05 补齐） | 6（Low 3 / Info 3） | 5 落改（F1/F2/F3/F4/F5/F6） | **0** |
| 镜头二 · 不变量与守卫反脆弱 | 通过（11 条注入全红、契约面双向、无恒真断言） | 2（Low 1 / Info 1） | 1 不采纳（F7）、1 记录（F9） | **0** |
| 镜头三 · 三镜头对抗 | 通过（11 条怀疑面逐条查证，无 Critical/High） | 4（Low 2 / Info 2） | 见落改清单 | **0** |

**总体：E82 收口通过（未闭合 0）**。五条 entry 全 `built`；`R1–R4` 与 `Done when` 逐条可对账；11 条注入反证全部
有牙；本轮新增 82.5 把三处「实现有、判据无」的空白补成可复跑用例。
