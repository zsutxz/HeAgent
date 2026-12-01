---
type: epic
code: E82
parent: brief
slug: epic-82-run-detail-recovery
covers: ["R1", "R2", "R3", "R4"]
sources: ["README.md", "docs/frame/network.md", "docs/frame/call-chains.md", "docs/errors.md", "docs/framework.md"]
after: []
risk: medium
refined: true
status: in-progress
---

# E82 · 单 run 只读详情端点与 run id 空间统一（断线恢复）

## Description

Web / APK 客户端断线后只有两条回路：`GET /api/runs/{run_id}/events` 的 SSE 事件流（要**保持连接**，
且要求记录还在进程内），或重发一次 prompt。前者在「服务端重启 / 记录被淘汰」时两头落空，后者会多跑
一次 run。本 epic 补一条**一次 GET 就能判断「还要不要等、答案是什么」**的只读面，并把 ack 的 `run_id`
与盘上产物（`.heagent/runs/<id>.json` / `<id>/rollout.jsonl`）统一成同一个 id —— 否则这条端点在最需要它
的场景（服务端重启后）永远 404。

- **只读详情模型**：`RunDetailResponse`（`run_id` / `status` / `answer` / `error` / `live`，
  `extra="forbid"`）住 `src/heagent/network/http_protocol.py:276`；`answer` 只在 `completed` 时非空
  （与 SSE `done` 同一截断口径 `clip_text`），失败 / 取消 / 超时把原因放 `error`，两种终态不混一个字段。
- **纯读投影**：`HttpRunService.run_detail()`（`src/heagent/network/http_server/service.py:171`）不建订阅、
  不占 in-flight / WS 名额、不写快照、不改 run 状态；原因从终态事件取（`_terminal_message`，
  `error_message` 只覆盖 `failed` 一路），事件已被缓冲淘汰时不编造原因、如实留空。
- **端点装配**：`endpoints_run.get_run`（`src/heagent/network/http_server/endpoints_run.py:118`）先取进程内
  记录；无记录时 `asyncio.to_thread(detail, run_id)` 走入口层注入的 `RunDetailSource`（`:32`，与
  `RunHistorySource` 同形态，读盘不占事件循环），两者都没有才回 404 `unknown_run`。新接缝 =
  `build_http_app(detail=…)` / `HttpServer(detail=…)`，装配点 `src/heagent/cli/http.py` 的 `detail=` 装配注入
  `run_detail_source(workspace.root)`。
- **盘上回填**（入口层 `src/heagent/cli/run_history.py:190` `load_run_detail`）：先读
  `.heagent/runs/<run_id>.json`（走 `RunSnapshot` 校验，字段漂移在此显性失败而不是把半个 dict 透给客户端），
  再退 `<run_id>/rollout.jsonl`（仅 `EVENTS_ROLLOUT_ENABLED=true`，只认终态事件）；两级都读不出回 `None`，
  **不按 prompt / 时间戳模糊匹配**「看起来像的那条」。run_id 拼进路径前过 `_RUN_ID_PATTERN`（`:48`）+
  `is_relative_to` 守卫 ⇒ 路径穿越在两级读侧都不可达。
- **id 空间统一**：`EngineContainer.create_run_context(run_id=…)`（`src/heagent/engine/container.py:463`）
  可**钉住**本次 id、`_build_loop(..., run_context=…)`（`src/heagent/cli/composition.py` 的 `run_context` 形参）透传给主 loop
  （cron loop 一律不接）、`HttpAgentHandler.new_loop(run_id=publisher.run_id)`
  （`src/heagent/cli/http_console.py:339`）用传输层记录 id 造上下文（`RunEventPublisher.run_id`，
  `network/http_server/records.py` 的只读访问器）⇒ ack 的 `run_id` 与 `.heagent/runs/<ack_id>.json`、
  `<ack_id>/rollout.jsonl` 是同一个 id。不传 `run_id` ⇒ 仍由 `RunContext` 生成 uuid4（CLI / GUI / 子 Agent
  全走这条，行为逐字不变）。
