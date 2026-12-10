---
title: "E85-S01 · RunSnapshot 三字段 + 旧快照兼容"
ticket: 1
status: built
baseline_revision: dadb423afd59dcf3e545a0dba51e5732bc5a9b9b
---

# E85-S01 · `RunSnapshot` 三字段 + 旧快照兼容

## Tasks & Acceptance

| 任务 | 验收 |
| --- | --- |
| `src/heagent/engine/store.py`：`RunSnapshot` 新增 `commits: list[str] = Field(default_factory=list)` / `dirty_files: int \| None = None` / `base_head: str \| None = None`，每字段一行中文注释（语义 + 「默认值 ⇒ 旧快照兼容」），并同步模块 docstring 的字段清单 | 三个字段出现在 `RunSnapshot.model_fields`；必填字段集仍只有 `{context, prompt}`（既有守卫 `test_run_snapshot_requires_only_context_and_prompt` 绿） |
| `tests/test_run_commits.py`：① 只含原七字段的 JSON 能 `model_validate`，`commits == []` / `dirty_files is None` / `base_head is None` | 用例 `test_legacy_seven_field_json_validates_with_new_field_defaults` 通过 |
| `tests/test_run_commits.py`：② 三字段写入后 `model_dump` → `model_validate` 往返一致（参数化两档：有提交 + 2 个脏文件；干净 run = `[]` / `0`） | 用例 `test_fact_fields_survive_a_serialize_then_load_roundtrip` 两档通过；`dirty_files=0` 读回仍是 `0` 而不是 `None` |
| `tests/test_run_commits.py`：③ 有牙反证——三字段真在 `model_fields`（不是被 `extra=ignore` 吞掉）、形状不合法显性 `ValidationError`、默认 list 每实例独立 | 用例 `test_fact_fields_are_real_model_fields_and_validate_shapes` 通过 |
| 本 entry **不做**：采集逻辑（85.2 `engine/vcs_state.py`）、收尾接线（85.3 `agent/run_persist.py`）、`scripts/verify_world.py`（85.4） | `src/heagent/engine/store.py` 里没有任何 `subprocess` / git 调用；`agent/run_persist.py` 工作树无改动 |

## Verification

起点（改前，同一解释器 `/usr/local/bin/python` 3.11.18）：

| 命令 | 结果 |
| --- | --- |
| `git -c safe.directory=/workspace status --porcelain` | 空（工作树干净）；`git rev-parse HEAD` = `dadb423afd59dcf3e545a0dba51e5732bc5a9b9b` |
| `python -m pytest tests/test_auto_resume_contract.py tests/test_architecture_contracts.py -q` | `59 passed in 9.88s`（改动前的基线） |

改后（本 entry 的 verify + 交付前自检）：

| 命令 | 结果 |
| --- | --- |
| `python -m pytest tests/test_run_commits.py -q` | `4 passed in 1.28s` |
| `python -m pytest tests/test_architecture_contracts.py -q` | `43 passed in 9.20s` |
| `python -m ruff check src tests scripts` | `All checks passed!` |
| `python -m ruff format --check src/heagent/engine/store.py tests/test_run_commits.py` | `2 files already formatted` |
| `python -m mypy src` | `Success: no issues found in 248 source files` |
| `python -m pytest tests/test_run_tree.py tests/cli/test_runs_cmd.py tests/network/test_run_detail_endpoint.py tests/test_run_store_prune.py tests/test_run_store_stale_running.py tests/test_auto_resume_judge.py -q` | `120 passed in 3.92s`（快照读写的既有邻居面未回归） |
| `python -m pytest tests/test_auto_resume_contract.py -q` | `1 failed, 15 passed` —— 唯一红是 `test_legacy_snapshot_matches_the_current_v2_field_set`（夹具字段集 == `model_fields` 的相等性断言），成因与处置见「Implementation Notes · 已知冲突」；该文件不在本条 write_set |
| `python -m pytest tests/test_docs_links.py -q` | 绿（本 plan 落 `docs/` 后补跑，见交付报告） |

### entry 级收口审查后（宿主复跑，最终口径）

| 命令 | 结果 |
| --- | --- |
| `python -m pytest tests/test_auto_resume_contract.py tests/test_run_commits.py -q` | `20 passed` |
| `python -m pytest tests/test_architecture_contracts.py tests/test_docs_links.py -q` | `68 passed`（含上条合计口径见下） |
| `python -m ruff check src tests scripts` | All checks passed（修掉一处 SIM300） |
| `python -m ruff format --check src tests scripts examples` | 599 files already formatted |
| `python -m mypy src` | Success: 248 source files |

