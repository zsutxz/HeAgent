---
ticket: 1
ref: 81.1
code: E81-S01
epic: epic-81-auto-resume-hardening
risk: medium
hitl: false
covers: ["R6"]
baseline_revision: eaade6be8442703bf5414a7241cd7dcf7a96efce
status: built
---

# E81-S01 · 陈旧 running 收尾提前到 run 快照 prune 之前（A84）

## Tasks & Acceptance

改动清单（两处，均在写集内）：

- `src/heagent/agent/run_lifecycle.py::init_new_run`：三段维护动作顺序由
  `prune_ledger_once` → `prune_runs_once` → `close_stale_runs_once` 改为
  `prune_ledger_once` → `close_stale_runs_once`（拿到 `closed` 后**立即** `_schedule_auto_resume`）
  → `prune_runs_once`；三段原有注释与语义逐字保留，另加一段注释写明「先收尾再 prune：否则超保留期的
  陈旧 running 会被先删掉、拿不到清单」。
- `tests/test_run_store_stale_running.py::TestCloseStaleRunsOnce`：新增一例
  `test_sweep_before_prune_keeps_the_snapshot_alive`（`+1` 例，用例数 19 → 20）。

验收（映射 R6）：

| R6 分句 | 判据 |
| --- | --- |
| `close_stale_runs_once()` 先于 `prune_runs_once()` 求值 | 新用例走 `AgentLoop.run()` 的真实启动路径：注入反证（换回旧序）必须变红 |
| 同时满足「陈旧」与「超保留期」的 running 快照仍进清单 | 种子快照 `updated_at` 回拨 30 天（> 6h 阈值）+ `*.json` mtime 回拨 30 天（> 7d 保留期）⇒ `closed == [run_id]` |
| 在收尾后按下次 prune 回收 | 同一次启动里的 prune 不删它（文件仍在、`status` 已 `failed`）；再回拨一个保留期后新容器的 `prune_runs_once()` 返回 `1` 并删掉记录 |

不变量（本次刻意零改动）：`RunStore.close_stale_running` / `RunStore.prune` /
`EngineContainer.close_stale_runs_once` / `EngineContainer.prune_runs_once` 一行未动；两条日志文案
`Closed N stale running snapshots as FAILED (idle > Xh)` 与 `Run snapshots pruned N expired entries`
逐字未变；无新增配置键、无默认值改动、无新依赖。

## Code Map

- `src/heagent/agent/run_lifecycle.py::init_new_run`（`+5 -1`）
  - `:247` 删除原 `await loop.engine.prune_runs_once()`（原在三段之首）。
  - `:252-256` 新增顺序说明注释（A84 理由 + mtime 刷新为何让本次 prune 跳过它）。
  - `:257-260` `closed = await loop.engine.close_stale_runs_once()` + `if closed: _schedule_auto_resume(...)` 原样前移。
  - `:261` `await loop.engine.prune_runs_once()` 下移到收尾之后。
- `tests/test_run_store_stale_running.py::TestCloseStaleRunsOnce::test_sweep_before_prune_keeps_the_snapshot_alive`（净 **+56 −0**，单 hunk）
  - 复用既有 `_stale_ctx` / `_seed` / `_age` / `_StubProvider`，未改动任何既有用例的断言。
  - 用 `monkeypatch.setattr(store, "close_stale_running", _sweep_spy)` + `monkeypatch.setattr(store, "prune", _prune_spy)`
    包住底层两个动作（容器 `*_once` 只是薄委托）：同时记录**调用序**、收尾清单与 prune 删除数，行为不变。
  - 四条断言：① 清单 `== [run_id]`；② `order[:2] == ["sweep", "prune"]`（钉住「prune 仍在启动路径上」+ 顺序）；
    ③ 本次 prune 返回 `0` 且文件仍在、`status is FAILED`；④ 再回拨后新容器 `prune_runs_once() == 1` 且文件消失。
  - 前提自检两行：`time.time() - record.stat().st_mtime > 7 * 86_400`（prune 判据走真实时钟）与
    `idle > 6.0`（收尾判据走 `NOW`）⇒ 常量被改弱时用例会直接红，不会静默失效。

## Verification

全部命令在仓库根 `/workspace` 执行，解释器 `.heagent/tmp/py311-venv-linux/bin/python`。

1) 判据测试（改动后）

```text
$ python -m pytest tests/test_run_store_stale_running.py tests/test_auto_resume_scan.py -q
.......................................                                  [100%]
39 passed in 2.84s
```

用例数 +1 实测：`--collect-only` 逐文件 20（本文件，现）/ 19（`test_auto_resume_scan.py`，未变），
合计 39；`git show HEAD:tests/test_run_store_stale_running.py` 中 test def 计 19 ⇒ 本文件 19 → 20。

2) 注入反证（把 `prune_runs_once` 挪回 `prune_ledger_once` 之后、收尾之前）

