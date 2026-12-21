# E89 规则加载集成报告

## 评审发现

2026-12-21 在 `fe02fefb` 核验 R23–R30。[三审](epic-89-context-rules-review.md) 与[回顾](epic-89-context-rules-retrospective.md)确认 13 项均已闭合。89.9 修正预算，89.10 处理原始路径，89.11 统一发现与解析，89.12 修复请求恢复及清窗。旧快照缺少区间信息时，完全仿照生成结构的示例仍可能产生歧义。未实测 Windows。

## 质量门禁

隔离检出 `fe02fefb`，在仓库根设置 `export PYTHONPATH="$PWD/src"`。以下为 12 份计划中去重后的验证记录。首批终端超时后按已落盘结果续跑，测试组存在重叠，不累计计数。

| 命令 | 实测结果 |
|---|---|
| `python -m pytest -q tests/test_context_rules_budget.py tests/test_context_rules.py tests/test_context_loader.py` | 107 passed in 78.06s (0:01:18) |
| `python -m pytest -q tests/test_context_rules_controls.py tests/test_context_rules.py tests/test_context_loader.py` | 113 passed in 67.20s (0:01:07) |
| `python -m pytest -q tests/test_context_rules_paths.py tests/test_context_rules.py tests/test_context_loader.py` | 111 passed in 61.72s (0:01:01) |
| `python -m pytest -q tests/test_context_rules_lifecycle.py tests/test_context_rules.py tests/test_context_loader.py tests/test_agent_loop.py` | 167 passed in 148.52s (0:02:28) |
| `python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py -k discovery` | 16 passed, 82 deselected in 4.19s |
| `python -m pytest -q -rs tests/test_context_rules.py tests/test_context_loader.py` | 98 passed in 82.89s (0:01:22) |
| `python -m pytest -q tests/test_config_catalog.py` | 61 passed in 2.60s |
| `python -m pytest -q tests/test_config.py::test_every_settings_field_is_documented_in_env_example tests/test_config_catalog.py::TestClassification::test_partition_is_complete tests/test_config_catalog.py::TestClassification::test_groups_are_emitted_once_and_cover_every_item` | 3 passed in 1.29s |
| `python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py -k merge` | 5 passed, 93 deselected in 3.04s |
| `python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py -k prompt` | 12 passed, 86 deselected in 5.44s |
| `python -m pytest -q tests/test_runtime_config.py::test_build_system_prompt_honors_snapshot` | 1 passed in 1.12s |
| `python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py -k command` | 7 passed, 91 deselected in 3.95s |
| `python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py tests/test_slash_help.py tests/test_architecture_contracts.py` | 170 passed in 86.12s (0:01:26) |
| `python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py -k paths` | 32 passed, 66 deselected in 13.23s |
| `python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py` | 98 passed in 70.58s (0:01:10) |
| `ruff check src/heagent/context/rules_match.py src/heagent/context/rules_discovery.py src/heagent/context/loader.py tests/test_context_rules.py` | All checks passed! |
| `ruff format --check src/heagent/context/rules_match.py src/heagent/context/rules_discovery.py src/heagent/context/loader.py tests/test_context_rules.py` | 4 files already formatted |
| `mypy src/heagent/context/rules_match.py src/heagent/context/rules_discovery.py src/heagent/context/loader.py tests/test_context_rules.py` | Success: no issues found in 4 source files |
| `python -m pytest -q tests/test_context_rules.py -k runtime` | 12 passed, 66 deselected in 28.93s |
| `python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py -k runtime` | 12 passed, 86 deselected in 33.61s |
| `python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py -k controls` | 10 passed, 88 deselected in 26.14s |

## 系统集成结论

通过。两个项目的同名规则分别生效，修改与启停在下一请求可见。条件规则在工具命中后的下一轮注入，重复命中仍为一份，取消后不带入新请求。超预算及无效路径有诊断，拒绝启停时磁盘内容保持原状。普通及流式恢复均不复活已删除的动态规则，清窗后保留摘要，规则字节数与模型输入一致。重试与流式回退均未重复注入。跨模块和完整门禁见[系统集成报告](../../step-08-system-integration-test/system-integration-test.md)。
