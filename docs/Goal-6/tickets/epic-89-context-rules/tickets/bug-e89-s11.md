---
id: 11
type: bug
title: "E89-S11 · 统一规则发现与路径解析边界"
parent: epic-89-context-rules
covers: [R1, R2, R5, R8]
after: [9, 10]
refined: true
hitl: false
risk: medium
---

# E89-S11 · 统一规则发现与路径解析边界

## Description

本机 Path 保留合法文件名，字符串兼容 Windows 分隔符和 **。核对读取目标一致性、异常根的脱敏诊断、空候选和异常项目文件遮蔽。说明 paths 头部支持的子集。

## Requirements
补充验收标准

- 本机 Path 保留合法文件名，字符串兼容 Windows 分隔符，** 覆盖零层和多层。
- 缺目录静默，异常根只记录来源与原因，重定向根仍返回空列表。读取前核对已打开文件与校验目标。
- 空或异常项目候选仍遮蔽同名系统规则，不注入空标题。文档说明 paths 列表、引号和不支持的写法。

Verify: python -m pytest -q tests/test_context_rules_paths.py tests/test_context_rules.py tests/test_context_loader.py

## References

- parent — docs/Goal-6/tickets/epic-89-context-rules/epic-89-context-rules.md

## Notes

- F07、F08、F11、F12。保留根重定向拒绝断言，区分缺目录与异常。
