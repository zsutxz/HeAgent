# E86 回顾 · P2 输出契约 + P3 完成标记短路 + P4 无进展看门狗

## 交付了什么

- 四个配置键（`output_tag` / `output_max_retries` / `completion_signal` / `run_idle_timeout_seconds`）落五处落点，
  新组 `self_report`（label「自觉能力（默认关）」），默认值共同构成「不配置 = 逐字旧行为」；
- `agent/output_contract.py`：三个纯函数（取标签 JSON / 内置 schema 校验 / 结尾 200 字符的完成标记），零 IO、不抛；
- `agent/run_lifecycle.enforce_output_contract`：同 run 内重问（预算 `output_max_retries`，不推进 `iteration`），
  结果经 `run_persist._record_vcs_facts` 落 `RunSnapshot.structured_output`，耗尽 ⇒ `None` + WARNING 且 run 照常 COMPLETED；
- `agent/idle_watchdog.py`：run 级无进展看门狗（默认关），三处 `hold()`（工具批次 / 暂停 / 等 follow-up），
  命中走既有 `on_run_failed`、错误文本 `idle timeout after <N>s (no progress)`；
- `scripts/verify_world.py ledger --run` 消费 `payload.declared_paths` 当声明写集（`CLEAN 0` / `LEAK 1` / `UNVERIFIABLE 2`）；
- 判据：`tests/test_output_contract.py`（18）、`tests/test_completion_signal.py`（9）、`tests/test_run_idle_watchdog.py`（14）、
  `tests/test_verify_world.py`（9，含 86.4 两例）；
- 文档：`docs/frame/config.md` 四行、`docs/frame/agent.md` 的「输出契约」「完成标记短路」「静默三档」三处。

## 学到的事（对后续 entry 有用的）

1. **新能力要按「用户真实入口」验收，不能只按测试里最省事的那条路径。** P3 首版只接非流式 `execute_run`，
   而 GUI / HTTP / 交互 CLI / 子 Agent **全部**走 `run_stream` ⇒ 开关装了但谁也用不上。三审的判据是
   `grep -rn "run_stream(" src/heagent`——先查调用面，再判「接线完成」。
2. **「无进展」必须把「等人」排除干净。** 暂停（`_wait_if_paused`）与等用户输入（`_inject_follow_up`）都不是卡住，
   漏了 `hold()` 就是「用户按了暂停，服务把 run 杀了」。凡是「等待外部人的动作」的 await，都要进 hold。
3. **判据读内存态，不读会持久化的标记。** 看门狗首版把 `metadata["idle_timeout_seconds"]` 当「这次判过超时」的证据，
   而那个键随快照落盘、`resume()` 时被恢复 ⇒ 续跑里用户 Ctrl+C 会被误记成超时失败，`metadata["cancelled"]`
   丢掉后自动续跑还会把它续起来。跨 attempt 的判据一律用实例态（`fired`），持久化键只作审计。
4. **审计痕迹与判据要分开设计**：同一个键既当「证据留档」又当「控制信号」是最容易出事的形态；
   本仓的写法是「键留给审计、实例布尔留给控制」。
5. **默认关的证明是「零副作用」**，不是「看起来一样」：P3 用 `caplog` 断零日志行、P4 直接断 `task is None`
   且 `asyncio.all_tasks()` 里没有 `idle-watchdog:` 前缀；只测「输出相同」会漏掉后台任务与日志污染。
6. **告警节拍与自检节拍要排名**：看门狗自检 `clamp(timeout/4, …)` 比注入的告警节拍粗时，一条 WARNING 都打不出来
   （实测踩到）。凡「周期 A 里判周期 B 是否到点」，A 必须 ≤ B。
7. **流式 chunk 的载体是「部分 `ProviderResponse`」**，不是独立 chunk 类型，且 `usage` 必填——写夹具前先看 Protocol 签名。
8. **命名以 `Error` 结尾的公开异常会进契约快照**（`scripts/contract_snapshot.py` 的异常枚举）⇒ 新增即需
   `--write --only exceptions`，否则 `test_contract_baselines` 红。
9. **全量回归里的「前置红」要单独分诊**：本次两条（`# nosec` 理由含 ASCII 词、`os.fstat` 全局替身骗掉 pytest 捕获层）
   都与 86.6 无关，单列 `fix` 提交修掉；混进本 entry 的提交会让「这条 entry 改了什么」失真。
10. **`.heagent/skills/*/SKILL.md` 的 frontmatter 不能写多行 flow sequence**：`triggers: [a⏎b⏎c]` 会让
    `test_skill_meta` 把续行当键名判红（本地产物、gitignored，但门禁会红）；多值一律单行逗号分隔。

## 遗留（出 goal 三类 + Info）

- 出 goal 三类：**无新增**。A89 `frozen`（`.git` 改名绕过，待用户裁决）、A90 / A91 与 E86 无交集。
- **Info**：① P4 击杀的 run 仍可被自动续跑（防循环靠既有 `already_resumed`；若要「击杀不可续」需显式加判断）；
  ② P2 纠正轮与压缩摘要调用都不 `touch()` 看门狗（与主循环同口径：单次长 LLM 调用本就该判无进展）；
  ③ `stream_run` 的纠正轮不是流式产出（用户看不到中间那段，刻意取舍）；④ `ledger --run` 对「缺 `declared_paths`
  键」判 `CLEAN`（与「无 `structured_output` ⇒ `UNVERIFIABLE`」是刻意的不对称）。

## 三审记录

| 镜头 | 结论 | 发现计数 | 落改去向 | 未闭合 |
| --- | --- | --- | --- | --- |
| 一 · 规格对账（`bmad-code-review`） | 有条件的通过 → 落改后通过 | 9 条核对 + 1 条 Description 漂移 | High：R4 只接半条路径（补流式）；Medium：Description 的 `output_schema` 漂移 | 0 |
| 二 · 不变量与守卫反脆弱 | 有条件的通过 → 落改后通过 | 11 条不变量 + 6 注注入（本 epic 累计 18 注） | High×2：暂停 / 等输入被算成无进展、判据读持久化键；Medium：命中即停丢工具这一事实未成文 | 0 |
| 三 · 三镜头对抗（`code_review`） | 通过 | 14 条（3 High / 3 Medium / 8 Info） | High/Medium 全部当轮落改；Info 具名保留（含「不改」的 5 条理由） | 0 |

收口判据：`epic-86-self-report-switches-review.md` 的每条发现都有去向，「未闭合 0」；`brief.md`「延期项」无需新增。
