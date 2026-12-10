# goal 进度：Goal-6

- 目标：外部参考借鉴：sandcastle 采纳项落地（P1–P7）
- Initiative：Goal-6（goal 目录本身即 initiative 根，Step 04 写定）
- 状态：in-progress（Step 01–06 完成 + Step 07 进行中，`/loop auto` 模式；E84 七条 entry：84.1–84.6 `built` / 84.7 `dropped`，epic 收口三审已完成且发现全部闭环；E85–E87 十一条 `planned`）
- 当前步骤：Step 07 —— E84 已收口（三审报告与回顾的未闭合计数回填为 0），**下一步取 85.1**（E85 的 epic 门在 E84 置 `done` 后打开）

## 步骤状态

| 步骤 | 名称 | 状态 | 产物 |
|---|---|---|---|
| 01 | market-research | completed（2026-12-10） | `step-01-market-research/report.md`（三种站位 / 体量成熟度 / P1–P7 驱动因素 / G-0–G-12 缺口 / R1–R9 需求总结 / Q1–Q7 开放问题）；`brief.md` 的「总结的需求」已写入 R1–R9 |
| 02 | brainstorm-options | completed（2026-12-10；轮 0 用户答 `a` = 选项 A，收敛轮用户答 `你来定` ⇒ 三项裁决委托宿主） | `step-02-brainstorm-options/report.md`（Pre-mortem 4 死因 / D1–D4 / 收敛排序 / 最小可行契约表 / 交付边界 / 风险登记） |
| 03 | analyze-requirements | completed（2026-12-10；首个子会话超迭代上限 ⇒ 宿主以事实给定重跑通过） | `step-03-analyze-requirements/report.md`（干系人 / AC1–AC16 / 19 条候选 entry / 4 个并行组 / 6 条开放问题默认处置） |
| 04 | define-product-scope | completed（2026-12-10；**审批门待放行**） | `prd-sandcastle-adoption/prd-sandcastle-adoption.md` + `brief.md`「目标与产出」（R1–R12 / C1–C5 / D-1–D-5 / B1–B5 / 6 条 Decision）+ `tickets/tickets.toml`（E84–E87 四个 epic 薄文件，`refined: false`） |
| 05 | design-architecture | completed（2026-12-10） | `architecture-sandcastle-adoption/architecture-sandcastle-adoption.md`（AD-84-1…9 / INV-1…6 / 接口形状 / 失败处理 / 5 条刻意留开）；四个 epic 已把 spine 记进 `sources:` |
| 06 | refine-stories | completed（2026-12-10） | `step-06-refine-stories/report.md` + 四个 epic `refined: true`（Requirements R1–R4 / R1–R4 / R1–R5 / R1–R3）+ 四份 entry `tickets.toml`（16 条） |
| 07 | implement-story | in-progress（E84 七条：84.1–84.6 `built`、84.7 `dropped`；E85–E87 待开工） | 见各 entry 的 plan（`tickets/epic-84-container-git-metadata/tickets/`）+ `epic-84-container-git-metadata-review.md` + `-retrospective.md` |
| 08 | system-integration-test | pending | |

## Epic 与 entry（Step 06 后维护，状态抄自 `tickets.py status`）

- 票树实测 2026-12-10（三审后重切）：`counts {total: 18, review: 5, planned: 13}`、四项检查全空、无 `problems`；E84 七条（84.1–84.7）

- E84 `epic-84-container-git-metadata`：P1 容器内 `.git` 危险元数据只读 + 源文档计数订正；`covers R2/R3/R4/R8/R10`；`refined: false`
- E85 `epic-85-run-facts-and-verify-world`：P6 快照 `commits`/`dirty_files` + P7 `verify_world.py` 四子命令与三档台账；`after E84`；`refined: false`
- E86 `epic-86-self-report-switches`：P2 输出契约 + P3 完成标记 + P4 无进展看门狗（三键同批）；`after E85`；`refined: false`
- E87 `epic-87-p5-tradeoff-doc`：P5 取舍（派生镜像实测 + 书面结论，不做 `per_run`）；`after E86`；`refined: false`
- 票树实测（2026-12-10）：`epics` 4 条、`counts {total: 0}`（entry 属 Step 06）、`unpinned_after` / `undeclared_after` / `order_conflict` 全空、无 `problems`；`next` 四组为空（尚无 entry）

