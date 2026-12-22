---
title: "E90-S01 · 固定项目、会话与运行归属"
ticket: 1
status: built
baseline_revision: 2e0ece80801b507bd95022baf2219004115ba063
---

# E90-S01 · 固定项目、会话与运行归属

依据 `brief.md`、`architecture-multi-project/architecture-multi-project.md` 的 ADR-002、004、`tickets/e90-project-runtime/e90-project-runtime.md` 和同目录 `entries.toml` 第 1 项。范围为 R04、R06、R08 的提交阶段。高风险，base 组，无前置票，无人工验收点。

## Tasks & Acceptance

<frozen-after-approval>

1. 在 `src/heagent/cli/http_console.py` 校验缓存运行时与登记目录一致。项目内解析会话后、创建记录前再次检查移除标记、登记项和目录，沿用会话删除保护。使用同一运行时的执行器和解析出的会话提交。
2. 核对 `src/heagent/cli/ws_project_adapter.py` 的项目透传、错误映射及幂等键，在 `tests/test_ws_project_adapter.py` 覆盖探测成功后提交被拒，确保无默认重试。保持 WS 响应字段不变。
3. 扩展 `tests/test_http_console_project_run.py` 的 `_Harness` 和 stub provider，按运行 ID 核对服务记录、会话、目录和实际系统消息中的独有规则标记。覆盖错误 ID 与异步解析期间目标失效。

- AC1（R04、R06）给定 A、B 和默认根各有独有规则及独立会话，当分别提交并返回 A 时，则每次按回执 ID 可找到对应项目及会话、所属目录中的快照，模型只看到目标标记，A 复用原会话。
- AC2（R06）给定启动根已有会话，当省略项目提交时，则保留默认服务作用域，按运行 ID 从启动根核对实际续用的会话和规则，项目运行不改变其归属。
- AC3（R08）给定未知或已移除 ID、已删除或变成文件的项目根，当提交或在解析会话期间失效时，则返回对应错误，无新增运行或模型调用，不改投启动根，其他有效项目仍可提交。

</frozen-after-approval>

## Verification

由宿主在 `/workspace` 复跑，检查 AC1–AC3 以及已有的会话、落盘、错误码和幂等回归。以下命令未由实现方执行。

```sh
python -m pytest -q tests/test_http_console_project_run.py tests/test_ws_project_adapter.py
```

## Implementation Notes

### Code Map

- `src/heagent/cli/http_console.py` 的 `_runtime_for`、`start_project_run`、`resolve_session` 和 `HttpAgentHandler` 负责运行时选择、提交与默认会话解析。
- `src/heagent/cli/ws_project_adapter.py` 的 `ensure_available` 与 `_submit` 负责探测、提交和协议投影。上述两个测试文件分别使用真实服务与可控控制台替身。

### Design Notes

显式 `default` 走项目控制台。省略项目时 `HttpRunService` 先建立空项目作用域记录，`HttpAgentHandler` 在执行时解析启动会话，保留该兼容路径，以运行 ID 关联落盘证据。不扩展网络层、容量、执行期工具复核、诊断或客户端。测试只观察合成标记，不输出规则正文。

既有测试目录不可读，无法完整审计忽略文件，采用串行兜底。临时证据仅限 `.heagent/tmp/g7-multi-project/90.1/`。宿主负责状态流转、验证、审查及提交。

### Plan Change Log

- Step06 在原 draft 补齐基线、实施顺序与验收，保留 ticket 和状态。环境无 `uv`，技能渲染产物超出写入范围，按宿主提供的 Step06 契约执行。

### 宿主验收与收口审查

计划命令 53 通过。旧版反证移除、删除和替换三例失败，当前版均通过。首次格式检查一处换行已修复。全量首次超时，重跑 pytest 6890 通过、73 跳过、31 未选、1 预期失败。Ruff 检查、格式、mypy src、Bandit -ll 通过。独立 R1、R2 审查通过。
