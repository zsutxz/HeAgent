---
ticket: 3
title: E89-S03 · 常驻规则按预算自动刷新
status: built
baseline_revision: 00c04cd5f7f19852e5b77b776ea8141f6fcb696c
---

# E89-S03 · 常驻规则按预算自动刷新

## Tasks & Acceptance

对应 R25、E89 R3、架构 D01、D03、D04 与 D06。前置 89.2 已提交。

- [x] 从传入工作区逐请求重读，保持开关、无规则行为及原分层上下文顺序。
- [x] 预算先留给原上下文，余量先项目后系统。呈现顺序为系统、项目、原上下文。
- [x] 按渲染后的 UTF-8 字节数计入标题和分隔符，超额规则整条跳过并记录原因。

## Code Map

- `src/heagent/context/rules_budget.py` 分配余量并保存渲染段落和加载、跳过记录。
- `src/heagent/context/loader.py` 统一分层扫描、规则发现与合并、渲染和字节计量。
- `src/heagent/agent/system_prompt.py` 将当前请求的配置快照传入加载器。
- `tests/test_context_rules.py` 验证实际系统提示词、热刷新、优先级及精确预算。

## Design Notes

沿用 89.2 的 `merge_rules` 与项目上下文通道。以传入工作区为规则根，只给原分层文件保留向上查找。沿用块内文本预算，无规则时不改变原提示词。按合并后相对路径顺序分配同来源规则。诊断与正文来自相同一次选择。

## Verification

```sh
python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py -k prompt
python -m pytest -q -rs tests/test_context_rules.py tests/test_context_loader.py
python -m pytest -q tests/test_runtime_config.py::test_build_system_prompt_honors_snapshot
```

## Implementation Notes

每次构建系统提示词时将当前配置传给加载器。分层文件按既有近端优先顺序保留。存在常驻候选时计入分隔符和能放下的省略说明，其余省略信息保留在 `omitted` 及警告中。块内最终字节数由 `ContextBundle.bytes_used` 给出。规则取舍记录位于 `rule_budget.loaded` 与 `rule_budget.skipped`，均不含正文。规则超额记为 `over_budget`。

四条提示词测试在实现前均失败，实现后通过。Windows 上规则与 loader 测试 36 通过、1 项因文件符号链接权限跳过，运行时配置快照测试通过。自审核对了空目录、传入工作区边界、逐请求增删改、整条跳过、中文恰好放下与差一字节、分隔符和省略说明均计入预算。

宿主单条审查通过。隔离副本移除规则分隔符费用后，精确预算用例失败，复原后通过。另验证 1408 组渲染组合。Linux 实际创建两个文件名含无效 UTF-8 字节的文件，修复后分别报告 `invalid_path` 和 `invalid_utf8`，正常规则仍完整注入。Windows 提示词 6 项通过、规则和 loader 38 项通过、1 项因文件符号链接权限跳过，配置快照 1 项通过。容器两文件 39 项全过。

## Plan Change Log

只读审查指出 POSIX 非 UTF-8 文件名可能在标题计费时触发 `UnicodeEncodeError`。模拟文件名中的代理字符后已复现。预算层将坏路径仅以转义形式记入诊断，保留已有跳过原因，原本可加载的候选标为 `invalid_path`，丢弃其正文。正常中文路径与正文不变。修复后提示词 6 项通过，规则与加载器 38 通过、1 跳过，配置快照、Ruff 与 mypy 通过。

宿主复核长中文相对路径时发现，1024 字节预算截在标题中，重新渲染重复添加标题导致 2211 字节。新增用例先复现，再统一标题构造并在有常驻候选时将无法保留完整标题的段落列入 `omitted`。复验该场景只保留 24 字节规则。提示词测试 5 项通过，规则和加载器 37 通过、1 跳过，运行时快照、Ruff 与 mypy 通过。

按 89.3 写集建立计划。
