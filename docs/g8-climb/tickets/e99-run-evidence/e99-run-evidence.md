---
type: epic
code: E99
parent: brief
slug: e99-run-evidence
title: E99 · 查询任务来源与真实终态
covers: ["R07", "R11", "R12"]
sources: ["docs/g8-climb/brief.md", "docs/g8-climb/prd-climb/prd-climb.md", "docs/g8-climb/architecture-climb/architecture-climb.md"]
after: []
refined: true
---

# E99 · 查询任务来源与真实终态

## Description

复用 CLI、WS 和 JSONL 通道，保留旧记录。不新增独立日志服务。

## Outcome

运行者从实时事件和历史回放得到一致的来源、取消及清理结论，旧调用方式仍可用。

## Boundaries

遵守父级 Constraints 与 Boundaries。关联架构决策 AD-C01, AD-C05, AD-C06, AD-C07, AD-C08。前置交付为运行者可停止指定任务及其后代，独立任务继续执行。超额受理被拒绝，未确认释放的资源可追踪。

## Requirements

- R07（父 R07）Cron 来源链：关联用户、任务、调度实例、运行 ID 和子代理 ID。 对应 E99-S01。
- R11（父 R11）运行观测：关联来源、父子关系、角色、状态、取消原因、预算和回收结果，安全失败不可隐藏。 对应 E99-S01、E99-S02。
- R12（父 R12）兼容诊断：非安全字段使用兼容默认值，安全上下文缺失时返回可操作拒绝原因。 对应 E99-S02。

## Done when

- E99-S01 实时事件和 JSONL 回放均能核对父子、来源、角色、状态、取消原因、预算及回收结果。注入脱敏故障无原文，非关键写入失败告警，安全状态未知不报成功。
- E99-S02 旧 CLI、WS 和技能调用可用，回放新旧记录时非关键字段缺失兼容，关键字段缺失拒绝且给出原因，终端与 WS 均可区分取消和回收失败。

## Notes

- 2026-12-25 Decision: 扩展字段可忽略。缺少非关键来源可显示 unknown，不能利用缺省值构造安全授权。
