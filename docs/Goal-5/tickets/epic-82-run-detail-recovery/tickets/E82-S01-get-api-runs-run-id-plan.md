---
ticket: 1
ref: 82.1
code: E82-S01
epic: epic-82-run-detail-recovery
risk: medium
hitl: false
covers: ["R1"]
baseline_revision: eb18418b76367656401e4ad268a43ea348eb27d4
status: built
---

# E82-S01 · GET /api/runs/{run_id} 端点与纯读投影

## Tasks & Acceptance

映射到 epic 的 **R1**（← 信封 R15）：一次 `GET` 读到 `status` + 终态 `answer` / `error` + `live`，
且这条路径**只读**（不建订阅、不占名额、不写快照、不改 run 状态）。

**交付形态的实情**：本条代码已随提交 `eb18418b`（`feat(http): 新增 GET /api/runs/{run_id} 只读详情并统一
run id 空间`，23 文件 / +719 −28）合入 HEAD —— 那是用户裁决「先提交规划产物、再呈报 E82 代码」的产物。
所以本 entry 的交付 = **按 write_set 逐处核对已交付实现 + 实跑 verify 与注入反证 + 落本 plan**，不是从零实现
（`git status --porcelain` 里本 entry 的 write_set 零改动，见 `## Verification` 第 5 段）。

- [x] **T1** `RunDetailResponse`（`run_id` / `status` / `answer` / `error` / `live`，`extra="forbid"`）住
      `src/heagent/network/http_protocol.py:276`，并登记进 `__all__`（`:712`）。
- [x] **T2** `HttpRunService.run_detail()`（`src/heagent/network/http_server/service.py:171`）是**纯读投影**：
      只 `self._runs.get(run_id)` + 读 `record.outcome` / `record.error_message` / `record.events`，
      不建订阅、不占 in-flight / WS 名额、不写快照、不改 `record.status`。
- [x] **T3** `answer` 与 SSE `done` 同一截断口径 `clip_text(...)`，且只在 `status is RunStatus.COMPLETED`
      时非空（`service.py:190`）；其余终态把原因放 `error`。
- [x] **T4** 原因取自终态事件：`record.error_message` 只覆盖 `failed` 一路，其余（`cancelled` / `timed_out`）
      由 `_terminal_message(record)`（`service.py:198`）从 `record.events` 里最后一条终态事件取；事件已被
      缓冲淘汰时返回 `""`（如实留空，不编造）。
- [x] **T5** `endpoints_run.get_run`（`src/heagent/network/http_server/endpoints_run.py:118`）先取进程内记录；
      无记录且**未注入** `detail` 源时回 404 `HttpErrorCode.UNKNOWN_RUN`。
- [x] **T6** 新接缝贯通：`build_http_app(detail=…)`（`app.py:155`）→ `_run_endpoints(...)`（`app.py:227`）→
      `HttpServer(detail=…)`（`listener.py:71`，`self.detail = detail` `:83`）→ `build_http_app(..., detail=self.detail)`
      （`listener.py:107`）；入口层装配点 `src/heagent/cli/http.py:468` 注入 `run_detail_source(workspace.root)`。
- [x] **T7** `RunEventPublisher` 只读 `run_id` 访问器（`src/heagent/network/http_server/records.py:216`），
      供 82.3 把引擎侧的 id 钉成传输层记录 id；本条只交付访问器本身。
- [x] **T8** 判据 `tests/network/test_run_detail_endpoint.py` 全绿（18 例，本条面 7 例）。

**不做**（epic Boundaries 的硬约束）：不建订阅 / 不占 in-flight 与 WS 名额 / 不写快照 / 不改 run 状态 /
不按 prompt 或时间戳模糊匹配「看起来像的那条 run」/ 不动 `WsFrameType` 与 `WsCommand`（`run` / `projects` /
`runs` 仍只在集合级端点 `/api/runs/ws` 有效）/ 不改 `RunSnapshot` 文件格式与 `SCHEMA_VERSION` /
不给 `/api/runs` 列表加详情字段。

**票面数字笔误（如实记录，不改票面）**：`verify` 写「本 entry 面 = 端点 / 投影 9 例」但只点了 7 个用例名；
实测本条面 = 7 例（`test_run_detail_endpoint.py:72-180`），盘上读侧 6 例（82.2）、id 空间 5 例（82.3），
7 + 6 + 5 = 18 = 整份文件用例数。判据结论不受影响（整份 18 例全绿且点名的 7 例都在）。

## Code Map

| 落点 | 作用 | 规模（`git show --numstat eb18418b`） |
| --- | --- | --- |
| `src/heagent/network/http_protocol.py` | 新增 `RunDetailResponse`（五键、`extra="forbid"`）+ `__all__` 登记 | +24 / −0 |
| `src/heagent/network/http_server/service.py` | 新增 `HttpRunService.run_detail()` 与 `_terminal_message()` | +38 / −0 |
| `src/heagent/network/http_server/endpoints_run.py` | 新增 `RunDetailSource` 类型别名 + `get_run` 端点 | +21 / −4 |
| `src/heagent/network/http_server/app.py` | `build_http_app(detail=…)` 参数与透传 | +7 / −3 |
| `src/heagent/network/http_server/listener.py` | `HttpServer(detail=…)` 构造参数与透传 | +5 / −1 |
| `src/heagent/network/http_server/records.py` | `RunEventPublisher.run_id` 只读访问器（含 docstring 说明 id 空间） | +10 / −0 |
| `tests/network/test_run_detail_endpoint.py` | 新建判据文件（18 例，本条面 7 例） | +429 / −0 |

