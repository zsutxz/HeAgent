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

以下两套命令各自在对应夹具的 A 项目根目录执行。两套数据相互独立，不能沿用另一套中的同名快照。

第一套对应 `test_show_after_restart_reads_sixth_run_and_isolates_projects`。A 有 A-1 至 A-6，另放入 B-7 的副本、坏档及文件名不符的快照。`recent` 应成功并依次列出 A-6、A-5、A-4、A-3、A-2。

```sh
heagent runs recent
heagent runs show A-1
heagent runs show B-7
```

第二套对应 `test_recent_and_show_without_execution`。A 只有 A-3、A-4 两条本地记录，B 实际保存 B-7，A 也放入它的副本。`recent` 应成功并依次列出 A-4、A-3。两套中查询 B-7 均应返回 1。

```sh
heagent runs recent
heagent runs show A-3
heagent runs show A-4
heagent runs show B-7
```

- AC06　新进程只列 A-6 至 A-2。A-1 仍可按完整 ID 查到项目、多行回答、两条提交和 2 个未提交变更文件。B-7 即使被复制到 A 目录仍与不存在的 ID 同样返回 1，标准输出为空。
- AC07　A-3 显示已存失败原因、无提交和 0 个变更文件。A-4 保留回答，提交和变更数均为未知。缺乏可靠终态时结果为未知。损坏、文件名不符和归属缺失的记录不影响其他结果。
- 只读核验覆盖目录项、快照 SHA-256 和修改时间。进程内对提交运行、AgentLoop 和模型路由入口计数，调用增量均为 0。新进程核验输出与文件指纹，计数探针仅覆盖进程内调用。

仓库根目录复跑，测试数据由 pytest 在临时目录创建。

```sh
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src"
python -m pytest -q -p no:cacheprovider tests/cli/test_runs_cmd.py tests/test_architecture_contracts.py
python -m ruff check --no-cache src tests scripts examples
python -m ruff format --check --no-cache src/heagent/cli/runs_cmd.py tests/cli/test_runs_cmd.py
python -m mypy --cache-dir=/dev/null src
python -m bandit -q -r src -ll
```

实现子会话报告 Linux 下 CLI 52 项、架构契约 49 项通过，包括原先失败的 `test_os_open_is_whitelisted_to_safe_open_and_lock_files`。Ruff、格式、mypy 和 Bandit 通过。宿主联合复验 100 通过、1 失败（False-state_dir 未触发替换），以宿主记录为准。未跑全仓 pytest，无真实 Windows 证据。独立复审和验收由宿主处理，旧评审结论已撤回。

### 夹具修复复验

92.2 修复前在工作区复现两个 Errno 13。改为先移动未打开的快照，按新路径真实打开，再将空状态目录替换成符号链接。原文件、打开的描述符和链接解析后的文件身份一致，单链接与拒显断言通过。工作区联合回归 101 通过，默认临时目录路径替换 12 通过。Ruff 检查与格式、mypy src、Bandit -ll 通过。全量首次超时，重跑 6973 通过、73 跳过、31 未选、1 预期失败、1 警告。随后补充读后替换反证，路径替换专项 12 项通过，CLI 与架构联合回归 102 项通过。证据见 `.heagent/tmp/g7-multi-project/92.2/fix-QsKU0D/`。全量命令 `PYTHONPATH="$PWD/src" PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider --tb=short`。

### 行为反证

在仓库根目录运行。临时目录承载测试项目，旧版 CLI 仅在第一个 Python 进程内加载。两次均使用当前测试，不切换工作树。第一条 pytest 预期失败，第二条预期通过。

```sh
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src"
export TMPDIR="$(mktemp -d)"
python - <<'PY'
import importlib, subprocess, pytest
module = importlib.import_module('heagent.cli.runs_cmd')
revision = '6efdc3011c0bad968b0cf3e6db6fda041e7a7215'
old = subprocess.check_output(['git', 'show', revision + ':src/heagent/cli/runs_cmd.py'])
exec(compile(old, '<old runs_cmd>', 'exec'), vars(module))
raise SystemExit(pytest.main(['-p', 'no:cacheprovider', '-q', '--tb=short',
                              'tests/cli/test_runs_cmd.py', '-k', 'transient_replacement']))
PY
python -m pytest -q -p no:cacheprovider tests/cli/test_runs_cmd.py -k transient_replacement
```

