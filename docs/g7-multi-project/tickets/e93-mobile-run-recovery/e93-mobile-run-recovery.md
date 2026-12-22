---
type: epic
status: done
code: E93
parent: brief
slug: e93-mobile-run-recovery
title: E93 · 手机断线恢复清单
covers: ["R16", "R17", "R18"]
sources: ["docs/g7-multi-project/brief.md", "docs/g7-multi-project/architecture-multi-project/architecture-multi-project.md"]
after: ["e91-mobile-projects", "e92-project-runs"]
risk: high
refined: true
---

# E93 · 手机断线恢复清单

## Description

列出恢复位置、确认前断线、续订去重、过期缺口和终态处理。

## Outcome

客户端开发者可依据[开发清单](../../client-checklist.md)实现和自测对应行为。

## Boundaries

仅交付清单。无需访问或修改客户端工程，不要求 Android 联调。服务端行为仍由 HeAgent 验证。

## Done when

核对四项操作、游标参数、去重依据和禁止自动重发的要求，包含 AC08 至 AC11 的自测说明。

## Requirements

以下各项列入清单并注明预期行为，验收对应 AC08 至 AC11 的覆盖度。

- R16（父级 brief.md R16）手机收到受理确认后保存项目、原会话、运行 ID 和已处理事件位置，切换项目或重启后仍能定位原任务。（G8-03）
- R17（父级 brief.md R17）重连先查询原运行，按需续订并去重。事件过期或不完整时查询终态，展示可信结果并说明缺口。（G8-04）
- R18（父级 brief.md R18）区分断网、失败、取消和待确认。确认前断线且无法唯一匹配时保留原消息，不按文本猜测。回看和恢复只读，只有用户明确重发才可新建运行。（G8-05）

## Notes

- Decision: 2026-12-22 按用户最新范围说明重切，取消手机源码核查和真机前置条件，保留接口与自测说明。
