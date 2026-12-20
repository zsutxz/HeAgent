---
id: 9
type: bug
title: "E89-S09 · 核对条件规则激活前后的渲染预算"
parent: epic-89-context-rules
covers: [R1, R3, R4]
after: [8]
refined: true
hitl: false
risk: high
---

# E89-S09 · 核对条件规则激活前后的渲染预算

## Description

仅有待匹配项时也按最终 UTF-8 字节计入标题、分隔符与省略说明。保留无规则时的原行为、分层上下文优先和项目优先。核对空正文、同来源排序、刚好容纳与差一字节时模型实收和诊断。

## Requirements

- 待匹配和激活后均按最终 UTF-8 计费，分隔符、省略说明和标题均在限额内。无规则时原样渲染。
- 保留分层优先、项目优先及同来源路径序，核对整条刚好容纳和差一字节时模型输入及诊断。
- 空项目正文继续遮蔽同路径系统规则，不注入空标题。

Verify: python -m pytest -q tests/test_context_rules_budget.py tests/test_context_rules.py tests/test_context_loader.py

## References

- parent — docs/Goal-6/tickets/epic-89-context-rules/epic-89-context-rules.md

## Notes

- F01、F05、F06，先复现，空正文保留遮蔽且不消耗标题额度。
