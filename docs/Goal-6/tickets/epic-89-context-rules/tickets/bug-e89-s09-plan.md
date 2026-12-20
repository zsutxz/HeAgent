---
title: "E89-S09 · 核对条件规则激活前后的渲染预算"
ticket: 9
baseline_revision: b350a28b9b84224eb014c20411c97cb874552ee3
status: built
---

## Code Map

`context/loader.py` 分配分层预算，`rules_discovery.py` 区分空正文，`rules_budget.py` 分配余额。历史忽略目录无法完整盘点，本轮串行。

## Design Notes

沿用 89.8 请求快照、模拟模型及诊断核对。先复现 F01、F05、F06，以实际渲染字节和规则标识为准。

<frozen-after-approval>

## Tasks & Acceptance

- 仅有待匹配项时也计入标题、分隔符和省略说明，激活前后最终 UTF-8 不超限。无规则时维持原行为。
- 分层优先、项目优先，验证同来源相对路径顺序和刚好容纳、差一字节时模型实收与诊断。
- 空正文不注入标题，保留同路径遮蔽。

## Verification

`python -m pytest -q tests/test_context_rules_budget.py tests/test_context_rules.py tests/test_context_loader.py`

</frozen-after-approval>

## Plan Change Log

初版覆盖 E89 R1、R3、R4。

## Implementation Notes

F01 在首轮为待匹配规则启用完整预算，复用分层结果。F06 在发现时保留空正文的路径并标记 empty。F05 经旧实现实测，同来源重新按相对路径排序符合现有规则，补充测试固定此行为。无需修改 rules_budget.py。

验证命令实测 107 通过。隔离副本 `.heagent/tmp/Goal-6/89.9/check-luf11E/` 基线 6 失败 3 通过，修复后 9 通过。单独撤销待匹配时的分隔符计费，`test_pending_counts_separator_but_no_rules_keeps_legacy_output` 失败，复原通过。Ruff 与 mypy 通过。

独立只读收口审查通过。R1 冻结验收与模型实收逐轮对账通过，R2 分隔符反证有效，无阻断项。
