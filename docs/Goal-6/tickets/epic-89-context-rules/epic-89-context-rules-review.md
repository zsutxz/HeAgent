---
review_loop_iteration: 0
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

追加 entry E89-S09 接 F01、F05、F06，E89-S10 接 F03 和关闭来源补测，E89-S11 接 F07、F08、F11、F12 与读取一致性，E89-S12 接 F02、F04、F09、F10、F13。均待解决。原有工具异常与上下文日志不属于本次 /rules 输出，未修改。

## 结论

三路审读完成，镜头三共 13 项候选，其中 3 项高。尚未通过验收，不进入 Step 08。
