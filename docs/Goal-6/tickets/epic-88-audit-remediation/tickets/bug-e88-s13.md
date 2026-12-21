---
id: 13
type: bug
title: "E88-S13 · Shell 工作目录跟随当前运行的目标项目"
parent: epic-88-audit-remediation
covers: [R11]
after: []
refined: true
hitl: false
risk: high
---

# E88-S13 · Shell 工作目录跟随当前运行的目标项目

## Description

[客户端审计](../../../../audit/audit-2026-12-20-fromclient-heagent-project-cwd.md) · P0 · Goal-6 R31 / E88 R11

作为同时操作多个项目的用户，我希望通过 `@项目` 切换后，Shell 在所选项目内执行相对路径命令，避免读到其他仓库的提交或误写服务目录。

## 复现与影响

从仓库 C 启动服务，共享一个执行器，在两个并发任务内分别绑定 A、B。直接查询当前目录和 Git HEAD。直接执行路径遗漏 `cwd`，两个任务都可能返回 C 的结果。已复现错读，尚无实际误写或会话合并证据。

## 验收

- A、B 的 Shell、Git、文件工具结果一致。并发写入只落在对应项目，服务进程目录保持不变。
- 已绑定目录失效时命令未执行且错误可见。沙箱、降级、持久会话与委派路径有独立核查记录。
- 新旧会话切换项目后，按真实工具结果核对回答，保留错误历史和纠正记录。

详见[实施计划与回归步骤](E88-S13-project-cwd-plan.md)。
