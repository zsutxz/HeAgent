# E90 项目归属、隔离与容量（AC01–05）

仓库根执行 `PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/test_http_console_project_run.py tests/test_ws_project_adapter.py tests/network/test_ws_remote_flow_live.py tests/network/test_ws_e2e.py tests/test_shell_project_workspace.py tests/network/test_http_run_service.py tests/test_g7_rules_snapshot.py --tb=short`，225 通过。覆盖会话绑定、失效目标、四类执行路径、项目与全局容量优先级和规则加载快照。按项目拒绝后不自动排队，另一项目有空位可继续。迟到事件和恢复另见总报告四项实测。
