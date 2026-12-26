---
type: epic
code: E96
parent: brief
slug: e96-delegation
title: E96 · 按授权执行子任务
covers: ["R01", "R02", "R04", "R05"]
sources: ["docs/g8-climb/brief.md", "docs/g8-climb/prd-climb/prd-climb.md", "docs/g8-climb/architecture-climb/architecture-climb.md"]
after: []
refined: true
---

# E96 · 按授权执行子任务

## Description

只处理委派链与工具执行，角色名称和提示词不能授予能力。

## Outcome

父任务可委派限定能力的子任务。同一授权对文件工具和 Shell 生效，嵌套委派无法扩大范围。

## Boundaries

遵守父级 Constraints 与 Boundaries。关联架构决策 AD-C01, AD-C02, AD-C03, AD-C04, AD-C08。前置交付为连续两条 Shell 命令可交换临时文件，其他运行看不到。隔离失效时停止后续动作，运行结束后可确认清理结果。

## Requirements

- R01（父 R01）运行上下文：建立运行 ID、父运行关系、来源和状态上下文，兼容旧入口。 对应 E96-S01。
- R02（父 R02）运行临时目录：建立独立根目录和授权子目录，防路径遍历与链接逃逸。 对应 E96-S02。
- R04（父 R04）隔离准入：Sandbox 或 Docker 能力无法确认时拒绝整个运行并报告原因。 对应 E96-S03。
- R05（父 R05）子代理最小权限：工具、网络、写入范围、持久会话和特权操作显式授权。 对应 E96-S01、E96-S02、E96-S03。

## Done when

- E96-S01 比较父授权、角色限制和显式请求，嵌套子任务无法扩权，未授权工具、网络、持久会话和特权操作被拒，授权请求可执行。
- E96-S02 授权目录写入成功，同级目录与链接越界被拒且目标保持原状，子任务退出不删除父目录。
- E96-S03 在同一写入矩阵中核对 Shell 和文件工具结果，网络关闭与父目录保护生效，后端不具备强制能力时停止运行。

## Notes

- 2026-12-25 Decision: 保留现有角色工具清单作为上限。后端不能兑现限制时执行 R04，拒绝仅记录审计后继续运行。
- 2026-12-26 Decision: E96-S03 通过通用执行契约验证 Shell 与文件工具授权一致，能力不足时拒绝执行。排除 Firejail 专项开发、适配和实机验收，保留既有支持。
