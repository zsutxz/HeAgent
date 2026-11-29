# E80 回顾 · 主循环崩溃后自动续跑（默认关 / 首期 report）

## 一、做成了什么

| entry | 交付 | 判据 |
|---|---|---|
| 80.1 | `close_stale_runs_once()` 返回收尾清单 `list[str]`（发现序、去重、不含历史 FAILED）；写 FAILED / 删心跳 / 日志文案逐字零变化 | `tests/test_run_store_stale_running.py` 19 passed（计数断言改清单断言） |
| 80.2 | `RUN_AUTO_RESUME_ENABLED`（默认 `False`）+ `RUN_AUTO_RESUME_MODE`（`off`/`report`/`resume`，默认 `off`）；配置白名单 56 → 58 | `test_config_catalog.py` 61 passed（含 `Literal` 派生 enum 写入口守卫） |
| 80.3 | 新增 `agent/auto_resume.py`：纯函数判定器 + 扫描器（`scan_once` / `submit`）+ 进程内单执行者 + `clone_loop_for_resume`；`init_new_run` 后台投递（不 await、恒不抛） | 34 passed（judge 19 + scan 15） |
| 80.4 | 三重放起点（`trigger="auto"` / `resumed_from_iteration` / 一条 WARNING）+ 失败回落 `auto-resume attempted:` 前缀 | `test_auto_resume_visibility.py`（本轮收口时 15 例） |
| 80.5 | 契约零破坏 13 例（事件 7 档 / `KNOWN_KINDS` / 状态三档 / `SCHEMA_VERSION` / 快照必填集 / 旧快照夹具走通续跑） | 55 passed + `contract_snapshot --check` 五份 `[OK]` |
| 80.6 | `docs/frame/{agent,engine,config}.md` 同步 + 三条 gap（A79–A81）进台账并四处计数 | 台账/文档守卫 24 passed + `mkdocs --strict` 0 warning |
| 80.7 | 真机 `report` 档承兑（真机 daemon 起 report 档 → 收尾播种快照 → 出一条清单 WARNING）+ `.env` 复原默认关 | 精确 grep 恰 1 行 + 快照 `status=failed` + `effective=off` |
| 80.8 | `framework.md` frame 索引补「自动续跑」；夹具数据域白名单三域 → 五域 + **双向**判据 | `test_fixtures_contract.py` 4 passed（含注入反证） |
| 80.9 | ADR-002 判据口径改「不写死条数」+ 文末 Amendment（四条判据 / 五域） | 两条 grep 判据 0/1 + 文档守卫 12 passed |
| 80.10 | `scan_once` 收尾一条清单 WARNING（`report` 档唯一取证出口；空清单零日志、`off` 档零构造） | 48 passed + 真机那 1 行 + 注入反证 `warning → debug` 转红 |

收口轮另落改 13 处（两条 High + 权威面加固），全部带判据或有台账去向，清单见
`epic-80-crash-auto-resume-review.md` 的「落改清单」。

## 二、代价与偏差（显式）

- **`report` 档一开始根本没有可见性出口**：80.7 开工前的核实现发现 `scan_once()` 只把结果写进内存 `last_report`，
  全文件仅三处 `logger.*` ⇒ 真机承兑判据（grep 一行 `run_auto_resume`）在旧实现下**恒不可达**。这不是「票据写得不对」，
  而是「epic Done when 有一条没有任何实现承载」——靠开工前的取证才发现，靠 80.10 补上。**教训**：写 Done when 的
  「可观察证据」时，要同时指出「该证据由哪段代码产生」，否则它可能压根不存在。
- **判据自污染**：80.7 原 verify 用的是字面 `grep -h run_auto_resume logs/*.log`，而 `logs/` 里 `tool_call_started|completed`
  会把 shell 命令原文写进 `target=` ⇒ 命中数随每次 grep 自增（实测 55 → 59），恒不可能归零。冻结 verify 改成带反斜杠转义的
  精确模式（实测两轮均 1 行、不自增）。**教训**：凡是「日志里 grep 某关键词」的判据，都要问一句「这条 grep 自己会不会进日志」。
- **`hitl` 那条真机承兑跨了 4 轮才收到证据**：根因不是「agent 不会做」，而是「容器内没有 daemon、也没有第二条 run 入口」——
  宿主 14:52 重启 daemon 后，本轮新 run 的 `init_new_run` 就把播种快照收尾并打出了那条 WARNING。**教训**：`hitl` 票的交接块
  要写「人工动作 = 做什么 + 做完之后哪条日志会出现」，这样下一轮一开工就能自证是否已完成（本轮就是这么发现的）。
