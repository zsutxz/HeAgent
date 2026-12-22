---
type: epic
status: done
code: E90
parent: brief
slug: e90-project-runtime
title: E90 · 项目执行隔离与诊断
covers: ["R04", "R05", "R06", "R07", "R08", "R09", "R10", "R11", "R12", "R13"]
sources: ["docs/g7-multi-project/brief.md", "docs/g7-multi-project/architecture-multi-project/architecture-multi-project.md"]
after: []
risk: high
refined: true
---

# E90 · 项目执行隔离与诊断

## Description

服务端固定项目归属，CLI 展示实际加载结果。

## Outcome

按项目独立执行、拒绝无效目标、可核对受理及文件预算。

## Boundaries

HeAgent 服务端和 CLI，不含手机界面。

## Done when

本地验证目录失效拒绝、跨项目受理与会话归属、规则快照。

## Requirements

- R04（父级 brief.md R04）发送时固定项目及会话，校验目标并使用对应规则与目录。（G7-02）
- R05（父级 brief.md R05）切换时原任务继续运行，迟到回复仅进入原会话，切回能续聊。（G7-02）
- R06（父级 brief.md R06）能核对项目、会话与运行 ID 的对应关系，兼容未指定项目的默认会话行为。（路线图实施顺序、调研第 2 项）
- R07（父级 brief.md R07）普通 Shell、持久会话、委派及沙箱按所属项目执行，写入互不干扰。（G7-03）
- R08（父级 brief.md R08）无效 ID、目录删除或替换成普通文件时拒绝执行，不回退到启动目录，其他项目仍可用。（G7-03）
- R09（父级 brief.md R09）`/rules` 列出上次请求实际选择的项目文件相对路径、完整或截断状态和预算省略原因。（G7-04）
- R10（父级 brief.md R10）仅查询已记录的诊断，不重新扫描、不显示正文，文件事后修改不改变结果。（G7-04）
- R11（父级 brief.md R11）全局有空位时，一个项目满额不妨碍其他有空位的项目提交并获得运行 ID。（G7-05、调研）
- R12（父级 brief.md R12）同项目满额拒绝新请求，保留可编辑草稿，不新增运行、不排队，释放名额后仅由用户重发。（Q1 选 A）
- R13（父级 brief.md R13）界面明确提示未受理，不显示为运行中，不把全局限额误报为项目满额。（G7-05、调研）

## Notes

- Decision: 2026-12-22 自动核对服务端记录与文件，无需人工逐条确认。按 ADR-004 修正 test_valid_session_shadows_invalid_project 的相反预期。诊断行的类型和排版留给实现。
