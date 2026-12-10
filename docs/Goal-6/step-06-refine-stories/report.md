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