审查发现 2 条 Low + 4 条 Info，**全部当轮落改**：① 放宽成「子集」后丢了「夹具缺键」方向的牙 ⇒ 补
`set(payload) >= _LEGACY_SNAPSHOT_FIELDS`（并把七键与 run 事实三键抽成模块常量，注释写明加字段须同批扩）；
② run 事实三键字面量硬编码 ⇒ 抽常量 + 注释；③ `first.commits is not second.commits` 易被误读成「防共享可变默认」
⇒ 改成形态自检并点明真牙是 `model_fields` 检查；④ epic Notes 的反引号嵌套（渲染断裂）已改；⑤ `store.py` 注释
前向引用 `engine/vcs_state.py`（R2 落点）⇒ 保留，R2 收口时回核路径。

## Implementation Notes

**为什么三个字段都带默认值。** R1 的硬要求是「旧七字段快照仍可 `model_validate`」，而崩溃现场的
旧快照正是自动续跑唯一的输入（`test_run_snapshot_requires_only_context_and_prompt` 的结构前提）。
`commits` 用 `Field(default_factory=list)` 而非裸 `[]`：本仓房规如此，且意图不依赖框架细节（Pydantic v2
对可变默认也会深拷贝，但显式工厂让「每实例一份 list」在源码上就是可读的）。`dirty_files` / `base_head`
取 `None` 而不是 `0` / `""`：`None` 表示**未采集**（旧快照缺键 / 非 git / 采集失败，85.2 的失败口径），
`0` 表示**采集到了、确实干净**——三值语义必须保住，采集侧别把失败写成 0，否则 85.4 的 ledger 会把
「没采集」误报成「干净」。

**旧快照兼容的判据落在哪一行。**

- 正面：`tests/test_run_commits.py::test_legacy_seven_field_json_validates_with_new_field_defaults` 里
  `payload = _legacy_payload()` 之后的 `assert snapshot.commits == []` / `assert snapshot.dirty_files is None`
  / `assert snapshot.base_head is None`；`_legacy_payload()` 由现行模型造一份再剥掉新键并断言键集
  `== _LEGACY_FIELD_SET`，所以「旧七字段」口径由 `RunSnapshot` 自己派生，85.2 / 85.3 再加字段时这例会
  显性失效而不是悄悄退化成「现行快照」。
- 有牙：`test_fact_fields_are_real_model_fields_and_validate_shapes`——若三字段**没真加**，`extra` 默认
  `ignore` 会把 `commits` 键当垃圾吞掉，「旧快照能读」这条对空实现也恒真。故该例同时钉
  `name in RunSnapshot.model_fields` 与「形状不合法 ⇒ `ValidationError`」（`commits` 给字符串、
  `dirty_files` 给中文数字）。

**实现时注意到的点。**

- `RunStore.save` 走 `snapshot.model_dump(mode="json")`，`load` 走 `load_json_model(..., RunSnapshot)` ⇒
  新字段**零改动**自动落盘 / 回读；`checkpoint()` 的签名刻意不加这三个参数（本轮 run 内 checkpoint 写出的
  快照取默认，85.3 只在 `finish_run` 收尾路径采集一次），以免把采集语义渗进「写只读」的 checkpoint 契约。
- `store.py` 731 → 741 行（上限 1000）。`RunSnapshot` 的三字段注释里 `"<sha>\t<subject>"` 的 `\t` 是
  字面反斜杠 t（注释文本，不是转义字符串），与 85.4 ledger 的解析口径一致。

**已知冲突（跨 entry 的 write_set 缺口，本条未处置）。**
`tests/test_auto_resume_contract.py::test_legacy_snapshot_matches_the_current_v2_field_set`（:348）断言
`set(夹具键) == set(RunSnapshot.model_fields)`，而夹具 `tests/fixtures/run_snapshots/snapshot-v2-legacy.json`
（E80-S05）是**逐字保留的旧七字段快照 ⇒ 加字段后必红**（实测 `1 failed, 15 passed`）。这个文件既不在本条
write_set，也不在 85.3 的 write_set，但 85.3 的 verify 却要求 `pytest tests/test_auto_resume_contract.py -q`
绿 ⇒ 需要有人认领。最小修法有两条，倾向后者：

1. 给夹具补三键（`commits: []` / `dirty_files: null` / `base_head: null`）——最省事，但夹具就不再是
   「旧七字段快照」，「旧快照仍可读」的端到端承兑也随之失效；
2. 把该断言改成「夹具键集 **⊆** 现行字段集，且不含 80.x 的新 metadata 键」，把「旧七字段能读」的判据
   交给本条已交付的 `tests/test_run_commits.py` 承接——语义不退化，夹具保持历史形状。
