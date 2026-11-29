---
ticket: 1
ref: 80.1
code: E80-S01
epic: epic-80-crash-auto-resume
risk: medium
hitl: false
covers: ["R1", "R3"]
baseline_revision: 17f4ac5aaff3fd708d1fdf9b95277a9e394cc9e9
status: built
---

# E80-S01 · sweep 返回形态改为收尾清单（list[str]）

## Intent

<frozen-after-approval>

`EngineContainer.close_stale_runs_once()` 返回本次收尾的 `run_id` 清单（发现序、去重、不含历史已 FAILED）；写 FAILED / 删心跳 / 日志文案逐字零变化；`_runs_stale_closed` 单闸仍在容器内 ⇒ 二次调用或另一进程仍得 `[]`。同批把 `tests/test_run_store_stale_running.py` 的 4 处计数断言改成清单断言。

</frozen-after-approval>

## Boundaries & Constraints

**Always**

- 只写两个文件：`src/heagent/engine/container.py`、`tests/test_run_store_stale_running.py`。
- 返回清单必须满足三条口径：**只含本次收尾**（历史已 FAILED 不在内）、**发现序**（= `RunStore.list_runs()` 遍历序）、**去重**（单次遍历同一 `run_id` 只追加一次）。
- 短路（`self._runs_stale_closed` 为真 / `run_stale_idle_hours <= 0`）与异常分支一律返回空清单 `[]`。
- 单闸 `_runs_stale_closed` **仍住 `EngineContainer`**（:303-305 位置不动）⇒ 同进程二次调用返 `[]`。
- 逐字零变化清单：`RunStore.close_stale_running`（写 FAILED、`updated_at` 回填、`error` 文案、逐条 WARNING）不动；容器内汇总日志 `"Closed %d stale running snapshots as FAILED (idle > %sh)"` 仍用 `len(closed)`、字面量不动；异常日志 `"Stale running sweep failed (%s: %s); skipping"` 不动。
- 测试改动只做「计数断言 → 清单断言」等价替换，**用例数不变**（19 例），不新增/删除用例。

**Never**

- 不改 `src/heagent/agent/run_lifecycle.py`（属 80.3 写集）；该调用点今天丢弃返回值，故 $80.1$ 无需它配合（见 Implementation Notes）。
- 不改 `src/heagent/config/*`、`.env.example`、`docs/frame/*`、`tests/test_config_catalog.py`（本批另一条并行 lane 的写集）。
- 不碰 `tests/test_architecture_contracts.py` 与 `docs/framework.md`；不动模块规模表等派生文档数字（交宿主批末统一重算）。
- 不改快照文件格式 / `SCHEMA_VERSION`，不做工具级幂等白名单，不碰 HTTP / WS 暴露面。
- `engine/` 不得导入 `heagent.agent`，新代码不得引入 resume / 续跑语义字样（AD-80-2）；判定与扫描属 agent 层（80.3）。

## Plan

1. 核调用点：`grep -rn "close_stale_runs_once" src/ tests/` ⇒ src 内唯一调用点 `agent/run_lifecycle.py:171`，写法 `await loop.engine.close_stale_runs_once()`，**既不判真也不做算术**（纯副作用调用）⇒ 返回形态拓宽对它零影响，不需要改该文件。
2. 改 `EngineContainer.close_stale_runs_once` 签名 `-> int` → `-> list[str]`：三处返回点（短路 / 异常 / 成功）分别由 `0` / `0` / `len(closed)` 改为 `[]` / `[]` / `closed`；汇总日志与异常日志字面量原样保留。
3. 重写方法 docstring（中文）：说明返回形态改为「本次收尾清单」的**理由**（收尾当场已写 FAILED + 删心跳，事后无法从盘上重判本次扫到谁）、三条清单口径、短路与故障返 `[]`、单闸位置不变。
4. 测试 4 处断言改清单断言：`== 1` → `== [ctx.run_id]`（发现序单元素）、三处 `== 0` → `== []`。
5. 顺手把 `test_loop_triggers_at_run_start` 里的 monkeypatch 替身 `_spy() -> int: return 0` 改为 `-> list[str]: return []`（纯类型诚实，不改判据）。
6. 跑判据测试 + 周边回归 + `ruff check` / `ruff format --check` / `mypy`（仅改动文件）。

## Tasks & Acceptance

- [x] T1 `grep -rn "close_stale_runs_once" src/ tests/` 核调用点 ⇒ src 唯一调用点丢弃返回值，无需改 `run_lifecycle.py`。
- [x] T2 签名与三处返回点改 `list[str]`：container.py:295（签名）、:317（短路 `[]`）、:325（异常 `[]`）、:330（成功 `return closed`）。
- [x] T3 docstring 重写（`src/heagent/engine/container.py:296-317`）：理由 + 三条清单口径 + 短路/故障 `[]` + 单闸位置。
- [x] T4 `tests/test_run_store_stale_running.py:292` → `== [ctx.run_id]`；`:294`、`:304`、`:333` → `== []`。
- [x] T5 `tests/test_run_store_stale_running.py:344` 替身注解改 `-> list[str]`。
- [x] T6 判据测试与门禁实跑通过（见 Verification 数字）。

**Acceptance（对应 entry verify）**

