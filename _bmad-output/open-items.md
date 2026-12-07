# Open Items — 活动台账（未闭合问题清单）

> 活动项正文真源（2026-11-15 由 `implementation-artifacts/open-items.md` 上移根目录；同一 ID 的正文只在此一处，不得两处并存）。
> 状态语义：`active`（有触发条件、未排期）／`scheduled`（已挂到 story 或 sprint）／`frozen`（挂起待裁定，**必须带裁定指针**——没有指针的「挂起」不是状态，是遗忘）。
> `retired`（显式退役，5 字段齐备）的规范与历史记录在 [`retrospective-all-cycles.md`](retrospective-all-cycles.md) §三。
> 当前状态总览与 epic 总目录见 [`epic-overview.md`](epic-overview.md)。

## 活动（未闭合）条目

当前活动项：**7 条**（`frozen` 3：A65 / A81 / A85；`active` 4：A55 / A67 / A87 / A88）。

| ID | 主题 | 状态 | 说明 |
| --- | --- | --- | --- |
| A55 | Epic 61 web_search 真实 Tavily 冒烟（61.3 验收残差） | `active` | **origin=新增（2026-11-16 Epic 61 收口，用户裁定跳过冒烟先闭合）**：61.1 引擎层（`66a5b9f`）/61.2 工具面（`1877250`）/61.3 文档收口已交付，三票 mark done；web_search 全链（config 解析→引擎调用→截断→围栏）未经真实密钥验证。闭合动作 = 用户提供 WEB_SEARCH_API_KEY 入 `.env` 后跑一次全链冒烟（参照 57-4 先例：临时 workspace，不触碰仓库记忆；key 不入 transcript/不入库/不入日志），通过后闭合 A55 并四处计数 7→6。**操作卡（2026-11-24 E78-S02）**：① 把 key 写进仓库根 `.env`（`WEB_SEARCH_API_KEY=…`，**不入库、不进 transcript、不进日志**）；② `python scripts/web_search_smoke.py --query "…"`（四段阈值可调 `--max-results`）；③ 通过判据 = 四段全 `[OK]` 且 exit 0（config 解析 / 引擎真调用 / 工具面截断 / 注入围栏）；④ 没 key 时先 `python scripts/web_search_smoke.py --self-check` 自检脚本本身（exit 0 即工具可用） |
| A65 | Pages 部署前置设置未验证（**用户裁定暂停**） | `frozen` | **origin=新增（2026-11-18 Epic 68 评审）**。`.github/workflows/docs.yml` 已就绪（触发分支含 `master` / `main` / `feat/module-integration`，`mkdocs.yml` 已配 `site_url`），但仓库 Settings → Pages 的 Source 必须选 “GitHub Actions” 才能部署，且从未跑过一次真实 `workflow_dispatch`。**裁定指针：2026-11-18 用户裁定「暂停」**（不推进 Pages 发布，站点构建门仍在 CI docs step 里照跑）。恢复条件 = 用户决定启用 Pages 时：改仓库设置 → 手动触发一次 → 确认 `page_url` 可访问（判据 = run 绿 + 200） |
| A67 | devcontainer 启动耗时为估算值 | `active` | **origin=新增（2026-11-19 Epic 65 retro #2 升台账）**。`README.md` / `.devcontainer/` 标「约 2–3 分钟」，但立项时所在开发容器无 docker daemon（`docker info` 不可用）⇒ 从未实测。触发条件 = 首次在有 daemon 的机器上 `devcontainer up`；闭合动作 = 回填实测值，偏差超 2 倍则改文案（判据 = 实测秒数写进 README 该行）。**2026-11-21 复测阻塞**：本开发容器 `docker info` = UNAVAILABLE 且无 `devcontainer` CLI ⇒ 仍无法实测；需在有 daemon 的宿主执行一次 `devcontainer up` 并回填。**操作卡（2026-11-24 E78-S03）**：① 在有 daemon 的机器上 `cd <repo> && time devcontainer up --workspace-folder .`；② 记 `real` 秒数并注明冷/热启动（首次含镜像构建）；③ 回填 `README.md`「约 2–3 分钟」那一行；④ 偏差 > 2 倍即改文案，判据 = 实测秒数写进该行 |
| A81 | 两个旁路标记 `superseded_by` / `cancelled` 都只有读侧、没有写侧（R6 两半边未覆盖） | `frozen` | **origin=新增（2026-11-29 E80 收口，2026-11-29 三审扩写）**。`judge_auto_resume` 读 `metadata["superseded_by"]` 与 `metadata["cancelled"]` 决定「已被新 run 取代 / 用户已取消就不续跑」，但仓内**两者都没有写入侧**（`cancelled` 连读侧口径的落盘形态都无处产生）⇒ 这两条否决在生产里恒不可达，只有测试手工塞 metadata 能造出来；改按时间推断（收尾时刻已有更新的 run 在跑）则该条件在触发时刻恒真 ⇒ 必误杀全部候选。**裁定指针：2026-11-29 E80-S04 收口裁定「写入侧不做」，Decision 记于 `docs/Goal-5/tickets/epic-80-crash-auto-resume/epic-80-crash-auto-resume.md` Notes 的 80.4 收口条**。恢复条件 = 出现真实的「run 被新 run 取代」语义（显式 supersede API 或调度器接管）时再补写入侧，判据 = 写入即拒、缺失/假值即放行 |
| A85 | **已知缺口**：GUI 的前台 run 与手动续跑不进退出 drain（设计如此） | `frozen` | **origin=新增（2026-11-29 E81-S11 收口审查，用户裁决「其他按你」）**。`heagent gui` 的退出 drain（E81-S11）只覆盖后台续跑任务（`run_lifecycle._AUTO_RESUME_TASKS`）；GUI 的**前台 run**（`gui/screens/chat.py:188` / `:244` 的 `_pending_submit`）与**手动续跑**（`gui/screens/runs.py:140` 的 `_pending_resume`）都不进该集合 ⇒ 退出时不被 drain，`bridge.cancel()` 只取消任务、不 `await` ⇒ 后果与「进程崩溃」同形（快照停在 `RUNNING`），由下一进程的 sweep + 跨进程 claim（E81-S06）兜底 —— 不重复执行，也不会残留 `auto_resume` 标记（该标记只由自动续跑写）。**为什么不修**：把前台 run 纳入退出等待会让 `ctrl+q` 最长等一个 run 的时长（用户正等着退出的那一刻），收益（省一次「下次启动才收尾」）与代价不匹配。**裁定指针：2026-11-29 用户裁决原话「其他按你」+ epic Notes 的 S11 收口 Decision**（`docs/Goal-5/tickets/epic-81-auto-resume-hardening/epic-81-auto-resume-hardening.md`）；恢复条件 = 用户明确要求「GUI 退出必须等前台 run 收尾」（那时须给 `ctrl+q` 加有界预算并接受最长等一个 run） |
| A87 | `doctor.slug_collision` 只看得见**当前 cwd** 那份项目注册表，跨项目撞名会漏报 | `active` | **origin=新增（2026-12-07 代码审查）**。`cli/doctor.py::_check_slug_collision` 用 `default_project_registry(paths.root)`，而注册表落点 = 当前项目自己的 `<data_root>/console/projects.json`（`docs/frame/network.md` 4.16）⇒ 若用户一直从项目 B 的控制台登记各项目，登记表躺在 B 的数据根里，从项目 A 目录跑 `heagent doctor` 看不到 ⇒ 折名撞名漏报（slug 无摘要后缀后折名非单射，这条检查是唯一确定性兜底）。docstring 只写了「注册表读不出来时跳过」，没写这个可见范围前提。触发条件 = 出现第二个登记项目且用户从非登记项目目录跑 doctor；闭合动作 = 要么让检查支持 `--registry` / `--project-root` 显式指定注册表，要么在 docstring + doctor 输出里点明「须从持有注册表的项目目录运行」，判据 = 从两个不同 cwd 各跑一次、撞名都能被点名 |
| A88 | `RunStore.delete()` 无生产调用方且不做 `run_id` 校验 | `active` | **origin=新增（2026-12-07 代码审查）**。`engine/store.py::delete` / `_retire_run` 的 `_path(run_id)` 直接 `self._base / f"{run_id}.json"`，不校验 `RUN_ID_PATTERN`；`grep 'run_store\\.delete' src` 零命中 ⇒ 目前未暴露（只有测试调用），但属「dead API + 无输入校验」：一旦有人把它接到 HTTP/WS 删除面，含分隔符的 run_id 会越界 unlink 数据根外的文件。`resume` 路径已由 `agent/resume_runtime.py::locked_resume_state` 的 `re.fullmatch(RUN_ID_PATTERN, run_id)` 前置挡住，`delete` 没有。触发条件 = 任何新调用方接入；闭合动作 = 二选一（删掉该方法 / 在 `_retire_run` 入口补同一 pattern 校验并加一条拒绝用例），判据 = 传入 `../x` 类 run_id 必须抛错且盘面无变化 |

