---
title: "E86-S02 · `agent/output_contract.py` 纯函数 + 单测"
ticket: 2
status: built
baseline_revision: "3fe59238"
---

# E86-S02 · `agent/output_contract.py` 纯函数 + 单测

## Intent

**问题**：P2（输出契约）/ P3（完成标记）都要「从模型文本里读结构」，但这段判定一旦写进
`run_lifecycle` 就只能靠起 run 测；而它本身是纯文本处理，值得单列、单测、单点维护。

**做法**：新建 `agent/output_contract.py`，三个纯函数——`extract_tagged_json`（取最后一个 `<tag>` 块的
JSON）、`validate_payload`（内置固定 schema → 问题清单）、`detect_marker`（只看结尾 200 字符）。
关闭档（`tag` / `marker` 空）一律立即 `None`：调用方据此零开销跳过。

## Boundaries & Constraints

**Always**

- 三个函数**不抛**：格式不合规是模型常态，异常会把「重问」升级成 run 失败。
- `extract_tagged_json` 取**最后一段**匹配，并剥掉 ```json 围栏（模型最常见的包装）。
- `validate_payload` 返回**问题清单**（空 = 合规）：清单会喂回模型当纠正提示，必须具体到键。
- schema 固定在内置常量（`_REQUIRED_KEYS` / `_DECLARED_PATHS_KEY`），**不进 Settings**（可配置的契约会让判据漂）。
- `detect_marker` 只扫 `text[-200:]`（`_MARKER_TAIL_CHARS`）；空 marker / 空文本 ⇒ `None`。

**Never**

- 不碰 provider / run 上下文 / 磁盘（本文件零 IO）；不实现重问循环（属 S03）。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
| --- | --- | --- | --- |
| 正常 | 单个 `<result>{…}</result>` | 返回 dict | 无 |
| 多段同名块 | 先举例、后交付 | 取**最后**一段 | 无 |
| 围栏包装 | 块内 ```json 围栏 | 剥围栏后解析成功 | 无 |
| 缺标签 / 坏 JSON / 顶层非对象 | — | `None` | 不抛 |
| `tag` 为空（关闭档） | `""` | `None` | 零扫描 |
| schema 违规 | 缺键 / tag 空 / payload null / `declared_paths` 非字符串列表 | 问题清单非空且逐条具体 | 不抛 |
| 完成标记在中段 | 前面提及、结尾无关 | `None` | 无 |
| 完成标记在结尾 | `"…\nDONE"` | 返回 `"DONE"` | 无 |

## Code Map

- `src/heagent/agent/output_contract.py`（新，99 行）—— `_MARKER_TAIL_CHARS` / `_REQUIRED_KEYS` /
  `_DECLARED_PATHS_KEY` / `_strip_code_fence()` + 三个公开函数 + `__all__`。
- `tests/test_output_contract.py`（新，15 例）—— 提取三档（正常 / 围栏 / 四类坏输入参数化）、schema 一正五反、
  标记三档（中段 / 结尾 / 两侧空）。

## Tasks & Acceptance

| 任务 | 验收 |
| --- | --- |
| `extract_tagged_json` 取最后一段 + 剥围栏 + 坏输入 `None` | `test_extract_takes_the_last_tagged_block` / `test_extract_strips_a_code_fence` / 参数化四例 |
| `validate_payload` 内置 schema → 问题清单 | 合规一例 + 参数化五例 |
| `detect_marker` 只扫结尾 200 字符 | 中段 / 结尾 / 两侧空三例 |

## Verification

基线（改前 `3fe59238`）：两文件均不存在。

| 命令 | 结果 |
| --- | --- |
| `python -m pytest tests/test_output_contract.py -q` | `15 passed in 1.44s` |
| `python -m ruff check src tests` | `All checks passed!`（修掉一处 E501：长文本拆成 f-string 片段） |
| `python -m ruff format --check src/heagent/agent/output_contract.py tests/test_output_contract.py` | 两文件 already formatted |
| `python -m mypy src` | `Success: no issues found in 250 source files`（248 → 250：`vcs_state` + `output_contract`） |

## Implementation Notes

**为什么「取最后一段」而不是第一段。** 模型常在举例后交付（「先给个例子：… 交付：…」），取第一段会拿到示例。
判据用例把这个顺序钉住（`example` 在前、`delivered` 在后）。

**为什么 `validate_payload` 只查 `declared_paths` 的形状。** 它是本仓唯一消费方（`verify_world.py ledger` 拿它当
声明写集）；形状错了会让「干净」变成假象（若不是列表，ledger 会当成「没有声明」⇒ CLEAN）。其余键只要求
`tag` 非空、`payload` 非 null——契约越窄，模型越容易稳定满足。

**`_strip_code_fence` 用正则而非 `str.removeprefix`。** 围栏带的语言标识（```json / ```JSON / 不带）不固定，
一条正则比三个 `if` 更不容易漏。

## Review Triage Log

**entry 级收口审查（宿主自做）。** `R1`：票面三函数与四类用例都在，实际提供 15 例（含围栏、多段、标记两档）。
`R2` 有牙：坏输入四档与 schema 五档都是「改坏实现即红」的断言；注入「取第一段」会让「取最后一段」用例红
（同类注入在 S03 的重问用例上再验一次）。**Info**：schema 不强制 `payload.declared_paths` 存在——它只是 ledger
的可选消费键，强制会让 P2 契约过窄。