- **两条 High 都在「并发」这条新面上，且测试视野之外**：E80 第一次让「第二条 run」与前台 run 同进程并发，于是
  ① 克隆共享 `engine` ⇒ 后台续跑继承 CLI 的 `ConsoleApprovalHandler`，会在用户正交互的终端上抢 stdin，且提示里没有 run 标识；
  ② 克隆共享 `session` ⇒ `save(base=None)` 整份覆写，直接写掉前台**正在进行**的会话历史（A80 的既有缺陷因此从「事后回看才发现」
  升级为「当场丢」）。两条的修法都只有一行级（engine 浅投影 / `session=None`），但**先得有人想到「共享对象在新并发形态下意味着什么」**。
- **守卫自己的有牙程度也要审**：E80 自带的 AST 导入守卫对 `from heagent import agent` 这种写法实测恒真（`ImportFrom.module`
  只给出 `heagent`），靠仓库既有 `test_architecture_contracts.py` 兜住。**教训**：自写 AST 守卫必须对「同一语义的不同写法」
  各来一条注入反证（本轮补了 `test_import_guard_sees_the_from_package_form`）。
- **一处环境限制被如实记成台账而非假装验过**：`resume` 档的真机承兑（`trigger="auto"` 在真机跑一次）没有做——容器内无 daemon、
  宿主也未开 `resume` 档；该档证据只有单测（`StubProvider`），已在本报告与 review 的「证据等级」条写明。这是一次**有意识的取舍**：
  首期形态是 `report` 档，`resume` 档在并发面收敛（A79/A82）之前不建议在交互进程里开。

## 三、留给下一轮的东西

- **四条台账承接**：A79（跨进程 claim + 同进程 workspace 互斥）、A80（会话整份覆写，自动续跑侧已隔离）、
  A81（两个旁路标记的写侧，`frozen`）、A82（取消/退出面的标记残留与 shutdown 取消）、A83（`resume` 档被拒候选可见性 +
  `report` 档清单重算入口）、A84（`sweep` 与 `prune_runs` 顺序）。
- **`resume` 档上线前的门槛**（建议写进下一次立项）：并发面四件套（workspace 互斥、取消清理、shutdown 取消、审批隔离的真机验证）
  必须先做完，再考虑把 `RUN_AUTO_RESUME_MODE=resume` 写进任何部署配置。
- **可复用判据形态**：`test_documented_reject_reasons_match_the_code`（文档枚举 ↔ 代码常量）、
  `test_auto_resume_modes_match_the_settings_literal`（两份真源双向）、`_imported_modules_of_source`（源码文本版 AST 守卫，
  便于做不落盘的注入反证）—— 这三种写法值得在下个 epic 直接复用到别的「文档抄本 / 双真源 / AST 守卫」面。

## 三审记录

| 镜头 | 结论 | 计数 | 落改去向 |
|---|---|---|---|
| 一 · 规格对账 | 有条件的通过 | C0 / H0 / M3 / L5 | M1（R6 前缀进 `run()` 前不可达）当轮落改 + 判据；M2（`metadata` 残留面比文档宽）随 H2 落改；M3（两份 plan 数字陈旧）加「三审复核」行；L4/L5（票面写集、Done when「两条 gap」）记录不改（票面与 Done when 是冻结段） |
| 二 · 不变量与守卫反脆弱 | 有条件的通过 | C0 / H0 / M3 / L5 | M1（档位双真源）落改 + 判据 ③；M2（异常原文）落改 + 判据 ⑦；M3（取消路径残留无判据）落 A82 + docs 指向；L1–L5 当轮落改（conftest 清 tasks / 跨域判据 / 拒绝面跨产物判据 / docstring / `load` 挪进 try），6 条注入反证全「红→复原→绿」 |
| 三 · 三镜头对抗（契约 / 并发 / 文档） | 有条件的通过 | H2 / M10 / L15 | H1（审批串台）、H2（会话并发覆写）当轮落改 + 判据 ①②；M1/M2/M3（档位、异常原文、R6 前缀）落改；M4–M8 落 A82/A83/A84/A79/A81；M9（AST 守卫假绿）落改 + 判据 ⑥；M10 部分落改（克隆面判据），真并发场景随 A82；L 级 4 条落改、11 条记录不改 |
| **合计** | **未闭合 0** | Critical 0 / High 2（均落改）/ Medium 16 / Low 25 | 全部带去向，详见 `epic-80-crash-auto-resume-review.md` 的「落改清单」 |
