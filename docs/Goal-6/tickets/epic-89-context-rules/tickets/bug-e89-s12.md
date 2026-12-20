---
id: 12
type: bug
title: "E89-S12 · 保持恢复和清窗后的请求规则一致"
parent: epic-89-context-rules
covers: [R3, R4, R6, R8]
after: [11]
refined: true
hitl: false
risk: high
---

# E89-S12 · 保持恢复和清窗后的请求规则一致

## Description

普通和流式恢复后能按合法路径激活规则。保留摘要和单份规则，清窗后诊断与模型输入一致。新路径使用本请求快照，取消、重试、回退和跨项目均不重复或串用。核对无规则的既有行为。

## Requirements

- F02 普通和流式恢复保留摘要与单份常驻规则，合法路径下一轮激活，越界或未命中不激活。
- F04 清窗后核对仅常驻及混合场景，摘要、实际提示与诊断来源、状态、用量和上限一致。
- F09 请求内新增路径沿用首次快照，新增、修改、删除下次请求生效，两项目同名规则互不继承。
- F10 重试和流式回退保持单份，取消后不遗留事件或激活状态，无规则沿用原恢复和清窗行为。
- F13 命中事件只消费一次，随后至少两轮无新增命中仍各保留一份，重复路径不重复计费。

Verify: python -m pytest -q tests/test_context_rules_lifecycle.py tests/test_context_rules.py tests/test_context_loader.py tests/test_agent_loop.py

## References

- parent — docs/Goal-6/tickets/epic-89-context-rules/epic-89-context-rules.md

## Notes

- F02、F04、F09、F10、F13。验证消费一次与后续仅保留一份，保持快照兼容。
