# E85 收口三审（`epic-85-run-facts-and-verify-world-review`）

审读对象：E85 五条 entry（85.1–85.5）在 `dadb423a..3ae98eec`（外加本条报告的收口提交）之间的全部改动。
三镜头在**同一份已提交快照**上互不依赖地各查一遍；本轮无可用子会话（本机 `task_delegate` 的子会话只有委派
三件套，无 shell / 读文件），三镜头由宿主串行完成，注入反证由宿主实跑。

## 范围

| 项 | 内容 |
| --- | --- |
| 改动面 | `src/heagent/engine/store.py`（三字段）、`src/heagent/engine/vcs_state.py`（新）、`src/heagent/agent/run_persist.py`（接线）、`scripts/verify_world.py`（新）、`scripts/verify_baseline.py`（头注释一行）、`tests/test_run_commits.py`、`tests/test_verify_world.py`（新）、`docs/frame/{engine,layout}.md`、`docs/testing.md`、`tests/test_architecture_contracts.py`（清单一行）、`tests/test_auto_resume_contract.py`（85.1 的放宽） |
| 判据来源 | epic Requirements R1–R4、`Done when` 三条、五份 plan 的 `<frozen-after-approval>` 与 `## Verification`、`architecture-sandcastle-adoption.md` 的 AD-84 / INV-2 |
| 本轮技能 | `bmad-code-review`（镜头一 / 镜头二）+ `code_review` 对抗三问（镜头三）；技能正文不可用时按契约口径由宿主手工执行同一组问题 |
| 实跑命令 | `pytest tests/test_run_commits.py -q`（19 passed）/ `tests/test_verify_world.py -q`（7 passed）/ `tests/test_agent_loop.py -q`（54 passed）/ `tests/test_auto_resume_contract.py` + `test_architecture_contracts.py` + `test_run_commits.py`（78 passed）/ `test_auto_resume_end_to_end.py`（6 passed）/ `tests/test_docs_links.py`（5 passed）/ `scripts/static_contract_check.py`（PASS）/ `mkdocs build --strict`（0）/ `ruff check`（PASS）/ `mypy src`（249 files）/ 四组注入脚本（13 注 13 红，见镜头二） |

## 镜头一 · 规格对账

| 判据 | 结论 | 证据（文件:行 / 命令） |
| --- | --- | --- |
| R1 三字段全带默认、旧快照仍可读 | **已交付** | `engine/store.py:103-131`；`tests/test_run_commits.py` 的三例（旧七字段 / 往返 / 有牙反证）；`pytest tests/test_run_commits.py -q` = 19 passed |
| R2 `collect_vcs_state` 非 git 0 spawn + 失败只 WARNING + engine 不导入 agent/goal | **已交付** | `engine/vcs_state.py:75-135`；`grep -rn "from heagent.goal\|import goal" src/heagent/engine/vcs_state.py` = 0 命中；非 git 用例用记录型替身断言调用次数 0 |
| R3 `verify_world.py` 四子命令 / world 根 / 三档退出码 / `HEAGENT_HOME` 未密封拒绝 | **已交付** | `scripts/verify_world.py` 的四个 `_cmd_*` + `_within_world_parent()`；`tests/test_verify_world.py` 七例；`doctor` 无 docker = 2（实测 `echo $?`） |
| R4 复用 VERDICT 词汇 + 新增 LEAK + 两处文档分工 | **已交付** | `verify_world.py` 的 `VERDICT_CLEAN/LEAK/UNVERIFIABLE` 与 `[verify-world] VERDICT:` 行；`grep -c verify_world docs/testing.md scripts/verify_baseline.py` = 1 / 1 |
| `Done when` ①「新快照带两字段」 | **已交付（措辞订正）** | 实为三字段；本条在 Step 06 第四次重切里把措辞改为「三个 run 事实字段」（R1 自始就是三字段，属订正） |
| `Done when` ②「ledger 能列出 commit / dirty 事实」 | **曾未交付，已由 85.5 补齐** | 85.4 的 `ledger` 只探活 world 声明路径；85.5 新增 `ledger --run <id>`（`scripts/verify_world.py` 的 `_cmd_run_facts`）+ `test_ledger_run_lists_snapshot_facts` |
| `Done when` ③「无 key ⇒ UNVERIFIABLE exit 2；人为留容器 ⇒ exit 1 且点名」 | **前半已交付 / 后半降级为证据缺口** | 无 key 两档实测（`test_unverifiable_never_degrades_to_zero`）；「真容器」需宿主 docker 凭证 ⇒ 台账 A91（出 goal 三类：真实联调与证据缺口），本条只承兑「人为留下的**声明路径** ⇒ LEAK 1 且点名」 |
| 各 plan 的 `## Verification` 是否有证据 | **有** | 五份 plan 的 `## Verification` 都是本轮真跑的实测输出；85.3 的「首版 3 failed」与 85.5 的「基线缺陷已复现」也留在 plan 里 |

