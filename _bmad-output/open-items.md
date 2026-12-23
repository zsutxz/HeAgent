# Open Items — 活动台账（未闭合问题清单）

> 活动项正文真源（2026-11-15 由 `implementation-artifacts/open-items.md` 上移根目录；同一 ID 的正文只在此一处，不得两处并存）。
> 状态语义：`active`（有触发条件、未排期）／`scheduled`（已挂到 story 或 sprint）／`frozen`（挂起待裁定，**必须带裁定指针**——没有指针的「挂起」不是状态，是遗忘）。
> `retired`（显式退役，5 字段齐备）的规范与历史记录在 [`retrospective-all-cycles.md`](retrospective-all-cycles.md) §三。
> 当前状态总览与 epic 总目录见 [`epic-overview.md`](epic-overview.md)。

## 活动（未闭合）条目

当前活动项：**9 条**（`frozen` 4：A65 / A81 / A85 / A89；`active` 5：A55 / A67 / A90 / A92 / A93）。

| ID | 主题 | 状态 | 说明 |
| --- | --- | --- | --- |
| A55 | Epic 61 web_search 真实 Tavily 冒烟（61.3 验收残差） | `active` | **origin=新增（2026-11-16 Epic 61 收口，用户裁定跳过冒烟先闭合）**：61.1 引擎层（`66a5b9f`）/61.2 工具面（`1877250`）/61.3 文档收口已交付，三票 mark done；web_search 全链（config 解析→引擎调用→截断→围栏）未经真实密钥验证。闭合动作 = 用户提供 WEB_SEARCH_API_KEY 入 `.env` 后跑一次全链冒烟（参照 57-4 先例：临时 workspace，不触碰仓库记忆；key 不入 transcript/不入库/不入日志），通过后闭合 A55 并四处计数 7→6。**操作卡（2026-11-24 E78-S02）**：① 把 key 写进仓库根 `.env`（`WEB_SEARCH_API_KEY=…`，**不入库、不进 transcript、不进日志**）；② `python scripts/web_search_smoke.py --query "…"`（四段阈值可调 `--max-results`）；③ 通过判据 = 四段全 `[OK]` 且 exit 0（config 解析 / 引擎真调用 / 工具面截断 / 注入围栏）；④ 没 key 时先 `python scripts/web_search_smoke.py --self-check` 自检脚本本身（exit 0 即工具可用） |
| A65 | Pages 部署前置设置未验证（**用户裁定暂停**） | `frozen` | **origin=新增（2026-11-18 Epic 68 评审）**。`.github/workflows/docs.yml` 已就绪（触发分支含 `master` / `main` / `feat/module-integration`，`mkdocs.yml` 已配 `site_url`），但仓库 Settings → Pages 的 Source 必须选 “GitHub Actions” 才能部署，且从未跑过一次真实 `workflow_dispatch`。**裁定指针：2026-11-18 用户裁定「暂停」**（不推进 Pages 发布，站点构建门仍在 CI docs step 里照跑）。恢复条件 = 用户决定启用 Pages 时：改仓库设置 → 手动触发一次 → 确认 `page_url` 可访问（判据 = run 绿 + 200） |
| A67 | devcontainer 启动耗时为估算值 | `active` | **origin=新增（2026-11-19 Epic 65 retro #2 升台账）**。`README.md` / `.devcontainer/` 标「约 2–3 分钟」，但立项时所在开发容器无 docker daemon（`docker info` 不可用）⇒ 从未实测。触发条件 = 首次在有 daemon 的机器上 `devcontainer up`；闭合动作 = 回填实测值，偏差超 2 倍则改文案（判据 = 实测秒数写进 README 该行）。**2026-11-21 复测阻塞**：本开发容器 `docker info` = UNAVAILABLE 且无 `devcontainer` CLI ⇒ 仍无法实测；需在有 daemon 的宿主执行一次 `devcontainer up` 并回填。**操作卡（2026-11-24 E78-S03）**：① 在有 daemon 的机器上 `cd <repo> && time devcontainer up --workspace-folder .`；② 记 `real` 秒数并注明冷/热启动（首次含镜像构建）；③ 回填 `README.md`「约 2–3 分钟」那一行；④ 偏差 > 2 倍即改文案，判据 = 实测秒数写进该行 |
| A81 | `superseded_by` 旁路标记仍只有读侧、没有写侧（**`cancelled` 半边已于 2026-12-08 闭合**） | `frozen` | **origin=新增（2026-11-29 E80 收口，2026-11-29 三审扩写；2026-12-08 部分闭合）**。原条目是「两个旁路标记都只有读侧」，现况一闭一挂。① **`cancelled`：已闭合（2026-12-08 用户裁定「做写入侧、默认形态」）** —— 危害实证：取消路径**不进** `on_run_failed`（`CancelledError` 是 `BaseException`），`finally` 的 `persist_and_cache` 只存会话、不存 run 快照 ⇒ 用户取消后快照停在 `RUNNING` 且零痕迹；`close_stale_running` 6h 后把它收尾成 `FAILED`，自动续跑据此判它可续 ⇒ **用户明确取消过的 run 会被续起来**。实现 = `agent/cancel_runtime.py::record_user_cancel`（两条运行时的 `except asyncio.CancelledError` / `except KeyboardInterrupt` 分支先写 `metadata["cancelled"]=True` 再 `raise`；写盘用本 run 已持有的执行权锁下的 `RunStore.checkpoint`，best-effort）与 `record_init_cancel`（初始化段 `init_or_resume` / `init_new_run` 在快照已写出后被打断时关锁前补写，未写出不建档）；意图由 `AgentLoop.mark_user_cancelled()` 在 `task.cancel()` **之前**置位，四处取消源 = HTTP/WS `DELETE`/`cancel_run`（`HttpRunService.cancel_run` 先调 `record.on_user_cancel()`，由 `HttpAgentHandler` 经 `RunEventPublisher.set_user_cancel_hook` 注入）、GUI `AgentBridge.cancel()`、CLI 交互双 Esc / Ctrl+C 补取消（非 tty 路径经 `asyncio.shield(run_task)` 避免连带取消跳过置意图）、单次入口 `heagent run`（`_run_single` 经 `cancel_runtime.await_in_foreground` 接住 `asyncio.Runner` 首次 Ctrl+C 对主任务的取消并先置意图再转交取消）；同步直冒的 `KeyboardInterrupt` 仍由 `except KeyboardInterrupt` 分支补置意图后落标记；**服务关停 / drain / 看门狗超时一律不写**（用户裁定：那两类 run 保持可续，由 sweep + `already_resumed` 兜底）。判据 `tests/test_user_cancel_marker.py`（流式/非流式 × 有意图/无意图对照 + `record_user_cancel` 未置位零写盘 + GUI/CLI/`await_in_foreground`/`_run_single` 接线 AST 判据 + 两运行时两取消形态 + 初始化段取消/KI/续跑/无快照边界 + 单次入口外层取消与内层自取消对照）+ `tests/test_cli_run_prompt.py`（tty 与非 tty 两条路径「那一刻」意图断言）+ `tests/network/test_http_run_service.py::TestCancellationHonesty::test_cancel_run_notifies_the_runtime_before_cancelling`（钩子在 `cancel()` 之前被调）；机制成文见 `docs/frame/agent.md` 4.2 的「取消面」段与 `docs/frame/network.md` 4.16 的取消段。② **`superseded_by`：仍挂（frozen）** —— 仓内依旧没有写入侧 ⇒ 该否决在生产里恒不可达。**裁定指针**：2026-11-29 E80-S04「写入侧不做」（epic-80 Notes 的 80.4 收口条）；**2026-12-08 复核维持**：按时间推断（收尾时已有更新 run）在触发时刻恒真、必误杀全部候选，候选语义（显式 supersede API 无人调用 / 同 session 新 run 会误杀「用户只是想接着聊」）也都不成立。恢复条件 = 出现真实的「run 被新 run 取代」语义（显式 supersede API 或调度器接管），判据 = 写入即拒、缺失/假值即放行 |
| A85 | **已知缺口**：GUI 的前台 run 与手动续跑不进退出 drain（设计如此） | `frozen` | **origin=新增（2026-11-29 E81-S11 收口审查，用户裁决「其他按你」）**。`heagent gui` 的退出 drain（E81-S11）只覆盖后台续跑任务（`run_lifecycle._AUTO_RESUME_TASKS`）；GUI 的**前台 run**（`gui/screens/chat.py:188` / `:244` 的 `_pending_submit`）与**手动续跑**（`gui/screens/runs.py:140` 的 `_pending_resume`）都不进该集合 ⇒ 退出时不被 drain，`bridge.cancel()` 只取消任务、不 `await` ⇒ 后果与「进程崩溃」同形（快照停在 `RUNNING`），由下一进程的 sweep + 跨进程 claim（E81-S06）兜底 —— 不重复执行，也不会残留 `auto_resume` 标记（该标记只由自动续跑写）。**为什么不修**：把前台 run 纳入退出等待会让 `ctrl+q` 最长等一个 run 的时长（用户正等着退出的那一刻），收益（省一次「下次启动才收尾」）与代价不匹配。**裁定指针：2026-11-29 用户裁决原话「其他按你」+ epic Notes 的 S11 收口 Decision**（`docs/Goal-5/tickets/epic-81-auto-resume-hardening/epic-81-auto-resume-hardening.md`）；恢复条件 = 用户明确要求「GUI 退出必须等前台 run 收尾」（那时须给 `ctrl+q` 加有界预算并接受最长等一个 run） |
| A89 | 容器 git 元数据只读面只锁「就地写」，不锁 `.git` 目录本身（替换 / 改名即可绕过） | `frozen` | **origin=新增（2026-12-10 E84 epic 收口三审，三镜头共同命中；`auto` 模式自动放行）**。AD-84-2 的 8 项 `:ro` 覆盖挂载只对「已存在的那些路径」生效：`.git` 目录本身在 rw 的 workspace 挂载面内且不是 mountpoint ⇒ 容器可 `mv .git .git-old && cp -r .git-old .git && printf … > .git/hooks/pre-commit`，宿主下一次 `git commit` 仍执行容器写的 hook（内核 `rename(2)` 只对 old/new **本身**是 mountpoint 才返 `EBUSY`，父目录含挂载点不拦）。同一机制另有三处不覆盖：`.git` 是**文件**（linked worktree / submodule 工作树）时零保护（每次启动一条 INFO）、宿主 `core.hooksPath` 指向 workspace 内目录、submodule 的 `.git/modules/*` 不在白名单。**已落改部分**（E84 本轮）：`docs/sandbox.md` §3 与 `docs/frame/tools.md` 的声明收窄为「锁就地写入」并把五条覆盖面边界成文（不再写「这条路被堵住」）。**裁定指针（2026-12-10）**：原计划的 `E84-S06`（整目录只读 + 写路径 rw 放行）与 `E84-S07`（rename 探针）在实现期被证**不可达**——git 在 `.git/` 根创建 `index.lock` / `config.lock` / `HEAD.lock` 再 rename，整目录 ro 会让容器内 `git add` / `git commit` 必失败；bind mount 没有 overlay 语义，rename 免疫需 overlayfs / FUSE（新机制 = 新依赖 + 另行立项）。S06 缩到可达面（缺失**目录型**受保护项 tmpfs 占位）并已交付，S07 `dropped`（理由见 `tickets/E84-S07-rename-immunity-plan.md`）。**同一机制上限的另两坑**（未修，随本条的裁定一并处置）：① `-v <host>:<容器>:ro` 的宿主段若含 `:`（POSIX 合法路径），docker 按段切分 ⇒ 挂错或整条 run 失败；② 扫描与 `docker run` 之间源路径消失时，旧式 `-v` 会在宿主**建目录**（`--mount type=bind` 会 fail-loud，但迁移会改 argv 形态与全部判据，未在 E84 内做）。**恢复条件** = 用户裁定引入可写上层机制后重切「`mv .git .git.bak` 期望 `EBUSY`」+「干净仓库上 `git add` 仍成功」双判据。 |
| A90 | 白名单项在宿主**不存在**时容器可自建（目录型已封，文件型待 A89 裁定） | `active` | **origin=新增（2026-12-10 E84 epic 收口三审；承接 84.5 entry 审查遗留 F1 的裁定，`auto` 模式自动放行）**。`.git/hooks` 在宿主被删（`git init --template=` 空模板、`copytree` 排除空目录、人工 `rm -rf`）时该条不挂 ⇒ 容器 `mkdir .git/hooks && printf … > .git/hooks/pre-commit` 直接落到宿主，宿主下次 `git commit` 执行它；`config.worktree` 同理（宿主已开 `extensions.worktreeConfig` 但文件缺失时可被写 `core.hooksPath`）。代码侧「不存在则跳过、不凭空造文件」是 R1 的**有意**语义（造文件会破坏仓库），故修法不是 mkdir 而是在该位置挂**可写 tmpfs**（`--mount type=tmpfs,…`）：写入落 tmpfs 并随容器销毁、宿主零改动。**已落改部分**：该边界成文于 `docs/sandbox.md` §3 覆盖面边界第 ⑤ 条。**2026-12-10 部分闭合（E84-S06）**：目录型受保护项（`hooks` / `info`）在宿主缺失时挂**可写** `tmpfs` 占位——容器写入落 tmpfs、不落宿主，判据 `tests/test_sandbox_docker.py` 26j 两例（含「占位不产生宿主文件」与 INFO 计数日志）。**仍开放**：文件型缺失项（`config` / `config.worktree` / `commondir` / `worktrees/*/{config.worktree,gitdir,commondir}`）无等价占位手段（tmpfs 只能挂目录），与 A89 的机制上限同源，随 A89 的裁定一并处置。**闭合判据** = A89 裁定落地后，文件型缺失项的容器自建通道亦被封（真容器判据覆盖） |
| A92 | E88 容器与 Actions 实机验证 | `active` | **origin=新增（2026-12-16 E88 三审）**。当前环境缺 Docker 与 Actions。按 `docs/Goal-6/brief.md` A92 取得启动、双卷持久化、OCI 标签和跨运行基线四项证据后关闭。 |
| A93 | G6 E88-S13 多项目实机验收 | `active` | **origin=新增（2026-12-23 E88-S13）**。按用户决定延期。环境就绪后按 [G6 延期项](../docs/Goal-6/brief.md#延期项出-goal-三类例外) 核对 Windows、原生沙箱、真实子代理和 Android 的项目归属，证据齐备后关闭。 |

### 速读（按行动姿态分组）

> 本节只列**活动**项，ID 集合须与上表逐字相等（已闭合 ID 一律迁 [`retrospective-all-cycles.md`](retrospective-all-cycles.md) §三，
> 不得留在本节——`tests/test_deferred_id_registry.py` 有可执行断言）。

- **等外部触发**：
  - A55 —— 用户提供 `WEB_SEARCH_API_KEY` 后跑一次真实全链冒烟
  - A67 —— 需在有 docker daemon 的宿主跑一次 `devcontainer up`，回填实测秒数
  - A92 —— 在 Docker 和 Actions 环境核实 E88 四项联调结果
  - A93 —— 环境就绪后补 G6 多项目实机验收证据
- **等用户裁定 / 恢复**：
  - A65 —— 用户裁定暂停 Pages 发布，恢复条件已写明
  - A81 —— `cancelled` 半边已闭合（2026-12-08）；`superseded_by` 仍 frozen：写入侧不做，恢复条件 = 出现真实的 run 取代语义
  - A85 —— **已知缺口**（设计如此）：GUI 前台 run / 手动续跑不进退出 drain，恢复条件 = 用户要求「退出等前台 run 收尾」
  - A89 —— 是否引入 overlayfs / FUSE 等可写上层机制换取 rename 免疫；已证「整目录 ro」与容器内 git 可用性互斥
  - A90 —— 目录型缺失项已封（E84-S06 tmpfs 占位）；文件型随 A89 的裁定

### 维护规则（活动项）

- 新增未闭合项**只写本节**：先登记 ID、状态（active / scheduled / frozen）、触发条件、裁定与验收证据，再开始实施；不要另建活动清单或复活历史档案活动区。
- `frozen` 必须带裁定指针（哪个 OQ / 哪份记录）。
- 闭合时把正文迁入 [`retrospective-all-cycles.md`](retrospective-all-cycles.md) §三（台账），或按归属 Epic 进 `epics/<周期>/deferred-work.md`，并从本表移除；**同一 ID 不得两处并存**。显式退役（裁定永不修）走 §三 的 `retired` 5 字段规范。
- `blocked` 需要产品或架构裁定，不能由实现者静默关闭。
