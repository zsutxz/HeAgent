---
ticket: 4
ref: 82.4
code: E82-S04
epic: epic-82-run-detail-recovery
risk: low
hitl: false
covers: ["R4"]
baseline_revision: 3484ad0dbed49b30936dbcd8071c3613dd0f72af
status: built
---

# E82-S04 · 契约基线与文档 / 前端同批同步

> **时点说明（E82-S05 落改后）**：三份判据文件现为 **161 passed / 5 skipped**（82.4 收口时 159），
> 本 plan 里的 159 是当时的时点值。

## Tasks & Acceptance

映射到 epic 的 **R4**（← 信封 R18）：把 82.1–82.3 的新端点与 id 语义铺到契约面、前端预设与文档面。

- [x] **T1** 三份契约基线重生成：`transport_routes.json` 的 `route_count` **28 → 29**（`:61` 实测 `29`）、
      `public_exports.json` 收录 `RunDetailResponse`、`exception_types.json`。
- [x] **T2** `tests/network/test_endpoint_security.py` 的 `_HTTP_CASES` 补
      `("http", ("GET",), "/api/runs/{run_id}")`（`:198`，boundary = `POST` 405、malformed = 未知 id 404 `unknown_run`），
      并把同路径 `DELETE` 那条（`:202`）的 boundary 探针由 `GET` 换成 **`PUT`** —— `GET` 被注册后原「`GET → 405`」
      会变成 200/404 而假红。
- [x] **T3** `src/heagent/web/api-console.js` 的 `PRESETS` 21 → **22**（`:24-27` 新增 `GET /api/runs/{run_id}`），
      与 `tests/test_web_api_console.py::test_preset_count_is_pinned` 的钉住计数（`:298`，`== 22`）同批。
- [x] **T4** 文档五处：`README.md`（端点表所在段）、`docs/frame/network.md:33`（运行 API 行）、
      `docs/frame/call-chains.md`（路由图）、`docs/framework.md:469`（§五 A35 行）、`docs/errors.md:87`
      （`unknown_run` 行）。

**边界**：不改 `HttpErrorCode` 的既有码值；不动 WS 帧 / 命令集契约；基线与覆盖表必须**双向严格相等**
（多一条少一条都红）。

## Code Map

| 落点 | 作用 | 规模（`git show --numstat eb18418b`） |
| --- | --- | --- |
| `tests/fixtures/contract_baselines/transport_routes.json` | `route_count` 28 → 29（含新路由条目） | +14 / −2 |
| `tests/fixtures/contract_baselines/public_exports.json` | 收录 `RunDetailResponse` | +2 / −0 |
| `tests/fixtures/contract_baselines/exception_types.json` | 新增模型派生的一条 | +7 / −0 |
| `tests/network/test_endpoint_security.py` | 补 GET 覆盖条目 + DELETE 的 boundary 换 `PUT` | +7 / −4 |
| `src/heagent/web/api-console.js` | `PRESETS` 21 → 22 | +1 / −0 |
| `tests/test_web_api_console.py` | 钉住计数 21 → 22 | +2 / −2 |
| `README.md` / `docs/frame/network.md` / `docs/frame/call-chains.md` / `docs/framework.md` / `docs/errors.md` | 端点 / 错误码 / 路由图 / 台账行同步 | +1 / −0、+2 / −2、+2 / −0、+2 / −0、+2 / −2（见 `git show --numstat`） |

## Verification

### 1. 三份判据文件 + 契约基线

```
$ .heagent/tmp/py311-venv-linux/bin/python -m pytest tests/network/test_endpoint_security.py \
    tests/test_web_api_console.py tests/network/test_run_detail_endpoint.py -q
....................................................................ssss [ 87%]
s...................                                                     [100%]
159 passed, 5 skipped in 2.69s

$ .heagent/tmp/py311-venv-linux/bin/python scripts/contract_snapshot.py --check
[OK] public (public_exports.json)
[OK] routes (transport_routes.json)
[OK] exceptions (exception_types.json)
[OK] transport_errors (transport_errors.json)
[OK] error_codes (error_codes.json)
```

`route_count` 实测：

```
$ grep -n "route_count" tests/fixtures/contract_baselines/transport_routes.json
61:  "route_count": 29,
```

### 2. 注入反证（脚本 `.heagent/tmp/Goal-5/82.4/inject.py`，宿主亲自跑）

