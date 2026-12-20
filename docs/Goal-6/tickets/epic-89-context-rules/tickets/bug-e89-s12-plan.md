---
title: "E89-S12 · 保持恢复和清窗后的请求规则一致"
ticket: 12
baseline_revision: f409b59567b08a273a4693821eadc83a3d9ecf15
status: built
---

## Code Map

`src/heagent/agent/run_lifecycle.py` 统一普通与流式恢复。`system_prompt.py` 管理请求，`context_runtime.py` 执行清窗。`src/heagent/context/loader.py` 与 `rules_discovery.py` 持有首轮匹配所需数据。依赖 89.11，单条串行。

## Design Notes

沿用 89.11 已校验的读取结果。按请求保存候选，新增路径只重新匹配和计费。恢复沿用原快照中非项目内容与摘要，避免重复包装。无规则时保留既有清窗行为。请求内数据不进持久化快照或诊断。

<frozen-after-approval>

## Tasks & Acceptance

- F02 在共享恢复入口初始化规则，普通与流式首轮保留摘要和单份常驻规则，合法路径下轮触发。
- F04 仅常驻及混合场景清窗后摘要、规则与诊断一致，无规则行为不变。
- F09 发现与加载按请求保存首次读取内容，新路径不重读，跨项目隔离，下次请求刷新。
- F10 在 `tests/test_context_rules_lifecycle.py` 覆盖取消、重试、回退、恢复与上述场景。
- F13 实测重复和后续多轮单份并在 `docs/frame/context.md` 说明消费时点。

## Verification

`python -m pytest -q tests/test_context_rules_lifecycle.py tests/test_context_rules.py tests/test_context_loader.py tests/test_agent_loop.py`

</frozen-after-approval>

## Plan Change Log

初版覆盖 E89 R3、R4、R6、R8。

## Implementation Notes

普通与流式恢复共用 init_or_resume，初始化项目块并保留摘要。仅常驻时也保留请求上下文。按新增路径匹配本请求私有候选并清空事件，诊断仍由实际渲染结果生成。见 `tests/test_context_rules_lifecycle.py`。

Linux 验证命令 163 通过，补测规则、恢复、文档与架构 105 通过。Ruff、五文件格式、mypy 257 文件通过。隔离副本 `.heagent/tmp/Goal-6/89.12/check-27mKRiVb` 将 loader 换为基线，test_snapshot_refresh_and_isolation 失败，复原通过。Windows 未实跑。

收口审查共三轮，未通过。第一轮修复旧规则正文引用结束标签导致旧正文残留，补测路径消费批次。回退去重逻辑 1 红，复原 11 绿。第二轮修复后续记忆引用结束标签导致误删，两轮边界反例分别 5 红，修复后主验证各 163 绿。第三轮前两项已闭环，新增 P2 一项。`resume_system_prompt` 首次匹配开始标签时会把自定义提示中的示例当作真实项目块。以 `PYTHONPATH=src python .heagent/tmp/Goal-6/89.12/check_prefix.py` 实测前缀未保留，记忆保留、新规则已加载。F02 未通过，须补测自定义前缀再处理边界。

用户授权重开后，F02 原反例加入普通、流式、有无摘要及删除场景，修前 5 红。新快照在既有 metadata 存储项目块字符区间，不含候选或路径。旧快照按生成器的标题及块分隔符识别。补充真实快照往返，覆盖自定义示例含规则标题、首轮有无规则。check_prefix.py 三项均 True，生命周期 13 通过，主验证 165 通过，恢复与架构等补测 105 通过，Ruff、五文件格式、mypy 257 文件通过。

重开第 1 轮审查发现已删除条件规则可能随历史消息恢复。普通与流式快照往返各 1 红，改为在初始前缀之后核对动态规则，生命周期 15 通过。重开第 2 轮独立审查 R1、R2 通过。最终主验证 167 通过，补测 105 通过，Ruff、五文件格式、mypy 257 文件和差异检查通过。历史快照若自定义内容完整模拟生成器结构且缺少区间信息，无法仅凭文本唯一还原边界。Windows 未实跑。
