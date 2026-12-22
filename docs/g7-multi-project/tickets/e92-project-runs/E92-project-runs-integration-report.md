# E92 终端历史（AC06–07）

`PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/cli/test_runs_cmd.py tests/test_architecture_contracts.py --tb=short`，128 通过。由 `test_show_after_restart_reads_sixth_run_and_isolates_projects` 和 `test_recent_and_show_without_execution` 分别驱动独立夹具。第一组 `heagent runs recent` 只列 A-6 至 A-2，`heagent runs show A-1` 仍能回看，第二组仅列 A-4、A-3。两组 `heagent runs show B-7` 均退出 1，跨项目副本不可见。旧档保留已知值，缺失信息显示未知，读取不执行任务。当前环境为 Linux，未实测 Windows 文件系统。
