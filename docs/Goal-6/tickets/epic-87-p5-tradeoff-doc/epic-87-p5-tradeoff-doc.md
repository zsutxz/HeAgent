---
type: epic
code: E87
parent: brief
slug: epic-87-p5-tradeoff-doc
covers: ["R6", "R7", "R10", "R12"]
sources: [
  "docs/Goal-6/architecture-sandcastle-adoption/architecture-sandcastle-adoption.md","todo/solutions/T-20261130-5_外部参考借鉴清单.md", "docs/sandbox.md", "src/heagent/tools/sandbox/docker.py"]
after: ["epic-86-self-report-switches"]
risk: medium
refined: true
status: done
---

# E87 · P5 取舍：派生镜像实测 + 书面结论（不做 per_run 共享容器）

## Description

不实现「同一 run 内多条命令共享同一台可写容器」；产出 = docs/sandbox.md §3.2 的一条派生镜像实测记录（容器内命令 A 装的依赖对命令 B 不可见 ⇒ 一次性容器口径成立；镜像内已装依赖时门禁可跑）+ 书面取舍（理由、成本证据、再评估条件）+ 反向断言（docker argv 逐字节不变、无新增档位/共享容器参数、口径逐字未改）。

## Outcome

一个带实测的取舍决定：共享容器被有理由地否掉，且不妨碍以后翻案。

## Done when（已知）

- [ ] 派生镜像实测三项（build 时间 / 层数 / 冷启动）在宿主记录并写明环境与容器内不可测部分
- [ ] 反向断言绿（docker argv 逐字节不变）
- [ ] 文档给出「不做 per_run」的理由 + 再评估条件

## Boundaries

- 不碰 argv 与挂载面（本 epic 零代码改动）
- 不改 docs/sandbox.md 的「每条命令一台一次性容器」口径
- 不新增配置键或档位参数

## Requirements

- **R1** `docs/sandbox.md` 记录一条派生镜像实测：容器内命令 A 安装的依赖对命令 B 不可见（一次性容器口径成立），而镜像内已装依赖时门禁可跑（八门）。
- **R2** 书面取舍：不做 `per_run` 共享容器的理由（冲击只读元数据挂载与租约语义、收益仅冷启动）+ 再评估条件（镜像层数 / 构建时间 / 冷启动三项阈值）。
- **R3** 反向断言：固定输入下 `build_run_argv` 输出与基线逐字节相等、无新增容器模式参数、`SANDBOX_BACKEND` 无新增档位字面。