## 决策日志（追加式，只增不改）

- 2026-12-10 `new-goal` 建骨架（脚本先建 `docs/goal-6`，因本仓命名口径为 `Goal-N` 而在同一文件系统内改名 `docs/Goal-6`；`docs/current` 置 `Goal-6`，`_bmad/custom/config.user.toml` 的 `active_initiative` 同步改 `../docs/Goal-6`）
- 2026-12-10 **选题裁定（宿主，按用户原话）**：本 goal 处理方案文档 `todo/solutions/T-20261130-5_外部参考借鉴清单.md` 的**正文**（sandcastle 轮 P1–P7）；末尾 dsh 附录已裁定归档、不在范围内。goal 标题取「外部参考借鉴：sandcastle 采纳项落地（P1–P7）」。
- 2026-12-10 Step 01 完成：外部证据由宿主 `web_fetch` 实抓（GitHub API / npm dist-tags / sandcastle `docs/guide` 四篇，main@2026-12-09，访问 2026-12-10）；Step 01 子会话无 `web_search`/`web_fetch`，只能引用宿主抓取记录 ⇒ 已在报告中记为 G-0。**宿主复跑否决子会话一处误订正**：子会话称 `grep response_format` 有 1 命中（`E_PROVIDER_RESPONSE_FORMAT`），实测为大小写不同的无关错误码 ⇒ 方案文档「零命中」成立。另实测确认 `tests/test_output_contract.py` / `test_completion_signal.py` / `test_run_idle_watchdog.py` / `test_run_commits.py` 均不存在、`tests/test_sandbox_docker.py` 存在、`scripts/verify_world.py` 不存在 ⇒ 方案文档的判据路径对新增测试文件是「待建」状态（G-12）。
- 2026-12-10 **Step 02 收敛（用户原话 `你来定`）**：三项裁决委托宿主并裁定 —— P5 **不做**共享容器（改派生镜像实测 + 书面取舍）、P7 **不跑真 provider**（骨架 + `UNVERIFIABLE` + exit 2）、P2 消费方 = `verify_world.py` 的 `ledger` / P3 = 能力储备不接线；最终排序 `P1 → P6 → P7骨架 → P2 → P3 → P4 → P5取舍`。
- 2026-12-10 Step 03 完成：首个子会话 `Exceeded 15 iterations` 未回报 ⇒ 宿主按 Goal-5 同型以「事实给定」收窄任务重跑通过，产出 AC1–AC16 + 19 条候选 entry + 4 个并行组 + 6 条开放问题默认处置。
- 2026-12-10 Step 04 完成：PRD `prd-sandcastle-adoption/`、信封 R1–R12（R1–R9 沿用 Step 01 同号 + R10 执行序 + R11 消费方前置 + R12 P5 取舍形态）、4 个 epic（E84–E87，编号承接 Goal-5 的 E80–E83）。**订正一处子会话产出**：Step 04 子会话把「非目标」写成自创的 NG1–NG11，宿主改为逐字取方案文档的 11 条不采纳 + SG1/SG2 两条减法。票树实测 `problems` 空。
- 2026-12-10 Step 02 轮 0 用户裁决（原话）：`a` ⇒ 交付边界取 **A：P1–P7 共 7 条全部进范围**；主追问「P5 隔离弱化是否接受」未答，轮 1 原样重报。Step 02 轮 1 产出 4 条 Pre-mortem 死因 + D1–D4 方向 + 排序短名单（P1 → P6 → P7骨架 → P2 → P3 → P4 → P5），待 P5 裁决后才定 P5 位置与形态。
- 2026-12-10 Step 01 订正事实：方案文档正文「八条采纳项 / S×3 · M×4 · L×1」与实表不符（实为 P1–P7 共 7 条；S=P1/P3/P6、M=P2/P4、P7 标 M–L、L=P5）⇒ 落成需求 R8，须在本 goal 内订正措辞与规模行，不动判据与不采纳裁决。
- 2026-12-10 84.2 完成（commit `e129037b`）：`_git_metadata_mounts` 纯函数 + `_GIT_METADATA_WHITELIST`（8 项）落 `tools/sandbox/docker.py`，未接线（接线属 84.3）；判据 26/26b–26g 七例。**entry 级审查第 1 轮「有条件的通过」**：High F1（白名单本体无字面钉住）+ Medium F2（fail-soft 作用域零覆盖）+ Low F3/F4/F5 ⇒ 当轮回实现落改四条，`src/` 零改动；宿主注入反证三次（整目录项 / 白名单多列 `objects` / 坏条目 `return mounts`）全部判红，复原后 58 passed。不可闭环项：Windows 盘符 posix 形态与 `worktrees` 枚举 EACCES 分支在 POSIX 容器内不可反证（宿主 Windows 侧验证）。
- 2026-12-10 84.3 完成（commit `50cbb79e`）：`build_run_argv` 与 `tools/mcp/stdio_sandbox.py` 接线 `_git_metadata_mounts`（IMAGE 前、workspace 挂载后），stdio 侧同函数复用（`is` + 哨兵双证）；判据 27 / 27b + stdio 四例，全套 80 passed；真仓库实测 5 条只读片段。**entry 级审查第 1 轮「有条件通过」**：High F1（`write_set` 漏 stdio 测试文件）⇒ 走 Step 06 重切（`auto` 自动放行，epic Notes 记 Decision）；Medium F2（同源判据可被「本地副本」绕过）⇒ 补哨兵判据；Medium F3（夹具太浅）⇒ 加深到白名单 8 项全在场；Low F4 / F5 ⇒ 空串与空 `.git` 目录上判据；F6（Info，`is` 会错杀合法委托包装）保留、以哨兵兜底。宿主注入三条全部判红（片段搬到 IMAGE 后 / stdio 复制清单 / 本地包装委托 `2 failed`）。
- 2026-12-10 84.4 完成（commit `eb333dfc`）：`test_real_git_metadata_mounts_are_read_only` + 三个纯文本判据函数；容器内 `1 skipped`（无 docker CLI，冻结判据允许的显性降级）。**entry 级审查第 1 轮「不通过（1 Critical）」**：F1 ③ 段在干净工作树 commit 必红 ⇒ 先 `echo t > t.txt` 再 add/commit 并新增「`nothing to commit` 即红」判据；F3/F5 只读签名按段定位（`===hooks===`/`===config===`/`===commit===`）+ 加「直接追加 `.git/config`」写路径；F2 ⇒ Step 06 重切票面 verify 补 `-m integration`（addopts 默认排除 integration，原字面 8 deselected + exit 0 = 假绿）；F4 宿主前提（Windows Docker Desktop / uid 对齐）与 F6 提示写进 docstring。离线五态复算：正常 `[]`／挂载失效 ①红／整目录只读 ③红／干净树 ③红两条／config Permission denied ②红。**待 epic 收口处理**：`Done when` 第一条无宿主凭证 ⇒ 三类例外（真实联调与证据缺口）。
- 2026-12-10 84.5 完成（commit `f51cc28c`）：`docs/sandbox.md` 硬化列表 + `docs/frame/tools.md` DockerRunner 段末各补一句只读 git 元数据口径（白名单 8 项 / 其余仍可写 / 单处决定点 / 指回 AD-84-1、AD-84-2）；`test_docs_links` + `test_sandbox_gates_image` + `test_security_posture_contract` = 74 passed，`mkdocs build --strict` exit 0 / 0 warning。**entry 级审查一次通过**；遗留 F1（白名单项在宿主不存在时被跳过 ⇒ 容器可自建 hooks，真实仓库不触发）交 epic 三审裁定。**E84 五条 entry 全部 `built` ⇒ 进入 epic 收口三审（新会话连跑）**。

