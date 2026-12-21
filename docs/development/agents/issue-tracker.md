# 任务与票据管理

HeAgent 在仓库中管理研发任务。技能要求查询或登记任务时，按下表定位文件，无需调用 `gh issue` 或 `gh pr`。

| 任务类型 | 从哪里查 | 如何登记 |
| --- | --- | --- |
| 已排期的需求、Epic、Story 和 Bug | 读取[当前目标](../../current)，进入 `docs/<goal-id>/` 查看 `brief.md`、需求和架构文档 | 按 BMAD 流程写入该目标的 `tickets/`，避免在其他目录建立平行票据 |
| 未排期的想法或请求 | 按 `T-YYYYMMDD-N` 查[待办表](../../../todo/todo.md)及对应的方案链接 | 用户确认收录后在表末追加 `草案`。仅在用户明确要求时编写 `todo/solutions/` 下的方案 |
| 已知技术缺口 | 按 `A<N>` 查[技术缺口台账](../../../_bmad-output/open-items.md) | 变更编号或活动条目数量时运行 `tests/test_deferred_id_registry.py` 和 `tests/test_deferred_ledger.py` |

用户提供了具体路径时直接读取该文件。如果提交记录和任务上下文都无法定位规格，说明缺少规格，必要时向用户确认。`_bmad-output/Goal-3/tickets/` 和 `_bmad-output/Goal-2-v6/tickets/` 仅供查阅历史。

## 查找一张票

以 `E88-S14` 为例，从 `docs/Goal-6/epics.toml` 找到 E88 的目录名，再查看 `tickets/epic-88-audit-remediation/` 下的 Epic 说明和 `entries.toml` 中编号为 `14` 的条目。该目录的 `tickets/` 子目录保存[具体计划与验收条件](../../Goal-6/tickets/epic-88-audit-remediation/tickets/E88-S14-ai-server-error-plan.md)。命令行引用为 `88.14`。

## 查询与变更状态

在仓库根目录运行下列只读命令，分别查看票据状态和下一项工作。示例使用 Goal-6，切换目标后请核对[当前目标](../../current)和对应的脚本路径。

```sh
python docs/Goal-6/scripts/tickets.py status docs/Goal-6
python docs/Goal-6/scripts/tickets.py next docs/Goal-6
```

变更票据状态只用 `tickets.py mark <目标或 Epic 目录> <票据引用> <状态>`。通过 `python docs/Goal-6/scripts/tickets.py mark --help` 查看允许的状态和参数。由脚本更新计划文件，不手改状态字段。[任务分类标签](triage-labels.md)只描述分工和评估结果。

## 探索阶段的记录

使用 `/wayfinder` 时，将探索记录放在 `.scratch/<effort>/map.md`，子问题放在同目录的 `issues/NN-<slug>.md`，保留 `Type:`、`Status:`、`Blocked by:` 三个字段。方案获批后再通过 BMAD 流程创建正式票据。
