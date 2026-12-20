---
title: "E89-S11 · 统一规则发现与路径解析边界"
ticket: 11
baseline_revision: dbbee04bbb5fb1cd9fc6525ccb2a2eb656041110
status: built
---

## Code Map

`rules_match.py` 解释路径，`rules_discovery.py` 校验规则根与读取目标，`rules_merge.py` 保留遮蔽，`docs/frame/context.md` 记录头部子集。89.12 依赖本条，串行执行。

## Design Notes

沿用 89.9 的空正文诊断和 89.10 原名比较。只为字符串转换跨平台分隔符。缺目录静默，根异常日志不带路径。读取时比较打开文件的身份与已校验目标，保留根外、循环和重定向拒绝检查。

<frozen-after-approval>

## Tasks & Acceptance

- F07 核对本机 Path、字符串、Windows 分隔符、** 的零层与多层匹配。
- F08 区分缺失和异常规则根，验证日志脱敏与读取目标一致性。
- F11 空候选和异常项目文件不注入正文且保留遮蔽。
- F12 说明 paths 头部子集、转义和不支持的形式。

## Verification

`python -m pytest -q tests/test_context_rules_paths.py tests/test_context_rules.py tests/test_context_loader.py`

</frozen-after-approval>

## Plan Change Log

初版覆盖 E89 R1、R2、R5、R8。

## Implementation Notes

F07 保留本机路径段，字符串仍兼容 Windows。F08 根目录异常仅记录来源和原因，读取前核对打开文件的身份与路径。保留原重定向拒绝断言，两个读取测试随实际接口改用 Path.open。F11 无正文候选保留遮蔽。F12 补充列表、转义与限制。文档初稿的无关改动已撤销，复查仅规则部分两处差异。

Linux Python 3.11 实测验证命令 111 通过。另跑 `python -m pytest -q tests/test_context_rules_controls.py tests/test_context_rules_budget.py tests/test_docs_links.py` 29 通过。Ruff、格式检查和 mypy 通过。`.heagent/tmp/Goal-6/89.11/check-Va1Y3m/` 隔离基线 10 失败 3 通过，撤销 samestat 比较导致读取前断言失败，复原后 13 通过。未实跑 Windows。

独立只读审查 R1、R2 通过，规格与证据一致，身份核验反证有效，无阻断项。
