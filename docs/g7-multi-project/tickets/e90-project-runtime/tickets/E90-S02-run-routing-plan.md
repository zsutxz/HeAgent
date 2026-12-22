---
title: "E90-S02 · 核对迟到事件归属"
ticket: 2
status: built
baseline_revision: a7dbfff6ba84dfcc093f07a7cc3e385029e66c0d
---

# E90-S02 · 核对迟到事件归属

依据 `brief.md`、架构 ADR-002、003、008、009、`e90-project-runtime.md` 与 `entries.toml` 第 2 项。覆盖 R05、R06，依赖 90.1，runtime 组，高风险，无人工验收点。因既有目录不可读，无法完整审计并行写集，本票串行执行。

## Tasks & Acceptance

<frozen-after-approval>

1. 核对 `src/heagent/network/ws_protocol.py`、`src/heagent/network/ws_commands.py` 的提交、查询和订阅契约。沿用单连接逐次确认、按回执运行 ID 订阅和服务端记录核对会话的方式。保持默认作用域和帧字段不变。
2. 在 `tests/network/test_g7_run_routing.py` 复用真实监听器、项目控制台和运行服务，由脚本模型分段输出并控制完成顺序。先订阅 A 并收到首段，再提交 B。B 完成后才放行 A，随后回到 A 发起新一轮。
3. 在运行中断开订阅，保留已处理序号，断线期间产生下一段。重连先用 `runs` 按原 ID 核对状态，再以 `last_event_id` 补收并跟随至终态。比较恢复前后的运行集合和模型调用。

- AC1（R05、R06）B 先完成时 A 仍在运行。两条订阅各自从序号 1 连续到唯一成功终态，内容与对应运行记录一致，无对方回复。
- AC2（R05、R06）按回执 ID 查到 A、B 各自的项目和不同会话。切回 A 的新运行复用 A 会话，模型历史含 A 的迟到回复且不含 B 的回答。
- AC3（R05、R06）查询仍在运行的原任务，续流从游标下一条开始。拼接前后两段与原记录逐条一致，终态只出现一次，查询和续订均不新增运行或模型调用。

</frozen-after-approval>

## Verification

由宿主在仓库根目录运行，确认新增两例实际执行，并复跑既有多项目、默认作用域及游标回归。

```sh
python -m pytest -q tests/network/test_g7_run_routing.py
python -m pytest -q tests/network/test_multi_project_live.py tests/network/test_ws_remote_flow_live.py tests/network/test_ws_e2e.py tests/test_http_console_project_run.py
```

## Implementation Notes

### Code Map

- `ws_protocol.py` 定义 `WsAckFrame`、`WsRunsFrame` 与 `WsEventFrame`。`ws_commands.py` 处理集合提交及 `list_runs()` 查询。单运行 URL 提供运行 ID。
- `ws_server.py` 的 `_prepare_subscription` 按 ID 查记录，`replay_then_follow` 衔接缓冲与实时事件。只读核对现有实现。
- `tests/network/test_multi_project_live.py` 提供真实服务装配及按输入生成不同回答的模型替身。新增测试用独立信号控制事件顺序，参照 `test_ws_remote_flow_live.py` 和 `test_ws_e2e.py` 的订阅方式。

### Design Notes

沿用 E90-S01 的真实控制台、运行记录和快照结论。前票已覆盖提交复核和默认工作区，本票通过 `service.run(run_id)` 查项目和会话，额外检查续聊时模型实际收到的历史。现有协议支持所需操作，计划只补测试。临时副本仅限 `.heagent/tmp/g7-multi-project/90.2/`。冻结冲突交宿主处理，状态、验收、审查和提交由宿主负责。

### Plan Change Log

- Step06 依据宿主已提交的规划交接补齐基线、任务和验收，保留原 ticket 与 draft。环境缺少 `uv`，未生成技能工作流。既有并发测试同时放行两个项目，本票单独验证反序完成和断线期间的事件补收。

### 宿主验收与收口审查

计划命令分别通过 2 和 47 项。临时游标置零触发首帧重复，复原两例通过。修正两个类型导入，Ruff、格式、mypy、Bandit 通过。全量 6892 通过、73 跳过、31 未选、1 预期失败。R1 和 R2 独立审查通过。
