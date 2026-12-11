# E86 收口三审（`epic-86-self-report-switches-review`）

审读对象：E86 六条 entry（86.1–86.6）在 `26f7fc5b..778b497a` 之间的全部改动，外加本轮收口落改。
本轮无可用子会话（本机 `task_delegate` 的子会话只有委派三件套，无 shell / 读文件），三镜头由宿主串行完成，
注入反证由宿主实跑。

## 范围

| 项 | 内容 |
| --- | --- |
| 改动面 | `config/__init__.py`（四键）、`config/catalog/{groups,guards}.py`、`.env.example`、`docs/frame/config.md`、`agent/output_contract.py`（新）、`agent/idle_watchdog.py`（新）、`agent/run_lifecycle.py`、`agent/run_persist.py`、`agent/stream_runtime.py`、`engine/store.py`（`structured_output`）、`scripts/verify_world.py`、`docs/frame/agent.md`、`tests/{test_config_catalog,test_output_contract,test_run_commits,test_verify_world,test_completion_signal（新）,test_run_idle_watchdog（新）}.py`、`tests/fixtures/contract_baselines/exception_types.json` |
| 判据来源 | epic Requirements R1–R5、`Done when` 三条、六份 plan 的 `## Verification` 与 `## Triage Log`、`architecture-sandcastle-adoption.md` 的 P2/P3/P4 段 |
| 实跑命令 | `pytest tests/test_output_contract.py`（18）/ `tests/test_verify_world.py`（9）/ `tests/test_completion_signal.py`（9）/ `tests/test_run_idle_watchdog.py`（14）/ `tests/test_config_catalog.py`（61）/ `tests/test_agent_loop.py`（54）/ `tests/test_auto_resume_{contract,end_to_end}.py` / 全量 `pytest -m "not integration and not benchmark"` = **6479 passed, 68 skipped, 1 xfailed** / `ruff check src tests` / `mypy src`（251 files）/ `bandit -r src -ll`（0 Medium 0 High）/ `mkdocs build --strict`（rc 0）/ 六组注入脚本（6 注 6 红） |

## 镜头一 · 规格对账

| 判据 | 结论 | 证据（文件:行 / 命令） |
| --- | --- | --- |
| R1 四键五处落点 + config catalog 两处字面 | **已交付** | `config/__init__.py:193-201`、`catalog/groups.py:133-136`、`catalog/guards.py:63,65`、`.env.example:114-117`、`docs/frame/config.md:49-52`、`tests/test_config_catalog.py:387,550-552`；`pytest tests/test_config_catalog.py -q` = 61 passed |
| R2 标签取 JSON + 内置 schema + 同 run 内重问 + 落快照 + 耗尽仍 COMPLETED | **已交付** | `agent/output_contract.py`（三纯函数）、`run_lifecycle.enforce_output_contract`、`run_persist._record_vcs_facts`；三条接线用例 + 关闭档零开销用例；`pytest tests/test_output_contract.py -q` = 18 passed |
| R3 关闭档零额外 provider 调用 / 零追加消息 / 零日志行 | **已交付** | `test_output_contract_disabled_costs_nothing`（喂 `caplog` 断零） |
| R4 结尾 200 字符命中即短路 + 写 metadata + 走既有 `finish_run` | **曾只交付一半（High），本轮补齐** | 86.5 只接了非流式入口；而 GUI / HTTP / 交互 CLI / 子 Agent **全部走 `run_stream`** ⇒ P3 在真实交互面等于没接。本轮在 `stream_runtime.stream_run` 内层循环补同一条判定（含 `record_skipped_tool_calls`），补两例流式判据（`test_stream_entry_short_circuits_on_marker` / `test_stream_entry_skips_requested_tool_calls`）；注入「流式不判」⇒ `2 failed` |
| R5 看门狗（阈值 / 错误文本 / 每分钟 WARNING / `finally` 取消 / 默认 0 零任务 / 不取代 6h） | **已交付，但两处语义漏洞（High×2）本轮修复** | ① **暂停**与**等 follow-up 输入**都是用户行为，原实现没有 `hold()` ⇒ 用户按暂停 / 在终端里想 1.5s 就被判「无进展」击杀；② 判据原读 `metadata` 上的键，而该键随快照持久化并在 `resume()` 时恢复 ⇒ 续跑一条曾被击杀的 run、之后用户 Ctrl+C 会被误记成 idle timeout 失败（丢 `metadata["cancelled"]` ⇒ 自动续跑会续它）。修法：`_wait_if_paused` / `_inject_follow_up` 包 `watchdog.hold()`；`start()` 先清残留键 + 判据改成内存态 `fired`（`watchdog.timeout_error()`）。注入三注三红 |
| `Done when` ① 三键默认关 + 关态成对回归 + 开态各一例 | **已交付** | `test_output_contract_disabled_costs_nothing` / `test_disabled_scans_nothing` / `test_disabled_keeps_every_iteration` / `test_default_off_spawns_no_task_and_logs_nothing`；开态各至少一例 |
| `Done when` ② `test_config_catalog.py` 两处字面同步 | **已交付** | 白名单计数 58 → 62、`RESOURCE_CEILINGS` 副本两条（`tests/test_config_catalog.py:387,550-552`） |
| `Done when` ③ P2 ⇒ ledger 消费 / P3 不在默认 prompt 面 / P4 挂死 FAILED + 长工具不误杀 | **已交付** | `ledger --run` 用 `structured_output.payload.declared_paths` 当声明写集（`tests/test_verify_world.py` 9 passed）；`grep -rn "completion_signal\|output_tag" src/heagent/agent/system_prompt.py src/heagent/skills/*.py` = **0 命中**；`test_hung_provider_fails_with_idle_timeout` / `test_long_tool_is_not_killed` |
| epic Description 的键清单 | **曾漂（Medium），本轮订正** | Description 原写 `P2 output_tag/output_schema/output_max_retries`，但 `output_schema` 是**不存在**的键（schema 内置、S01 的 Decision 明确不进配置）；已改为 `output_tag/output_max_retries（schema 内置、不进配置）`，并把「P3 能力储备、不接线」订正为「默认空 = 不扫描，两个入口都接」 |