## Verification

### 1. 主判据（整份文件）

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/network/test_run_detail_endpoint.py -q
..................                                                       [100%]
18 passed in 2.37s
```

18 例的分布：端点 / 投影 7（`:72-180`）、盘上读侧 6（`:228-283`，归 82.2）、id 空间 5（`:291-402`，归 82.3）。
**时点说明**：82.2 为 `is_relative_to` 补了一条软链例后该文件变为 **19** 例（本 entry 的 7 例未变）；
19 例全绿的实测见 `E82-S02-disk-read-side-plan.md` 的 `## Verification`。
本条点名的 7 例逐条核对在册：`test_a_running_record_is_reported_without_an_answer`、
`test_a_completed_record_carries_the_final_answer`、`test_a_cancelled_record_reports_the_terminal_reason`、
`test_an_unknown_run_is_a_404_without_a_disk_source`、`test_the_disk_source_fills_in_after_the_record_is_gone`、
`test_the_disk_source_is_not_consulted_while_the_record_lives`、`test_run_detail_does_not_create_a_subscriber`。

### 2. 注入反证（脚本 `.heagent/tmp/Goal-5/82.1/inject.py`，宿主亲自跑）

```
$ .heagent/tmp/py311-venv-linux/bin/python .heagent/tmp/Goal-5/82.1/inject.py
[baseline] exit=0  18 passed in 1.70s
A: run_detail 顺手建订阅: RED (ok)  restored_identical=True  [1 failed, 17 passed in 3.69s]
    FAILED tests/network/test_run_detail_endpoint.py::test_run_detail_does_not_create_a_subscriber
    restored run: exit=0  18 passed in 2.56s
B: 投影里回写 record.status: RED (ok)  restored_identical=True  [2 failed, 16 passed in 4.57s]
    FAILED tests/network/test_run_detail_endpoint.py::test_a_running_record_is_reported_without_an_answer
    FAILED tests/network/test_run_detail_endpoint.py::test_a_cancelled_record_reports_the_terminal_reason
    restored run: exit=0  18 passed in 2.38s
VERDICT: all injections caught
```

- **A** 锚点 = `service.py` 的 `answer = record.outcome.answer if record.outcome is not None else ""`，
  注入 `record.try_add_subscriber(asyncio.Queue(), self.config.max_subscribers)` ⇒ 恰好打红订阅例
  （「只读」这条约束真的有用例咬住，且不是靠别的断言顺带覆盖）。
- **B** 锚点 = `        return RunDetailResponse(`，注入 `record.status = RunStatus.COMPLETED` ⇒ 打红 running 例
  与 cancelled 例 2 条 —— 断言的是「投影不改状态」，两条用例各自独立咬一处语义。
- 两次复原均 `restored_identical=True`（`sha256` 逐字节一致），复原后各跑一次仍 18 passed。

### 3. 相邻回归（端点安全覆盖表 + 架构契约）

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/network/test_endpoint_security.py tests/test_architecture_contracts.py -q
134 passed in 18.05s
```

### 4. 静态门禁

```
$ .heagent/tmp/py311-venv-linux/bin/python -m ruff check <本条 6 个源文件 + 判据文件>
All checks passed!
$ .heagent/tmp/py311-venv-linux/bin/python -m ruff format --check <同上 7 个文件>
7 files already formatted
$ .heagent/tmp/py311-venv-linux/bin/python -m mypy <本条 6 个源文件>
Success: no issues found in 6 source files
```

### 5. 写集自证

```
$ git -c safe.directory=/workspace status --porcelain
 M docs/Goal-5/progress.md
 M todo/solutions/T-20261130-8_客户端内置CA信任.md
 M todo/todo.md