- **AC1**（R1）判据文件 19 例全绿；收尾集合、日志行、终态与 `error` 文案零变化 ⇒ 等价为「`RunStore.close_stale_running` 未被改动 + 容器内日志字面量 diff 为空」。
- **AC2**（R3）`close_stale_runs_once()` 的返回值即本次收尾 `run_id` 清单，agent 层可据此决定后续处置、不必二次扫盘。
- **AC3** 同进程二次调用返 `[]`（`test_sweeps_then_dedupes` 第二断言）；清单三条口径（发现序 / 去重 / 不含历史已 FAILED）由同例的「2 条陈旧 running + 1 条已 FAILED」种子一次钉住。
- **AC4** 用例数不变：改动前 19 例、改动后 19 例。

## Verification

| 命令 | 期望 / 实测 |
| --- | --- |
| `.heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_run_store_stale_running.py -q` | 19 passed（实测 `19 passed in 3.11s`） |
| `.heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_run_store_prune.py tests/test_cli_http_lifecycle.py -q` | 45 passed（同构维护动作 + HTTP 生命周期回归，实测 `45 passed in 40.77s`） |
| `.heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_architecture_contracts.py -q` | 42 passed（依赖方向守卫，实测 `42 passed in 10.30s`） |
| `.heagent/tmp/py311-venv-linux/bin/python -m ruff check src/heagent/engine/container.py tests/test_run_store_stale_running.py` | `All checks passed!` |
| `... ruff format --check <同两文件>` | `2 files already formatted` |
| `... mypy src/heagent/engine/container.py` | `Success: no issues found in 1 source file` |
| `grep -n "close_stale_runs_once" tests/test_run_store_stale_running.py` | 恰 4 处断言（:292/:294/:304/:333）+ 1 处 docstring + 1 处 monkeypatch |

## Implementation Notes

**实现要点**

- 返回形态是**纯传递**：`closed` 由 `RunStore.close_stale_running` 按 `list_runs()` 遍历序逐条 `append` 得到（store.py:289 `closed.append(run_id)`），容器原样返回即满足「发现序 + 去重（单次遍历）+ 不含历史 FAILED（判据要求 `status == RUNNING`）」。刻意不加二次去重/排序：加了就与「发现序」冲突，且掩盖 store 侧的重复 bug。
- 短路与异常分支的空清单必须是新建 `[]`（不是共享常量），避免调用方偶发原地修改污染后续调用。
- 汇总日志仍用 `len(closed)`：日志文案逐字不变（INV-1），故不能改成 `len(closed)` 之外的任何写法。
- 今天唯一 src 调用点 `agent/run_lifecycle.py:171` 是裸 `await`、丢弃返回值 ⇒ 拓宽返回形态**零兼容成本**；80.3 会把它改成消费清单（接线 `/api/`-无关的后台投递），本 entry 不动那行。

**自测结论**

- 判据文件 19 例全绿；`ruff check` / `ruff format --check` / `mypy`（container.py）干净；架构守卫 42 例全绿（`engine/` 未新增对 `agent/` 的导入，未引入 resume 语义）。
- 用例数前后一致（19），4 处计数断言已全部改为清单断言。

**留给 80.3 的那一半**

- `src/heagent/agent/run_lifecycle.py:171` 的裸 `await` 需要改成 `closed = await loop.engine.close_stale_runs_once()` 并把清单交给 agent 层扫描器（默认关 ⇒ 清单仍被丢弃，行为与今天逐字一致）。
- 本 entry 未新增端到端用例覆盖「清单 → 续跑投递」，属 80.3 / 80.4 的 verify 面。

## 收口审查（entry 级，2026-11-29）

只读审读子会话按 R1（规格对账）+ R2（守卫有牙）各查一遍，宿主串行执行注入反证与落改。

**R1 规格对账结论**：entry 的 11 条可验断言全部落地，`verify` 客观成立（4 处断言行号 :292/:294/:304/:333 逐行对得上、用例数 19 → 19、实测 19 passed）。无 Critical / High。

**当轮落改（L1–L3，均在 write_set 内）**：把 `test_sweeps_then_dedupes` 的单 run 种子换成「2 条陈旧 running + 1 条已 FAILED」，并加 `caplog` 断言汇总 INFO 文案 —— 于是「发现序」「去重」「不含历史已 FAILED」「汇总日志逐字不变」四条此前只有结构保证、没有判据的声明全部有牙（用例数仍 19）。

**R2 注入反证表（宿主实跑，复原后逐字节回到基线）**

| 注入 | 期望 | 实测 |
| --- | --- | --- |
| `container.py:330` `return closed` → `return []` | `:292` 那条红 | `1 failed, 18 passed`（红在 `test_sweeps_then_dedupes`） |
| 顺序反转 `return list(reversed(closed))` | 发现序断言红 | `1 failed, 18 passed` |
| 重复两次 `return closed + closed` | 去重断言红 | `1 failed, 18 passed` |
| 汇总 INFO 文案改写为 `"Closed %d stale snapshots (idle > %sh)"` | 文案逐字断言红 | `1 failed, 18 passed` |
| 全部复原后 | 19 passed | `19 passed` |

注入/复原均用「内存中保留原文 → 写盘 → 跑测 → 写回原文」，复原后 `git diff` 的 sha256 与注入前逐字节相同。

**未落改项与去向**

- **M1（Medium）· 「另一进程仍得 `[]`」是措辞 overclaim**：串行成立（另一进程启动时该快照已 FAILED ⇒ `store.py:260` 跳过），并发窗口不成立（收尾路径无跨进程锁），而 AD-80-6 已把「跨进程单一执行者」降级为 gap。Intent 段已冻结、不属本 story 写集，故不改冻结段，**去向 = 80.6 的 `_bmad-output/open-items.md` 两条 gap（含跨进程双跑）**，本行即为其口径依据。
- **L4 · plan 行号漂移**：T2 已按实测校正为 `:317 / :325 / :330`。
