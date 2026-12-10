---
title: "E85-S05 · `ledger` 列出 run 事实 + `cleanup` 路径围栏（epic 三审落改）"
ticket: 5
status: built
baseline_revision: "161598c0"
---

# E85-S05 · `ledger` 列出 run 事实 + `cleanup` 路径围栏（epic 三审落改）

## Intent

**问题**（epic 收口三审的三条命中）：

1. **High / 安全**：`cleanup --world <任意目录>` 没有路径围栏——实测 `cleanup --world /tmp/victim` 会把那个
   目录 `rmtree` 掉并打印 `VERDICT: CLEAN`。回收是破坏性动作，越界必须拒绝。
2. **Medium / 规格缺口**：epic `Done when` 第二条要求「`ledger` 能列出 commit / dirty 事实」，而 S04 交付的
   `ledger` 只探活 world 里声明的路径，run 事实一个字段都读不到。
3. **Medium / 文档不实**：`scripts/verify_world.py` 的头注释自称「骨架零第三方依赖也能跑」，但
   `_data_root()` 走 `WorkspacePaths`（依赖 pydantic）——不实的声明比没有声明更坏。

**做法**：① `cleanup` 增加 `<data_root>/tmp/verify/` 围栏（越界 ⇒ `UNVERIFIABLE(2)` 且**不动盘面**，父目录
自身也不许删）；② `ledger --run <run_id> [--runs-dir]` 只读 run 快照，逐条打印 `commits` 并给出
`dirty_files` / `base_head`；③ 头注释改成「不 import `heagent.config`（不解析四层优先级与 `.env`），但
`data_root` / `runs` 仍经 `WorkspacePaths`（需 pydantic）」。

## Boundaries & Constraints

**Always**

- `cleanup` 只许动 `<data_root>/tmp/verify/<run_id>`：`--root` 决定围栏基线；越界或等于父目录 ⇒ `2` 且不删。
- `ledger --run` **只读**：不建目录、不写、不做 Pydantic 反序列化（三个字段够了，校验交给 `engine.store`）。
- 快照缺失 / 不可解析 / `commits` 形状不合法 ⇒ `2 UNVERIFIABLE`（「没读到事实」不是「干净」）。
- 输出保持稳定行：`ledger: commit=<"<sha>\t<subject>">`（逐条）、`ledger: run=<id> commits=N dirty_files=<v>
  base_head=<sha|unset>`（汇总）、`[verify-world] VERDICT: …`（判定）。
- `dirty_files` 原样打印（可能是 `None`）：那是「未采集」，不许在这里被改写成 `0`。

**Never**

- 不改 world 面的既有语义（`create` / `doctor` / `ledger --world` 的输出与退出码）。
- 不给 `cleanup` 加「按声明路径删除」——声明路径是证据，回收只针对 world 目录。
- 不把 `--run` 与 `--run-id` 合并：前者是 run 快照 id，后者是 world id（帮助文本分别写清）。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
| --- | --- | --- | --- |
| 合法 world 回收 | `create` 出的 world + 同 `--root` | `cleanup: removed=<world>` + `VERDICT: CLEAN` | 退出码 0，目录消失 |
| 越界路径 | `--world /tmp/victim --root <tmp>` | `VERDICT: UNVERIFIABLE（拒绝回收世界外路径…）` | 退出码 2；目录与内容**原样保留** |
| 父目录自身 | `--world <data_root>/tmp/verify` | 同上（父目录不算某个 world） | 退出码 2 |
| 有快照的 run | `--run <id> --runs-dir <dir>` | 逐条 `ledger: commit=…` + `ledger: run=… commits=2 dirty_files=2 base_head=deadbeef` | 退出码 0 |
| 快照缺失 | `--run nope` | `VERDICT: UNVERIFIABLE（run 快照缺失或不可解析…）` | 退出码 2 |
| 快照 `commits` 形状坏 | `"commits": "x"` | 同上（`commits 形状不合法`） | 退出码 2 |

## Code Map

- `scripts/verify_world.py` —— 新增 `_runs_dir()`（`WorkspacePaths.runs`）、`_world_parent()` /
  `_within_world_parent()`（围栏）、`_cmd_run_facts()`（run 面）；`_cmd_ledger()` 按 `args.run` 分派；
  `cleanup` 与 `ledger` 子命令补 `--root` / `--run` / `--runs-dir` 帮助文本；头注释两处措辞订正。
- `tests/test_verify_world.py` —— 追加四例：越界拒删（含「目录与内容仍在」）、合法回收、`--run` 列出三字段、
  无快照 ⇒ 2。
