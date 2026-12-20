---
title: "E89-S10 · 核对启停操作的原始相对路径"
ticket: 10
baseline_revision: bce70f093830fba49a5fd357f164145ac7f122d4
status: built
---

## Code Map

`cli/rules_command.py` 的 `_control` 负责写入前核对。复用 `context/rules_state.py` 的工作区持久化和 89.8 请求快照，新增 `tests/test_context_rules_controls.py`。历史忽略目录无法完整盘点，继续串行。

## Design Notes

F03 的快照仅计数，文件改名后可能写入新目标。折叠空白仅用于查找和判重，逐字比较同来源的快照与当前目录原始相对路径。保留 D03 系统来源开关以及 D06 工作区隔离。

<frozen-after-approval>

## Tasks & Acceptance

- 双向单空格和双空格改名后拒绝启停，已有状态逐字节不变，不创建缺失的状态文件。
- 任一侧歧义、目标消失或系统来源关闭时拒绝写入。
- 原名一致且唯一时允许双空格文件启停，核对真实持久化键和下一请求。

## Verification

`python -m pytest -q tests/test_context_rules_controls.py tests/test_context_rules.py tests/test_context_loader.py`

</frozen-after-approval>

## Plan Change Log

初版覆盖 E89 R1、R4、R7。

## Implementation Notes

F03 现按来源分别收集快照与当前目录候选，两侧都唯一且原始相对路径一致才写入。新增目标尚未出现在快照时也拒绝。未改持久化和目录发现接口。专项测试核对已有 JSON 字节不变、缺失文件不被创建、原始双空格键和下一请求的诊断与提示词。

验证命令 113 通过，Ruff、mypy 通过。`.heagent/tmp/Goal-6/89.10/check-Z6AQ0X/` 基线 6 失败 9 通过，单独删除原名比较后 expand 和 collapse 共 4 失败，复原后 15 通过。

独立只读审查通过。R1 规格、实现与测试证据一致，R2 单独撤销原名比较的反证有效，无阻断项。
