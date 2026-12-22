# Goal-7 调研与现状核对

## 市场综述

[LangSmith Agent Server](https://docs.langchain.com/langsmith/double-texting.md) 将拒绝和排队列为两种不同策略，默认排队。文档未标注发布日期，访问于 2026-12-21。搜索服务超时后直接核读官方文档。单个案例不足以推断行业偏好。

## 决策驱动因素

内部证据取自 2026-12-21 的仓库快照 `58545cd2`，核对日期同日。未单独发布的文件以快照日期为准。

`src/heagent/network/http_server/service.py` 的 `_start_run_now` 在创建记录前检查项目名额，再检查全局名额。`run_conflict` 和 `total_inflight_limit` 可能对应不同原因。按[首轮 Q1](../step-01-grill/grill.md) 选择 A，验证跨项目并行时要给全局保留空位。

## 三项待查事实与证据缺口

1. **客户端**　2026-12-21 本机目录检索未找到 `aihome-client`。源码版本、项目选择、草稿和延迟回复的实际表现均为 gap。
2. **请求归属**　`src/heagent/cli/http_console.py` 的 `start_project_run` 按项目取得运行时并解析会话，创建运行时传入二者。`src/heagent/cli/ws_project_adapter.py` 的 `_submit` 仅投影运行 ID 与状态。手机如何关联发送目标与迟到的回复仍为 gap。
3. **执行环境**　[Goal-6 进度](../../Goal-6/progress.md) 2026-12-21 记录 E88.13 指定回归 246 通过、8 跳过。当前 Linux 环境未找到 adb、Docker、Firejail，Windows、真实沙箱和 Android 的切换实测仍为 gap。

## 需求总结

已确认服务端有按项目判断名额和保存运行归属的基础。2026-12-21 在上述快照执行以下现有测试，220 项通过。测试覆盖控制台、适配器、运行服务、Shell 和上下文规则，未验证 Android 界面和跨端联调。

```sh
python -m pytest -q -rs tests/test_http_console_project_run.py tests/test_ws_project_adapter.py tests/network/test_http_run_service.py tests/test_shell_project_workspace.py tests/test_context_rules.py
```
