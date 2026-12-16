---
title: "E88-S12 · 工作流与镜像契约验证"
ticket: 12
baseline_revision: "9eacd895748297b80c9815c63d894b42637acb56"
status: built
---

<frozen-after-approval>

## Tasks & Acceptance

跳过性能比较和多键覆盖版本会被测试拦截，发布条件行尾空白兼容，ADR 索引与实际比较一致。

## Verification

`python -m pytest -q tests/test_benchmark_history.py tests/test_release_workflow_contract.py tests/test_image_version.py`

</frozen-after-approval>

## Code Map

["tests/test_benchmark_history.py", "tests/test_release_workflow_contract.py", "tests/test_image_version.py", "docs/decisions/README.md"]

## Implementation Notes

88.12 · bug · high · R7 / R8 / R10

- 按步骤检查上传前的 `scripts/benchmark_history.py check` 和首次运行参数。在内存中注入作业或步骤 `if: false`、条件表达式、注释和 `echo`，逐项断言检查失败。
- 检查 runner 中每条 `LABEL` 的所有键。反例覆盖注释掉版本、后续多键覆盖、续行带注释和同一行重复键。注释或描述值中提及版本键可通过。
- 发布条件允许行尾空格和制表符，仍拒绝额外文本与重复条件。ADR-001 索引同步当前脚本与超过 10% 的失败阈值。

## Verification Results

指定 pytest 命令通过 49 项，跳过 1 项（HEAD 无 `v*` 标签）。另运行 `python -m pytest -q tests/test_release_intent.py`，12 项通过。三个测试文件均通过 Ruff 检查。验证限于本地静态契约和离线样本。

## 收口审查

前两轮先后发现作业尾部条件、单双引号条件键漏检。新增用例分别先失败 1 项、4 项。按当前 CI 缩进扫描整个作业和比较步骤的条件键后，原验证命令 54 passed、1 skipped（HEAD 无版本标签）。Ruff 通过。
第三轮独立审查通过，作业尾部、步骤首键及内部三处共 9 个条件反例均被拦截。
