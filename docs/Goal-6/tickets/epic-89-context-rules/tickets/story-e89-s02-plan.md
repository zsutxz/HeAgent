---
ticket: 2
title: E89-S02 · 稳定合并并隔离异常文件
status: built
baseline_revision: 9cba8b6092b93ec88cca1516612d075cfc79207e
---

# E89-S02 · 稳定合并并隔离异常文件

## Tasks & Acceptance

对应 R24、E89 R2、架构 D03 与 D06，前置 89.1 已 built。

- [x] 按相对 POSIX 路径稳定排序，项目版遮蔽同路径系统版，子目录同名规则共存。
- [x] 遮蔽先于有效性判定。项目文件无效时不回退，记录跳过来源、相对路径与原因，不保留正文。
- [x] 隔离坏编码、读取异常、循环与越界链接，不影响同根或另一根中的正常规则。

## Code Map

- `src/heagent/context/rules_discovery.py` 发现并标记异常候选。
- `src/heagent/context/rules_merge.py` 合并双根候选，分开返回有效规则和跳过记录。
- `tests/test_context_rules.py` 验证覆盖、排序、异常隔离及诊断边界。

## Design Notes

沿用 89.1 的 `RuleCandidate`。用完整相对路径判定覆盖，独立于输入枚举顺序。保留同路径双方的来源及判定结果。预算与展示顺序由 89.3 处理。

## Verification

```sh
python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py -k merge
python -m pytest -q -rs tests/test_context_rules.py tests/test_context_loader.py
```

## Implementation Notes

`merge_rules(discover_rules(project_root, settings))` 返回 `MergedRules`，其中 `rules` 只含可用规则，`skipped` 仅含来源、相对路径和原因。项目规则异常或带头部时保留原原因，对应系统版标为 `shadowed`。目录枚举失败记为 `unreadable`，祖先循环及解析时的循环链接记为 `cycle`。本条未接入提示层。

自审核对了逆序输入、完整相对路径、异常项目文件遮蔽、跳过记录无正文、根外目标未读及正常文件保留。Windows 下 merge 4 通过、1 跳过、28 未选中。规则及 loader 共 32 通过、1 跳过。目录联接实测通过，文件符号链接因 WinError 1314 跳过。Ruff 检查、格式检查及指定 `.lockenv` 依赖的 mypy 均通过。

宿主复核 R1、R2 通过。隔离副本仅让有效项目文件遮蔽系统版时，`test_merge_invalid_project_still_shadows_system` 捕获三条意外恢复的规则。复原后转绿。Python 3.11 容器规则与 loader 33 项全过，包含文件符号链接。全仓门禁 6744 通过，覆盖率 93.28%，无遗留阻塞发现。

## Plan Change Log

按 89.2 已批准写集建立初稿。
