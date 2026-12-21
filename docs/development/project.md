# 项目：HeAgent

## 项目目标与全景

HeAgent 是一个自学习 AI Agent 框架。它以单进程异步 Python 库编排模型调用和工具执行，支持从不同入口运行项目任务。整体设计见[架构与工作流程](../architecture/README.md)。

[活动指针](../current)记录当前目标的目录名。各目标的 `brief.md` 保存需求与验收标准，`progress.md` 记录流程进度，票据状态由各自的票树管理。

## 非目标

- 本次补建索引不迁移历史目录，不重开已放行的工作，也不把 `_bmad-output/` 下的历史归档纳入活动票树。

## 约束

- 每个目标独立维护票树，依赖关系限于同一目标内。每个会话只推进活动指针指向的目标。
- 保留已有目录名。新增目标由 `new-goal.py` 分配递增编号，清单的 `goal` 列与目录名一致。
- 项目级安全边界遵循[架构文档](../architecture/README.md)第 4.18 节。

## Goal 清单

| 编号 | goal | 标题 | 状态 | 备注 |
|---|---|---|---|---|
| G4 | Goal-4 | WS 远程项目通道（多项目控制） | done | [E78 增量已放行](../Goal-4/progress.md) |
| G5 | Goal-5 | 崩溃后自动恢复运行 | done | [E80–E83 已放行](../Goal-5/progress.md) |
| G6 | Goal-6 | sandcastle 采纳项、全项目审查整改与规则加载 | in-progress | [E88 追加 88.13](../Goal-6/progress.md) |

## 决策记录

- 2026-12-19 Decision: 按用户确认补建项目清单。沿用三个历史目录名及其已有编号，保留原有验收记录和 `docs/current` 指向。G6 在 E89 增量完成系统集成验收后再更新为 `done`。
