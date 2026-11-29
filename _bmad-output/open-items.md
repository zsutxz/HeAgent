# Open Items — 活动台账（未闭合问题清单）

> 活动项正文真源（2026-11-15 由 `implementation-artifacts/open-items.md` 上移根目录；同一 ID 的正文只在此一处，不得两处并存）。
> 状态语义：`active`（有触发条件、未排期）／`scheduled`（已挂到 story 或 sprint）／`frozen`（挂起待裁定，**必须带裁定指针**——没有指针的「挂起」不是状态，是遗忘）。
> `retired`（显式退役，5 字段齐备）的规范与历史记录在 [`retrospective-all-cycles.md`](retrospective-all-cycles.md) §三。
> 当前状态总览与 epic 总目录见 [`epic-overview.md`](epic-overview.md)。

## 活动（未闭合）条目

当前活动项：**9 条**（`frozen` 2：A65 / A81；`active` 7：A55 / A67 / A79 / A80 / A82 / A83 / A84）。

| ID | 主题 | 状态 | 说明 |
| --- | --- | --- | --- |
| A55 | Epic 61 web_search 真实 Tavily 冒烟（61.3 验收残差） | `active` | **origin=新增（2026-11-16 Epic 61 收口，用户裁定跳过冒烟先闭合）**：61.1 引擎层（`66a5b9f`）/61.2 工具面（`1877250`）/61.3 文档收口已交付，三票 mark done；web_search 全链（config 解析→引擎调用→截断→围栏）未经真实密钥验证。闭合动作 = 用户提供 WEB_SEARCH_API_KEY 入 `.env` 后跑一次全链冒烟（参照 57-4 先例：临时 workspace，不触碰仓库记忆；key 不入 transcript/不入库/不入日志），通过后闭合 A55 并四处计数 7→6。**操作卡（2026-11-24 E78-S02）**：① 把 key 写进仓库根 `.env`（`WEB_SEARCH_API_KEY=…`，**不入库、不进 transcript、不进日志**）；② `python scripts/web_search_smoke.py --query "…"`（四段阈值可调 `--max-results`）；③ 通过判据 = 四段全 `[OK]` 且 exit 0（config 解析 / 引擎真调用 / 工具面截断 / 注入围栏）；④ 没 key 时先 `python scripts/web_search_smoke.py --self-check` 自检脚本本身（exit 0 即工具可用） |
| A65 | Pages 部署前置设置未验证（**用户裁定暂停**） | `frozen` | **origin=新增（2026-11-18 Epic 68 评审）**。`.github/workflows/docs.yml` 已就绪（触发分支含 `master` / `main` / `feat/module-integration`，`mkdocs.yml` 已配 `site_url`），但仓库 Settings → Pages 的 Source 必须选 “GitHub Actions” 才能部署，且从未跑过一次真实 `workflow_dispatch`。**裁定指针：2026-11-18 用户裁定「暂停」**（不推进 Pages 发布，站点构建门仍在 CI docs step 里照跑）。恢复条件 = 用户决定启用 Pages 时：改仓库设置 → 手动触发一次 → 确认 `page_url` 可访问（判据 = run 绿 + 200） |
| A67 | devcontainer 启动耗时为估算值 | `active` | **origin=新增（2026-11-19 Epic 65 retro #2 升台账）**。`README.md` / `.devcontainer/` 标「约 2–3 分钟」，但立项时所在开发容器无 docker daemon（`docker info` 不可用）⇒ 从未实测。触发条件 = 首次在有 daemon 的机器上 `devcontainer up`；闭合动作 = 回填实测值，偏差超 2 倍则改文案（判据 = 实测秒数写进 README 该行）。**2026-11-21 复测阻塞**：本开发容器 `docker info` = UNAVAILABLE 且无 `devcontainer` CLI ⇒ 仍无法实测；需在有 daemon 的宿主执行一次 `devcontainer up` 并回填。**操作卡（2026-11-24 E78-S03）**：① 在有 daemon 的机器上 `cd <repo> && time devcontainer up --workspace-folder .`；② 记 `real` 秒数并注明冷/热启动（首次含镜像构建）；③ 回填 `README.md`「约 2–3 分钟」那一行；④ 偏差 > 2 倍即改文案，判据 = 实测秒数写进该行 |
| A79 | 自动续跑无跨进程 claim，且同进程与前台 run 共用 workspace 无互斥 | `active` | **origin=新增（2026-11-29 E80 收口）**。`AUTO_RESUME_MAX_PER_PROCESS`（1）与「本进程已续集合」都只在本进程内生效；陈旧收尾 sweep 的 `_runs_stale_closed` 单闸同样只是进程内标志 ⇒ CLI + GUI/daemon 同时启动时各自扫到同一个可续 run，续跑被执行两次（工具调用可被 `ExecutionLedger` 的 `run_id:call.id` 幂等缓存兜住一部分，但模型轮次与会话写入会重复）。触发条件 = 多进程同时启动且存在可续 run；默认 `off` 档不构造扫描器 ⇒ 不阻塞 E80 默认关形态。闭合动作 = 引入 run 级租约/claim（`ExecutionLedger` 已有租约面可复用）或显式文件锁，判据 = 两进程并发启动只产生一次续跑（无 daemon 环境可用两进程集成测试）。**2026-11-29 E80 三审扩写**：同进程内的第二条面——后台续跑 run 与前台 run 共用同一 workspace 与执行面（`registry` / `guard` / `executor` 全共享），二者可同时对同一批文件做编辑或执行 shell，仓内无 workspace 级互斥；触发条件 = `mode=resume` 且有可续 run，闭合动作同上（租约按 workspace 粒度或按 run 串行）；`mode=report` 不触发（零执行） |
| A80 | `resume` 的 `session.save(base=None)` 整份覆盖会话 | `active` | **origin=新增（2026-11-29 E80 收口）**。续跑（含 E80 的自动续跑）沿用既有 `resume()` 路径：以快照重建窗口后 `session.save(base=None)` **整份覆写**会话文件 ⇒ 同一 session 里此前的其它轮次被覆盖。E80 Boundaries 明确不修、只登记。触发条件 = 对同一 session 续跑后再回看历史。闭合动作 = 改为按 run 段追加落盘或按 run_id 分段落盘，判据 = 续跑前后会话内既有轮次逐条不丢 |
| A82 | 自动续跑后台任务的取消/退出面（标记残留 + 无 shutdown 取消与超时） | `active` | **origin=新增（2026-11-29 E80 三审）**。§一.4 + §二.1 两条同族发现：① `AUTO_RESUME_METADATA_KEY` 在续跑**之前**落盘，而清理只有 `finish_run` / `on_run_failed` 两处 ⇒ `CancelledError`（用户取消、容器关闭、进程退出时任务被回收）直穿，盘上留着 `auto_resume=True`，事后人工 `resume()` 该 run 会被误标 `trigger="auto"` 并吃 `auto-resume attempted:` 前缀；② 后台任务无 shutdown 钩子、无 `wait_for` 超时，进程正常退出时被硬杀，下一次 sweep 会把它再收尾再续跑（额度按进程重置）。**修法约束**：取消中的任务再 `await` 会二次取消 ⇒ 清理需 `asyncio.shield`（或改同步落盘路径），不能直接照抄两处清理点。闭合动作 = 取消分支尽力摘标记 + 退出前显式 cancel/await，判据 = 取消后快照无该键、退出中途不留 RUNNING（`docs/frame/agent.md` 的「取消路径不摘」段同步改写） |
| A83 | `resume` 档跳过原因零日志 + `report` 档清单不可重算 | `active` | **origin=新增（2026-11-29 E80 三审）**。① `resume` 档只对「真续跑 / `judge_error` / `resume_failed`」出声，被 `in_flight_tool` / `cancelled` / `superseded_by` / `already_completed` / `max_per_process` / `already_attempted` 挡下的候选**一行日志都没有**（`report.skipped` 只活在内存 `last_report`）——80.10 给 `report` 档补汇总行的动因在 `resume` 档原样存在；② `report` 档清单只能从「本进程首个新 run 启动」那一刻取一次（被收尾的快照此后恒 FAILED、不再满足 sweep 判据），日志轮转或人当时没盯就永久拿不回，且无 CLI/HTTP 只读入口可重算。闭合动作 = ①`resume` 档收尾补一条同格式汇总行（需同批改「恰一条 WARNING」判据与 R4 措辞）；②加只读重算入口（如 `heagent runs auto-resume --report`）。判据 = 被拒候选在 `logs/` 可读、已 FAILED 快照可随时重出清单 |
| A84 | `sweep` 与 `prune_runs` 的顺序依赖（陈旧 running 可能先被保留期删掉） | `active` | **origin=新增（2026-11-29 E80 三审）**。`init_new_run` 的顺序是 `prune_ledger_once` → `prune_runs_once` → `close_stale_runs_once`：一条既陈旧又超过 `run_retention_days` 的 running 快照会被**先删掉**，既拿不到 FAILED 也进不了清单 ⇒ `resume` 档下「本该续跑的 run」被静默丢掉。顺序是 E80 之前的既有写法，但清单成为唯一续跑来源后从无害变有风险。闭合动作 = 把 `close_stale_runs_once` 提到 `prune_runs_once` 之前（或让 prune 跳过 RUNNING 快照），判据 = 同时满足「陈旧」与「超保留期」的 running 快照仍进清单并在收尾后按下次 prune 回收 |
| A81 | 两个旁路标记 `superseded_by` / `cancelled` 都只有读侧、没有写侧（R6 两半边未覆盖） | `frozen` | **origin=新增（2026-11-29 E80 收口，2026-11-29 三审扩写）**。`judge_auto_resume` 读 `metadata["superseded_by"]` 与 `metadata["cancelled"]` 决定「已被新 run 取代 / 用户已取消就不续跑」，但仓内**两者都没有写入侧**（`cancelled` 连读侧口径的落盘形态都无处产生）⇒ 这两条否决在生产里恒不可达，只有测试手工塞 metadata 能造出来；改按时间推断（收尾时刻已有更新的 run 在跑）则该条件在触发时刻恒真 ⇒ 必误杀全部候选。**裁定指针：2026-11-29 E80-S04 收口裁定「写入侧不做」，Decision 记于 `docs/Goal-5/tickets/epic-80-crash-auto-resume/epic-80-crash-auto-resume.md` Notes 的 80.4 收口条**。恢复条件 = 出现真实的「run 被新 run 取代」语义（显式 supersede API 或调度器接管）时再补写入侧，判据 = 写入即拒、缺失/假值即放行 |

