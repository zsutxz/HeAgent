---
type: epic
code: E98
parent: brief
slug: e98-run-control
title: E98 · 独立取消并归还资源
covers: ["R01", "R03", "R09", "R10"]
sources: ["docs/g8-climb/brief.md", "docs/g8-climb/prd-climb/prd-climb.md", "docs/g8-climb/architecture-climb/architecture-climb.md"]
after: []
refined: true
---

# E98 · 独立取消并归还资源

## Description

统筹运行、工具与后端，保留现有 HTTP 限额和批次上限。无需独立编排服务。

## Outcome

运行者可停止指定任务及其后代，独立任务继续执行。超额受理被拒绝，未确认释放的资源可追踪。

## Boundaries

遵守父级 Constraints 与 Boundaries。关联架构决策 AD-C01, AD-C02, AD-C03, AD-C04, AD-C05, AD-C06, AD-C07, AD-C08。前置交付为用户可从一次调度追到派生任务。错过与重叠有可查原因，授权并发实例相互独立。

## Requirements

- R01（父 R01）运行上下文：建立运行 ID、父运行关系、来源和状态上下文，兼容旧入口。 对应 E98-S01。
- R03（父 R03）临时目录生命周期：覆盖正常清理、异常延迟回收、诊断元数据和生命周期上限。 对应 E98-S04。
- R09（父 R09）取消传播：按运行归属传播到所属子代理、Shell、Docker、工具和子进程。 对应 E98-S02、E98-S04。
- R10（父 R10）资源预算：分层控制逻辑运行名额及进程、容器、CPU、内存和临时空间。 对应 E98-S01、E98-S03、E98-S04。

## Done when

- E98-S01 同一预算下并发提交 HTTP、Cron 和委派任务，超额明确拒绝，嵌套不重复占同类逻辑名额，失败归还且不放宽已有 HTTP 上限。
- E98-S02 分别从 HTTP 和 WS 取消子任务与父任务，重复请求幂等，未完成工具停止，兄弟任务在仅取消子任务时继续，独立 Cron 实例不受影响。
- E98-S03 分别达到进程、容器、CPU、内存与临时空间预算，观测实际限制及释放，底层占用随嵌套增长，必需限制无法执行时拒绝并解释。
- E98-S04 协作退出不触发强杀，宽限期后终止残留进程组及容器，无法确认时标为异常且不误归还名额，重启重试成功后仅释放一次。

## Notes

- 2026-12-25 Decision: S01 和 S03 以现有限额及平台能力核定预算，S04 以退出时延实测核定固定宽限期。先记录依据再启用，无法执行必需限制时拒绝准入。
- 2026-12-26 Decision: E98-S03、E98-S04 通过通用进程监督及范围内后端验证预算、终止和释放确认。排除 Firejail 专项开发、适配和实机验收，保留既有支持。
