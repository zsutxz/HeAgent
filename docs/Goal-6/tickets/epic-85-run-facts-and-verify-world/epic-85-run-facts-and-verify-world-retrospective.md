# E85 回顾 · P6 run 事实 + P7 verify_world 骨架

## 交付了什么

- `RunSnapshot` 三个 run 事实字段（`commits` / `dirty_files` / `base_head`，全带默认值 ⇒ 旧七字段快照仍可读）；
- `engine/vcs_state.py`：`collect_vcs_state`（一次只读采集）+ `current_head`（起点单命令特化），失败只 WARNING；
- `agent/run_persist.py` 接线：起点记 `metadata["vcs_base_head"]`、收尾 load → 赋三字段 → save；
- `scripts/verify_world.py` 骨架：`create / doctor / ledger / cleanup` + `CLEAN(0) / LEAK(1) / UNVERIFIABLE(2)`，
  `ledger --run` 列出 run 事实，`cleanup` 带 `<data_root>/tmp/verify/` 围栏；
- 判据：`tests/test_run_commits.py`（19 例）、`tests/test_verify_world.py`（7 例）、`engine/` 模块清单与两处文档同步。

## 学到的事（对后续 entry 有用的）

1. **性能也是判据的邻居**：把「整份采集」放在 run 起点，会把 `tests/test_agent_loop.py` 三条
   `wait_for(timeout=2)` 打红（`3 failed, 51 passed in 96.71s`）。起点只要一个 sha，就该只跑一条 `rev-parse`
   （0.02 s vs 1.2 s，本仓 9p 挂载实测）——「同一份语义」不等于「同一个调用代价」。
2. **票面字面会写错 git 细节**：`--format=%H%t%s` 里 `%t` 是 abbreviated tree hash，TAB 是 `%x09`；
   照抄会产出 `"<sha><tree><subject>"`。判据（`"<sha>\t<subject>"`）才是真源，命令行只是手段。
3. **破坏性动作必须自带围栏**：`cleanup --world <任意目录>` 曾能 rmtree 任何路径并报 CLEAN——「调用方会传对」
   不是不变量；围栏要排在「读清单」之前，否则「没清单 ⇒ 直接删」的老毛病会复现。
4. **`Done when` 是逐字判据**：`ledger 能列出 commit / dirty 事实` 这条在 S04 之后仍缺一半（只交了 world 面），
   是三审 R1 抓出来的；每条 `Done when` 都要能被一条命令兑现。
5. **冗余保护要写明**：`_record_vcs_facts` 的「全默认 early-return」与「三字段直赋」互为遮蔽，单注不红；
   不写清就会被后来者当成死代码删掉一条，然后「非 git 写成 0」就复现了。
6. **文档声明也要有判据**：头注释「零第三方依赖」没人测，就是一句会漂的话；改后按「不 import `heagent.config`，
   但 `WorkspacePaths` 仍要 pydantic」写实。
7. **本机子会话没有工具面**：`task_delegate` 的子会话只有委派三件套 ⇒ Step 07 的实现、entry 审查与注入反证
   全部由宿主承担；两轮 `Exceeded N iterations` + 零落盘是环境事实，不是任务写坏了。

## 遗留（出 goal 三类 + Info）

- **真实联调与证据缺口**：真容器「不留痕」取证需要宿主 docker 凭证（台账 A91 / `brief.md`「延期项」）；本条只
  承兑「人为留下的声明路径 ⇒ LEAK 1 且点名」。
- **Info**：`on_run_failed` 不采集事实（票面范围）；自动续跑沿用原 attempt 的 `vcs_base_head`（「同一条 run」语义）；
  `dirty_files` 以 `status --porcelain` 行数为准（未跟踪目录折叠成 1 行）。

## 三审记录

| 镜头 | 结论 | 发现计数 | 落改去向 | 未闭合 |
| --- | --- | --- | --- | --- |
| 一 · 规格对账（`bmad-code-review`） | 通过（`Done when` ② 由 85.5 补齐、① 措辞订正、③ 后半属 A91 证据缺口） | 8 条核对 | 追加 entry 85.5（已 built） | 0 |
| 二 · 不变量与守卫反脆弱 | 有条件的通过 → 落改后通过 | 7 条不变量 + 13 注注入 | High：`cleanup` 围栏（85.5）；Medium：`current_head` 降起点成本（85.3）、`%x09`/`--reverse`（85.2） | 0 |
| 三 · 三镜头对抗（`code_review`） | 通过 | 16 条（1 High / 2 Medium / 4 Low / 5 Info + 证据缺口 1） | High/Medium 全部当轮或 85.5 落改；Low/Info 具名保留；证据缺口 ⇒ A91 | 0 |

收口判据：报告 `epic-85-run-facts-and-verify-world-review.md` 的落改清单每条都有去向，未闭合 **0**；
`brief.md`「延期项」只需收 A91 那一类（真实联调与证据缺口）。
