---
title: "E85-S04 · `scripts/verify_world.py` 骨架 + 三档退出码 + 文档分工"
ticket: 4
status: built
baseline_revision: "9469709a"
---

# E85-S04 · `scripts/verify_world.py` 骨架 + 三档退出码 + 文档分工

## Intent

**问题**：P6 让快照能说「这次 run 改了什么」，但没有任何东西回答更外一层的问题——**这次 run 有没有在世界里
留下垃圾**（容器 / 临时目录 / 声明的产物路径）。运维手上只有 `verify_baseline.py`，它判的是「门的红是不是本次
改动弄的」，两件事混用会把「没验」读成「干净」。

**做法**：新增 `scripts/verify_world.py` 骨架，四子命令 `create / doctor / ledger / cleanup`；world 落
`<data_root>/tmp/verify/<run_id>/`（不在容器挂载面内），`ledger` 逐个探活 world 清单里声明的路径，给
`CLEAN(0) / LEAK(1) / UNVERIFIABLE(2)` 三档；**不具备取证条件一律 2，绝不退化成 0**。骨架阶段不跑真 provider。

## Boundaries & Constraints

**Always**

- 三档退出码互斥：`0` CLEAN（声明路径全不在）/ `1` LEAK（至少一条还在且逐条点名）/ `2` UNVERIFIABLE。
- `HEAGENT_HOME` 未密封（env 未设）⇒ `create` / `ledger` / `cleanup` **拒绝运行**并返回 2；`doctor` 把它记成
  一条 `check=heagent_home ok=no` 后同样 2。理由：未密封时 world 会写进真实家根，那是污染而不是取证。
- `data_root` 只经 `WorkspacePaths.data_root` 取（slug 规则单源），脚本不复制任何 slug 逻辑。
- `ledger` / `cleanup` 的判定要能被 grep：输出保留 `[verify-world] VERDICT: <CLEAN|LEAK|UNVERIFIABLE>` 与
  `ledger: leak=<path>` / `ledger: declared=N leaked=M` 这类稳定行。
- 与 `scripts/verify_baseline.py` 的分工在**两者头注释**与 `docs/testing.md` §二 各写一行（同一套 VERDICT 词汇、
  两套判据面）。
- 骨架零第三方依赖也能跑：不 import `heagent.config`（provider key 只看四个环境变量名）。

**Never**

- 不跑真 provider / 不建容器 / 不判 run 的正确性（P7 只交骨架，真联调属后续 ticket）。
- 不改 `scripts/verify_baseline.py` 的判读逻辑（只加头注释一行分工）。
- `cleanup` 不删「声明路径」（那是证据），只删 world 目录；残留的声明路径按 LEAK 报出。
- 不把 docstring 里带 `|…|…` 的表格内容塞进 md 表格单元格（会切坏列，见 S02 的判例）。

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
| --- | --- | --- | --- |
| 干净 world | `create --declare <不存在路径>` → `ledger` | `ledger: declared=1 leaked=0` + `VERDICT: CLEAN` | 退出码 0 |
| 有残留 | 声明路径被创建 → `ledger` | `ledger: leak=<path>` + `VERDICT: LEAK` | 退出码 1 |
| 未密封家根 | `HEAGENT_HOME` 未设 | `VERDICT: UNVERIFIABLE` | 退出码 2，且不写任何文件 |
| 无 docker | `PATH` 里没有 docker | `doctor: check=docker_cli ok=no` + UNVERIFIABLE | 退出码 2 |
| 需要真 provider 但无 key | `--requires-provider` 且四个 key 全空 | `UNVERIFIABLE（… provider …）` | 退出码 2 |
| world / 清单缺失 | `--world` 指向不存在目录 | `VERDICT: UNVERIFIABLE` | 退出码 2 |
| `cleanup` 后仍有残留 | world 已删、声明路径还在 | `cleanup: leftover=<path>` + `VERDICT: LEAK` | 退出码 1 |

## Code Map

- `scripts/verify_world.py`（新，231 行）—— `ROOT` + `sys.path.insert(0, src)`（与 `cpolar_publish.py` 同形态）；
  常量 `VERDICT_*` / `EXIT_*` / `MANIFEST_NAME` / `_PROVIDER_KEY_ENVS`；`_data_root()` 延迟 import
  `WorkspacePaths`（骨架零依赖）；四个 `_cmd_*` + `_build_parser()`（**子命令在前**）+ `main()`（`OSError` ⇒ 2）。
- `tests/test_verify_world.py`（新，120 行）—— 只走子进程 CLI 面（不 import 脚本内部函数），`HEAGENT_HOME` 指纹
  到 `tmp_path`，`doctor` 的「无 docker」用空 `PATH` **造**出来。
- `scripts/verify_baseline.py` —— 头注释加一段分工（不动判读逻辑）。
- `docs/testing.md` §二 —— 加一段「两个脚本别混用」。
- 复用点：`docs/testing.md` §二 的 verdict 判读表、`scripts/verify_baseline.py` 的 `[baseline] VERDICT: …` 输出形态。

## Tasks & Acceptance

