# E92 三审中间证据（未放行）

基线 9396ef95 到 6efdc301。三镜头已返回，先前草稿结论撤回。未完成修复后独立复审。原工作区 `.heagent/tmp/g7-multi-project/92.2/` 的 `review.invalid`、`retrospective.invalid` 仅用于追溯，不可用作验收依据。

- R1 低，AC07 无可靠终态与隔离证据需在报告列出。测试 `test_show_never_infers_terminal_result` 验证未知，不改冻结段。详情使用已存提交和未提交变更文件数。
- R2、R3 共同命中，文件替换和无 O_NOFOLLOW 分支风险。工作树 `runs_cmd.py` 的 `_read_project_snapshot` 已复核打开前后文件身份、链接及父目录。补充 ID、目录异常、显式 null、偏移时间和只读验证。真实 Windows 环境尚无证据。既有 auto-resume 不属于 E92 改动。
- 旧版读取器运行 `-k history_rechecks_paths_before_read` 8 项失败，其中有 `assert replaced` 未触发，不能把它解释成实际读到异项目数据。需追加针对实际行为的反证。复原后 `tests/cli/test_runs_cmd.py` 48 通过。Ruff check 和 format 检查 src tests scripts examples、mypy src、Bandit -ll、两文件 diff --check 通过。
- 全量 `python -m pytest -q` 退出 1。本轮导出了定向 TMPDIR，首个失败为 `tests/network/test_http_console_config.py::test_panel_reports_the_write_gate_so_the_ui_can_disable_editing`，夹具退出时 FileNotFoundError。原始日志见临时目录 full。下一轮先使用默认 TMPDIR 在独立进程复测首例和全量，对照同环境基线，再做独立复审及收口。

## 2026-12-22 默认临时目录复测

`env -u TMPDIR python -m pytest -q tests/network/test_http_console_config.py::test_panel_reports_the_write_gate_so_the_ui_can_disable_editing` 单测通过。`env -u TMPDIR python -m pytest -q` 退出 1，6968 通过、1 失败、73 跳过、31 未选、1 预期失败。唯一失败为 `tests/test_architecture_contracts.py::test_os_open_is_whitelisted_to_safe_open_and_lock_files`。该守卫仅允许 tools/path_safety.py 和 pub/persist.py 使用 os.open。HEAD 与未提交修复均含直接调用，当前位于 src/heagent/cli/runs_cmd.py:188。日志 `.heagent/tmp/g7-multi-project/92.2/full-default.log`。未做基线全量对照，不能据此断定上次夹具失败的原因。

## 2026-12-22 安全读取内核复验

宿主加载 6efdc301 版本运行 transient_replacement，4 项失败且输出含替换内容，工作树同组 4 项通过。`TMPDIR=$PWD/.heagent/tmp/g7-multi-project/92.2 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=$PWD/src python -m pytest -q -p no:cacheprovider tests/cli/test_runs_cmd.py tests/test_architecture_contracts.py` 退出 1，100 通过，架构检查全部通过，唯一失败为 `test_history_rechecks_paths_before_read[False-state_dir]`，第 619 行 `assert replaced` 为假。尚无证据表明发生误读。下轮先检查 CliRunner 捕获的异常、返回码及替换回调是否执行，保留行为断言。宿主后续静态检查与全量未运行。子会话无法加载 loop 原文，使用所给约束及 bmad-build 快照，宿主依照原文验收，未予放行。

## 2026-12-22 状态目录回归续跑

首次委派 d680dfbacb43406dbc61f7e5365f8695 误用 uv 渲染入口，返回 127。宿主已提供步骤全文，重试 c0da1e6c495e4235be34164db8cb3cad 的诊断及测试夹具修改任务被自动安全审查以可能存在网络安全风险为由拦截。测试文件已有未验收的夹具与错误报告改动。未取得完整测试结论，不能确认原始失败原因。依总则 10 停止，未提交。

## 2026-12-22 宿主入口联合复验

```sh
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src" TMPDIR="$PWD/.heagent/tmp/g7-multi-project/92.2"
python -m pytest -q -p no:cacheprovider tests/cli/test_runs_cmd.py tests/test_architecture_contracts.py
```

退出 1，100 通过、1 失败。仅 `test_history_rechecks_paths_before_read[False-state_dir]` 失败。夹具已完成移动和创建链接，置 `replaced = True` 后，`real_open` 打开 `swap.json` 抛出 `[Errno 6] No such device or address`，在 `tests/cli/test_runs_cmd.py:629` 转为显式失败。尚未确认底层原因，也不能据此推断发生误读。日志位于 `.heagent/tmp/g7-multi-project/92.2/host-resume-check.log`。本轮未进入新实现、静态检查、全量测试或独立复审。

## 2026-12-22 再次入口复验（host-entry-kFsmMV）

沿用上节环境和联合 pytest 命令，退出 1，100 通过、1 失败，30.24 秒。唯一失败为 tests/cli/test_runs_cmd.py:629 的 test_history_rechecks_paths_before_read[False-state_dir]。替换后 real_open 打开 swap.json 返回 Errno 6。尚未确定原因。日志位于 `.heagent/tmp/g7-multi-project/92.2/host-entry-kFsmMV`。依 loop 总则 10 保留 blocked，未进入实现、静态检查、全量或复审。

## 2026-12-22 打开后替换复验

沿用上节 TMPDIR、PYTHONPATH 和联合 pytest 命令。state_dir 改在真实打开叶文件后、交还描述符前替换，保留身份、链接和拒显断言。两个分支均在移动 .heagent/runs 到 moved/runs 时收到 Errno 13，tests/cli/test_runs_cmd.py:619 报夹具失败。未到拒显断言，尚不能判断产品行为。退出 1，99 通过、2 失败，31.26 秒。日志 `.heagent/tmp/g7-multi-project/92.2/host-timing-fKUJK1`。下轮先隔离打开文件时的目录移动限制，核实能否在不移动打开文件的情况下维持同一 inode 和链接断言。

## 2026-12-22 入口复验与目录移动对照（entry-check-a7VsUa）

在 `.heagent/tmp/g7-multi-project/92.2/entry-check-a7VsUa/` 运行 `python check.py`。四组分别创建独立目录和普通文件，尝试将 `.heagent/runs` 移到 `moved/runs`。未打开任何文件、仅持有目录描述符均成功。仅打开叶文件、同时打开叶文件和目录均返回 Errno 13。结果见 `check.log`，仅代表本工作区文件系统。

沿用前述 TMPDIR、PYTHONPATH 和 PYTHONDONTWRITEBYTECODE 运行 `python -m pytest -q -p no:cacheprovider tests/cli/test_runs_cmd.py tests/test_architecture_contracts.py`，退出 1，99 通过、2 失败，30.71 秒。`joint.log` 中两个 state_dir 分支均在 tests/cli/test_runs_cmd.py:619 报相同错误，尚未到达拒显断言。下轮评估在打开前准备目录布局，避免移动含已打开文件的目录，仍须验证同一文件身份、链接替换与拒显行为。

## 最终复验

先前夹具错误已解决。e20bf25e 单条复审通过，后续三审修正后的联合测试 128 通过，全量 7000 通过，见 auto-e20bf25e/joint.log、full.log。
