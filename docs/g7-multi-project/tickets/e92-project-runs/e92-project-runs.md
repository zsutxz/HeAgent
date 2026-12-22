---
type: epic
status: done
code: E92
parent: brief
slug: e92-project-runs
title: E92 · 终端任务历史与详情
covers: ["R14", "R15"]
sources: ["docs/g7-multi-project/brief.md", "docs/g7-multi-project/architecture-multi-project/architecture-multi-project.md"]
after: ["e90-project-runtime"]
risk: medium
refined: true
---

# E92 · 终端任务历史与详情

## Description

在当前项目查看最近运行和指定记录。

## Outcome

重启终端后仍可找回原回答或已知失败原因。

## Boundaries

只读本地项目快照，不聚合其他项目，不启动运行。

## Done when

AC06、AC07 通过，提供命令示例、隔离与残缺快照回归结果。

## Requirements

- R14（父级 brief.md R14）`heagent runs recent` 按时间倒序列出当前项目最近 5 次运行的时间、目标摘要、状态和运行 ID，无记录时明确提示。（G8-01）
- R15（父级 brief.md R15）按运行 ID 查看本项目的项目归属、最终回答或失败原因、已有提交和文件变更。缺失字段标为未知，其他项目记录不可见。（G8-02）

## Notes

- Decision: 2026-12-22 复用当前工作区快照读取入口，列表与详情共用命令模块，按依赖串行落地。
