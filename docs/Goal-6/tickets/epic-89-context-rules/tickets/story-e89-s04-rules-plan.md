---
ticket: 4
title: E89-S04 · 用 /rules 核对实际状态
status: built
baseline_revision: 950f1c2fa281984d801103c1a61ea7ee5763206b
---

# E89-S04 · 用 /rules 核对实际状态

## Tasks & Acceptance

对应 R26、E89 R4 与 D01、D04、D06，前置 89.3 已提交。

- [x] 通过交互命令注册表和帮助页提供 `/rules`，处理尚无请求、关闭、空结果和错误参数。
- [x] 同一请求的提示词和诊断共用选择结果及 UTF-8 预算。文件改动在下次请求才改变报告。
- [x] 分列来源、相对路径、状态和跳过原因。会话间隔离，不保留正文或绝对路径。

## Code Map

- `context/loader.py` 从已渲染的分层上下文生成诊断，`agent/system_prompt.py` 绑定本请求的记录器。
- `cli/interactive.py` 和 `cli/rules_command.py` 管理交互会话的最近一次诊断及命令展示。
- `tests/test_context_rules.py` 覆盖命令和请求集成。同步 `tests/test_architecture_contracts.py` 的 CLI 清单与 `docs/frame/cli.md`。

## Design Notes

每个交互会话独立持有最近一次请求的无正文快照。通过请求上下文将记录器传入构建系统提示词的工作线程，只记录首个项目上下文。按 89.3 预算口径报告整个项目上下文块内部字节数。条件文件暂标待匹配，解析及单条启停留给 89.5 和 89.7。

## Verification

```sh
python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py -k command
python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py tests/test_slash_help.py tests/test_architecture_contracts.py
```

## Implementation Notes

交互输入和自定义命令各自为本次请求创建记录器。工作线程从 `ContextVar` 取得记录器，首次构建项目上下文时写入结果，后续子任务无法覆盖。仅保留来源、相对路径、状态和预算，清空会话或请求异常退出后清空记录。文件名中的终端控制字符按转义形式展示。

Windows 命令测试 3 通过、39 未选中。规则、加载器、帮助及架构契约 113 通过、1 项因文件符号链接权限跳过。另跑斜杠命令、提示词运行、配置快照及公开符号文档共 61 项通过，Ruff、格式及 mypy 检查通过。自审核对了删除后查询与下次刷新、跨会话及子任务隔离、取消、空状态、关闭来源、字节计量和正文脱敏。

宿主复核 R1、R2 通过。用模拟 Provider 对照两次实际流式请求，删除文件后仍可查到上次请求的记录，新请求才更新。两次查询均未调用模型。分别去掉普通消息绑定、子任务保护后，测试分别捕获记录缺失和子任务覆盖，复原后通过。容器全仓门禁 6758 项通过，覆盖率 93.30%。

## Plan Change Log

用户批准同步 `tests/test_slash_help.py` 的内置帮助测试、README 与 FAQ 命令表，明确常驻文件自动加载，查询可选。

增量复核发现 `_run_prompt` 和 `_consume_stream` 在交互层处理了部分中断和业务异常，外层不能只靠异常传播判断请求是否完成。以真实流消费逻辑和模拟键盘事件、流复现双 Esc、Ctrl+C、预算耗尽及 Provider 异常，四项修复前均误报未完成请求。现显式作废这些报告，保留原有取消和错误呈现。CliRunner 临时项目用例屏蔽 readline 初始化，避免退出时向已清理的目录写历史。复验命令 7 项通过、39 未选中。规则、加载器、帮助和架构合计 117 通过、1 跳过。另 61 项关联测试、Ruff 和 mypy 通过。

按用户确认的 05b 增补范围建立计划。
