---
ticket: 1
title: E89-S01 · 发现两个目录的规则
status: built
baseline_revision: 190f119b3a225fec408649fbc28b41edd1ef177a
---

# E89-S01 · 发现两个目录的规则

## Tasks & Acceptance

对应 brief R23、E89 R1 和架构 D03、D06。无前置、未决项或检查点。

- [x] 递归读取项目根 `.heagent/rules` 和动态 `heagent_home()/rules` 的 UTF-8 Markdown，保留来源与相对路径。
- [x] 新增独立的系统规则开关，默认关闭。总开关关闭时跳过两个来源。缺目录和空目录不产生提示词块。
- [x] 在配置示例中说明系统规则开关的默认值、目录与开关依赖，并归入配置目录的「上下文」组。
- [x] 校验根与后代的真实路径，隔离越界链接和坏文件。只读取文本，带头部的规则不作为常驻正文。
- [x] 用 discovery 测试覆盖开关组合、目录重定向、递归、空结果、原上下文和安全边界。

## Code Map

- `src/heagent/config/__init__.py` 增加 `context_rules_system_enabled`。
- `.env.example` 提供 `CONTEXT_RULES_SYSTEM_ENABLED=false` 示例，`src/heagent/config/catalog/groups.py` 将该键纳入上下文可写白名单。
- `src/heagent/context/rules_discovery.py` 提供 `discover_rules` 和候选记录。
- `tests/test_context_rules.py` 提供隔离的双根夹具和 discovery 用例。
- `tests/test_config_catalog.py` 核对新键、上下文分组及白名单精确计数。

## Design Notes

调用方传项目根和配置。按来源保留候选，供 89.2 合并。89.3 在 loader 和提示层接入预算与注入，本条保持现有接缝不变。头部只识别分隔行，解析交给 89.5。

## Verification

初版宿主实测 15 passed、14 deselected。Ruff check、format --check 三文件通过，mypy 与 Bandit 两个源码文件通过。

```sh
python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py -k discovery
python -m pytest -q -rs tests/test_context_rules.py tests/test_context_loader.py
python -m pytest -q tests/test_config_catalog.py
python -m pytest -q tests/test_config.py::test_every_settings_field_is_documented_in_env_example tests/test_config_catalog.py::TestClassification::test_partition_is_complete tests/test_config_catalog.py::TestClassification::test_groups_are_emitted_once_and_cover_every_item
```

## Implementation Notes

已完成发现层、配置和测试编写。单条发现测试通过。

`discover_rules(project_root, settings)` 每次返回 `list[RuleCandidate]`。系统来源 `system` 在项目来源 `project` 前，来源内按 `relative_path` 的 POSIX 表示排序。`context_files_enabled` 关闭时提前返回，`context_rules_system_enabled` 默认为假，独立于 `context_files_user_level`。调用方传入已确定的项目根。

供 89.2 和 89.3 使用时，先按来源和相对路径判定遮蔽，再检查 `reason`。仅 `reason is None` 的 `content` 可作为常驻正文。首个非空行是 `---` 时返回 `frontmatter`，不解析 YAML，不返回正文。89.5 可在 `_read_rule` 扩展解析。目录缺失、为空或规则根被重定向时不产生候选。

静态自审未发现遗留 Critical。核对了根目录重定向、后代越界、祖先循环、坏编码隔离和开关短路。测试夹具使用 `.heagent/tmp/Goal-6/89.1/`。当前只核对空候选及原 loader 的兼容行为，完整提示词接入由 89.3 覆盖。已执行单条验收与 built 后只读审查。

审查 R1 未发现高优先级问题。R2 反证强制开启系统规则后，`test_discovery_sources_and_home_override` 第 48 行失败，逐字恢复源码后重跑 1 passed。已补齐审查指出的证据缺口。

初版仓库门禁 `python scripts/quality_gate.py` 退出 1。静态契约第 8 项报告既有未跟踪文件 `scripts/install_bmad_tickets.py` 第 60、61 行直接调用 `is_symlink()`。未运行后续全仓检查，未提交。保留现场，下轮可在隔离工作树验证本条快照。

2026-12-20 配置增量复验，配置三项全部通过。发现测试 11 通过、4 跳过、14 未选中。`-rs` 显示当前环境无法创建符号链接，本轮未复验这 4 个场景。配置分组的 Ruff 静态检查与格式检查通过。

2026-12-20 Windows 复验使用真实 NTFS 目录联接，项目 .heagent、项目规则根、系统规则根的重定向以及后代越界和循环均通过。发现测试 15 通过、1 跳过、14 未选中。完整规则与 loader 测试 29 通过、1 跳过。仅文件符号链接组合因 Windows 缺少创建权限（WinError 1314）跳过。配置三项复验通过。

2026-12-20 宿主复跑 Verification 三条命令，结果与上文 Windows 复验一致。增量只读审查 R1、R2 通过。在隔离副本移除上下文分组的 `CONTEXT_RULES_SYSTEM_ENABLED` 后，`test_partition_is_complete` 报出该键并失败，恢复分组后 1 项通过。

Windows 配置目录回归 61 项通过。容器 Python 3.11 在含 Git 索引的提交快照执行 `python scripts/quality_gate.py`，6741 通过，覆盖率 93.26%，所有门禁通过。平台差异与首轮失败见进度表。

## Plan Change Log

2026-12-20 用户批准在 89.1 同步白名单精确计数，新增键名及分组断言。保留既有验收条件。

初稿按 89.1 的 write_set 划定范围。实现后补充候选字段语义及静态自审结论，范围未变。

2026-12-20 按 05b 决策（`e52a9529`）补齐配置示例和分组，追加三个配置回归用例。原发现逻辑与验收命令不变。

2026-12-20 将目录越界和循环单独列为一组，在 Windows 用目录联接建夹具。保留同时包含文件符号链接的原始组合及其读取边界、顺序与错误原因断言。
