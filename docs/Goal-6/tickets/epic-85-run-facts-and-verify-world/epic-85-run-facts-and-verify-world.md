---
type: epic
code: E85
parent: brief
slug: epic-85-run-facts-and-verify-world
covers: ["R2", "R4", "R10", "R11"]
sources: [
  "docs/Goal-6/architecture-sandcastle-adoption/architecture-sandcastle-adoption.md","todo/solutions/T-20261130-5_外部参考借鉴清单.md", "docs/Goal-6/step-03-analyze-requirements/report.md", "src/heagent/engine/store.py", "scripts/verify_baseline.py"]
after: ["epic-84-container-git-metadata"]
risk: medium
refined: true
status: done
---

# E85 · P6 run 快照 commits/dirty_files + P7 verify_world.py 四子命令与残留台账三档

## Description

run 快照能回答「这次 run 改了什么、提交了什么」（commits 取 base_head..HEAD，dirty_files 计工作树未提交改动，非 git 或采集失败写确定性空值且只 WARNING 不阻断收尾，旧快照缺键仍可反序列化）；同时新增 scripts/verify_world.py 的 create/doctor/ledger/cleanup 四子命令，world 落 <data_root>/tmp/verify/<run_id>/（不在容器挂载面内），ledger 复用既有 VERDICT 词汇并给 CLEAN / LEAK / UNVERIFIABLE 三档退出码 0/1/2，无 key 时 UNVERIFIABLE + exit 2 绝不 exit 0。P7 只交骨架，不跑真 provider。

## Outcome

run 事实可核：事后一条命令说清一次 run 的文件事实，ledger 成为 P2 的落点，无 key 时不假装成功。

## Done when（已知）

- [ ] 新快照带三个 run 事实字段（`commits` / `dirty_files` / `base_head`）、旧快照（无该键）仍可读且按空处理
- [ ] verify_world.py 四子命令可调，ledger 能列出 commit / dirty 事实
- [ ] 无 key 场景输出 UNVERIFIABLE 且 exit 2；人为留容器 ⇒ exit 1 且点名

## Boundaries

- 不跑真 provider（无 key 时不 exit 0）
- 不复制 doctor 的诊断职责，只做 run 级事实审计
- 不动 scripts/verify_baseline.py 的 VERDICT 判读

## Notes

- Decision: 2026-12-10 Step 06 重切（`/loop auto` 自动放行）—— E85-S01 的 `write_set` 追加 `tests/test_auto_resume_contract.py`。 依据：该文件的 `test_legacy_snapshot_matches_the_current_v2_field_set` 断言「旧快照夹具字段集 == `RunSnapshot.model_fields`」，R1 加三字段后必然失配（实测 `1 failed, 15 passed`）；修法是把相等放宽成「子集 + 三键必须缺席」（旧快照承兑的正是「缺键取默认」），属实现必然触达的判据面，原声明漏列。`description` / `verify` / `covers` / `after` / 表序与 R1–R4 逐字不动。

- Decision: 2026-12-10 Step 06 重切（`/loop auto` 自动放行）—— E85-S02 的 `write_set` 追加 `tests/test_architecture_contracts.py` / `docs/frame/layout.md` / `docs/frame/engine.md`。依据：R2 明令新模块落 `engine/vcs_state.py`，而 `test_engine_layout_is_pinned` 把 `engine/` 平铺模块清单钉成字面量表（实测 `vcs_state` ≠ `workflow_events` 必红），其 docstring 同时要求同步 `docs/frame/layout.md` 目录树；`docs/frame/engine.md` 模块表另有一行「其余七个模块」会失真。三处均属实现必然触达的判据 / 文档面，原声明漏列。`description` / `verify` / `covers` / `after` / 表序与 R1–R4 逐字不动。

- Decision: 2026-12-10 Step 06 重切（第三次，`/loop auto` 自动放行）—— E85-S03 的 `write_set` 追加 `src/heagent/engine/vcs_state.py`。依据：收尾采集需要区间左端（run 起点 HEAD），而把整份 `collect_vcs_state` 放到 `start_run_record` 会让每次 run 起点多付一次 `status --porcelain`（本仓在 9p 挂载上实测 1.2 s），连带 `tests/test_agent_loop.py` 三条 `wait_for(timeout=2)` 用例超时；故新增 `current_head()` 单命令特化（`rev-parse` 实测 0.02 s）供起点使用，采集器仍是唯一失败姿态出口。`description` / `verify` / `covers` / `after` / 表序与 R1–R4 逐字不动。

- Decision: 2026-12-10 Step 06 重切（第四次，`/loop auto` 自动放行）—— ① 追加 entry 85.5（`ledger --run` 列出 run 事实 + `cleanup` 路径围栏），依据 = epic 收口三审的 R1 缺口（`Done when` 第二条「ledger 能列出 commit / dirty 事实」未交付）与 R2/R3 命中的安全缺口（`cleanup --world <任意目录>` 可 rmtree 非 world 目录并报 CLEAN，实测已复现）；② `Done when` 第一条措辞由「两字段」订正为「三个 run 事实字段」（R1 自 85.1 起就是三字段，属订正而非放宽）。R1–R4 与四条既有 entry 的 `description` / `verify` / `covers` / `after` / 表序逐字不动。

## Requirements

- **R1** `RunSnapshot` 新增 `commits: list[str] = []` / `dirty_files: int | None = None` / `base_head: str | None = None`，全带默认值 ⇒ 旧七字段快照仍可 `model_validate`。
- **R2** `engine/vcs_state.collect_vcs_state(root)`：非 git 先判 `.git` 存在性（0 次 spawn、不打 WARNING）；超时（120s 常量）/ 失败 ⇒ 空值 + WARNING，收尾不阻断；engine 不导入 `agent/` 或 `goal/`。
- **R3** `scripts/verify_world.py` 四子命令 `create / doctor / ledger / cleanup`，world 根 `<data_root>/tmp/verify/<run_id>/`（不在容器挂载面内），退出码三档 **0 CLEAN / 1 LEAK / 2 UNVERIFIABLE**；`HEAGENT_HOME` 未密封时拒绝运行（2）。
- **R4** `ledger` 复用既有 VERDICT 词汇并新增 `LEAK`；与 `scripts/verify_baseline.py` 的职责分工在两者头注释与 `docs/testing.md` 各写一行（前者判「回归 vs 环境」，后者判「一次 run 是否干净」）。