替换文件声明同一项目、同一 ID，目标与回答写入“替换内容”。Linux 下在打开后恢复原路径，旧版无 `O_NOFOLLOW` 的 `Path.read_bytes` 分支用 `io.open` 模拟同一替换。旧版 4 项均在输出中实际出现“替换内容”。修复后 4 项均通过，列表为空，详情未找到。此实验验证替换拒显，跨项目归属过滤另由 B-7 用例验证。

## Implementation Notes

### Code Map

- `src/heagent/cli/runs_cmd.py` 的 `recent` 与 `show` 共用 `_project_snapshots()`。仅列表按 `started_at` 倒序和完整 ID 升序截取五条。历史视图只解析归属与展示字段，保留旧快照中的已知内容。
- `tests/cli/test_runs_cmd.py` 覆盖重启、隔离、残缺快照、只读计数、文件与父目录替换、读后替换及无 `O_NOFOLLOW` 回退。

### Design Notes

按完整 ID 匹配，要求显式 `workspace_root`、`run_id` 与项目根和文件名相符。仅从已完成或失败的快照读取对应结果。文件变更信息限于已存 `dirty_files`，不扫描工作树。

`read_bytes_under_root` 不向调用者暴露描述符。为核对实际打开的文件，复用 `tools.path_safety.resolve_under_root` 和内部 `_open_walked`、`_open_resolved`。打开前 `lstat` 与 `fstat` 比对，读前读后检查普通文件、单链接、路径身份和父目录链接。内部接口变更时须同步核对调用方。

### Plan Change Log

- 2026-12-22 R2 发现检查与读取竞态，采用文件描述符 `O_NOFOLLOW` 与 `fstat` 收窄读取窗口。
- 本轮保留现场的身份核验、ID 过滤、时间偏移和目录异常处理。移除 CLI 直接调用 `os.open`，补上读后复核与临时替换反证。未改架构守卫或冻结段。
- 92.2 恢复：`False-state_dir` 移动 `runs` 后通过原 `dir_fd` 打开叶文件报 `Errno 6`。两种打开路径下，`state_dir` 用例均在真实打开叶文件后、交还 fd 前替换目录，保留原 inode、符号链接与拒显断言。交还前替换或 `fstat` 异常时关闭 fd 并重新抛出。其余分支仍在打开前替换。本次仅静态核对，验证由宿主执行。
- 2026-12-22 entry 收口补强：新增 `test_history_rejects_replacement_after_read`，在 `read()` 返回后替换快照路径，验证读后 `_same_snapshot()` 失败时不展示替换内容。专项 12 项、CLI 与架构联合 102 项通过。

### 92.2 回修说明

- 详情按目录项的 `stem` 预筛，再核对路径、项目和完整 ID。旧消息、工具结果或缺失的 `prompt` 不影响已知回答和失败原因。缺失目标在列表中显示未知。
- 仅当 `commits` 显式为空列表，且非空的 `context.metadata.vcs_base_head` 与 `base_head` 相同时显示无提交。缺少证据时显示未知。`dirty_files` 只接受非负整数，布尔值、浮点数和数字字符串均显示未知。
- 新增 `test_show_empty_commits`、`test_show_dirty_files`、`test_history_legacy_fields`、`test_show_prefilters_stem`。`test_history_rejects_replacement_after_read` 在替换前关闭被包装的流，覆盖列表、详情及去掉 `O_NOFOLLOW` 的回退路径。
- 上文验证结果均为既有记录。本次只编辑文件，复验、审查和提交由宿主执行。

### 收口复核

单条复审 R1、R2 通过。E92 复核按运行起点和收尾基线一致性判断零提交。修正后的联合测试 128 通过，全量 7000 通过，静态检查通过。最终口径见 [E92 评审](../E92-project-runs-review.md)。