- **契约与文档同批**：`tests/fixtures/contract_baselines/transport_routes.json` 的 `route_count` 28→29、
  `public_exports.json`（新模型导出）、`exception_types.json`；
  `tests/network/test_endpoint_security.py` 的 `_HTTP_CASES` 补一条并改 `DELETE` 的 boundary 探针
  （`GET` 被注册后原「`GET → 405`」会假红）；`src/heagent/web/api-console.js` PRESETS 21→22 与
  `tests/test_web_api_console.py:298` 的计数；`README.md` 端点表、`docs/frame/network.md:33`、
  `docs/frame/call-chains.md` 路由图、`docs/framework.md:469`（§五 A35 行）、`docs/errors.md:87`
  （`unknown_run` 行）。

## Requirements

- **R1**（← 信封 R15）新增 `GET /api/runs/{run_id}` 只读详情：一次 GET 读到 `status` + 终态 `answer` / `error` + `live` 标记（`RunDetailResponse` 五键、`extra="forbid"`）；不建订阅、不占 in-flight / WS 名额、不写快照、不改 run 状态（来源：`network/http_protocol.py`、`network/http_server/service.py::run_detail`）
- **R2**（← 信封 R16）进程内无记录时按盘上产物回填：先 `.heagent/runs/<id>.json`（`RunSnapshot` 校验）再退 `<id>/rollout.jsonl`，标 `live=false`；两处都读不出回 404 `unknown_run`，**不按 prompt / 时间戳模糊匹配**；`run_id` 拼路径前过 `_RUN_ID_PATTERN` + `is_relative_to`（来源：`cli/run_history.py::load_run_detail`、`network/http_server/endpoints_run.py::get_run`）
- **R3**（← 信封 R17）run id 空间统一：ack 的 `run_id` 与 `.heagent/runs/<ack_id>.json` / `<ack_id>/rollout.jsonl` 是同一个 id；不传 `run_id` 时仍生成 uuid4，CLI / GUI / 子 Agent 行为逐字不变（来源：`engine/container.py::create_run_context`、`cli/http_console.py::new_loop`、`network/http_server/records.py::run_id`）
- **R4**（← 信封 R18）契约与文档同批：三份契约基线（`route_count` 28→29）、`test_endpoint_security` 的 `_HTTP_CASES` 与 `DELETE` boundary 探针、api-console PRESETS 21→22 与计数、README / `docs/frame/network.md` / `docs/frame/call-chains.md` / `docs/framework.md` §五 A35 行 / `docs/errors.md` 的 `unknown_run` 行（来源：工作树 diff + 161 passed / 5 skipped）

## Outcome

客户端断线（或服务端在两次请求之间重启）后用 ack 拿到的 `run_id` 发一次 `GET /api/runs/{run_id}`，就能
读到终态与答案，`live=false` 明示「这是盘上回填、不是进程内实时记录」；进程内记录还在时 `live=true`：
`running` 就去订阅事件流、终态就直接渲染，省掉「建连 → 立刻收到终态 → 关连」这一圈。两个 id 空间合并后，
「按 ack 的 id 查不到盘上快照也找不到 rollout」这一类断线恢复缺口不再存在；既有的 SSE / 提交 / 取消路径的
事件与状态契约零变化。

## Boundaries

- 详情端点**只读**：不建订阅、不占 in-flight / WS 名额、不写快照、不改变 run 状态、不触发续跑或取消。
- 响应**不含** prompt 原文、工具输出原文、绝对路径：字段封闭在 `RunDetailResponse` 的五个键
  （`extra="forbid"`），加字段必须过同一处模型。
- **不动 WS 帧与命令集**：`WsFrameType` / `WsCommand` 逐字不变（`run` / `projects` / `runs` 三条仍只在集合级
  端点 `/api/runs/ws` 有效），详情只走 HTTP `GET`，不新开 WS 命令
  （`tests/test_architecture_contracts.py::test_ws_endpoints_and_commands_stay_closed` 不动）。