## 镜头二 · 不变量与守卫反脆弱

**不变量（逐条给守者）**

| 不变量 | 守者 | 结论 |
| --- | --- | --- |
| `dirty_files` 三态（`None` 未采集 / `0` 确认干净） | `engine/vcs_state.py::_failed()`（单出口）+ `tests/test_run_commits.py` 三例 | 守住（注入 `dirty_files=0` ⇒ 3 红） |
| 失败只 WARNING、绝不阻断收尾 | `collect_vcs_state` 的 `try/except` 三档 reason + `run_persist._record_vcs_facts` 的兜底 | 守住 |
| 非 git 0 次 spawn | `collect_vcs_state` / `current_head` 的前置 `.git` 判断 + 记录型替身 | 守住 |
| 起点不付 `status` 的钱 | `current_head`（单条 `rev-parse`） | 守住（S03 首版把 `test_agent_loop.py` 打红，改后 54 passed） |
| engine ↛ agent/goal | `tests/test_architecture_contracts.py` 的 `FORBIDDEN_RUNTIME_IMPORTS` | 守住（43 passed） |
| `cleanup` 只能动 world | `_within_world_parent()`（本轮新增） | **曾破（High），已修** |
| 三档退出码互斥、2 不退化 0 | `_unverifiable()` 单出口 + 子进程级用例 | 守住 |

**注入反证（宿主实跑，四组共 13 注）**

| 条目 | 注入 | 结果 |
| --- | --- | --- |
| 85.2 | `_failed()` 改 `VcsState(dirty_files=0)` / 去 `.git` 前置 / 去 `--reverse` / `%x09`→`%t` | 4 红；复原 13 passed |
| 85.3 | 去收尾采集 / 去起点基线 / 绕过 early-return 且 `or 0` | 3 红；单注 `or 0` 仍绿（冗余保护，已记 Info）；复原 19 passed |
| 85.4 | `_unverifiable` 返 0 / LEAK 返 0 / doctor 忽略无 docker | 3 红；复原 3 passed（当时） |
| 85.5 | cleanup 去围栏 / `--run` 缺快照返 0 / 不打印 commit 行 | 3 红；复原 7 passed |

**跨产物一致性**：`docs/frame/layout.md` 的 `engine/` 目录树、`docs/frame/engine.md` 的模块表都已有 `vcs_state.py`；
`test_engine_layout_is_pinned` 的清单与磁盘一致（43 passed）。`store.py` 的字段注释与
`docs/frame/engine.md` 的三字段口径一致。

## 镜头三 · 三镜头对抗

对抗（默认假设有问题，共 16 条）：

1. **[High]** `cleanup --world <任意目录>` 可删非 world 目录并报 CLEAN（已实测复现）⇒ 85.5 加围栏。
2. **[Medium]** `ledger` 读不到 run 事实，`Done when` ② 未兑现 ⇒ 85.5 加 `--run`。
3. **[Medium]** 头注释自称「零第三方依赖」但 `_data_root` 需 pydantic ⇒ 85.5 改措辞。
4. **[Medium]** 起点整份采集让 `test_agent_loop.py` 三条 `wait_for(2)` 超时 ⇒ 85.3 改 `current_head`。
5. **[Medium]** 票面 `--format=%H%t%s` 的 `%t` 是 tree hash，会产出 `"<sha><tree><subject>"` ⇒ 85.2 改 `%x09` 并记偏差。
6. **[Low]** `commits` 顺序未在票面写明，`git log` 默认新→老与 `store.py` 注释「按时间序」相反 ⇒ 85.2 加 `--reverse`。
7. **[Low]** `dirty_files` 计 `status --porcelain` 行数：未跟踪目录被折叠成 1 行，与「未提交改动的文件数」措辞有偏差 ⇒ 记 Info（`-uall` 在大仓会枚举爆炸，口径以行数为准并已在 docstring 写明）。
8. **[Low]** `collect_vcs_state` 失败只打 reason、不打 git stderr ⇒ 有意（日志不落仓库内容）；记 Info。
9. **[Low]** `finish_run` 收尾多一次 load + save（为不改 `checkpoint` 签名）⇒ 已在 S03 plan 记账。
10. **[Low]** 失败 run（`on_run_failed`）不采集事实 ⇒ 票面范围外；记 Info（对自动续跑的价值可能更高，属后续 ticket）。
11. **[Low]** 自动续跑沿用原 attempt 的 `vcs_base_head` ⇒ 语义上「同一条 run」，跨 attempt 的提交会累计；记 Info。
12. **[Info]** `metadata["vcs_base_head"]` 会随 context 进快照与 `run_started` 事件 ⇒ sha 非敏感。
13. **[Info]** `--run-id`（world id）与 `--run`（run id）命名近似 ⇒ 帮助文本已区分；改名会破坏 S04 已交付的 CLI 面。
14. **[Info]** `create` 不打印 verdict 行（准备动作没有判定）⇒ 保持。
15. **[Info]** `ledger --run` 会打印 commit subject，可能含业务信息 ⇒ 与快照本身同等敏感，属本地取证面。
16. **[Info]** `current_head` 失败时仍打 WARNING ⇒ 起点仓库坏掉时每 run 一条，可接受（正是需要的可观测性）。

