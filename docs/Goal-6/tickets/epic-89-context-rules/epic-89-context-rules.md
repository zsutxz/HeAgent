---
type: epic
code: E89
parent: brief
slug: epic-89-context-rules
title: E89 · 系统级与项目级 Markdown 规则自动加载和按路径生效
covers: ["R23", "R24", "R25", "R26", "R27", "R28", "R29", "R30"]
sources: ["docs/Goal-6/brief.md", "docs/frame/context.md", "docs/Goal-6/architecture-context-rules/architecture-context-rules.md"]
after: []
risk: high
refined: true
status: in-progress
---

# E89 · 系统级与项目级 Markdown 规则自动加载和按路径生效

## Description

用户可跨项目复用规则，在项目内覆盖同名规则，通过 /rules 核对实际注入内容的来源、状态与预算。

## Outcome

第一期 89.1–89.4 交付常驻规则与可见的加载结果。第二期 89.5–89.8 交付条件激活、启停、冲突提示和跨项目验证。详见 [Story 清单](entries.toml)。

## Boundaries

复用 `context/loader.py` 和 `agent/system_prompt.py` 的项目上下文通道。规则只指导模型行为，不授予工具权限。禁止执行 YAML 标签、读取根外目标或改写用户原始规则。保持已有 AGENTS.md、CLAUDE.md、CONTEXT.md 之间的相对顺序。系统级规则开关独立于用户级 AGENTS.md。

## Requirements

- R1（父 R23）发现两个目录的规则。递归读取 heagent_home()/rules 和项目根 .heagent/rules 内的 UTF-8 Markdown，尊重 HEAGENT_HOME。系统级单独开关默认关闭，项目级随上下文总开关启用。空目录、缺目录或关闭时原提示词保持不变。
- R2（父 R24）稳定合并并隔离异常文件。按根内相对 POSIX 路径排序。相同相对路径仅保留项目版，不同子目录的同名文件共存。跳过坏编码、不可读文件、循环链接与指向根外的文件或目录链接，给出相对路径和原因。
- R3（父 R25）常驻规则按预算自动刷新。每个新请求重读新增、改动和删除。按系统、项目、原分层上下文顺序呈现，保留现有上下文优先预算，剩余额度优先项目规则。按渲染后 UTF-8 字节计量，整条放不下就跳过并记录。
- R4（父 R26）用 /rules 核对实际状态。显示来源、相对路径、生效与跳过原因、用量和上限。区分覆盖、禁用、超限、解析失败和待匹配，默认不输出正文或用户绝对路径。用同一请求的提示词核对结果。
- R5（父 R27）解析 paths 并按文件操作激活。无头部的 Markdown 常驻。YAML paths 是非空 glob 字符串列表，任一匹配即生效。相对项目根匹配，覆盖 Windows 分隔符、** 零层和多层。无效条件告警跳过。首期遇到条件文件也不得当常驻加载。
- R6（父 R28）在同一请求内动态注入。文件工具解析出合法工作区路径后，下一次模型调用前加入命中的规则。多路径取并集，重复访问只注入一次，继续受预算限制。新请求、并发会话和切换项目均隔离，越界路径不触发。
- R7（父 R29）控制单条规则并解释冲突。/rules disable 和 /rules enable 使用来源与相对路径定位，按工作区持久化并可恢复。列出覆盖双方，诊断重复标识与同名遮蔽，明确不推断自然语言语义矛盾。未找到或歧义时不写设置。
- R8（父 R30）端到端验证与用户文档。在临时 HEAGENT_HOME 和两个项目运行模拟模型及文件工具，核对首轮、后续轮、跨请求和 /rules。补充配置说明、条件示例、升级默认行为和故障排查，回归已有上下文加载。

## Done when

- [ ] 在两个项目放置不同版本的 `git.md`，验证项目覆盖只影响本项目。更改、删除和禁用后，下次请求与 `/rules` 一致。
- [ ] 条件规则 `paths: ["src/**/*.py"]` 首轮缺席，读取 `src/a.py` 后下一轮出现一次。仅访问 `docs/a.md` 的独立请求中始终缺席。
- [ ] 超额、坏文件、目录链接越界均有解释，原上下文与正常规则仍可使用，模型输入和诊断均无根外内容。
- [ ] 两期测试与原上下文回归通过，记录实际执行结果和未验证项。

## Notes

Decision: 2026-12-19 每条 Story 对应一项本地需求，按既有前置链分成八批，分别独占测试文件。内部数据结构由各计划确定。项目文件异常时仍遮蔽同路径系统规则，请求取消清除触发状态。

Decision: 2026-12-19 E89-S01 增加 `.env.example` 与 `src/heagent/config/catalog/groups.py` 两处手工维护的配置文件。系统规则开关的示例和分组随字段一起交付。保留八条 Story 的目标、验证命令、前置和并行组。

Decision: 2026-12-20 用户批准 E89-S01 同步维护 `tests/test_config_catalog.py`。可写键从 63 个增至 64 个，须同时验证系统规则开关在上下文分组中。

Decision: 2026-12-20 用户批准 E89-S04 增补 `tests/test_architecture_contracts.py` 和 `docs/frame/cli.md`。新增命令模块须同时列入 CLI 布局白名单和职责表，保留 R4 与原验收要求。

Decision: 2026-12-20 用户批准 E89-S04 同步 `tests/test_slash_help.py` 的内置命令表、`README.md` 和 `docs/faq.md` 的命令清单。规则配置及条件示例仍由 E89-S08 交付。

Decision: 2026-12-20 收口复核追加 89.9–89.12。保留 R1–R8、完成条件和前八条票。89.9、89.10 写集互斥，可同批。89.11 核对发现结果和启停，89.12 复用前述结果。按 PRD R28 和 S08 实收断言，路径事件只消费一次，本请求后续轮次保留一份，取消及新请求不继承。
