---
title: "E90-S05 · 记录项目规则加载快照"
ticket: 5
status: built
baseline_revision: 23ded072c7a8c15010753b75d12f1be76844ddac
---

# E90-S05 · 记录项目规则加载快照

仅 90.5。依据 `brief.md`、`architecture-multi-project/architecture-multi-project.md`、`tickets/e90-project-runtime/e90-project-runtime.md` 全文和同目录 `entries.toml` 第 5 项。覆盖 R09、R10，遵循 G7-ADR-006。after = []，hitl = false，risk = medium，parallel_group = base。范围为服务端上下文和 CLI，不含手机。

## Tasks & Acceptance

<frozen-after-approval>

1. 在 `render_context` 从本次 `ContextBundle.files` 与 `omitted` 记录独立的项目文件诊断行，沿用预算及排序，排除用户级文件。
2. 无参数 `/rules` 只展示上次请求留存的诊断，转义路径控制字符，保留规则启停与会话状态处理。
3. 以真实请求渲染和命令输出对照测试文件选择、预算、只读查询与请求丢弃。

- AC1（R09）同层 `AGENTS.md` 与 `CLAUDE.md` 并存时，逐项对照实际提示词，显示项目相对路径和完整、截断或因字节预算不足省略的状态。诊断不改变提示词和预算。
- AC2（R10）改动文件后禁止扫描和读取再查询，结果保持一致。项目文件诊断不保存正文、绝对路径或整个 bundle，输出无正文。
- AC3（R10）丢弃请求后看不到旧结果或本次结果，未记录和禁用时保留既有提示。

</frozen-after-approval>

## Verification

由宿主在仓库根目录复跑。临时目录限定在本票下。

```sh
mkdir -p .heagent/tmp/g7-multi-project/90.5
PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider --basetemp=.heagent/tmp/g7-multi-project/90.5/pytest tests/test_g7_rules_snapshot.py
```

## Implementation Notes

### Code Map

- `src/heagent/context/loader.py` 的 `ContextBundle._project_files` 保存项目文件快照，`render_context` 每次将其赋给 `RuleReport.project_files`。
- `src/heagent/agent/system_prompt.py` 已按请求捕获诊断并支持丢弃，沿用现有生命周期。
- `src/heagent/cli/rules_command.py` 在 `_show` 中单独展示项目文件，启停仍操作 `rows`。
- `tests/test_g7_rules_snapshot.py` 覆盖选择、预算、修改后查询、路径安全及请求生命周期。

### Design Notes

加载器允许同层两个文件同时入选。扫描用户文件后记录项目起始索引，按保留、再省略的顺序从预算结果提取项目相对路径和状态，各组保持原层序。后续重算规则时复用该快照。沿用 `repr` 转义和 `RulesCommand.request()` 的清空逻辑。宿主独占 mark、验证、审查、交接与进度维护。

### Plan Change Log

- 初始 draft。bmad-build 启动返回 `sh: 1: uv: not found`，按宿主给出的 Step 06 契约手工执行。无范围调整。
- `tests/test_context_rules.py` 已超过仓库千行约定，其夹具固定在 Goal-6 下写临时文件。本票新增用例统一放入 `tests/test_g7_rules_snapshot.py`，使用 `tmp_path` 和指定的 `--basetemp`。
- 定向命令仅运行本票用例，各用例使用独立仓库边界。通用加载器测试含无仓库标记场景，在仓库内指定临时目录会受上层规则文件干扰。
- Step 06 原票修复。项目内字面路径 `~/.heagent/AGENTS.md` 可与用户文件同标签，改按扫描索引区分来源。新增真实同名文件完整保留、项目文件省略及规则重算后的回归断言。

宿主复核与独立复审 R1、R2 通过。清空快照后三种预算均判红。按索引修复同名标签后计划命令 9 通过，全量 6925 通过。
