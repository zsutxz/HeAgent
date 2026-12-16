# Step 06 · refine-stories（故事细化）

- goal：`docs/Goal-6` ｜ 2026-12-10
- 输入：PRD、信封 R1–R12、架构 spine（`architecture-sandcastle-adoption/`）、`step-03-analyze-requirements/report.md` 的 19 条候选 entry
- 票树实测：`counts {total: 16, planned: 16}`、4 个 epic `refined: true`、`unpinned_after` / `undeclared_after` / `order_conflict` 全空、无 `problems`

## Epic 细化

| epic | Requirements | Outcome 回读 | 遗留决策（`Decision:` 行已写 epic Notes 或 spine） |
| --- | --- | --- | --- |
| **E84** `epic-84-container-git-metadata` | R1 只读清单（白名单六类 + worktrees 元数据，缺路径跳过）；R2 argv 顺序与形态不回退（含 MCP stdio 同源）；R3 真容器三判据；R4 计数订正 | 「收窄爆炸半径：容器内改不动宿主仓库的 git 元数据，且源文档计数不再自相矛盾」——可达 | `_git_metadata_mounts` 放 `tools/sandbox/docker.py` 单处（AD-84-1）；不挂整个 `.git`（AD-84-2）；`.git` 是文件时不覆盖 + 记 A 号 |
| **E85** `epic-85-run-facts-and-verify-world` | R1 三字段全默认；R2 采集层归属与失败姿态；R3 四子命令 + 三档退出码；R4 与 `verify_baseline.py` 分工 | 「run 事实可核 + ledger 成为 P2 落点 + 无 key 不假装成功」——可达 | 采集住 `engine/vcs_state.py`（engine ↛ goal/agent）；`commits` 粒度留 Step 06 已定 = `base_head..HEAD` 全量（大仓长度靠实现期实测） |
| **E86** `epic-86-self-report-switches` | R1 四键五处落点；R2 标签 JSON + 内置 schema + 同 run 内重问；R3 关闭档零额外调用；R4 结尾 200 字符判定；R5 看门狗走既有失败收尾 | 「三键默认关、配置面齐备」——可达 | schema 内置固定（不开放自定义，Step 03 开放问题 3 默认处置）；标记为固定字面（开放问题 4）；看门狗与 6h 的关系按 AD-84-7 一张表 |
| **E87** `epic-87-p5-tradeoff-doc` | R1 派生镜像实测记录；R2 书面取舍 + 再评估条件；R3 反向断言 | 「一个带实测的取舍决定」——可达 | 零代码改动；`per_run` 字面在 `src/` 零命中即判据 |

## Story 拆分

| ref | 标题 | 依赖 | risk | checkpoint |
| --- | --- | --- | --- | --- |
| 84.1 | E84-S01 方案文档计数订正（8 → 7 条） | — | low | 无（`auto` 自动放行） |
| 84.2 | E84-S02 `_git_metadata_mounts` 纯函数 + 单测 | 84.1 | medium | 无 |
| 84.3 | E84-S03 `build_run_argv` 接线 + MCP stdio 复用 + 顺序断言 | 84.2 | medium | 无 |
| 84.4 | E84-S04 真容器 integration（宿主跑） | 84.3 | medium | 无（缺 docker 显性 skip） |
| 84.5 | E84-S05 安全口径成文（两处文档） | 84.3 | low | 无 |
| 85.1 | E85-S01 `RunSnapshot` 三字段 + 旧快照兼容 | — | low | 无 |
| 85.2 | E85-S02 `engine/vcs_state.py` + 单测 | 85.1 | medium | 无 |
| 85.3 | E85-S03 收尾接线（`agent/run_persist.py`） | 85.2 | medium | 无 |
| 85.4 | E85-S04 `scripts/verify_world.py` 骨架 + 三档 + 分工文档 | 85.1 | medium | 无 |
| 86.1 | E86-S01 四个配置键五处落点 | — | low | 无 |
| 86.2 | E86-S02 `agent/output_contract.py` 纯函数 + 单测 | 86.1 | low | 无 |
| 86.3 | E86-S03 run 内重问接线 + `structured_output` | 86.2 | medium | 无 |
| 86.4 | E86-S04 `ledger` 消费 `structured_output` | 86.3 | medium | 无 |
| 86.5 | E86-S05 完成信号短路接线 | 86.1 | medium | 无 |
| 86.6 | E86-S06 无进展看门狗 + 静默三档表 | 86.1 | high | 无 |
| 87.1 | E87-S01 P5 取舍文档 + 反向断言 | — | low | 无 |