```text
$ python -m pytest tests/test_run_store_stale_running.py -q -k test_sweep_before_prune
>       assert swept and swept[0] == [ctx.run_id]
E       AssertionError: assert ([[]] and [] == ['045e74e786f...2e17d71af031']
1 failed, 19 deselected in 3.70s
```

红因符合预期：旧序下种子快照先被 prune 删掉 ⇒ 收尾清单为空。复原后逐字节自证：

```text
$ python -c "filecmp.cmp('.heagent/tmp/run_lifecycle.good.py','src/heagent/agent/run_lifecycle.py', shallow=False)"
identical: True

$ git diff -- src/heagent/agent/run_lifecycle.py
（单一 hunk：删 1 行 prune 调用 + 加 5 行注释/调用，其余无差异）
```

3) 静态门

```text
$ python -m ruff check src/heagent/agent/run_lifecycle.py tests/test_run_store_stale_running.py
All checks passed!

$ python -m ruff format --check src/heagent/agent/run_lifecycle.py tests/test_run_store_stale_running.py
2 files already formatted

$ python -m mypy src/heagent/agent/run_lifecycle.py
Success: no issues found in 1 source file
```

4) 复原后复跑判据（确认反证未留在工作树）：`39 passed in 2.84s`（同上）。

## Implementation Notes

- **用例形态偏离票面一处**（更强，不是更弱）：票面写「在 `TestCloseStaleRunsOnce` 里直接调
  `close_stale_runs_once()` / `prune_runs_once()`」。首版就是这么写的，结果**注入反证不红**——
  手调两个 `*_once` 与 `init_new_run` 的调用序无关，用例只钉住了「收尾会刷 mtime」这一半语义。
  改为走 `AgentLoop.run()`（真实启动路径）+ `monkeypatch` 包住 `store.close_stale_running` 记清单，
  三条断言全部保留（①清单 ②首次 prune 不删 ③下次回收），且旧序下必红。
- **`prune_runs_once` 的进程内去重门**：`_runs_gate` 决定同容器二次调用恒返 0，故用例第 ③ 步用
  **新容器**（`EngineContainer(run_store=store, run_retention_days=7)`）触发真扫，返回 `1`
  （记录本体；`_enable_locks` 默认 False ⇒ 无 `.json.lock`，无产物目录）。
- **两条判据的时间基准**：`close_stale_running` 用真实 `datetime.now()`，`prune` 用真实
  `time.time()`；种子的 `updated_at` 与 mtime 都回拨 30 天，远离 6h / 7d 两条边界（既有 `_age`
  以模块常量 `NOW` 为基准，当前系统时钟 2026-11-29 下 `NOW - 720h` 早于 7 天 cutoff）。
- **`_schedule_auto_resume` 无副作用**：`effective_mode` 在 `run_auto_resume_enabled` 为假时归一化为
  `off`，`_schedule_auto_resume` 立即 `return None`（不构造扫描器、不碰 loop）⇒ 本用例不会残留后台任务。
- **未改 `tests/test_auto_resume_scan.py`**：该文件没有依赖「prune 先于 sweep」的用例，改序后仍全绿。
- 文档同步（`docs/frame/engine.md` 的先后关系成文、`open-items.md` A84 闭合）按票面归属 E81-S09，
  本票未碰任何 `docs/frame/*` 与 `docs/framework.md`。

## 收口审查（entry 级，只读子会话 + 宿主串行核验）

- 审查结论：**有条件通过**（R1 四分句交付真实、门禁可复现；初版守卫只覆盖「sweep 产出」一腿，第三腿与前提自检缺失）。
- 宿主亲自复跑注入反证（`.heagent/tmp/inject_e81.py`，一次性脚本）：换回旧序 ⇒ `1 failed`，复原 ⇒ `1 passed`，
  `sha256` 逐字节一致。
- 当轮落改 4 条（均在本 entry 边界内）：
  1. 补 `store.prune` spy + `order[:2] == ["sweep", "prune"]` ⇒ 钉住「prune 仍在启动路径上」与「②→③ 顺序」；
     复验注入「删掉 `prune_runs_once()` 调用」⇒ `1 failed`（初版此注入**仍绿**，审查发现 M1 属实）。
  2. 补两条前提自检（mtime 超 7d、idle 超 6h）⇒ 常量被改弱时不再静默失效（审查 M2）。
  3. 本 plan 的 Code Map 行数由 `+30 -14` 更正为净 `+56 −0`（审查 L1）。
  4. `run_lifecycle.py` 的 prune 行注释「同上去重」→「与 ledger 清理同去重门」（审查 L4，只改指代、日志串不动）。
- 未落改（升层或在案）：`if closed: _schedule_auto_resume(...)` 的端到端 wiring 无断言（E80 既有缺口，
  与 S02/S06 同面，交 epic 收口三审统一裁）；③ 用新容器代表「下一次 prune」与真实再次启动等价（plan 已记明，不改）。
- 落改后门禁：`pytest tests/test_run_store_stale_running.py tests/test_auto_resume_scan.py -q` = **39 passed**；
  `ruff check` / `ruff format --check` 两文件干净。