- 2026-12-10 **E84 epic 收口三审完成（`auto` 自动放行，未呈报）**：三镜头 `task_parallel` 只读并行 → 合并去重 → 宿主串行落改。结论 = **不通过**（未闭合 2）。报告 `tickets/epic-84-container-git-metadata/epic-84-container-git-metadata-review.md`，回顾 `-retrospective.md`（含 `## 三审记录`）。**本轮落改 15 条**：新增离线判据文件 `tests/test_sandbox_git_metadata_probe.py`（12 例，补「判据内核在常驻门禁零覆盖」）、`docker.py` 跳过条目打 WARNING（原空 catch 静默降级）、判据 26g 改平台无关注入、26e 两条恒真断言改实、新增 26h 盘符形态 / 26i 文档↔代码白名单、删 `worktrees` 常态 DEBUG traceback、两处文档收窄 + 补 `git config` / `remote add` / `submodule add` 被拒、S03 plan 数字订正、S05 plan 重复行删除、stdio 判据改用 `_spec().image`。**注入反证 5/5 判红**（脚本 `.heagent/tmp/e84-injections.py`）。
- 2026-12-10 **Step 06 重切（`auto` 自动放行）—— E84 追加 R5 / R6 与 entry 84.6 / 84.7（**同日二次重切见决策日志末尾**）**：依据 = 三审共同命中的规格层缺陷（AD-84-2 的按文件 ro 覆盖可被 `.git` 改名 / 替换绕过、白名单项缺失时容器可自建；台账 A89 / A90）。E84 Boundaries 第一条改写为「不引入**没有 rw 放行面**的 `.git` 全量只读」；原五条 entry 的 `description` / `verify` / `covers` / `after`、E85–E87 全部声明逐字不动。追记见 `step-06-refine-stories/report.md` 的「追加重切」节。
- 2026-12-10 **台账**：新增 A89（`frozen` 待用户裁决）/ A90（`active`，目录型已封、文件型随 A89）+ A91（`active`，出 goal 三类 = 真实联调与证据缺口），活动项 5 → 8；四处计数同步（`open-items.md` 头部与速读节、`epic-overview.md` 两处、`_bmad-output/README.md` 导航行）；`brief.md` 新增「延期项」段记 A91。
- 2026-12-10 **口径订正（三审实测）**：`tests/test_mcp_stdio_sandbox.py` 是 20 例（此前交接块记 22）；84.3 的「基线 63 ⇒ +17」与收集数不符，实为「74 ⇒ 80（+6）」，已在 plan 内订正。
- 2026-12-10 **`tickets.py` epic 门语义（三审实测，勿再试 entry 级跨 epic 引用）**：epic 级 `after` 一律等「该 epic 置 `done`」（`classify()` 里 `gated_by` 对 `done` 比对，不像 entry `after` 认 `review` 态）；把跨 epic 依赖写成 entry 级引用会让 `undeclared_after` 红。⇒ 跨 epic 链的推进方式 = epic 收口时写 `status: done`。

