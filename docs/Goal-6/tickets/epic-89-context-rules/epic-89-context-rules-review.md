---
review_loop_iteration: 1
---
# E89 规则加载收口复核

## 范围

`20714952..7e455c9f`，S01–08 全部计划、E89 R1–8 与完成条件、D01–06。使用 loop、code_review。三路初读后追加三项窄范围复核。以下均为待验证项。

| 宿主命令 | 结果 |
|---|---|
| `python -m pytest -q tests/test_context_rules.py tests/test_context_loader.py` | 98 通过，66.54 秒 |
| `git show --stat HEAD` | S08 四个文件 |
| `git diff --stat 20714952 HEAD -- src` | 14 个源码文件 |
| `python .heagent/skills/bmad-agent-po/scripts/tickets.py status docs/Goal-6` 及 `next` | 八条 built，无可开工条目 |

## 镜头一 · 规格对账

- R1–2 由 discovery、merge 组检查。R3–4 由 prompt、command 组检查。R5–6 由 paths、runtime 组检查。R7–8 由 controls 和双项目端到端测试检查。四项完成条件均需在本快照核对，历史门禁单列。
- `rules_command.py:113` 按 D03 仅扫描已启用来源。保持系统来源默认关闭，补测拒绝写入。跨快照误选见 F03。
- `progress.md:5–10` 已纠正状态。S01、S04 的规划文件为已批准的协调产物。S05 的 `tests/test_agent_loop.py` 属用户批准的隔离修正，未列入原写集，保留历史差异说明。报告和回顾在本步生成。

## 镜头二 · 不变量与守卫反脆弱

| 检查 | 处置 |
|---|---|
| `python -m pytest -q tests/test_context_rules.py::test_prompt_budget_includes_separator_and_gives_project_first_choice` | 隔离副本 rules_budget.py 删除分隔符计费后 1 失败，复原后 1 通过。F01 待匹配分支仍需独立验证。 |
| `file.py:285` 和 `loader.py:130` 原有文件异常与日志 | 对照基线区分旧行为及 R4 诊断范围 |
| `rules_discovery.py:53–81` 文件读取一致性 | 低，待复核 D06 文件读取边界 |

## 镜头三 · 三镜头对抗

| 项 | 级别 | 位置与待核验行为 |
|---|---|---|
| F01 | 高 | loader.py:298–340，只有待匹配项时遗漏分隔符和省略说明费用 |
| F02 | 高 | run_lifecycle.py:524、resume_runtime.py:82，恢复后未初始化规则请求 |
| F03 | 高 | rules_command.py:110–131，空白折叠后原始文件名变化仍写状态，多镜头共同命中 |
| F04 | 中 | context_runtime.py:162，仅常驻规则清窗后诊断不一致 |
| F05 | 中 | rules_budget.py:43，同来源按路径重新竞争预算 |
| F06 | 中 | rules_discovery.py:34，空正文参与计费 |
| F07 | 中 | rules_match.py:140，本机 Path 与字符串分隔符语义 |
| F08 | 中 | rules_discovery.py:51，根目录异常缺原因 |
| F09 | 中 | loader.py:121，同请求新路径触发重读 |
| F10 | 中 | stream_runtime.py:126，取消、重试和回退组合缺证 |
| F11 | 低 | rules_merge.py:43，非法输入和空候选的类型边界 |
| F12 | 低 | docs/frame/context.md:34，补充 paths 头部子集 |
| F13 | 低 | 架构 D05 单次消费与后续多轮保留一份的解释差异 |

## 落改清单

追加 entry E89-S09 接 F01、F05、F06，E89-S10 接 F03 和关闭来源补测，E89-S11 接 F07、F08、F11、F12 与读取一致性，E89-S12 接 F02、F04、F09、F10、F13。第一轮待解决，复核后均已落改，详见下表。原有工具异常与上下文日志不属于本次 /rules 输出，未修改。

## 评审发现复核（20714952..2b7c4a4c）

S01–12 均 built。原表保留第一轮发现。第二轮按提交核对如下，宿主验证已完成。

- R1 对账 S09 的 F01、F05、F06。`loader.py:298–334` 计入待匹配规则，`rules_budget.py:37` 计分隔符，`rules_merge.py:21` 同源按路径重新竞争，空正文遮蔽但不计费。
- R2 对账 S10 的 F03。`rules_command.py:110–133` 核原名，`test_context_rules_controls.py:31–100` 比对落盘字节。S11 的 F07、F08、F11、F12 见 `rules_match.py:140–157`、`rules_discovery.py:51–106,162–177`、`rules_merge.py:24–35` 和 `docs/frame/context.md:43–57`。读取时核文件身份，字符串和本机路径分开处理。
- R3 对账 S12 的 F02、F04、F09、F10、F13。`system_prompt.py:71–89,198–269` 重建项目块，`loader.py:122–129` 复用候选。`test_context_rules_lifecycle.py:64–261` 检查恢复、清窗、取消、重试和路径只消费一次。旧快照缺区间且示例完整仿照生成结构时仍有歧义。

| 命令 | 结果 |
|---|---|
| `python -m pytest -q tests/test_context_rules*.py tests/test_context_loader.py tests/test_agent_loop.py tests/test_slash_help.py tests/test_architecture_contracts.py tests/test_config_catalog.py tests/test_runtime_config.py::test_build_system_prompt_honors_snapshot tests/test_config.py::test_every_settings_field_is_documented_in_env_example` | Linux 339 通过，279.96 秒 |
| `python -m pytest -q -o pythonpath= tests/test_context_rules_budget.py -k pending` | PYTHONPATH 指向隔离副本，去掉 loader.py:298 的待匹配判断后 3 失败 4 通过，复原 7 通过 |
| `python -m ruff check $(git diff --name-only 20714952 2b7c4a4c -- src tests \| grep '\.py$')` | 通过 |
| `python -m mypy src/heagent` | 257 文件通过 |

## 结论

R1 复核 3 项、R2 复核 5 项、R3 原 13 项均通过。去重后 3 高、7 中、3 低，已由 S09–12 处理，未闭合 0。R1、R2 子会话另报测试结果，超出只读分工，表中只采宿主重跑结果。Windows 未实跑。