```

本条 write_set 的 7 个路径**全部零改动**（代码已在 `eb18418b` 里），工作树上的三项都不属本条
（`progress.md` 是本轮 Step 07 的记账，`todo/` 两项按用户裁决「另属一题、不提交」）。

## Implementation Notes

- **为什么投影不建订阅**：断线恢复的第一个问题是「还要不要等」。若这条 GET 也走订阅面，客户端会拿到
  一条订阅额度却只用来读一个终态值 ⇒ 既浪费 `max_subscribers` 配额，也让「GET 详情」在高并发下退化成
  第二个瓶颈。用例 `test_run_detail_does_not_create_a_subscriber` 直接断言订阅集合不变（注入 A 验证它有牙）。
- **为什么 `answer` 与 `error` 分字段**：`answer` 只在 `completed` 时非空、失败 / 取消 / 超时把原因放
  `error`。合成一个 `message` 会让客户端无法区分「这是答案」还是「这是失败原因」，而不给半截答案
  （`clip_text` 截断）是为了让「终态即终稿」这句话成立。
- **为什么用 `_terminal_message` 而不是只读 `error_message`**：`error_message` 只有 `failed` 一路会写，
  `cancelled` / `timed_out` 的文案只在终态事件里。两条来源并存时先取 `error_message`（失败主因），
  没有再回退到事件；事件也被缓冲淘汰时返回空串 —— **不编造原因**是本条与 epic Boundaries 的共同要求。
- **为什么 `asyncio.to_thread` 只在「无进程内记录」时走**：活记录的投影是纯内存读、零 I/O；只有进程重启 /
  记录被淘汰之后才去碰盘（那是 82.2 的 `detail` 源）。把盘读放在事件循环里会阻塞同一 loop 上的在途 run。

## 收口审查（entry 级）

**审查方式**：按契约应起**只读子会话**做 R1（规格对账）+ R2（守卫有牙）。本轮两条子会话通道都不可用：
① 实现子会话在 `iterations: 26` 处超限失败（`Exceeded 25 iterations without final answer`），工作树只留下
注入脚本、未落 plan；② 只读审查子会话（`supervisor`）**没有执行面**（实测 `iterations=1` 只吐出未执行的
`<shell>` 伪块、无 stdout，三路下级同形复现）⇒ 它按纪律拒绝编造，判「未承兑」。
⇒ 按 E80-S07 / E81-S05 同先例，改由**宿主直审**两镜头并逐项附取证：plan 由宿主补齐、`## Verification` 第 1–5 段
全部是宿主亲自跑的原文，R2 的注入脚本也由宿主亲自执行（含复原后阳性控制）。

### R1 规格对账

| 票面要求 | 交付证据 | 结论 |
| --- | --- | --- |
| `RunDetailResponse` 五键 + `extra="forbid"` + 进 `__all__` | `http_protocol.py:276`（`model_config = ConfigDict(extra="forbid")`，五字段）、`:712` `__all__` | 已交付 |
| `run_detail` 纯读（不建订阅 / 不占名额 / 不写快照 / 不改状态） | `service.py:171-195` 全为内存读；注入 A / B 分别咬住「不建订阅」「不改状态」 | 已交付 |
| `answer` 与 `done` 同口径且非 `completed` 为空 | `service.py:190` `clip_text(answer) if record.status is RunStatus.COMPLETED else ""`；用例 `test_a_running_record_is_reported_without_an_answer` | 已交付 |
| 失败 / 取消 / 超时原因从终态事件取；缓冲淘汰时不编造 | `service.py:198-206` `_terminal_message` 反向扫 `record.events`，无命中返回 `""`；用例 `test_a_cancelled_record_reports_the_terminal_reason` | 已交付 |
| 无记录且无 `detail` 源 ⇒ 404 `unknown_run` | `endpoints_run.py:120-130`；用例 `test_an_unknown_run_is_a_404_without_a_disk_source` | 已交付 |
| 接缝 `build_http_app(detail=…)` / `HttpServer(detail=…)` 贯通 | `app.py:155/227`、`listener.py:71/83/107`、装配点 `cli/http.py:468` | 已交付 |
| `RunEventPublisher.run_id` 只读访问器 | `records.py:216-223`（只 `return self._record.run_id`，含 id 空间说明） | 已交付 |
| 判据 18 例全绿 + 注入转红 | `## Verification` 第 1–2 段实测 | 已交付 |

### R2 守卫有牙

- 注入 A / B 均「红 → 逐字节复原 → 绿」，且红的用例正是点名的两条语义（A → 订阅例；B → running 例
  + cancelled 例）⇒ 不是一条判据顺带覆盖两处。
- **阴性对照（互不串红）**：注入 A 只红 1 例（订阅例，running 例仍绿）；注入 B 红 2 例但订阅例仍绿 ⇒ 两例
  各自守自己的语义，不是同一条断言被两处触发。
- **阳性控制**：每条注入复原后各跑一次全量判据（`18 passed`），`restored_identical=True` 只说明字节还原，
  这条补跑才说明「还原后仍然全绿」。
- 「只断言 200 / 断言 `live` 字段」这类恒真断言不构成牙：本条的牙在「订阅集合前后不变」与「running 的
  `answer` 必须为空」两处，注入 B 顺带证明了后者（回写 `COMPLETED` 后 running 例立刻红）。

### 发现与去向

| # | 严重度 | 发现 | 去向 |
| --- | --- | --- | --- |
| L1 | Low | 票面 `verify` 写「本 entry 面 = 端点 / 投影 9 例」，实为 7 条点名用例（18 = 7 + 6 + 5） | 本 plan 如实记录（改票面属 Step 06 重切口径，不改；判据结论不受影响） |
| L2 | Low | 实现子会话超迭代上限，未落 plan | 宿主接手补齐（本 plan）并亲自复跑全部门禁，已在 `## 收口审查` 写明 |

**结论：通过**（Critical 0 / High 0 / Medium 0 / Low 2 均当轮处置）。本条未新增文档段落 ⇒ 端点 / 错误码 /
架构文档的同步归 82.4。