**并行面**（`parallel_group`）：`p-doc`（84.1 / 84.5 / 87.1）、`p-argv`（84.2 → 84.3 串行）、`p-verify`（84.4）、`p-facts`（85.1 → 85.2 → 85.3 串行）、`p-script`（85.4 / 86.4）、`p-config`（86.1）、`p-self-report`（86.2 → 86.3；86.5 / 86.6 与 86.3 同改 `run_lifecycle.py` ⇒ 跨组串行）。

**跨 epic 串行**：`epic-85.after = E84`、`epic-86.after = E85`、`epic-87.after = E86`（表序即构建序）。

## 追加重切（2026-12-10，E84 收口三审的闭环门）

E84 收口三审的共同命中项是**规格层缺陷**：AD-84-2 的「按文件 ro 覆盖」只锁「已存在路径的就地写」，`.git` 目录
本身仍可改名 / 替换后重建（台账 A89），白名单项在宿主不存在时容器也能自建（A90）。E84 原 Boundaries 明令
「不引入 .git 全量只读」⇒ 不能在原 entry 内修，按闭环标准在**同一 epic** 重切（`/loop auto` 自动放行）：

- **E84 Boundaries 第一条改写**：从「不引入 .git 全量只读（会挡掉 git worktree add）」改为「不引入**没有 rw 放行面**的
  `.git` 全量只读」——带写路径白名单放行的整目录只读属新 R5 的形态；`git worktree add` 的顾虑显式化为「冲突时以不削弱
  只读面为先并成文」。
- **E84 追加 R5 / R6**：R5 = deny-by-default 机制（整目录 ro + 写路径 rw 放行清单 + 缺失项 tmpfs 占位 + `--mount` 形态 +
  symlink 逃逸跳过 + `worktrees/*` 上限 64）；R6 = 判据（离线单测 + 真容器 rename 免疫 / 缺失项不可自建 + 三处文档同批）。
- **E84 追加两条 entry**（表序排在 5 之后，`id` 6 / 7 不复用）：

| ref | entry | after | risk | checkpoint |
| --- | --- | --- | --- | --- |
| 84.6 | E84-S06 `.git` 改 deny-by-default（整目录 ro + 写路径 rw 放行 + 缺失项占位） | 84.3 | medium | 无 |
| 84.7 | E84-S07 真容器判据：改名免疫 + 缺失项不可自建（宿主跑） | 84.6 | medium | 无 |

- 不动面：epic 表序（E84 → E85 → E86 → E87）、E85–E87 的 Requirements / entry 清单 / `after` / 三条 epic 门、
  E84 原五条 entry 的 `description` / `verify` / `covers` / `after`。票树实测 `problems` 空、四项检查空。
- 处置说明：`tickets.py` 的 epic 级 `after` 一律等「该 epic 置 `done`」⇒ 跨 epic 依赖只能表达成 epic 门（entry 级
  跨 epic 引用会让 `undeclared_after` 红）；因此依赖链的推进方式是「epic 收口时写 `status: done`」，不是「entry 收口即放行」。

## 追加重切（2026-12-10 第二次，E85-S02 实现期）

85.2 实现时实测 `tests/test_architecture_contracts.py::test_engine_layout_is_pinned` 必红：该用例把 `engine/` 的
平铺模块清单**钉死**（`sorted(engine/*.py)` 与字面量表相等），而 R2 明令新模块落 `engine/vcs_state.py` ⇒ 新增文件必然
触发清单同步；其 docstring 同时要求同步 `docs/frame/layout.md` 的目录树，`docs/frame/engine.md` 的模块表也有一行
「其余七个模块」会随之失真。三处都属「实现必然触达的判据 / 文档面」，原 `write_set` 漏列。

