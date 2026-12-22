---
title: "E92-S02 · 按运行 ID 回看项目内详情"
ticket: 2
status: built
baseline_revision: 06f368596896597a33dd52f85589e7615b7fe354
---

# E92-S02 · 按运行 ID 回看项目内详情

依据 R15、G7-ADR-007 和 E92 第二条契约，依赖 92.1，risk high，hitl false。

## Tasks & Acceptance

<frozen-after-approval>

1. 在 `runs` 下按完整 ID 查询 `_project_snapshots()` 全集，沿用显式项目归属和文件名核验。输入不拼路径，其他项目和不存在统一提示未找到。
2. 只读展示项目、最终回答或失败原因、提交和文件变更。缺失信息明确为未知，不从消息或当前工作树推测结果。
3. AC06、AC07 在重启后查询 A 第六近的记录、失败和残缺快照，再查询 B 的 ID。核对已知内容、未知字段、跨项目隔离和单条损坏容错，文件指纹不变，提交与模型调用增量均为零。

</frozen-after-approval>

## Verification

在仓库根目录使用 `.heagent/tmp/g7-multi-project/92.2` 作为临时目录运行 `python -m pytest -q tests/cli/test_runs_cmd.py`。

示例在 A 项目根目录依次执行。

```sh
heagent runs recent
heagent runs show A-1
heagent runs show A-3
heagent runs show A-4
heagent runs show B-7
```

## Implementation Notes

实现 `heagent runs show RUN_ID`，复用当前项目快照迭代器，展示项目、结果、失败原因、提交和变更摘要。读取快照时在支持的平台使用 `O_NOFOLLOW` 加文件描述符和 `fstat`，避免检查后路径被替换成链接。定向 29 项测试、Ruff、格式检查和 diff 检查通过。R1 通过。R2 发现的检查读取竞态已落改，复验 29 项通过。等价路径兼容性保留为低风险说明，当前生产快照写入规范绝对路径。

### Code Map

- `src/heagent/cli/runs_cmd.py` 增加 `show` 命令和抗替换读取路径。
- `tests/cli/test_runs_cmd.py` 覆盖详情、隔离、残缺、损坏和只读行为。

### Design Notes

详情查询只从当前项目快照全集按完整 ID 匹配，不拼接用户输入路径。缺失字段显示未知，单条损坏记录跳过。`O_NOFOLLOW` 不可用的平台保留现有链接检查回退路径。

### Plan Change Log

- 2026-12-22 R2 发现检查与读取竞态，采用文件描述符 `O_NOFOLLOW` 与 `fstat` 收窄读取窗口。

### Review Conclusion

R1 通过。R2 的 M1 已落改并复验，未发现阻断项。E2 作为证据边界记录，未扩大实现范围。

## Verification

宿主在仓库根目录执行。

```sh
python -m pytest -q -p no:cacheprovider --basetemp=.heagent/tmp/g7-multi-project/92.2/pytest tests/cli/test_runs_cmd.py
python -m ruff check src/heagent/cli/runs_cmd.py tests/cli/test_runs_cmd.py
python -m ruff format --check src/heagent/cli/runs_cmd.py tests/cli/test_runs_cmd.py
python -m ruff check src tests scripts examples
python -m mypy src
python -m bandit -q -r src -ll
```

结果：29 passed，Ruff、格式、mypy、Bandit 和 diff check 通过。单条损坏、跨项目、缺失字段、提交与模型调用增量和目录指纹回归均通过。

### 原计划评审结论

92.1 已提供未截断的项目快照迭代器，现有快照字段满足本票，无需修改存储或启动运行。
