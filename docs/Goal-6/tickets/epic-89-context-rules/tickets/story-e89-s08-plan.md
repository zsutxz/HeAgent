---
title: "E89-S08 · 端到端验证与用户文档"
ticket: 8
baseline_revision: 3fe32988ec52822504eee2583e02422b08e9c078
status: built
---

## Tasks & Acceptance

- [x] 临时 HEAGENT_HOME 与两个工作区，模拟模型经真实文件工具观察首轮、后续轮和新请求，验证项目隔离。
- [x] 用真实 /rules 命令核对模型输入、开关、诊断和预算。
- [x] 写明目录、配置、条件示例、升级默认行为与排错，回归既有分层上下文。

## Code Map

`tests/test_context_rules.py` 复用已有文件工具和模型测试辅助函数，`docs/frame/context.md` 补充面向使用者的说明。与 89.7 共用测试文件且依赖其实现，串行交付。

## Design Notes

保持 89.7 规范化工作区的持久化方案及请求快照。只添加测试和说明，不修改运行时代码。对照模拟模型实收内容与诊断，使用不同项目标识区分同名规则。

## Verification

```sh
python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py
```

## Plan Change Log

初始范围沿用 E89 R8。

## Implementation Notes

端到端测试在临时 HEAGENT_HOME 和两个临时项目中经真实文件工具、模拟模型及 `/rules` 入口运行。覆盖同名项目规则、修改刷新、禁用恢复、删除回退、条件规则首轮缺席、读取 `src/a.py` 后单次注入、重复访问去重和只访问 `docs/a.md` 的新请求隔离。诊断核对来源、相对路径、状态、预算及脱敏，模型输入核对正文和原上下文。

`docs/frame/context.md` 补充规则目录、配置开关、常驻与条件规则示例、覆盖顺序、预算、`/rules` 启停、升级默认行为和故障排查。实现代码未改动。

宿主复验：`python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py` 通过 98 项，五文件 Ruff、格式和 mypy 通过。R2 变异将重复读取断言从双项改为单项，测试 1 项失败，复原后 1 项通过。独立复审确认 R1/R2 均通过。

### 宿主收口核验

- 独立工作树执行 `python scripts/quality_gate.py` 全部门禁通过，6810 通过、73 跳过、31 未选、1 预期失败、1 警告，覆盖率 93.35%。日志见 `.heagent/tmp/Goal-6/89.8/gate.log`。
- S08 已完成单条收口复审，R1/R2 通过，未发现遗留 Critical。E89 三镜头收口须在 S08 提交后的同一快照执行。