- **E85-S02 的 `write_set` 追加**：`tests/test_architecture_contracts.py`（`test_engine_layout_is_pinned` 清单 +
  `docs/frame/layout.md`）、`docs/frame/layout.md`（`engine/` 目录树新增一行）、`docs/frame/engine.md`（模块表新增一行）。
- 不动面：`description` / `verify` / `covers` / `after` / `title` / 表序、E85 的 R1–R4、E84 / E86 / E87 的全部声明。
- 处置同 85.1 的先例：`/loop auto` 自动放行，Decision 记 E85 的 Notes（`mark 85.2 blocked` 不适用——缺口只影响判据
  面，不影响实现路线，属纯 `write_set` 声明补全）。

## 追加重切（2026-12-10 第三次，E85-S03 实现期）

85.3 的接线需要「run 起点 HEAD」当 `commits` 区间的左端。首版把它实现成在 `start_run_record` 里调一次
`collect_vcs_state`（拿 `base_head`），实测两处代价：① 起点多付一次 `status --porcelain`（本仓 9p 挂载上
1.2 s，`rev-parse` 只有 0.02 s）；② `tests/test_agent_loop.py` 三条 `wait_for(..., timeout=2)` 用例因此超时
（`54 passed` 之前是 `3 failed, 51 passed in 96.71s`）。

- **E85-S03 的 `write_set` 追加** `src/heagent/engine/vcs_state.py`：新增 `current_head(root, *, timeout_seconds=…)`
  （单条 `rev-parse`，非 git 0 次 spawn、失败仍打具名 WARNING、`timeout_seconds <= 0` 抛 `ValueError`），
  起点只用它；收尾仍走 `collect_vcs_state`（唯一完整采集点与失败姿态出口）。
- 不动面：`description` / `verify` / `covers` / `after` / 表序、E85 的 R1–R4、E84 / E86 / E87 的全部声明。
- 处置：`/loop auto` 自动放行，Decision 记 E85 的 Notes。改后 `tests/test_agent_loop.py` = `54 passed in 45.26s`。

## 追加重切（2026-12-10 第五次，E86-S03 实现期）

R2 要求 P2 的校验结果落 `RunSnapshot.structured_output`，而 85.1 只给快照加了三个 run 事实字段（Spine 的字段
清单里 `structured_output` 是 P2 的）。同时 `finish_run` 有**两个**调用方（非流式 `execute_run` 与流式
`stream_runtime.stream_run`）——只接一边会让「开了 `output_tag` 的流式 run 静默不校验」，而票面的
`write_set` 只列了 `run_lifecycle.py`。

- **E86-S03 的 `write_set` 追加**：`src/heagent/engine/store.py`（新字段 `structured_output`）、
  `tests/test_run_commits.py`（`_legacy_payload` 的「原七字段」键集断言会随新字段变红，属实现必然触达的判据面）、
  `src/heagent/agent/stream_runtime.py`（同一条收口在流式路径上也调用）。
- 不动面：`description` / `verify` / `covers` / `after` / 表序、E86 的 R1–R5、E84 / E85 / E87 的全部声明。
- 处置：`/loop auto` 自动放行，Decision 记 E86 的 Notes。

## Epic 细化（E88，2026-12-16）

已按增量 PRD 回读 Outcome 和 Done when。十项全部映射到 R1–R10，架构决策 AD88-1 至 AD88-5 已采纳。没有待裁决项。外部实测单列，不执行发布。

