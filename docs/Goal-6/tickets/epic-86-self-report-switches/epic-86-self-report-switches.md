---
type: epic
code: E86
parent: brief
slug: epic-86-self-report-switches
covers: ["R2", "R4", "R10", "R11"]
sources: [
  "docs/Goal-6/architecture-sandcastle-adoption/architecture-sandcastle-adoption.md","todo/solutions/T-20261130-5_外部参考借鉴清单.md", "docs/Goal-6/step-03-analyze-requirements/report.md", "src/heagent/config/__init__.py", "src/heagent/agent/run_lifecycle.py", "src/heagent/engine/ledger.py"]
after: ["epic-85-run-facts-and-verify-world"]
risk: medium
refined: true
status: done
---

# E86 · P2 输出契约 + P3 完成标记短路 + P4 无进展看门狗（三键同批落配置面）

## Description

三个默认关的开关同时存在且配置面齐备（P2 output_tag/output_max_retries（schema 内置、**不进**配置）、P3 completion_signal、P4 run_idle_timeout_seconds 五处落点同批 + 配置目录守卫字面同步）：P2 在指定标签内取 JSON 并按内置 schema 校验，不合规时在同一 run 内追加纠正消息重问（上限有界，不做 session resume、不用 provider response_format），结果落快照并被 scripts/verify_world.py 的 ledger 消费；P3 只看最后一条 assistant 文本结尾段是否含固定标记，命中即短路后续迭代（能力储备：默认空 = 不扫描，**两个入口**都接）；P4 以既有 120s 租约续租为「有进展」信号，超阈值走既有失败收尾落 FAILED、错误具名 idle timeout、每分钟一条 WARNING，默认 0 = 关，且不取代 run_stale_idle_hours=6.0 的陈旧兜底。

## Outcome

自觉能力上桌但不打扰：三键默认关、配置面五处齐备，想用的人才开。

## Done when（已知）

- [ ] 三键默认关（P4 默认 0），关态成对回归绿、开态各一例
- [ ] tests/test_config_catalog.py 两处字面同步（白名单与上界表）
- [ ] P2 的校验结果能被 ledger 消费；P3 确认未出现在默认 prompt 面；P4 挂死 FAILED 且长工具不误杀

## Boundaries

- 不接线 P3（不改默认 prompt 面）
- 不引入 provider response_format
- 不新增第四套超时判据取代 6h 兜底

- Decision: 2026-12-10 Step 06 重切（`/loop auto` 自动放行）—— E86-S03 的 `write_set` 追加 `src/heagent/engine/store.py` / `tests/test_run_commits.py` / `src/heagent/agent/stream_runtime.py`。依据：R2 要求结果落 `RunSnapshot.structured_output` ⇒ 必须给模型加字段（Spine 已列该字段，但 85.1 只落了三个 run 事实字段），而 `tests/test_run_commits.py::_legacy_payload` 断言「旧快照键集 == 原七字段」⇒ 加字段必红（同 85.1 的判例）；另外 `finish_run` 有两个调用方（非流式 `run_lifecycle.execute_run` 与流式 `stream_runtime.stream_run`），只在其中一边接线会让「开了 `output_tag` 的流式 run 静默不校验」。`description` / `verify` / `covers` / `after` / 表序与 R1–R5 逐字不动。

- Decision: 2026-12-10 实现期重切（`/loop auto` 自动放行）—— E86-S06 的 `write_set` 追加 `src/heagent/agent/idle_watchdog.py` / `src/heagent/agent/stream_runtime.py`。依据：① 看门狗本体（监控循环 / 进展点 / `hold()` / 取消投递）约 200 行，塞进已 900 行的 `run_lifecycle.py` 会撞 1000 行硬线；② R5 明写「流式 chunk」是进展点 ⇒ 流式入口必须接同一条判定，只在非流式入口接线会让流式 run 完全不设防（provider 挂死在流式面一个 chunk 都不产）。非流式入口的取消分支与 `stream_run` 的取消分支**逐字同口径**（`idle_timeout_error_from` 分流 + 既有 `on_run_failed`）。`description` / `verify` / `covers` / `after` / 表序与 R1–R5 逐字不动。

## Requirements

- **R1** 四个新配置键（`output_tag=""` / `output_max_retries=1` / `completion_signal=""` / `run_idle_timeout_seconds=0.0`）落五处落点 + `tests/test_config_catalog.py` 两处字面同步，默认值共同构成「不配置 = 逐字旧行为」。
- **R2** `output_tag` 非空时：从最后一条 assistant 文本的指定标签里取 JSON、按内置固定 schema（`{tag: str, payload: object}`）校验；不合规在同一 run 内追加一条 user 纠正消息重问（≤ `output_max_retries`），结果落 `RunSnapshot.structured_output`；耗尽 ⇒ `None` + WARNING，run 正常收尾。
- **R3** 关闭档（`output_tag=""`）零额外 provider 调用、零追加消息、零额外日志行（成对回归）。
- **R4** `completion_signal` 非空时只看最后一条 assistant 文本结尾 200 字符，命中即走既有 `finish_run` 并写 `RunContext.metadata["completion_signal"]`；默认空 ⇒ 不扫描、行为逐字不变。
- **R5** `run_idle_timeout_seconds > 0` 时起 run 级看门狗任务：超阈值走既有 `on_run_failed`、错误文本 `idle timeout after <N>s (no progress)`、每分钟一条 WARNING（logger 名沿用 `heagent.agent.run_lifecycle`）、`finally` 取消任务；默认 0 时零任务零告警；不取代 `run_stale_idle_hours=6.0`。