- 不按 prompt / 时间戳模糊匹配「看起来像的那条 run」：两处读侧都读不出就 404，宁可让客户端重发。
- 不改 `RunSnapshot` 文件格式与 `SCHEMA_VERSION`；不给 `/api/runs` 列表加详情字段（列表契约不变）。

## 已知的 Done when

- 三态可判：进程内 `running` ⇒ `live=true` + `status=running` + `answer=""`；进程内终态 ⇒ `live=true` +
  `answer` 或 `error`；进程内无记录但盘上有快照 ⇒ `live=false` + 终态；两处都无 ⇒ 404 `unknown_run`。
- 非法 / 穿越型 `run_id` 回 404 而非 500，且读不到工作区之外的东西（`_RUN_ID_PATTERN` 与 `is_relative_to`
  两道守卫各有一例）。
- 提交一条 run ⇒ ack 的 `run_id` 能直接读到 `.heagent/runs/<ack_id>.json`；进程重启后同一条 `GET` 仍能读到
  终态（判据 `tests/network/test_run_detail_endpoint.py`）。
- `GET` 不占名额：已有在途 run 时（`run_conflict` 窗口）详情端点照常 200；`live=false` 的记录不进入
  in-flight 计数。
- `pytest tests/network/test_run_detail_endpoint.py tests/network/test_endpoint_security.py
  tests/test_web_api_console.py -q` 全绿（实测 161 passed / 5 skipped）；`scripts/contract_snapshot.py --check`
  三份基线全 OK（`route_count` = 29）。

## Notes

- `Decision: 2026-12-01`（Step 06 细化）**四条 entry 全部串行、不设 `parallel_group`**：`tests/network/test_run_detail_endpoint.py`（18 例）是 82.1 / 82.2 / 82.3 的共享写集，且三条判据都跑整份文件 ⇒ 并行必撞；`after` 链 = 1 → 2 → 3 → 4（82.4 收前三条的落点：`route_count` 与 PRESETS 计数只有端点与文档定型后才能定稿）。
- `Decision: 2026-12-01`（Step 06 细化）**E82 的代码已存在于工作树（未提交）**：四条 entry 的交付形态是「按 `write_set` 分四次提交 + 判据实跑收口」，不是从零实现 ⇒ `write_set` 必须列全（漏列等于漏提交），`verify` 一律写成可复跑命令。
- `Decision: 2026-12-01`（Step 06 细化）**同路径 `GET` 与 `DELETE` 的 boundary 探针必须换未注册方法**：实装取 `PUT`（`tests/network/test_endpoint_security.py`），`POST` 亦可；沿用 `GET` 会因新注册的 GET 变成 200/404 而假红。
- `Decision: 2026-12-01`（Step 07 落改，`auto` 自动放行 Step 06 重切）**共享判据文件的例数不写死**：
  `tests/network/test_run_detail_endpoint.py` 由 82.1 / 82.2 / 82.3 共同写入，82.2 为 `is_relative_to` 补一条软链例后
  由 18 → **19** 例（并以该例为 `is_relative_to` 的独立判据；票面原写「删守卫 ⇒ 穿越例红」实测不成立 ——
  穿越例由 `_RUN_ID_PATTERN` 守着）。四条 entry 的 `verify` 例数同批回写为「时点 + 现数」，判据语义与点名用例未变。
- `Decision: 2026-12-01`（E82 三审落改）**rollout 无终态行时详情面报 `cancelled`，不是 404**：
  `cli/run_history.load_run_history` 对「崩溃/中断导致 rollout 没有终态事件」会补一条合成的
  `RunEventKind.CANCELLED`（message = `history replay: the rollout ends without a terminal event`），
  `load_run_detail` 取最后一条即得该判定 —— 与 SSE 回放**同源同口径**（客户端在两条读侧看到一致结论），
  文案自证「这是无终态收尾」。⇒ R2 的「只认终态事件」按此细化：合成的那条就是终态事件。
- `Decision: 2026-12-01`（Step 06 细化）`RunDetailSource` 与 `RunHistorySource` **同形态**（`Callable[[str], Model | None]`），且只在「无进程内记录」时经 `asyncio.to_thread` 调用：盘上读不占事件循环，活记录不落盘读。
