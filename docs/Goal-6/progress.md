# goal 进度：Goal-6

- 目标：外部参考借鉴：sandcastle 采纳项落地（P1–P7）
- Initiative：Goal-6（goal 目录本身即 initiative 根，Step 04 写定）
- 状态：in-progress（Step 01–06 完成 + Step 07 进行中，`/loop auto` 模式；E84 五条 entry 全 `built`，**epic 收口三审待跑**；E85–E87 十一条 `planned`）
- 当前步骤：Step 07 收口 —— **E84 epic 收口三审**（新会话连跑：三镜头并行 → 合并 `-review.md` → 串行落改 → 回顾 → 提交），再转 E85

## 步骤状态

| 步骤 | 名称 | 状态 | 产物 |
|---|---|---|---|
| 01 | market-research | completed（2026-12-10） | `step-01-market-research/report.md`（三种站位 / 体量成熟度 / P1–P7 驱动因素 / G-0–G-12 缺口 / R1–R9 需求总结 / Q1–Q7 开放问题）；`brief.md` 的「总结的需求」已写入 R1–R9 |
| 02 | brainstorm-options | completed（2026-12-10；轮 0 用户答 `a` = 选项 A，收敛轮用户答 `你来定` ⇒ 三项裁决委托宿主） | `step-02-brainstorm-options/report.md`（Pre-mortem 4 死因 / D1–D4 / 收敛排序 / 最小可行契约表 / 交付边界 / 风险登记） |
| 03 | analyze-requirements | completed（2026-12-10；首个子会话超迭代上限 ⇒ 宿主以事实给定重跑通过） | `step-03-analyze-requirements/report.md`（干系人 / AC1–AC16 / 19 条候选 entry / 4 个并行组 / 6 条开放问题默认处置） |
| 04 | define-product-scope | completed（2026-12-10；**审批门待放行**） | `prd-sandcastle-adoption/prd-sandcastle-adoption.md` + `brief.md`「目标与产出」（R1–R12 / C1–C5 / D-1–D-5 / B1–B5 / 6 条 Decision）+ `tickets/tickets.toml`（E84–E87 四个 epic 薄文件，`refined: false`） |
| 05 | design-architecture | completed（2026-12-10） | `architecture-sandcastle-adoption/architecture-sandcastle-adoption.md`（AD-84-1…9 / INV-1…6 / 接口形状 / 失败处理 / 5 条刻意留开）；四个 epic 已把 spine 记进 `sources:` |
| 06 | refine-stories | completed（2026-12-10） | `step-06-refine-stories/report.md` + 四个 epic `refined: true`（Requirements R1–R4 / R1–R4 / R1–R5 / R1–R3）+ 四份 entry `tickets.toml`（16 条） |
| 07 | implement-story | in-progress（84.1–84.5 `built`；E84 待三审） | 见各 entry 的 plan（`tickets/epic-84-container-git-metadata/tickets/`） |
| 08 | system-integration-test | pending | |

## Epic 与 entry（Step 06 后维护，状态抄自 `tickets.py status`）

- 票树实测 2026-12-10：`counts {total: 16, planned: 16}`、四项检查全空、无 `problems`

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

## 交接块（下一轮入口）

- 下一条：**E84 epic 收口三审**（`epic-84-container-git-metadata`：三镜头并行审读 → 合并落 `epic-84-container-git-metadata-review.md` → 串行验证与落改 → 写 `epic-84-container-git-metadata-retrospective.md`（含 `## 三审记录`）→ 提交），通过后再取 85.1
- 票树实测：`counts {total: 16, review: 5, planned: 11}`、`problems` 空、`unpinned_after` / `undeclared_after` / `order_conflict` 全空；E84 五条（84.1–84.5）全 `built`
- 必读：`docs/Goal-6/tickets/epic-84-container-git-metadata/`（epic 文件 + 五份 plan 的 `## Implementation Notes`）· 本文件「决策日志」的 84.1–84.5 五条 · `architecture-sandcastle-adoption/architecture-sandcastle-adoption.md`（AD-84-1/2、INV-1/5）
- 未关闭的门：无审批门 / 无 `hitl`。**三审必须处理两件事**：① 三审报告每条发现给层内去向且「未闭合 0」；② 84.5 审查留下的 **F1**（白名单项在宿主**不存在**时被跳过 ⇒ 容器可经 rw 的 workspace 挂载自建 `.git/hooks/pre-commit`，宿主 git 后续仍会执行；`git init` 默认建 `hooks/` 故真实仓库不触发）= 冻结 R1「不存在则跳过」的设计边界，处置三选一：本 epic 追加 entry（改挂载策略）/ 同一 goal 追加 epic / 出 goal 三类（须写清类别与判据）
- 本轮结论：① E84 五条全 `built` 并逐条提交（`e129037b` 84.2 / `50cbb79e` 84.3 / `eb333dfc` 84.4 / `f51cc28c` 84.5；84.1 为 `68519b5a`）；② 容器 argv 现在自带 git 只读面（真仓库 5 条片段），stdio 侧同函数复用（`is` + 哨兵）；③ 判据新基线：`tests/test_sandbox_docker.py` 58、`tests/test_mcp_stdio_sandbox.py` 22、`tests/test_sandbox_docker_integration.py` 8（其中 1 例 `git_metadata` 在容器内显性 skip）；④ 两次 Step 06 重切（84.3 `write_set` 补 stdio 测试、84.4 `verify` 补 `-m integration`）均已记 `Decision:`；⑤ **宿主凭证缺口**：epic `Done when` 第一条（docker 判据 `1 passed`）只能在装 docker 的宿主取，三审时按「真实联调与证据缺口」处置
- 宿主上下文水位：**高（已到边界）**（判据：本会话收口 5 条 entry、5 次 entry 审查、多轮注入反证与两次 Step 06 重切；建议 `/clear` 或另开会话后发 `/loop next`，下一轮开工先重读本交接块再动手）

## 开放问题

- Q1 计数订正（已入 R8，E84 内落地）；Q2/Q3/Q4 已由 `你来定` 裁决；Q5 P4 阈值基准（取不到就保持默认 0=关）；Q6 沙箱能力矩阵文档不纳入本 goal（P5 取舍里作「未来重启条件」）；Q7 P1 只读覆盖面 vs `git worktree add`（E84 判据内显式处理）