## 镜头二 · 不变量与守卫反脆弱

**不变量（逐条给守者）**

| 不变量 | 守者 | 结论 |
| --- | --- | --- |
| 四键默认关 = 逐字旧行为 | 三组关闭档用例（P2 零调用 / P3 零扫描 / P4 `task is None`） | 守住 |
| 关闭档零日志行 | P3 用 `caplog`（logger 名 `heagent.agent.run_lifecycle`）断零；P2 同 | 守住 |
| 重问不推进 `iteration` | `test_output_contract_retries_once_then_persists` 的 `iteration == 1` | 守住 |
| 耗尽仍 COMPLETED | `test_output_contract_exhausted_keeps_the_run_completed` | 守住 |
| 命中即停 + 工具不执行但转录合法 | `record_skipped_tool_calls`（两入口） + `test_marker_hit_skips_requested_tool_calls` / 流式同名例 | 守住 |
| 看门狗击杀 ≠ 用户取消 | `IdleWatchdog.fired` / `timeout_error()`（内存态）+ `record_user_cancel` 内部的 `user_cancel_requested` 门 | **曾破（续跑误判），已修** |
| 长工具 / 暂停 / 等输入不算无进展 | `hold()`（三处：工具批次、暂停、follow-up） | **曾破（暂停与 follow-up 漏了），已修** |
| P4 不取代 6h 兜底 | `test_stale_idle_hours_judgement_is_untouched`（`inspect.getsource(close_stale_running)` 不含 P4 字样） | 守住 |
| ledger 三档语义（0/1/2）不退化 | `tests/test_verify_world.py`（含形状坏 / 缺键两档） | 守住 |
| 单文件 ≤1000 行 | `run_lifecycle` 926 / `idle_watchdog` 223 / `stream_runtime` 313 | 守住 |
| 契约快照与代码一致 | `tests/test_contract_baselines.py` + 重生成的 `exception_types.json`（新增 `IdleTimeoutError`） | 守住 |

**注入反证（宿主实跑，6 注 6 红；脚本 `.heagent/tmp/Goal-6/86-review-injections.py`）**