- 2026-12-10 **E84-S06 实现期否决 → 二次重切（`auto` 自动放行）**：原 R5 的「`.git` 整目录 ro + 写路径 rw 放行」被证**不可达**——git 在 `.git/` 根创建瞬态锁文件（`index.lock` / `config.lock` / `HEAD.lock` 再 rename），整目录 ro 会让容器内 `git add` / `git commit` 必失败；bind mount 无 overlay 语义。按开发阶段变更规则 `mark 84.6 blocked` 后重切：**84.6 缩为「缺失目录型受保护项（`hooks` / `info`）tmpfs 占位 + 挂载条数 INFO 可观测」并交付**（判据 26j 两例 / 27c 占位位置 / 26k 枚举失败留痕），**84.7 `dropped`**（rename 免疫转 A89，plan 里写明「若恢复」的三件事），R5 / R6 与 epic 的 Description / Done-when / Boundaries 同批改写，无「见 Notes」死指针。
- 2026-12-10 **E84-S06 entry 级审查（只读子会话）**：R1 判「机制与判据交付面到位、规格面残留」⇒ 当轮落改 6 条（epic 三处旧口径、`.git` 整个不存在这一档成文、占位在 argv 中的位置判据、`_git_specs` 只抽 `:ro` 造成的 26e 失明、26 的恒真 `--mount` 断言、27b docstring 与断言脱节）；R2 判「26j 有牙但只在纯函数单点、27 对占位零判据」⇒ 新增 27c 与 26k，并把 26e 改成**全量片段**口径。另修 `worktrees` 枚举用 `is_dir()` 吞 `OSError` 的静默降级（改 `stat()` + WARNING）、`ruff format --check` 门红 3 处。

