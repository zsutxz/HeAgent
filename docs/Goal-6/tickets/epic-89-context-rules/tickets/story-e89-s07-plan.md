---
title: "E89-S07 · 控制单条规则并解释冲突"
ticket: 7
baseline_revision: 4ad06bdcd8cf2a4f7527d205d012f5cea3c0572b
status: built
---

## Tasks & Acceptance

- [x] 根据来源与相对路径控制启停，拒绝歧义及未找到的目标，拒绝时不改配置。
- [x] 按规范化工作区持久化，重启、恢复和双项目隔离均可验证，动态刷新遵守禁用状态。
- [x] 解释重复标识和同名遮蔽双方，不输出正文、用户绝对路径，不推断自然语言语义矛盾。

## Code Map

`cli/rules_command.py` 处理命令与诊断，`context/rules_state.py` 保存状态，`context/loader.py` 和 `context/rules_merge.py` 在首轮与动态刷新时应用开关，`tests/test_context_rules.py` 验证。依赖 89.6，写集与后续条目重叠，按顺序实现。

## Design Notes

沿用 D06，状态跟随工作区，规则标识含来源及完整相对路径。保持既有覆盖顺序，禁用项目规则不得意外启用同名系统规则。保留上次真实请求快照，设置在下次请求生效。

## Verification

```sh
python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py -k controls
python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py
```

宿主复验：首次专项 6 项、模块 93 项通过。修复 M1 后专项 9 项、模块 96 项通过。五文件 mypy 通过。
独立工作树执行 `python scripts/quality_gate.py` 全部门禁通过，6808 通过，覆盖率 93.35%。

## Plan Change Log

初始范围沿用 E89 R7。

## Implementation Notes

- `/rules disable project team/git.md` 与 `/rules enable project team/git.md` 按来源、完整相对路径选择规则，系统来源使用 `system`。工作区来自当前会话最近一次启用上下文的请求，写入前重新扫描，拒绝缺失、重复或斜杠命令合并空白后有歧义的标识。无参数查询仍显示上次请求的实际快照。
- `rules_state.py` 使用规范化工作区路径摘要在 `heagent_home()/rules-state/` 下分文件存放禁用标识。复用 `atomic_update_text` 的跨进程锁与 UTF-8 原子替换，拒绝链接重定向。状态损坏时保留分层上下文，规则标为 `state_error`，不覆盖损坏文件。
- 首轮及请求内动态刷新共用一份禁用集合。合并先判定同路径遮蔽，再应用开关，禁用项目版仍遮蔽系统版。报告列出双方及重复标识，不推断自然语言语义矛盾，不输出正文、工作区绝对路径或原始异常。
- `controls` 覆盖独立进程重启与恢复、并发双项目、条件规则动态刷新、无效输入和歧义不写入、状态目录重定向、损坏设置与诊断脱敏。验证日志在 `.heagent/tmp/Goal-6/89.7/`。原计划与验证命令保留。
- R1 首审 M1：命令行合并空白导致唯一的双空格文件无法启停。现在用折叠后的标识判重，校验并保存真实标识。经真实斜杠命令验证唯一双空格、历史歧义及不可打印字符，复审通过。
- R2 隔离副本把 `keys.add(key)` 换为 `keys.discard(key)`，原六项中重启、项目隔离、动态刷新三项失败。复原后六项通过。最终九项专项全部通过，无遗留发现。证据在 `.heagent/tmp/Goal-6/89.7/`。