| 注入 | 预期红的判据 | 实测 |
| --- | --- | --- |
| A 流式入口不判完成标记 | `tests/test_completion_signal.py` 两例 | `2 failed, 7 passed` |
| B 暂停等待不 `hold()`（非流式） | 暂停用例 | `1 failed` |
| C 等 follow-up 不 `hold()` | follow-up 用例 | `1 failed` |
| D 暂停等待不 `hold()`（流式） | 流式暂停用例 | `1 failed` |
| E `start()` 不清残留标记 | 残留标记用例 | `1 failed` |
| F `timeout_error()` 改回认 `metadata` 键 | 同上（start 后写入键那段） | `1 failed` |
| 复原 | — | `23 passed` |

（六条 entry 各自的注入见各 plan 的 `## Triage Log`：86.3 三注、86.5 四注、86.6 五注，合计 12 注 12 红。）

## 镜头三 · 三镜头对抗

对抗（默认假设有问题，共 14 条；标 **【落改】** 的已在本轮修掉，其余给去向）：

1. **【落改 High】** R4 只在非流式入口生效 ⇒ GUI / HTTP / 交互 CLI 面 P3 是死开关。已接 `stream_run`。
2. **【落改 High】** 暂停 / 等 follow-up 被算成「无进展」⇒ P4 会杀用户主动暂停的 run、杀正在等用户输入的 run。三处 `hold()` 补齐。
3. **【落改 High】** 看门狗判据读 `metadata` 键 ⇒ 续跑一条曾被击杀的 run 后用户取消会被误判成超时失败（丢取消标记 ⇒ 自动续跑会续它）。改内存态 `fired` + `start()` 清残留。
4. **【落改 Medium】** epic Description 写了不存在的 `output_schema`；「P3 不接线」的表述与实际（默认关但两入口都接）不符。已订正。
5. **【落改 Medium】** 「命中即停会丢弃该轮请求的工具」这一事实原先只在 plan 里，用户面文档（`config.md` / `agent.md`）没有；已在两处成文。
6. **【落改 Medium/文档】** R2 / R4 的机制此前只有 `config.md` 一行表格，`agent.md` 无段（`frame/` 才是机制落点）。已补两段。
7. **P2 纠正轮的 provider 调用没有 `touch()`**（Info，**不改**）：主循环里「单次 LLM 调用超过阈值」本来就该判无进展，纠正轮同口径；相反若给纠正轮 touch，会让「模型在纠正轮里挂死」永远判不出来。
8. **`maybe_compress` 的内部摘要调用同样没有 touch**（Info，同 7 的口径）。
9. **P4 击杀的 run 仍可被自动续跑**（Info，**不改**）：`metadata["cancelled"]` 只在用户取消时写，P4 击杀不带该标记 ⇒ 自动续跑可续它；防循环靠既有 `already_resumed`。若将来要「P4 击杀不可续」，应显式加判断并写台账，本 epic 不动它（`Boundaries` 只说不新增第四套超时判据，未涉及续跑语义）。
10. **`stream_run` 的 P2 纠正轮不是流式产出**（Info，86.3 已记）：用户看不到中间那段，属刻意取舍。
11. **`_record_vcs_facts` 的 `load → save` 在收尾**（Info）：只改 VCS 三字段与 `structured_output`，且执行权锁在手 ⇒ 不会覆盖别人的写入。
12. **看门狗 `_fire` 之后 run 任务已结束时只写 metadata 不取消**（Info）：无害，`timeout_error()` 仍会让失败收尾。
13. **`verify_world ledger --run` 对「声明写集为空但确有改动」判 CLEAN**（Info，86.4 的既定语义）：`declared_paths` 缺键 ⇒ `CLEAN`，「没声明」用 `structured_output is None ⇒ UNVERIFIABLE` 区分；这是有意的不对称，已在 86.4 的 plan 成文。
14. **配置面「五处落点」是仓库惯例而非全量**（Info）：`docs/framework.md` 未列这四个键（framework 不放逐键表，指到 `docs/frame/config.md`），与既有键一致。

## 结论

- 未闭合：**0**（14 条发现全部有去向：6 条本轮落改、8 条 Info 给理由）。
- 延期项：本 epic 未新增出 goal 的三类项（外部前置 / 待用户裁决 / 真实联调与证据缺口）；台账两笔既有挂账
  （A89 `frozen` 待裁定、A90/A91 随其）与 E86 无交集。
- `Done when` 三条全部承兑；M1（`auto` 自动放行）按契约记决策日志。