- R1（父 R13，P1-01）同一执行键只有一个持有者。开启文件锁后双实例 20 轮及双进程竞争每轮恰好一次成功，续租与完成交错时终态不回退。
- R2（父 R14，P1-02）一次性任务跨分钟不重复执行。首次仍在运行时再次匹配，调用总数保持 1，成功后移除。失败重试规则有测试。
- R3（父 R15，P1-03）容器默认 CLI 能独立启动。干净镜像使用文档所列单次、交互命令可进入运行流程，无可选依赖错误。
- R4（父 R16，P1-04）Compose 持久化覆盖双根。只读根文件系统下能写会话、账本、运行记录、记忆和定时任务，重建后可读回。
- R5（父 R17，P2-01）创建与运行使用一致的 Cron 语法。越界、倒序范围和缺步长在入库前拒绝，合法范围与步进仍正常。
- R6（父 R18，P2-02）重叠运行时可辨认活动任务与最近结果。两轮乱序结束时，活动数量和最近结果均可核对，覆盖成功、失败与中断。
- R7（父 R19，P2-03）CI 可获取历史性能基线。区分首次、下载失败和有效历史基线。记录来源，已知均值退化超过 10% 时比较失败。
- R8（父 R20，P2-04）手动测试与发布意图分离。仅测试时发布 Job 跳过，显式发布与版本标签路径保留，用条件矩阵验证，不实际发布。
- R9（父 R21，P3-01）Cron 空字段符合解析契约。空字段、连续逗号及首尾空片段抛出 ValueError，合法列表正常。
- R10（父 R22，P3-02）镜像版本可追溯。指定 VERSION 构建后，检查 OCI 版本标签与输入一致。

## Story 拆分（E88）

按表序每组三项，均无人工门和额外 checkpoint。验证列为本地命令，外部判据沿用上表。

| 编号 | 目标 | 依赖 | 风险 | 验证 |
|---|---|---|---|---|
| E88-S01 | 同一执行键只有一个持有者 | 无 | high | `python -m pytest -q tests/test_ledger_claim.py` |
| E88-S02 | 容器默认 CLI 能独立启动 | 无 | medium | `python -m pytest -q tests/test_image_start.py` |
| E88-S03 | 创建与运行使用一致的 Cron 语法 | 无 | medium | `python -m pytest -q tests/test_cron_validation.py` |
| E88-S04 | 一次性任务跨分钟不重复执行 | 88.1 | high | `python -m pytest -q tests/test_cron_once.py` |
| E88-S05 | Compose 持久化覆盖双根 | 88.2 | high | `python -m pytest -q tests/test_compose_storage.py` |
| E88-S06 | CI 可获取历史性能基线 | 无 | high | `python -m pytest -q tests/test_benchmark_history.py` |
| E88-S07 | 重叠运行时可辨认活动任务与最近结果 | 88.4 | high | `python -m pytest -q tests/test_cron_overlap.py` |
| E88-S08 | 镜像版本可追溯 | 88.5 | low | `python -m pytest -q tests/test_image_version.py` |
| E88-S09 | 手动测试与发布意图分离 | 88.6 | high | `python -m pytest -q tests/test_release_intent.py` |

## Epic 细化

2026-12-16 E88 仍为 refined。R1（父 R13）双实例与双进程各 20 轮唯一获胜且终态不回退。R2（父 R14）一次任务仅成功后删除。十项证据目标及 Done when 不变。采纳 AD88-6，锁内先持久化代次，prune 保留，拒绝旧代恢复，允许本代及无历史初始化，无绑定须显传代次，Cron 校验完成及代次。

## Story 拆分

E88-S01 原编号重切，覆盖 R1、R2，after 空，high，无门。宿主纠正规划草案的写集沿用建议，增加 scheduler.py 和 test_cron_once.py。与已建 S04 共享路径，单独串行。演示接管清理后旧代不能覆盖及一次任务仅本代成功删除。S02–09 不动。

`python -m pytest -q tests/test_ledger_claim.py tests/test_cron_once.py tests/test_coverage_ledger.py tests/test_window_reset.py`

## Epic 细化

2026-12-16 E88 保留原有十项、Outcome、Done when 和已批准票。三审追加三条 bug，宿主将草案中发现编号映射为实际风险。

## Story 拆分

同组 G10，无依赖或门，互斥写集见票树。以下命令分别验证取消时保留互斥、续租长任务可收尾、工作流跳过及版本覆盖判红。

- title = "E88-S10 · 文件锁取消安全"
- verify = "python -m pytest -q tests/test_file_locking.py"
- risk = "high"
- title = "E88-S11 · 长任务续租"
- verify = "python -m pytest -q tests/test_cron_overlap.py tests/test_cron_once.py"
- risk = "medium"
- title = "E88-S12 · 工作流与镜像契约验证"
- verify = "python -m pytest -q tests/test_benchmark_history.py tests/test_release_workflow_contract.py tests/test_image_version.py"
- risk = "high"