- 只读参照：`src/heagent/engine/store.py::RunStore`（`WorkspacePaths.runs` 默认根）、
  `src/heagent/engine/vcs_state.py`（三字段语义：`dirty_files=None` = 未采集）。

## Tasks & Acceptance

| 任务 | 验收 |
| --- | --- |
| `cleanup` 围栏 | `test_cleanup_refuses_paths_outside_the_world_root`（越界 2 且 `keep.txt` 内容原样）/ `test_cleanup_removes_a_real_world`（合法 0，删后 `ledger` 2） |
| `ledger --run` | `test_ledger_run_lists_snapshot_facts`：两条 `ledger: commit=` + 汇总行三字段 + `CLEAN` |
| 无快照 / 坏形状 ⇒ 2 | `test_ledger_run_without_snapshot_is_unverifiable` + 形状分支（`_unverifiable` 单出口） |
| 头注释不实声明订正 | docstring 与 `_PROVIDER_KEY_ENVS` 注释都不再出现「零第三方依赖」 |

## Verification

基线（改前 `161598c0`）：`pytest tests/test_verify_world.py -q` = `3 passed`；`cleanup --world <普通目录>` = `0`
且目录被删（缺陷已复现）。

改后（宿主复跑）：

| 命令 | 结果 |
| --- | --- |
| `python -m pytest tests/test_verify_world.py -q` | `7 passed in 5.91s`（3 → 7：越界拒删 / 合法回收 / `--run` 三字段 / 无快照 ⇒ 2） |
| `python -m pytest tests/test_verify_world.py tests/test_docs_links.py -q` | `12 passed in 9.30s` |
| `python scripts/static_contract_check.py` | `VERDICT: PASS` |
| `python -m ruff check src tests scripts` | `All checks passed!` |
| `python -m ruff format --check scripts/verify_world.py tests/test_verify_world.py` | 两文件 already formatted |
| `python -m mypy src` | `Success: no issues found in 249 source files` |

## Implementation Notes

**围栏的边界条件。** `_within_world_parent()` 用 `relative_to()` + 「不等于父目录」两条：前者挡住 `../../etc`，
后者挡住「`cleanup --world <data_root>/tmp/verify` 把整个 verify 根端了」。顺序上围栏检查排在 `_load_manifest()`
**之前**——清单缺失时也绝不能先删后判（缺陷正是「没清单 ⇒ 直接 rmtree + CLEAN」）。

**为什么 `ledger --run` 不反序列化成 `RunSnapshot`。** 脚本的价值是「一条命令看一眼事实」，而 `RunSnapshot`
要求 `context` / `prompt` 齐全；运维手上的快照可能来自旧版本或半截写入，用 Pydantic 校验会把「字段可读」
退化成「整体不可读」。只取三个字段、形状不合法才判 2，信息量与鲁棒性都更好。

**`dirty_files` 原样打印。** `None` 表示「未采集」（非 git / 旧快照），在这里被改写成 `0` 会让
「没采集」看起来像「干净」——同一个三态坑，S02/S03 已各踩过一次面。

**与 S04 的关系。** 本条只加围栏与新子面，S04 的三档语义与输出形态不动；S04 plan 的 `## Verification` 仍成立
（3 例的判据未被改写，只是新增了 4 例）。

## Review Triage Log

**entry 级收口审查（宿主自做）。** `R1`：票面三条（cleanup 围栏 / `ledger --run` / 头注释订正）逐条对上实物；
`verify` 三条命令实测（7 passed / 越界 2 且目录仍在 / 汇总行三字段）。epic `Done when` 第二条至此由本条的
`ledger --run` 兑现（S04 只交了 world 面，见 epic 三审 R1）。

`R2` 守卫有牙（脚本 `.heagent/tmp/Goal-6/85.5/injections.py`，三注三红、复原转绿）：

| 注入 | 预期红判据 | 实测 |
| --- | --- | --- |
| `cleanup` 的围栏判断改成 `if False:` | 越界拒删用例 | `1 failed, 6 passed` |
| `ledger --run` 缺快照时返回 0 | 无快照用例 | `1 failed, 6 passed` |
| `ledger --run` 不打印提交行 | 三字段用例 | `1 failed, 6 passed` |
| 复原 | — | `7 passed` |

**Info（不落改）**：`--run-id`（world id）与 `--run`（run 快照 id）名字近似，帮助文本已分别写清；真要合并
命名会破坏 S04 已交付的 CLI 面，属「不值得的破坏性改名」。
