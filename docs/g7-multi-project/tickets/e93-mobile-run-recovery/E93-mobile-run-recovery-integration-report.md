# E93 断线和结果恢复（AC08–11）

`awk -f .heagent/tmp/g7-multi-project/93.1/check.awk docs/g7-multi-project/client-checklist.md` 输出 `1 4 4 1 1`。结合 PRD 第 24–27 行逐项复读，覆盖未知受理不补发、重启去重、跨项目离线完成及过期缺口。

`PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests/network/test_run_detail_endpoint.py tests/network/test_ws_server.py --tb=short`，71 通过，一条弃用警告。覆盖终态原因、未知运行、盘上回填以及 WS 不提供 HTTP 路由。恢复依赖同实例可达的独立 HTTP 详情接口。仅 WS 时保留消息并提示详情不可用。自测说明中的手机端计数为预期，未实测 Android。
