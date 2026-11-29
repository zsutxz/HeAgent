---
ticket: 7
ref: 80.7
code: E80-S07
epic: epic-80-crash-auto-resume
risk: low
hitl: true
covers: ["R1", "R8"]
baseline_revision: 330193a0df3987ac06334db66abefe11b3f3dc4b
status: built
---

# E80-S07 · 真机 report 档承兑（hitl）

## Intent

<frozen-after-approval>

在真机（非容器、有 daemon 的宿主）把 `.env` 置 `RUN_AUTO_RESUME_ENABLED=true` + `RUN_AUTO_RESUME_MODE=report`
并重启 daemon，制造一个陈旧 `running` run（`RUN_STALE_IDLE_HOURS` 默认 6h 到期、无心跳），确认日志留一行
`run_auto_resume` WARNING 与该 run 的可续清单、其终态仍 `failed`；随后把 `.env` 复原为默认关
（`RUN_AUTO_RESUME_ENABLED=false` / `RUN_AUTO_RESUME_MODE=off`）。

verify：可观察：`grep -ahE ' WARNING \[heagent\.agent\.auto_resume\] run_auto_resume ' logs/*.log` ≥1 行，且该 run
快照 `status=failed`；**不得**改用字面判据 `grep -h run_auto_resume logs/*.log`（`tool_call_started|completed`
会把命令原文写进 `target=` 回显，命中数随每次 grep 自增、恒不可能归零）

</frozen-after-approval>

## Boundaries & Constraints

**Always**

- 本 entry 的写集只有 `.env`（承兑期姿态与其还原）与**本 plan**；源码、测试、契约基线一律不改。
- 判据只用带转义的精确 grep；每条结论都要能指到「文件:行号」或「命令 + 输出」。
- 承兑完成后 `.env` 必须回到默认关（`effective_mode == "off"`），否则每次 daemon 启动都多一条 `report` 档汇总行。

**Never**

- 不改 `src/heagent/**` 与 `tests/**`（本条无代码面；任何实现缺口走闭环标准升层，不在此就地改）。
- 不改已冻结的判据口径（精确 grep 与「终态 `failed`」两条）。
- 不写 `done`（`done` 只在 Step 08 放行后由人或 `auto` 逐条写）。

## Plan

1. **姿态置位**（上一轮完成）：项目级环境文件 `.env` 末尾一节置 `RUN_AUTO_RESUME_ENABLED=true` +
   `RUN_AUTO_RESUME_MODE=report`，`PYTHONPATH=src` 实测解析为 `enabled=True | mode=report | effective=report`、
   `run_stale_idle_hours=6.0`。
2. **播种陈旧 run**：`.heagent/tmp/Goal-5/80.7/seed_stale_run.py`（run_id `92217cefa3484b66adc2cb3ee0f83d90`，
   `prompt="seed for E80-S07 attest"`、`iteration=2`、`updated_at` 取 36h 前、不建 `.alive` 心跳）。
3. **真机触发**：宿主重启 daemon（真机日志 `logs/heagent-20261129-145220.log` 起 14:52:20，起 `127.0.0.1:9101`
   HTTP 与 `192.168.2.226:9201` WS `listener=external tls=ws auth=token`）；随后**任意一条新 run** 走
   `init_new_run` → `close_stale_runs_once()` → `_schedule_auto_resume(mode=report)`，当轮即产出汇总行。
4. **取证 + 还原**：核精确 grep ≥1 行、核该 run 快照 `status=failed` 且心跳已删，然后把 `.env` 两行注释回默认关，
   再实测 `effective=off`。

## Tasks & Acceptance

- [x] 真机日志出现且仅出现 1 行 `WARNING [heagent.agent.auto_resume] run_auto_resume mode=report …`，格式与 80.10 冻结口径逐字一致。
- [x] 该行带可续清单（`candidates=1` / `resumable=[<run_id>@2]` / `skipped=[]`），重放起点 = 轮边界 2。
- [x] 被收尾 run 的快照 `status=failed`、`updated_at` 保持末次真实活动时刻、`.alive` 心跳已删。
- [x] `.env` 复原为默认关，实测 `enabled=False | mode=off | effective=off`。
- [x] 无源码/测试改动（`git status --porcelain` 不含 `src/` 与 `tests/`）。

## Verification

| 命令 | 期望 / 实测 |
| --- | --- |
| `grep -ahE ' WARNING \[heagent\.agent\.auto_resume\] run_auto_resume ' logs/*.log` | **1 行**（`logs/heagent-20261129-145220.log:22`）：`2026-11-29 14:52:34 WARNING [heagent.agent.auto_resume] run_auto_resume mode=report candidates=1 resumable=[92217cefa3484b66adc2cb3ee0f83d90@2] skipped=[]` |
| 同日志上下文（`:20` / `:21`） | `closed stale running run 92217cefa3484b66adc2cb3ee0f83d90 (idle 44.1h)` → `Closed 1 stale running snapshots as FAILED (idle > 6.0h)` → 汇总行 |
| `.heagent/runs/92217cefa3484b66adc2cb3ee0f83d90.json` | `status=failed`；`updated_at=2026-11-27T18:48:08`（未被收尾时刻覆盖）；`error=interrupted: stale running snapshot (last update 2026-11-27T18:48:08, idle 44.1h > 6.0h); closed at 2026-11-29T14:52:31 by RunStore.close_stale_running` |
| `ls .heagent/runs/92217…json.alive` | **No such file**（心跳已删 ⇒ 陈旧判据的两条信号都成立） |
| `grep -n 'ws event=started\|http event=started' logs/heagent-20261129-145220.log` | `http event=started address=127.0.0.1:9101`、`ws event=started address=192.168.2.226:9201 listener=external tls=ws auth=token` ⇒ 真机 daemon（非容器：本容器无 `192.168.2.226` 网卡、无出网） |
| `PYTHONPATH=src … effective_mode(get_settings())`（还原后） | `enabled= False \| mode= off \| effective= off \| stale_idle_h= 6.0` |
| `.heagent/tmp/py311-venv-linux/bin/python -m pytest tests/test_auto_resume_scan.py tests/test_auto_resume_visibility.py tests/test_auto_resume_contract.py tests/test_config_catalog.py -q` | **104 passed in 4.47s**（还原后回归面仍绿） |

