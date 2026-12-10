---
title: "E86-S01 · 四个配置键五处落点"
ticket: 1
status: built
baseline_revision: "26f7fc5b"
---

# E86-S01 · 四个配置键五处落点

## Intent

**问题**：E86 的三个自觉能力（P2 输出契约 / P3 完成标记 / P4 无进展看门狗）都要「默认关、想用的人才开」，
但四个键还不存在——没有配置面，后三条 entry 无处读开关。

**做法**：一次把四个键落到本仓既定五处（`Settings` 字段 / catalog 分组 / 上界表 / `.env.example` /
`docs/frame/config.md`），并同步 `tests/test_config_catalog.py` 的白名单计数与上界表副本。默认值共同构成
「不配置 = 逐字旧行为」。

## Boundaries & Constraints

**Always**

- 默认值：`output_tag=""`、`output_max_retries=1`、`completion_signal=""`、`run_idle_timeout_seconds=0.0`
  —— 空 / 0 即关闭，关闭档不许有任何额外 provider 调用、追加消息或日志行。
- 数值键要同时在 `config/catalog/guards.py` 的 `RESOURCE_CEILINGS` 给出上界（`OUTPUT_MAX_RETRIES` = count 族
  100、`RUN_IDLE_TIMEOUT_SECONDS` = seconds 族 604800），口径沿用该表头注释（同族同刻度 + ≥10× 默认值）。
- 新组 `self_report`（label「自觉能力（默认关）」）单独成组：这批键的立场是「默认关」，与 `limits` /
  `resilience`（常在的限额与退避）风险面不同。
- 五处落点同批提交，缺一处即配置面不完整（目录报告与 `docs/frame/config.md` 会漂）。

**Never**

- 不改既有键的默认值 / 分组 / 上界；不动 `tests/test_config_catalog.py` 里别的字面。
- 不在本 entry 实现任何行为（P2/P3/P4 的接线在 S02–S06）。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
| --- | --- | --- | --- |
| 默认构造 | 无 `.env`、无用户层 | 四键取 `"" / 1 / "" / 0.0` | 无 |
| 负数重问预算 | `OUTPUT_MAX_RETRIES=-1` | pydantic `ValidationError`（`ge=0`） | 构造期失败 |
| 负静默阈值 | `RUN_IDLE_TIMEOUT_SECONDS=-1` | 同上 | 构造期失败 |
| 目录报告 | `/api/status` 的 settings 面 | 四键出现在 `self_report` 组、`impact` 为 high（在 `RESOURCE_CEILINGS` 里） | 无 |

## Code Map

- `src/heagent/config/__init__.py`（`max_output_tokens` 之后新增一段「自觉能力」）——四个 `Field`。
- `src/heagent/config/catalog/groups.py` —— 新组 `self_report`（`auto_resume` 之后）。
- `src/heagent/config/catalog/guards.py` —— `RESOURCE_CEILINGS` 两条。
- `.env.example` —— 一段四行（含 `RUN_STALE_IDLE_HOURS` 关系说明）。
- `docs/frame/config.md` —— 四行表格。
- `tests/test_config_catalog.py` —— 白名单 58 → 62、`RESOURCE_CEILINGS` 副本两条。

## Tasks & Acceptance

| 任务 | 验收 |
| --- | --- |
| 四个 `Field`（含 `ge` 下界）+ 注释写清语义与默认关 | `python -c "…print(s.output_tag=='', s.output_max_retries, s.completion_signal=='', s.run_idle_timeout_seconds)"` = `True 1 True 0.0` |
| 分组 / 上界 / `.env.example` / 文档四处同步 | `pytest tests/test_config_catalog.py -q` 全绿（61 例） |
| 白名单与上界表两处字面同步 | 同上（计数 58→62，副本两行） |

## Verification

基线（改前 `26f7fc5b`）：`pytest tests/test_config_catalog.py -q` = 61 passed（58 键口径）。

改后：

| 命令 | 结果 |
| --- | --- |
| `python -c "from heagent.config import Settings; …"` | `True 1 True 0.0` |
| `python -m pytest tests/test_config_catalog.py -q` | `61 passed in 2.65s`（计数改 62 后仍 61 例全绿） |
| `python -m pytest tests/test_config_catalog.py tests/test_docs_links.py -q` | `66 passed in 5.86s` |
| `python -m ruff check src tests` | `All checks passed!` |
| `python -m mypy src` | `Success: no issues found in 249 source files` |

## Implementation Notes

**为什么单独成组而不是塞进 `limits`。** catalog 分组是「面板上一起看一起写」的单位；这批键的共同点是
**默认关**（关掉就是旧行为），而 `limits` / `resilience` 里都是常在生效的限额与退避。混在一起会让
「影响面」报告把「没开」的旋钮算进常态预算。

**上界选择。** `OUTPUT_MAX_RETRIES` 归 count 族（100）：默认 1，100 已经等于「每轮最多重问一百次」这种不可完成量级；
`RUN_IDLE_TIMEOUT_SECONDS` 归 seconds 族（604800 = 7 天）：与 `PRUNE_MIN_INTERVAL_SECONDS` 同族，且 0 = 关
（想「永不超时」请保持 0，而不是写一个大数）。

**P2 的 schema 不落配置。** 内置固定 schema（`{tag: str, payload: object}`）在 S02 的纯函数里，不进 Settings：
「schema 可配置」会把校验语义变成运行时数据，判据与文档都跟着漂。

## Review Triage Log

**entry 级收口审查（宿主自做）。** `R1`：票面「四个键五处落点 + 两处字面同步」逐条对上（五处文件 + 测试两处），
`verify` 两条命令实测（`True 1 True 0.0` / 61 passed）。`R2` 有牙判据：白名单计数 58 → 62 是硬字面（少落一处键
即 `test_whitelist_keys_all_exist` 红）；`RESOURCE_CEILINGS` 副本与 `.env.example` 的同步由
`test_config_catalog.py` 的分区完整性用例守。**Info**：S02–S06 若新增键，需同批扩这两处字面（本 plan 已写明）。
