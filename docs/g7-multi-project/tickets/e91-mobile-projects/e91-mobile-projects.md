---
type: epic
status: done
code: E91
parent: brief
slug: e91-mobile-projects
title: E91 · 手机项目切换与收发清单
covers: ["R01", "R02", "R03", "R04", "R05", "R06", "R07", "R08", "R11", "R12", "R13"]
sources: ["docs/g7-multi-project/brief.md", "docs/g7-multi-project/architecture-multi-project/architecture-multi-project.md"]
after: ["e90-project-runtime"]
risk: high
refined: true
---

# E91 · 手机项目切换与收发清单

## Description

列出项目选择、有效性、会话归属、回执、迟到回复和容量拒绝处理。

## Outcome

客户端开发者可依据[开发清单](../../client-checklist.md)实现和自测对应行为。

## Boundaries

仅交付清单。无需访问或修改客户端工程，不要求 Android 联调。服务端行为仍由 HeAgent 验证。

## Done when

核对六项操作、两类容量错误、重选与草稿行为，包含 AC01、AC02、AC03、AC05 的自测说明。

## Requirements

以下各项列入清单并注明预期行为，验收对应 AC01、AC02、AC03、AC05 的覆盖度。

- R01（父级 brief.md R01）手机端展示可用项目和当前选择，支持切换。（G7-01）
- R02（父级 brief.md R02）区分空列表、加载失败和项目失效，无有效选择时不提交项目任务。（G7-01）
- R03（父级 brief.md R03）目标失效时刷新列表，保留草稿，重选后由用户发送。（路线图实施顺序）
- R04（父级 brief.md R04）发送时固定项目及会话，校验目标并使用对应规则与目录。（G7-02）
- R05（父级 brief.md R05）切换时原任务继续运行，迟到回复仅进入原会话，切回能续聊。（G7-02）
- R06（父级 brief.md R06）能核对项目、会话与运行 ID 的对应关系，兼容未指定项目的默认会话行为。（路线图实施顺序、调研第 2 项）
- R07（父级 brief.md R07）普通 Shell、持久会话、委派及沙箱按所属项目执行，写入互不干扰。（G7-03）
- R08（父级 brief.md R08）无效 ID、目录删除或替换成普通文件时拒绝执行，不回退到启动目录，其他项目仍可用。（G7-03）
- R11（父级 brief.md R11）全局有空位时，一个项目满额不妨碍其他有空位的项目提交并获得运行 ID。（G7-05、调研）
- R12（父级 brief.md R12）同项目满额拒绝新请求，保留可编辑草稿，不新增运行、不排队，释放名额后仅由用户重发。（Q1 选 A）
- R13（父级 brief.md R13）界面明确提示未受理，不显示为运行中，不把全局限额误报为项目满额。（G7-05、调研）

## Notes

- Decision: 2026-12-22 按用户最新范围说明重切，取消手机源码核查和真机前置条件，保留接口与自测说明。