### 速读（按行动姿态分组）

> 本节只列**活动**项，ID 集合须与上表逐字相等（已闭合 ID 一律迁 [`retrospective-all-cycles.md`](retrospective-all-cycles.md) §三，
> 不得留在本节——`tests/test_deferred_id_registry.py` 有可执行断言）。

- **等外部触发**：
  - A55 —— 用户提供 `WEB_SEARCH_API_KEY` 后跑一次真实全链冒烟
  - A67 —— 需在有 docker daemon 的宿主跑一次 `devcontainer up`，回填实测秒数
- **等用户裁定 / 恢复**：
  - A65 —— 用户裁定暂停 Pages 发布，恢复条件已写明
  - A81 —— 裁定「superseded_by 写入侧不做」，恢复条件 = 出现真实的 run 取代语义
- **等排期实施（本仓可动手，无外部前置）**：
  - A79 —— 自动续跑补跨进程 claim / 文件锁，判据 = 两进程并发只续一次
  - A80 —— `resume` 的会话整份覆盖改为按 run 段追加，判据 = 续跑前后既有轮次不丢
  - A82 —— 取消/退出路径尽力摘 `auto_resume` 标记 + 补 shutdown cancel，判据 = 取消后快照无该键
  - A83 —— `resume` 档被拒候选补汇总行 + `report` 档清单加只读重算入口
  - A84 —— `close_stale_runs_once` 提到 `prune_runs_once` 之前，判据 = 陈旧且超保留期的 running 仍进清单

### 维护规则（活动项）

- 新增未闭合项**只写本节**：先登记 ID、状态（active / scheduled / frozen）、触发条件、裁定与验收证据，再开始实施；不要另建活动清单或复活历史档案活动区。
- `frozen` 必须带裁定指针（哪个 OQ / 哪份记录）。
- 闭合时把正文迁入 [`retrospective-all-cycles.md`](retrospective-all-cycles.md) §三（台账），或按归属 Epic 进 `epics/<周期>/deferred-work.md`，并从本表移除；**同一 ID 不得两处并存**。显式退役（裁定永不修）走 §三 的 `retired` 5 字段规范。
- `blocked` 需要产品或架构裁定，不能由实现者静默关闭。
