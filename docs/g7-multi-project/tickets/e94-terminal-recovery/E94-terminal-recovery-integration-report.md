# E94 服务端历史恢复集成验收

## 评审发现

复审 G7-R1、G7-R2 与 E94 三审九项均已处理。首轮全量 7038 通过、4 失败、1 错误。旧七字段断言两项失败，改在既有 metadata 内按运行 ID 记录维护归因，撤销新增顶层字段。旧发布器缺超时接口，改为可选注册。共享台账补 A93 来源，延期状态保留。归档副本缺 Git 索引，改用独立工作树。

## 质量门禁

`PYTHONPATH=src python -m pytest -q tests/network/test_terminal_recovery.py tests/network/test_run_detail_endpoint.py tests/test_deferred_ledger.py tests/test_http_events_rollout.py tests/test_run_commits.py tests/test_shipped_assets.py` 90 通过。最终版本 15f7c590 全量和跨项目命令见[总报告](../../step-08-system-integration-test/system-integration-test.md)。

## 系统集成结论

首帧后取消、请求时限、空闲时限和工具时限分别核对实时结果、B 触发 A 淘汰、关闭并重建服务实例后重复 HTTP GET。原 ID、项目和原因一致，运行及模型调用无增量，快照不变。另用新进程运行陈旧清理后核对四类历史详情。关停不推断用户取消。测试 provider 与工具阻塞均受控，未连接外部模型。写盘失败、缺失快照或抢锁失败时只能依已有证据回查。
