---
title: "E89-S06 · 在同一请求内动态注入"
ticket: 6
baseline_revision: 912df459ab2f67491bf2ad92fa6faf08cba2d7fe
status: built
---

## Tasks & Acceptance

- [x] 文件工具在工作区路径合法解析后记录事件，越界不触发。
- [x] 首轮仅常驻，下一轮加入命中规则，多路径合并、重复去重，保持预算和诊断一致。
- [x] 验证普通与流式请求、跨项目并发、取消后新请求隔离。
- [x] R1 清窗后有无新增路径均保留进度摘要、当前请求系统提示与已命中规则，后续更新不重复注入。无动态规则时保持原清窗行为。

## Code Map

`tools/builtins/file.py` 采集已校验路径，`agent/loop.py` 绑定请求生命周期，`agent/context_runtime.py` 在迭代边界刷新规则，复用 `context/loader.py` 及 89.5 的规则匹配能力。在 `tests/test_context_rules.py` 核对模型输入。依赖 89.5 且与后续测试写集重叠，串行实现。

## Design Notes

请求内累积合法路径的并集，重复访问不得重复追加正文。保留原系统提示的非规则部分、原上下文优先预算和规则呈现顺序。请求结束或异常退出时释放绑定。不得从原始工具参数猜测访问路径。

## Verification

```sh
python -m pytest -q tests/test_context_rules.py -k runtime
python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py -k runtime
python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py
```

宿主复验通过。运行时专项 11 项、规则与加载器回归 87 项、`python -m pytest -q tests/test_api_docstrings.py` 14 项全部通过。`python scripts/quality_gate.py` 在独立工作树通过，覆盖率 93.35%。

## Plan Change Log

初始计划沿用 E89 R6。

## Implementation Notes

首轮 `load_context_files` 捕获有待匹配规则的上下文包。`run` 和 `run_stream` 分别绑定基于 ContextVar 的 `RuntimeSlot`，让首轮构建线程与后续迭代共享请求对象。`_runtime_scope` 核对工作区并绑定路径集合，读、写、编辑在解析和拒绝检查通过后记录真实路径。退出或取消时恢复上层绑定。

`begin_iteration` 在有新增路径时按并集重选规则，沿用首轮分层文件及其他提示块。复用原合并和整条字节预算，更新同一份脱敏报告，替换消息首位的 SYSTEM 或按需新建。重复路径不重新扫描。未改工具执行链。

自审以模拟模型收到的逐轮消息核对。旧实现四轮均缺少 Python 规则，修复后各轮出现次数为 0、1、1、1。覆盖并发双项目、无初始 SYSTEM、取消、拒绝路径、预算与报告。未发现遗留 Critical。宿主复验及收口另行进行。

本地验证时将 pytest 的 `--basetemp` 设在 `.heagent/tmp/Goal-6/89.6/isolated/context/loader/tests/pytest`，避免无仓库夹具上溯到宿主仓库。专项 6 项通过，规则和加载器回归 82 项通过。六个 Python 文件 Ruff 和 mypy 通过。

### R1（High）清窗后恢复系统提示与规则

`WindowReset.reset` 返回的首条 SYSTEM 仅含进度摘要。原逻辑在新增路径时用刷新后的提示覆盖摘要，重复路径时又跳过刷新，导致模型只收到摘要。现在仅对已捕获动态规则包的请求，在清窗后将最新摘要单独保存在 `RuleRequest` 中，立即按原顺序拼接当前提示块和摘要。后续路径刷新只更新项目上下文块，再用同一方法生成一条 SYSTEM。重复路径无需重新匹配，无动态规则时保留原消息窗口。

评审结论：普通和流式请求分别覆盖清窗当轮有新增路径和仅重复访问两种情况。逐轮核对模型输入，确认后续新增路径及再次重复访问均保留摘要、自定义提示、原项目上下文和已命中规则，各出现一次。无动态规则的对照用例仍只收到清窗摘要。修复前四个回归用例均失败，修复后专项 11 项、规则与加载器回归 87 项全部通过。R1 已修复，本轮未发现遗留 Critical。

### 宿主收口核验

- R2 在隔离副本禁用 `paths.add(resolved)`，原六项全红，复原后六项全绿。修复 R1 后宿主按 Verification 复验 11 项专项和 87 项模块回归，六文件 Ruff、格式、mypy 通过。第二轮只读审查 R1、R2 均通过。
- `python scripts/quality_gate.py` 退出 1。静态契约第 9 项发现 `tests/test_context_rules.py:809` 的 `read_text()` 未显式指定 UTF-8。其余十项静态检查通过，后续门禁未执行。日志在 `.heagent/tmp/Goal-6/89.6/gate.log`。
- `auto` 续跑已补 `read_text(encoding="utf-8")`。静态契约全部通过，宿主复验 11 项专项、87 项模块回归通过。单独对测试文件执行 mypy 未解析本仓源码，按原六文件范围复验通过。独立工作树 `python scripts/quality_gate.py` 退出 1，6798 通过、1 失败、73 跳过、31 未选、1 预期失败，覆盖率 93.35%。唯一失败为 `tests/test_api_docstrings.py:90`，`src/heagent/agent/system_prompt.py:74` 的 `RuleRequest.refresh` 缺少 docstring。后续门禁未运行，见 `.heagent/tmp/Goal-6/89.6/utf8-gate.log`。
- 补齐 `RuleRequest.refresh()` 的中文文档字符串，说明刷新条件和无需更新时的返回值。与上轮相比仅新增一行方法说明。独立工作树全仓门禁通过，6799 通过、73 跳过、31 未选、1 预期失败、1 警告。静态契约、契约快照、冒烟、Ruff、格式、mypy、Bandit 及运行态检查通过。已逐个比对主工作区六个源码及测试文件，均与验证副本一致。日志见 `.heagent/tmp/Goal-6/89.6/docstrings-gate.log`。