边界追踪（空值 / 空集合 / 上限 / 超时 / 取消 / 重试 / 部分失败 / 顺序依赖）：

- `base_head` 缺失（非 git 起点 / 旧快照）⇒ `collect_vcs_state` 退化 `HEAD..HEAD`、`commits` 空，不猜区间；
- `workspace_root` 空串 ⇒ `_run_workspace_root` 返 `None`，起点与收尾都零 spawn（有用例守护非 git 面）；
- `timeout_seconds <= 0` ⇒ `ValueError`（两入口同口径）；超时 ⇒ 空值 + `reason=timeout`；
- 快照被删（`load` 返 `None`）/ 落盘异常 ⇒ 只 WARNING，不改 run 终态；
- `commits` 形状不合法（`ledger --run`）⇒ `2`；
- 取消路径（`CancelledError`）不经 `_record_vcs_facts`（`finish_run` 只服务正常完成）——取消的 run 无事实，属预期。

验证缺口（声称通过但证据不足）：

- 「真容器不留痕」只有声明路径面（`LEAK 1` 且点名），没有真 docker 的容器残留取证 ⇒ A91（出 goal 三类）。
- `tests/test_run_commits.py` 的 E2E 只覆盖 `finish_run`（成功收尾），`on_run_failed` 面按票面范围不采集，无覆盖。

## 落改清单

| # | 发现 | 级别 | 去向 |
| --- | --- | --- | --- |
| 1 | `cleanup` 无路径围栏（可 rmtree 任意目录） | High | 已落改：`scripts/verify_world.py::_within_world_parent()`（85.5，commit `3ae98eec`），`test_cleanup_refuses_paths_outside_the_world_root` |
| 2 | `ledger` 不列 run 事实（`Done when` ②） | Medium | 追加 entry 85.5（已 built，commit `3ae98eec`）：`_cmd_run_facts` + `test_ledger_run_lists_snapshot_facts` |
| 3 | 头注释「零第三方依赖」不实 | Medium | 已落改：`scripts/verify_world.py` 头注释与 `_PROVIDER_KEY_ENVS` 注释（85.5） |
| 4 | 起点整份采集导致 3 条时序用例超时 | Medium | 已落改：`current_head()` + `run_persist._capture_vcs_base`（85.3，commit `a35f2569`） |
| 5 | `%t` 非 TAB；`commits` 顺序未定 | Medium / Low | 已落改：`%x09` + `--reverse`（85.2，commit `a9c1b00d`），plan 具名记录 |
| 6 | `dirty_files` 行数语义（未跟踪目录折叠） | Low | 保留并记口径（`engine/vcs_state.py` docstring）；不引入 `-uall` |
| 7 | 采集失败不打 git stderr | Low | 保留（日志不落仓库内容） |
| 8 | 收尾多一次 load + save | Low | 保留（换 `checkpoint` 签名会污染中途调用方，见 S03 plan） |
| 9 | `on_run_failed` 不采集事实 | Low | 保留（票面范围），记入本报告 |
| 10 | 自动续跑沿用原起点 base | Low | 保留（「同一条 run」语义），记入本报告 |
| 11 | 「真容器不留痕」无真 docker 取证 | 证据缺口 | 出 goal 三类：真实联调与证据缺口 ⇒ `brief.md`「延期项」/ 台账 A91 |
| 12 | Info 五条（metadata 入事件 / 命名近似 / create 无 verdict / commit subject / 起点 WARNING） | Info | 保留，理由见镜头三 |

## 结论

| 镜头 | 结论 | 发现计数 | 未闭合 |
| --- | --- | --- | --- |
| 一 · 规格对账 | 通过（`Done when` ② 由 85.5 补齐、① 措辞订正、③ 后半属 A91 证据缺口） | 8 条核对，1 条曾缺口（已补） | 0 |
| 二 · 不变量与守卫反脆弱 | 有条件的通过 → 落改后通过（`cleanup` 围栏 High 已修） | 7 条不变量 + 13 注注入 | 0 |
| 三 · 三镜头对抗 | 通过（3 条 Medium 已落改 1 条 High 已落改，其余 Low/Info 有具名去向） | 16 条 | 0 |

**总体结论：通过（未闭合 0）。** E85 五条 entry 全部 `built`；本条报告落改后重跑
`pytest tests/test_run_commits.py tests/test_verify_world.py tests/test_auto_resume_contract.py
tests/test_architecture_contracts.py tests/test_auto_resume_end_to_end.py tests/test_docs_links.py -q`
与 `ruff check src tests scripts` / `mypy src` / `scripts/static_contract_check.py` 全绿（数字见 `-retrospective.md`）。