| 任务 | 验收 |
| --- | --- |
| 四子命令 + world 根 / 清单 `world.json` | `create` 打印 `create: world=<data_root>/tmp/verify/<run_id>`，清单含 `run_id` / `workspace_root` / `created_at` / `declared_paths` / `requires_provider` |
| `ledger` 三档 | 三例测试：CLEAN(0) / LEAK(1，点名路径) / UNVERIFIABLE(2，四档) |
| `doctor` 三查 | 无 docker ⇒ `rc=2`（实测 `echo $?` = 2） |
| `cleanup` 只删 world、残留按 LEAK 报 | 手工实测：`cleanup` 在有残留时 `rc=1` 且打印 `cleanup: leftover=` |
| 两处文档各一行分工 | `grep -c verify_world docs/testing.md scripts/verify_baseline.py` 均 ≥1 |

## Verification

基线（改前 `9469709a`）：`scripts/verify_world.py` / `tests/test_verify_world.py` 均不存在；`grep -c verify_world docs/testing.md` = 0。

改后（宿主复跑，`/usr/local/bin/python` 3.11.18，cwd `/workspace`）：

| 命令 | 结果 |
| --- | --- |
| `python -m pytest tests/test_verify_world.py -q` | `3 passed in 4.07s`（CLEAN / LEAK / UNVERIFIABLE 三档互斥） |
| `python scripts/verify_world.py doctor; echo $?` | `doctor: check=docker_cli ok=no` + `VERDICT: UNVERIFIABLE` ⇒ `2`（本机无 docker CLI，符合票面预期） |
| `grep -c verify_world docs/testing.md scripts/verify_baseline.py` | `1` / `1` |
| `python scripts/static_contract_check.py` | `[5/5] docs links: OK` + `VERDICT: PASS` |
| `python -m pytest tests/test_docs_links.py -q` | `5 passed` |
| `python -m mkdocs build --strict` | 退出码 0，`Documentation built in 6.95 seconds` |
| `python -m ruff check src tests scripts` | `All checks passed!`（修掉 UP017 / F541 两处） |
| `python -m ruff format --check scripts/verify_world.py tests/test_verify_world.py scripts/verify_baseline.py` | 三文件 already formatted |
| `python -m mypy src` | `Success: no issues found in 249 source files` |

手工三档复算（`HEAGENT_HOME=/tmp/vw-home`，`--run-id probe`）：`create` = 0；`ledger` = `0 CLEAN`；`touch` 声明路径
后 `ledger` = `1 LEAK`（`ledger: leak=/tmp/vw-leak.txt`）；`cleanup` 在同状态下 = `1 LEAK`（`cleanup: leftover=…`）；
world 删掉后再 `ledger` = `2 UNVERIFIABLE（world 不存在）`。

## Implementation Notes

**三档的实现口径。** `_unverifiable(detail)` 是**唯一**的 2 出口（打印 verdict + 返回 2），任何「不具备条件」的分支
都必须走它，不许各自 `return 2`——注入「把它改成返回 0」即可让三条用例同时红（见 Review Triage Log）。
`main()` 另把 `OSError` 兜成 2：盘面错误同样是「没法取证」，不是干净。

**为什么 `ledger` 也要求密封家根。** 未密封时 `create` 会把 world 写进真实 `~/.heagent`，`ledger` 则会去读那里——
两条路都在动真实家根。密封检查放在**所有**会碰盘的分支（create / ledger / cleanup），`doctor` 只报告。

**`cleanup` 不删声明路径。** 声明路径是「这次 run 碰过的东西」，删掉就等于销毁证据；`cleanup` 只回收 world 目录
（清单 + 产物），残留按 LEAK 报出，由调用方决定怎么处置。这条让 `cleanup` 与 `ledger` 共用同一套判定。

**骨架边界。** `_PROVIDER_KEY_ENVS` 只看环境变量名，不 import `heagent.config`：脚本在「没装依赖的裸解释器」里
也要能跑（与 `static_contract_check.py` 同精神）；真正的 provider 接线留到后续 ticket（A91 的 docker 凭证面同理）。

**`--requires-provider` 只是声明。** `ledger` 不会因此去发请求，只在「声明要真 provider 而这台机器没有 key」时
判 UNVERIFIABLE——P7 的取舍是「无 key 时不假装成功」，不是「无 key 时报错退出」。

## Review Triage Log

**entry 级收口审查（宿主自做）。** `R1` 规格对账：epic R3 的四个子命令、world 根、三档退出码、`HEAGENT_HOME`
未密封拒绝，与 R4 的「复用 VERDICT 词汇 + 新增 LEAK + 两处文档分工」逐条对上实物；票面 `verify` 三条命令实测
（3 passed / doctor rc=2 / grep 各 1 命中）。**未交付项（已具名）**：真 provider 联调与真容器取证不在本条
（P7 骨架 + 出 goal 三类的「真实联调与证据缺口」，台账 A91 挂着）。

`R2` 守卫有牙（脚本 `.heagent/tmp/Goal-6/85.4/injections.py`，三注三红、复原转绿）：

| 注入 | 预期红判据 | 实测 |
| --- | --- | --- |
| `_unverifiable()` 返回 `EXIT_CLEAN`（2 退化 0） | `test_unverifiable_never_degrades_to_zero` | `1 failed, 2 passed` |
| `ledger` 的 leaked 分支返回 0 | `test_leak_names_the_surviving_path_and_exits_one` | `1 failed, 2 passed` |
| `doctor` 不把「无 docker」记进 problems | doctor 那三小档 | `3 failed` |
| 复原 | — | `3 passed` |

**Info（不落改）**：`create` 不打印 verdict 行（它是准备动作、没有判定），与 `ledger` / `cleanup` / `doctor` 的
「有判定才打 verdict」口径一致；若后续要 machine-readable 输出，加 `--json` 比改这条更合适。
