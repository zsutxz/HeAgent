---
title: "E89-S05 · 解析 paths 并按文件操作激活"
ticket: 5
baseline_revision: f78225791ddcd53f0f4c406b0daa3387321f7633
status: built
---

# E89-S05 · 条件规则匹配

## Tasks & Acceptance

- [x] 在 `rules_match.py` 解析 paths 行内及分行列表，拒绝无效条件。匹配以项目根为准，验证 Windows 路径和 `**` 零层、多层。
- [x] 在 `rules_discovery.py`、`loader.py` 区分常驻、待匹配、命中和解析失败，保留原预算、覆盖顺序与脱敏。
- [x] 在 `tests/test_context_rules.py` 验证上述行为及未命中隔离。89.4 已完成，本条独占测试文件，串行执行。

## Code Map

1. 先在 `tests/test_context_rules.py` 用加载器和真实规则目录验证解析、命中、越界、预算与遮蔽，确认旧实现失败。
2. 在 `rules_match.py` 复用共享头部分隔器，限定列表语法，按路径段匹配。
3. `loader.py` 传入本次操作路径，`rules_discovery.py` 在合并前选择正文或跳过原因。运行下列回归并核对诊断。

## Verification

```sh
python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py -k paths
python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py
ruff check src/heagent/context/rules_match.py src/heagent/context/rules_discovery.py src/heagent/context/loader.py tests/test_context_rules.py
ruff format --check src/heagent/context/rules_match.py src/heagent/context/rules_discovery.py src/heagent/context/loader.py tests/test_context_rules.py
mypy src/heagent/context/rules_match.py src/heagent/context/rules_discovery.py src/heagent/context/loader.py tests/test_context_rules.py
```

实测结果：路径专项 31 通过，规则和加载器共 76 通过，四文件 Ruff 检查、格式检查及 mypy 均通过。

补充验证：在 `f7822579` 独立工作树中核对本条七个变更文件后，`python -m pytest -q tests/test_run_commits.py tests/test_agent_loop.py tests/test_skill_meta.py --tb=short` 通过 91 项。`python scripts/quality_gate.py` 全部门禁通过，默认回归 6788 通过、73 跳过、31 未选、1 预期失败，覆盖率 93.32%。

## Design Notes

`collect_context_files` 和 `load_context_files` 接收可选 `rule_paths`，默认空集合。相对路径以调用方指定的工作区为根，统一 Windows 分隔符，解析真实路径后排除根外目标。每次调用独立去重，多个路径或多个模式命中同一候选时仅保留一份正文。文件工具事件、请求内跨轮消费由 89.6 接入。

复用 `split_frontmatter`，只接受单个 `paths` 字段及行内或分行列表。支持普通字符串、单引号双写转义和双引号 JSON 转义。以 `*` 开头的模式须加引号，避免与 YAML 别名混淆。拒绝标签、锚点、额外字段、空列表、非字符串和无效路径，不引入 YAML 运行时依赖。普通段用 `fnmatchcase`，独立 `**` 匹配任意层数。

## Implementation Notes

先写加载器测试，确认旧接口拒绝 `rule_paths`。发现阶段剥离有效头部，未命中沿用 `frontmatter`，解析失败以 `invalid_paths` 告警并跳过。两者都保留项目相对标识以遮蔽系统同名项。命中后复用既有合并、整条预算和报告，诊断不携带正文、模式或绝对操作路径。现有 `/rules` 对新增原因显示「已跳过 [invalid_paths]」。

自审复现并修复了非十进制标量、非法字符范围及单个越界字符串按字符触发规则的问题。核对常驻与待匹配隔离、符号链接越界、重复命中、UTF-8 分隔符预算及诊断脱敏，未发现遗留 Critical。Linux 下路径专项 29 项通过，45 项未选中，规则与加载器回归 74 项通过。四文件 Ruff、格式与 mypy 通过。Windows 分隔符由用例模拟，未在原生 Windows 运行。宿主另行复验和收口。

## Plan Change Log

实施范围保持不变。同步旧测试中带未知标签的头部预期，更新文件名测试替身以接收新增关键字参数，补齐 89.4 流测试替身的类型标注。

### 宿主复验与单条审查记录

- R1 初审发现分行列表误拒普通逗号路径、误收显式映射。新增两例先失败后通过，复审确认闭合。
- R2 隔离副本禁用 `**` 匹配后 3 项失败，复原后原 29 项通过。最终专项 31 项通过，完整规则与加载器回归 76 项通过，四文件 Ruff、格式及 mypy 通过。
- 提交前 `python scripts/quality_gate.py` 在默认回归约 87% 时达到 900 秒上限，退出 124。未取得完整失败详情与覆盖率，暂不提交。
- 后续在同一工作区分别加载 S04 和 S05 源码，三个暂停恢复用例均在等待 Git 状态采集时超时。按用户同意的方案，仅在 `tests/test_agent_loop.py` 的三个用例中给 `AgentLoop` 指定 `tmp_path`，保留 2 秒限制和原断言。默认 Git 配置下三项通过，跟踪未出现 `git status` 调用。
- 主工作区全仓回归通过后，运行态检查发现新增 `.alive`。独立工作树复跑保留全部检查并通过，解除上次超时阻塞。证据见 `.heagent/tmp/Goal-6/89.5/worktree-gate.log`。