## Implementation Notes

**为什么这条必须真机、且容器内无法替代。** `report` 档汇总行只在「本进程首个新 run 启动」这条链上产出
（`run_lifecycle.py:240-242`）；容器里没有 daemon、也没有第二条 run 入口，任何「容器内造影子进程」的做法都要
自建 provider 与 run 入口，等价于在测试里断言已有的 `caplog` 用例（80.10 已有 3 例），对 epic `Done when` 的
「真机留下一行」零增量。所以上一轮停在门口是对的，本轮能收到证据是因为**宿主的 daemon 已于 14:52:20 重启**
（环境文件里两行是上一轮就置好的 report 姿态）。

**证据链四段（逐段可复核）。**

1. **姿态**：`.env` 承兑期两行 `RUN_AUTO_RESUME_ENABLED=true` / `RUN_AUTO_RESUME_MODE=report`（现已注释回默认关）。
2. **播种**：`.heagent/tmp/Goal-5/80.7/seed_stale_run.py` 产出 `RUNNING` 快照 + 无心跳，`updated_at` 36h 前
   ⇒ 实测 44.1h 闲置（`RUN_STALE_IDLE_HOURS` 默认 6.0 到期）。
3. **触发**：14:52:33 起的那条新 run（`run=7b801e33712846a2803ab5bd2f98ac16`）走 `init_new_run` 首段的
   prune/sweep 序列，`close_stale_runs_once()` 返回清单非空 ⇒ `_schedule_auto_resume` 后台投递。
4. **产出**：`scan_once` 汇总行（模块内 `run_auto_resume ` 前缀唯一落点）与快照终态 `failed`。

**为什么这行不是「自己 grep 出来的假绿」。** 三点可判：① 行首 logger 是 `heagent.agent.auto_resume`、时间是
`14:52:34`（早于本轮任何 shell）；② 同日志 14:52:24 有真机 listener 启动公告与真 `deepseek-flash`
`provider_call_completed`，而容器无出网、无该网卡；③ 精确 grep 的模式带反斜杠转义 ⇒ 命令原文回显到 `target=`
时**不会**自匹配（两次实测均 1 行、不随 grep 次数增长），而字面 grep 那条判据的命中数只会自增——这正是冻结
verify 明确禁用字面判据的原因。

**还原动作。** `.env` 两行改为注释并留一行「承兑完成（E80-S07，2026-11-29 14:52）」的说明，实测
`enabled=False | mode=off | effective=off`；`.env` 不入版本库，故本条对工作树只产生文档改动（本 plan + `progress.md`
+ epic Notes）。

**残留（不属本条写集、已在台账同族项覆盖）。** 承兑期造出的那份种子快照（`92217…`，终态 `failed`、
`prompt="seed for E80-S07 attest"`）留在 `.heagent/runs/` 里，与其余历史快照同待遇（`run_retention_days` 到期
自然回收）；它没有对应真实会话，`runtime_stats` 会把它计入一次失败 run —— 与 A79–A81 三条 gap 同属「测试/承兑
产物进真实运行目录」这一族，已由 80.6 登记的 gap 覆盖，不另立 entry。

## 收口审查（entry 级，2026-11-29）

**形态**：本条无代码/测试改动（写集只有 `.env` 与 plan）⇒ 宿主直审（不派实现型子会话），只核「判据是否真的达成」
与「证据是否可复核」。

| # | 镜头 | 结论 |
| --- | --- | --- |
| R1 | 规格对账 | **通过**：verify 两条（精确 grep ≥1 行 / 该 run 快照 `status=failed`）实测都成立；description 的五步动作（置位 → 重启 → 播种陈旧 run → 观测 → 还原）逐条有证据落点 |
| R2 | 证据有牙 | **通过**：注入面反证已由 80.10 的用例承担（`warning → debug` ⇒ 2 failed）；本条另加「不随 grep 自增」判据——精确 grep 两次均 1 行 |
| R3 | 边界 | **通过**：`git status --porcelain` 无 `src/`、无 `tests/`；`.env` 已复原默认关；未写 `done` |

**发现**：Critical 0 / High 0 / Medium 0 / Low 1。
L1（Low，无需处置）= 种子快照留在真实运行目录、会被 `runtime_stats` 计入一次失败 run；去向见上文「残留」段
（覆盖在 80.6 登记的同族 gap，不另立 entry）。