## 交接块（下一轮入口）

- 下一条：**85.1 E85-S01**（`epic-85-run-facts-and-verify-world`：`RunSnapshot` 三字段 + 旧快照兼容）
- 票树实测：`counts {total: 18, review: 6, dropped: 1, planned: 11}` / `problems` 空 / `unpinned_after` · `undeclared_after` · `order_conflict` 全空；`next` 的 `ready_to_start` = `85.1`（85.2 / 85.3 待前一条 built）
- 必读：`tickets/epic-85-run-facts-and-verify-world/`（epic 文件 + `tickets/tickets.toml` 的四条 entry）· `src/heagent/engine/store.py`（`RunSnapshot`）· `docs/frame/engine.md` 的快照段 · `tickets/epic-84-container-git-metadata/epic-84-container-git-metadata-retrospective.md` 的「教训」6 条（尤其第 6 条：机制类 Requirement 先画写路径图）
- 未关闭的门：无审批门 / 无 `hitl`。**台账三笔**：A89 `frozen`（待用户裁决：是否引入 overlayfs / FUSE 换 rename 免疫；已写恢复条件）、A90 `active`（目录型已封，文件型随 A89）、A91 `active`（E84 的真容器 `1 passed` 只能在装 docker 的宿主取，命令与判据都已写进 A91）
- 本轮结论：① **E84 收口**（七条：84.1–84.6 `built`、84.7 `dropped`；epic 置 `status: done`），三审 + 回顾的未闭合计数归零；② 判据新基线 = `tests/test_sandbox_docker.py` 68 / `tests/test_mcp_stdio_sandbox.py` 20 / `tests/test_sandbox_git_metadata_probe.py` 12（离线，无 docker 可跑）；③ 三条「安全面必须留痕」的口径已用判据钉住：跳过条目 WARNING、worktrees 不可枚举 WARNING、挂载条数 INFO；④ 占位片段（`--mount type=tmpfs,…`）必须排在 IMAGE 之前，判据 27c 专盯这条；⑤ `.git` 整目录 ro **不可行**（`index.lock` 等瞬态锁文件）——别再按「全量只读」重构，先读 A89；⑥ `tickets.py` 的 epic 门只有在 epic 文件写 `status: done` 时才放行下游 epic
- 宿主上下文水位：**高（已到边界）**（判据：本会话完成 E84 三审 + 2 次 Step 06 重切 + 2 条 entry 的实装与审查 + 4 次提交 + 4 轮门禁；建议 `/clear` 或另开会话后发 `/loop next`，下一轮开工先重读本交接块与 E85 的 epic 文件）

## 开放问题

- Q1 计数订正（已入 R8，E84 内落地）；Q2/Q3/Q4 已由 `你来定` 裁决；Q5 P4 阈值基准（取不到就保持默认 0=关）；Q6 沙箱能力矩阵文档不纳入本 goal（P5 取舍里作「未来重启条件」）；Q7 P1 只读覆盖面 vs `git worktree add`（E84 判据内显式处理）