### 速读（按行动姿态分组）

> 本节只列**活动**项，ID 集合须与上表逐字相等（已闭合 ID 一律迁 [`retrospective-all-cycles.md`](retrospective-all-cycles.md) §三，
> 不得留在本节——`tests/test_deferred_id_registry.py` 有可执行断言）。

- **等外部触发**：
  - A55 —— 用户提供 `WEB_SEARCH_API_KEY` 后跑一次真实全链冒烟
  - A67 —— 需在有 docker daemon 的宿主跑一次 `devcontainer up`，回填实测秒数
- **可自行推进（active，无外部前置）**：
  - A87 —— 把 `doctor.slug_collision` 的注册表可见范围写进 docstring / 加 `--project-root`，判据 = 两个 cwd 都点名撞名
  - A88 —— `RunStore.delete` 补 `RUN_ID_PATTERN` 校验或直接删除该 dead API，判据 = `../x` 被判拒
- **等用户裁定 / 恢复**：
  - A65 —— 用户裁定暂停 Pages 发布，恢复条件已写明
  - A81 —— 裁定「superseded_by 写入侧不做」，恢复条件 = 出现真实的 run 取代语义
  - A85 —— **已知缺口**（设计如此）：GUI 前台 run / 手动续跑不进退出 drain，恢复条件 = 用户要求「退出等前台 run 收尾」

### 维护规则（活动项）

- 新增未闭合项**只写本节**：先登记 ID、状态（active / scheduled / frozen）、触发条件、裁定与验收证据，再开始实施；不要另建活动清单或复活历史档案活动区。
- `frozen` 必须带裁定指针（哪个 OQ / 哪份记录）。
- 闭合时把正文迁入 [`retrospective-all-cycles.md`](retrospective-all-cycles.md) §三（台账），或按归属 Epic 进 `epics/<周期>/deferred-work.md`，并从本表移除；**同一 ID 不得两处并存**。显式退役（裁定永不修）走 §三 的 `retired` 5 字段规范。
- `blocked` 需要产品或架构裁定，不能由实现者静默关闭。
