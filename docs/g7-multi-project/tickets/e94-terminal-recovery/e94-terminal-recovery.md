---
type: epic
status: in-progress
code: E94
parent: brief
slug: e94-terminal-recovery
title: E94 · 服务端终态持久化与只读恢复
covers: ["R15", "R17", "R18"]
sources: ["docs/g7-multi-project/brief.md", "docs/g7-multi-project/architecture-multi-project/architecture-multi-project.md", "docs/g7-multi-project/review-50b0c5e3.md"]
after: ["e92-project-runs"]
refined: true
---

# E94 · 服务端终态持久化与只读恢复

## Description

修复 G7-R1 和 G7-R2 的实时状态与历史详情不一致问题。

## Outcome

内存记录淘汰或服务重启后，用户可按原运行 ID 找回可信终态及原因。

## Boundaries

服务端记录与 HTTP 只读详情，兼容旧快照。排除手机实现、自动重发和跨项目聚合。

## Done when

用户取消、请求、空闲和工具超时均可恢复。普通中断、关停、旧快照不误判。HTTP 淘汰及重启回归验证原 ID 和项目归属，重复查询不新增运行或模型调用，不覆盖已知终态。AC07、AC11 有证据。

## Requirements

- R15（父 R15）保留可信终态，兼容旧快照。
- R17（父 R17）恢复用户取消及三类超时的状态与原因。
- R18（父 R18）只读回查，区分中断、关停和显式取消。

## Notes

- Decision: 2026-12-23 共用历史投影与服务端归因，合为单一缺陷修复，具体持久化由实施计划决定。