```
[baseline] exit=0  159 passed, 5 skipped in 2.78s
A: 删掉 _HTTP_CASES 的 GET /api/runs/{run_id} 条目: RED (ok)  restored_identical=True  [1 failed, 155 passed, 5 skipped in 5.00s]
    FAILED tests/network/test_endpoint_security.py::test_coverage_table_equals_the_transport_route_baseline
    restored run: exit=0  159 passed, 5 skipped in 2.83s
B: DELETE 的 boundary 探针换回 GET（新注册的 GET 会 200/404 假红）: RED (ok)  restored_identical=True  [1 failed, 158 passed, 5 skipped in 5.75s]
    FAILED tests/network/test_endpoint_security.py::test_http_route_enforces_its_authorization_boundary[route_key2]
    restored run: exit=0  159 passed, 5 skipped in 3.02s
C: PRESETS 加一条但不改钉住的计数: RED (ok)  restored_identical=True  [3 failed, 156 passed, 5 skipped in 4.05s]
    FAILED tests/test_web_api_console.py::TestPresets::test_every_api_path_literal_matches_a_backend_route
    FAILED tests/test_web_api_console.py::TestPresets::test_presets_cover_exactly_the_backend_routes
    FAILED tests/test_web_api_console.py::TestPresets::test_preset_count_is_pinned
    restored run: exit=0  159 passed, 5 skipped in 2.81s
VERDICT: all injections caught
```

- **A** 证明覆盖表与基线路由集合是**双向严格相等**（少一条就红），不是「只要我列的都存在」。
- **B** 证明当初把 `GET` 换成 `PUT` 不是洁癖：`GET` 被注册后 `405` 断言必假红。
- **C** 三条判据同时红（字面路径要对得上后端路由 / 覆盖集合相等 / 计数钉死）⇒ 前端预设不是「加个按钮」的事。

### 3. 文档面

```
$ grep -n "api/runs/{run_id}" README.md docs/frame/network.md docs/frame/call-chains.md | wc -l
（三份文档均有命中；`docs/frame/network.md:33` 的运行 API 行完整描述只读详情语义）
$ grep -n "A35" docs/framework.md | head -1
469:| HTTP 会话/事件无持久化（2026-11-18 A35 部分改判） | …另有 `GET /api/runs/<id>`（只读详情…标 `live=false`）…
$ grep -n "unknown_run" docs/errors.md | head -1
87:| `unknown_run` | 404 | 没有该 `run_id` | …（`GET /api/runs/{id}` 还会再查盘上快照与 rollout，那些也没有才是未知）…
```

### 4. 写集自证

本条 11 个 write_set 路径的改动**全部已在 `eb18418b`**；`git status --porcelain` 零残留（注入两次复原，
`sha256` 前后一致）。

## Implementation Notes

- **为什么 `DELETE` 的 boundary 探针必须换 `PUT`**：boundary 探针的语义是「同一路径上**未注册**的方法应回 405」。
  `GET` 一旦注册，同一路径的 `GET` 就变成 200/404，原断言从「方法不允许」变成「别的东西」⇒ 假红（注 B 实测）。
- **为什么前端预设也要钉三条**：`api-console.js` 的 `PRESETS` 是**手抄**的后端路由清单，天然会漂移。三条判据分别
  管「字面路径真实存在」「集合与后端相等」「数量钉死」，任一条都能拦住「加了按钮但后端没这路由」。
- **为什么 `exception_types.json` 也会变**：新增 `RunDetailResponse` 属于公开模型 ⇒ 异常/公开导出基线由机器派生
  重生成（与 80.3 同类）。

## 收口审查（entry 级）

**审查方式**：`supervisor` 子会话无执行面 ⇒ 按 E80-S07 / E81-S05 先例**宿主直审** R1 / R2，取证即上面实测原文。

### R1 规格对账

| 票面要求 | 交付证据 | 结论 |
| --- | --- | --- |
| `route_count` 28 → 29、三份基线 | `transport_routes.json:61` = 29；`contract_snapshot --check` 五份 `[OK]` | 已交付 |
| `_HTTP_CASES` 补 GET 条目 | `test_endpoint_security.py:198`；注入 A 转红 | 已交付 |
| `DELETE` 的 boundary 换 `PUT` | `:202`；注入 B 转红 | 已交付 |
| PRESETS 22 + 计数钉死 | `api-console.js:24-27`、`test_web_api_console.py:298`；注入 C 三例转红 | 已交付 |
| 文档五处 | `README.md` / `docs/frame/network.md:33` / `docs/frame/call-chains.md` / `docs/framework.md:469` / `docs/errors.md:87` 逐处 grep 命中 | 已交付 |

### R2 守卫有牙

- 三条注入分别打红**三个不同判据族**（覆盖表双向相等 / 授权边界 405 / 预设三条），无重叠 ⇒ 每条都独立成立。
- 复原为逐字节（`sha256` 前后一致），复原后各跑一次 159 passed / 5 skipped（阳性控制）。

### 发现与去向

| # | 严重度 | 发现 | 去向 |
| --- | --- | --- | --- |
| Info-1 | Info | 本条判据例数与 82.2 新增的软链例相关（159 而非票面原写的 158） | 已在 82.2 轮把票面改写成「时点 + 现数」，本 plan 记 159 |

**结论：通过**（Critical 0 / High 0 / Medium 0 / Low 0 / Info 1）。
