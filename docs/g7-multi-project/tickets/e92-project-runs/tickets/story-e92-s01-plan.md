---
title: "E92-S01 · 查看当前项目最近五次运行"
ticket: 1
status: built
baseline_revision: 9396ef95636d776e499c46c03c47fd35c838270f
---

# E92-S01 · 查看当前项目最近五次运行

仅 92.1，依据 brief R14、G7-ADR-007 和 E92 首条契约。无前置依赖。

## Tasks & Acceptance

<frozen-after-approval>

1. 在 `runs` 命令组加入 `recent`，只读当前项目 `WorkspacePaths.runs` 的已有快照。隔离损坏、异项目和链接记录，保留供详情复用的未截断读取入口。
2. 按开始时间倒序、同时间按完整运行 ID 升序取五条，逐行展示时间、目标摘要、状态和运行 ID。空项目明确提示。
3. AC06（R14）在 A 保存六次运行、B 保存一次，重启后核对 A 仅显示最近五条及顺序、四字段。覆盖空项目、同时间与隔离场景。查询前后文件集、快照内容不变，不启动运行或模型。

</frozen-after-approval>

## Verification
本轮下列命令 23 通过。临时把 > 改为 >= 后 80 字符用例失败，复原后 3 通过。全量 6944 通过，静态检查通过。

宿主在仓库根目录执行。

```sh
mkdir -p .heagent/tmp/g7-multi-project/92.1
TMPDIR="$PWD/.heagent/tmp/g7-multi-project/92.1" PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider --basetemp=.heagent/tmp/g7-multi-project/92.1/pytest tests/cli/test_runs_cmd.py
```

## Implementation Notes

### Code Map

- `src/heagent/cli/runs_cmd.py` 增加项目快照迭代、排序与 `recent` 输出，保留 `auto-resume` 行为。
- `tests/cli/test_runs_cmd.py` 用真实快照、新进程 CLI 和目录指纹覆盖 AC06。

### Design Notes

用 `RunSnapshot` 校验磁盘数据，要求显式记录 `context.workspace_root` 和与文件名一致的 `run_id`。列表采用 `context.started_at`，目标取 `prompt` 单行摘要。详情不在本票实现。

### Plan Change Log

- 初始 draft，按宿主 Step 06 契约直接执行，不渲染。验证、审查、进度与提交由宿主负责。

### 实现评审结论

静态复核 92.1 的 PLR2004 修复。`heagent runs recent` 的目标摘要以 `_GOAL_SUMMARY_LIMIT` 统一控制长度，超过 80 字符时为省略号预留一位。补充旧快照的边界用例，空白归一后恰好 80 字符应原样保留，81 字符应显示前 79 字符和 `…`。项目过滤、排序和只读路径未改动。独立 R1、R2 通过。无模型调用依据为只读调用路径与文件指纹，未单独计数。
