---
type: retrospective
epic: epic-82-run-detail-recovery
code: E82
date: 2026-12-01
---

# E82 · 回顾（单 run 只读详情端点与 run id 空间统一）

## 交付了什么

- **只读详情端点** `GET /api/runs/{run_id}`：`RunDetailResponse` 五键（`extra="forbid"`）+ `HttpRunService.run_detail`
  纯读投影（不建订阅、不占名额、不写快照、不改状态），`answer` 与 SSE `done` 同 `clip_text` 口径，失败 / 取消 / 超时
  的原因从终态事件取。
- **盘上回填**：`cli/run_history.load_run_detail` 先快照（`RunSnapshot` 校验）后退 rollout（`EVENTS_ROLLOUT_ENABLED`），
  两级都标 `live=false`、都读不出回 404 `unknown_run`；`_RUN_ID_PATTERN` + `is_relative_to` 双守卫，两级各有独立判据
  （快照文件软链、rollout 目录软链）。
- **id 空间统一**：`create_run_context(run_id=…)` 可钉 id、`_build_loop(run_context=…)` 只给主 loop、
  `HttpAgentHandler.new_loop(run_id=publisher.run_id)` ⇒ ack 的 id 与 `.heagent/runs/<id>.json` / `<id>/rollout.jsonl`
  同一个；不传仍 uuid4（CLI / GUI / 子 Agent 零变化）。
- **契约与文档**：三份基线（`route_count` 29）、覆盖表补 GET 条目 + DELETE boundary 换 `PUT`、PRESETS 22、
  五处文档同批。
- **判据**：判据文件 21 例（含本轮升层补的 3 例）+ 三文件 161 passed / 5 skipped；11 条注入反证全部「红 → 逐字节复原 → 绿」。

## 做对了什么

- **「实现有、判据无」被当成缺陷处理**：三审镜头一指出 `Done when` 的「GET 不占名额」零用例，没有停在「实现是对的」，
  而是追加 E82-S05 把它变成可观测（名额设 2 才有区分度 —— 设 1 时两种失败不可区分）。
- **注入反证三次纠正了注入自身**：82.2（删 `is_relative_to` 首跑绿，因为穿越例被正则守着）、82.3（`setdefault` 是等价
  改写）、82.5（`POST` 成功码 201 而非 200）—— 都是「先怀疑注入 / 先看实测」这条纪律的实证。
- **文档与票面口径跟着实测走**：epic 的 158 → 161、三处行号漂移、rollout 无终态行报 `cancelled` 的口径，都补进
  Notes 的 `Decision`，不留在对话里。

## 哪里踩了坑

- **判据文件是共享写集**：82.2 加一例就让 82.1 / 82.3 / 82.4 票面写死的例数全部漂移 ⇒ 同批把四条 `verify` 改成
  「时点 + 现数」，并在 epic Notes 记 Decision（共享判据文件的例数不写死）。
- **epic 正文数字没人对账**：`R4` 的 `sources:` 与 `Done when` 都写着 158，四份 plan 却各自写 159 —— 只有三审镜头一
  把两份数字并排看才发现。⇒ 后续 epic 收口前应先跑一次「文档里的数字 vs 实跑」对账。
- **三镜头子会话不稳定**：镜头一成功（18 次迭代），镜头二 / 三都在 26 次处超限未回报 ⇒ 宿主手工补两镜头并在报告里
  记 gap，没有拿「跑了两个镜头」冒充三审。

## 下一轮要注意

- E82 / E83 都已收口（entry 全 `built`），剩下 **Step 08**：逐 epic 集成场景 + 跨 epic 端到端 + 质量门禁。
- 判据文件的例数现在是 **21**（一份）/ **161 passed / 5 skipped**（三份），后续引用别再写 19 / 158 / 159。

## 三审记录

| 镜头 | 结论 | 发现计数 | 落改去向 | 未闭合 |
| --- | --- | --- | --- | --- |
| 镜头一 · 规格对账（`bmad-code-review` 轴，子会话执行） | 通过 | 6（Low 3 / Info 3） | F1 epic 数字 158→161、F2+F3 追加 E82-S05、F4 记 Decision、F5 S05 第二条用例、F6 行号指针改指路 | **0** |
| 镜头二 · 不变量与守卫反脆弱（子会话超限 ⇒ 宿主手工） | 通过 | 2（Low 1 / Info 1） | F7 不采纳（500 比伪装 404 诚实）、F9 记 `code_review` 技能 gap | **0** |
| 镜头三 · 三镜头对抗（手工同形，技能不可用） | 通过 | 4（Low 2 / Info 2） | 见 `-review.md` 落改清单（无 Critical / High） | **0** |

**E82 收口判据**：五条 entry 全 `built`；每条发现都有层内去向；**未闭合 0**；11 条注入反证全部有牙；
三份判据文件 161 passed / 5 skipped；`contract_snapshot --check` 五份 `[OK]`。
