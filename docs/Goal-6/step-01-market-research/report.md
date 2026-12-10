# Step 01 · market-research（市场调研）

- goal：`docs/Goal-6` — 外部参考借鉴：sandcastle 采纳项落地（P1–P7）
- 需求来源：`todo/solutions/T-20261130-5_外部参考借鉴清单.md`（更新 2026-12-10；末尾 dsh 附录已裁定归档、不启动）
- 取证日期：2026-12-10（外部证据全部由宿主 `web_fetch` 实抓；沙箱容器内无外网，子会话无 `web_search` / `web_fetch`）
- 本步产出：市场综述 / 决策驱动因素 / 证据缺口 / 需求总结（后者已同步写入 `brief.md` 的「总结的需求」段）

## 市场综述

### 1. 这一层的三种站位

| 站位 | 定义 | 代表 | 可核实证据 |
| --- | --- | --- | --- |
| A. 自研 loop + 自带工具链 | 自己拥有 agent 循环、工具执行链与服务面，沙箱只是执行后端之一 | HeAgent | 工具执行链固定为 `PolicyEngine.evaluate()` → `ToolExecutor` → `SafetyGuard.check()` → handler（`CLAUDE.md`「硬约束」段，工作树@2026-12-10，访问 2026-12-10）；沙箱后端 `auto`/`host`/`docker`/`firejail`/`winjob` 四类实现（`config/__init__.py:305`，工作树@2026-12-10） |
| B. 纯编排 seam | 自己不做 loop，只编排「宿主 + 外部 agent CLI + 可插拔沙箱」，agent 是黑盒进程 | sandcastle | 四类沙箱：bind-mount（docker/podman）、native（bwrap/seatbelt）、isolated（e2b·modal·sprites·vercel·daytona·cloudflare）、no-sandbox，每类显式写「挡什么、放什么」（`docs/guide/kinds-of-sandbox.md`，main@2026-12-09，访问 2026-12-10） |
| C. 云沙箱平台 | 把执行世界搬到远端托管沙箱 | 上表 isolated 档的六家 | 仅「sandcastle 支持接入」可核实（同上）；六家自身能力矩阵、隔离强度、定价、SLA 本次未取到任何一手材料（见 G-4） |

站位 B 的「不兜底」是设计信条而非疏漏：native 档不可用时抛 `NativeSandboxUnavailableError`，**绝不静默回退无沙箱**（`docs/guide/kinds-of-sandbox.md`，main@2026-12-09，访问 2026-12-10）。这一条与 HeAgent「三层非边界 + 显性失败」同源，是两者唯一可以直接互认的价值观。

### 2. sandcastle 的体量与成熟度

| 指标 | 值 | 判读 |
| --- | --- | --- |
| 创建 / 活跃 | 2026-03-17 创建；`pushed_at` 2026-12-09T19:29:42Z，`updated_at` 2026-12-10T07:56:20Z | 不足一年、日更级迭代（`api.github.com/repos/mattpocock/sandcastle`，访问 2026-12-10） |
| 体量 | stars 9,486 / forks 1,018 / open issues 89；TypeScript；MIT | 中小型聚焦项目，非平台级（同上） |
| 版本 | npm `latest = 0.19.0`；预发布 `v1-next = 1.0.0-v1-next.20261209191521` | 仍处 0.x，1.0 只在 next 通道（`registry.npmjs.org/-/package/@ai-hero/sandcastle/dist-tags`，访问 2026-12-10） |

**推断（非核实）**：0.x + 日更 + 1.0 仅 next ⇒ 形态已稳、API 签名未承诺稳定。对 HeAgent 的含义是：**可借鉴的是判据与失败姿态**（只读挂载清单、完成信号语义、双超时语义、world + 台账三档判读），**不宜照抄 API 形态与默认值**（`Output.object({tag, schema, maxRetries})` 的签名、`<promise>COMPLETE</promise>` 这个字面标记）。置信度受 G-3（发布节奏 / issue 关闭率未取）限制。

### 3. 「站位相反」对借鉴面的实际影响

- **它靠宿主兜住的事，我们只能落进自己的执行链**：sandcastle 在 bind-mount 下把「决定 git 会执行什么」的文件（`.git/config`、`.git/config.worktree`、`.git/hooks`、`.git/info`、各 worktree 的 `config.worktree`/`gitdir`/`commondir`、`.git/commondir`）**只读挂载**，并让宿主侧 git 忽略仓库内 hooks 与「指名外部程序」的配置（fsmonitor / filter / diff / merge driver / credential helper）（`docs/guide/where-commits-land.md`，main@2026-12-09，访问 2026-12-10）。它能这么做是因为「宿主」与「执行者」是两个进程；HeAgent 里两者是同一进程的两面 ⇒ 同一保护必须落到 `docker run` 的挂载参数上，无法委托给「宿主侧另跑一条 git」。这解释了为什么 P1 在本仓是必做项而非可选加固。
- **它的保护边界比它做的事更窄**（同文档自陈：只覆盖 sandcastle 自己的 git 命令，用户自己在被沙箱写过的仓库里跑 `git status`/`git pull` 仍需自负风险）⇒ P1 落地后**不得声称彻底消除**该路径，只能声称「沙箱内 agent 这一腿被堵住」。
- **它提供的是以「loop 在外」为前提的完整编排契约**（agent provider 抽象 / branch strategy 三档 / session fork / worktree 生命周期）⇒ 方案文档「不采纳」表把这些整体判掉，是站位差异的推论而非保守（`todo/solutions/T-20261130-5_外部参考借鉴清单.md`，更新 2026-12-10，访问 2026-12-10）。该表实 11 行，与「11 条不采纳裁决」计数一致。

## 决策驱动因素

| 采纳项 | HeAgent 既有事实（证据） | 判断 |
| --- | --- | --- |
| **P1 `.git` 元数据只读** | workspace 整目录**无 `:ro`** 挂进 `/workspace`（`tools/sandbox/docker.py:163` `f"{workspace.as_posix()}:{CONTAINER_WORKDIR}"`，挂载追加于 `:215`，工作树@2026-12-10）；硬化段已有 `--cap-drop=ALL` + `no-new-privileges` + 非 root `--user`（`tools/sandbox/docker.py:167 hardening_flags`） | **最高优先级（安全，S）**。硬化段挡的是提权**出容器**，挡不住「在挂载面里写文件、宿主侧随后执行它」——这是不同方向的攻击 |
| **P6 run 级 commit/branch 记录** | `RunSnapshot` 只有 `context`/`prompt`/`system`/`messages`/`results`/`final_answer`/`error` 七个字段（`engine/store.py:103-119`）；git 子进程超时口径已存在 `_GIT_TIMEOUT_SECONDS=120.0`（`goal/worktree.py:35`） | **最高优先级（S，只读、零执行链改动）**。与 P1 是同一条链的「前堵后查」两半 |
| P3 完成信号短路 | 预算固定：`max_iterations=50` / `goal_max_iterations=20`（`config/__init__.py:161-162`），无「模型自报没活了」的短路路径 | 值得做（S，默认关 ⇒ 旧行为不变）；收益 = 省 token，**取决于有无调用方去写标记**（goal 域提示词），否则属能力储备 |
| P2 结构化输出 | 终态只有自由文本 `final_answer`（`engine/store.py:117`）；请求侧无结构化输出面：`grep -rn "response_format\|json_schema" src/heagent` **零命中**（宿主 2026-12-10 复跑；`pub/exceptions.py:161` 的 `E_PROVIDER_RESPONSE_FORMAT` 是大小写不同的无关错误码，不构成反证） | 值得做（M），但**收益完全取决于消费方**（客户端渲染 / cron 机器判定 / goal 判定） |
| P4 空闲看门狗 | 陈旧兜底 `run_stale_idle_hours=6.0`（`config/__init__.py:275`）；租约续租原语已存在 `heartbeat(key, lease_seconds=120)`，唯一调用方是工具在途续租（`engine/ledger.py:264`、`agent/tool_execution._renew_ledger_lease`）；**每项目在途名额默认 1**（`config/__init__.py:380`） | 值得做（M）。关键放大因子是那个 1：一条挂死的 run 让该项目后续提交**全部被拒**（名额非等待式拒绝）⇒ 6h 兜底的真实代价是「项目级不可用 6 小时」 |
| P5 容器会话复用 | 「每条命令都是一台新的一次性容器」是**成文口径**（`docs/sandbox.md:218`）；cwd 复用已有 marker 机制（`tools/sandbox/session.py`） | **唯一 L + 唯一削弱隔离**的项 ⇒ 必须用户先裁决，且落地必须与文档口径同批改 |
| P7 verify world | `scripts/verify_baseline.py` / `scripts/quality_gate.py` 存在，`scripts/verify_world.py` 不存在（宿主 2026-12-10 实测 `ls scripts`）⇒ 「隔离 world + 残留台账」确实空白 | 值得做（M–L），但**唯一要真 key 与真花费**，且需与 `verify_baseline.py` 显性分工 |

### 为什么 P1 与 P6 优先级最高

1. 容器内 agent 写 `.git/config` 或 `.git/hooks/pre-commit`（挂载面无 `:ro`，`tools/sandbox/docker.py:163`）；
2. `--rm` 只保证**容器内自身状态**蒸发，bind mount 的写入落在宿主文件系统上、不随之消失（`--rm` 见 `:205`）；
3. 宿主侧随后任何一次 `git` 读取这些元数据 ⇒ **执行 agent 写的内容**；
4. run 收尾只留 `final_answer` 与 `results`，没有字段回答「这个 run 改了哪些文件、提交了什么」（`engine/store.py:103-119`）⇒ 第 3 步发生时连取证都没有着力点。

**P1 堵住入口，P6 让合法写入事后可核**——两条合起来才构成完整处置，缺任一条只关掉半扇门。两者同时满足三个低风险条件：成本都是 S、都不动固定执行链、失败姿态都规定为「只 WARNING 不影响收尾 / 不凭空造文件」。反观 P5 唯一**削弱**隔离、P7 唯一**要花钱**，排到 P1/P6 之前没有依据。

**P1 的两条真实约束**：① 只读挂载覆盖面过大会挡掉合法操作（`git worktree add` 需写 `.git/worktrees`）⇒ 只能挂已知危险文件；② Windows + Docker Desktop 下「父挂载 rw + 子路径只读覆盖」的实际行为本次**无一手证据**（G-6）——这正是 P1 判据必须含真容器用例的原因。

## 证据缺口

**凡标 gap 的，后续步骤不得当作已核实事实引用。**

### G-A 取证能力缺口

- **G-0**：Step 01 子会话工具面只有文件读写与检索，**无 `web_search` / `web_fetch`**（`web_search` 在本环境报超时）⇒ 外部证据全部来自宿主抓取记录（二手传递）；宿主已对仓库侧行号逐条复跑，并**否决了子会话的一处误订正**：子会话称「`response_format` grep 有 1 命中」，实测为大小写不同的 `E_PROVIDER_RESPONSE_FORMAT`，原文「零命中」成立。

### G-B sandcastle 侧拿不到的一手证据

| 编号 | 缺口 | 影响 | 处置 |
| --- | --- | --- | --- |
| G-1 | `.agents/skills/verify/SKILL.md` 原文未取到（world 组成、五段泄漏台账、`VERIFIED / FAILED / UNVERIFIABLE` 三档判读只有方案文档转述） | P7 判据形态建立在**转述**上 | 记 gap；P7 若实现，须先取原文或由本仓自定义判据（不得声称「对齐 sandcastle 的 world」） |
| G-2 | `.out-of-scope/provider-error-retry.md` 未一手读 ⇒「sandcastle 明确拒绝重试」为转述 | 只影响不采纳表一行理由强度 | 记 gap，不升级为事实 |
| G-3 | 发布节奏 / 维护者数 / issue 关闭率 / 覆盖率未取 | 「0.x 快速迭代」只有版本号与 `pushed_at` 两个弱指标 | 记 gap；已标「推断（非核实）」 |
| G-4 | 云沙箱六家的能力矩阵、隔离强度、定价、SLA 未取 | 站位 C 只能证明「存在且被接入」，无法评估真实隔离水平 | 记 gap；不采纳表的理由只能落在**本仓产品形态**上，不能落在「云沙箱不行」上 |
| G-5 | 方案文档「`grep COMPLETE` 只命中 `RunStatus.COMPLETED`」未复跑 | P3 缺口证据链不完整 | 记 gap（实现前补跑） |
| G-6 | Windows + Docker Desktop 下「workspace 父挂载 rw + `.git/*` 子路径只读覆盖」的实际行为（文件 vs 目录、缺失路径、盘符 posix 形态）无一手证据 | P1 在目标平台是否生效只能靠真容器证明 | 记 gap；P1 判据必须含真容器 integration |
| G-7 | **已复核结案**：方案文档「`response_format` / `json_schema` 零命中」成立（宿主 2026-12-10 复跑）；`E_PROVIDER_RESPONSE_FORMAT` 为无关错误码 | 无 | 不订正方案文档此处表述 |

### G-C HeAgent 侧未定项（本步不能替用户定的）

- **G-8 P5 隔离弱化**：是否接受「同一 run 内多条命令共享同一可写容器」，还是维持一次性口径改用镜像预装依赖——**用户裁决前置**。
- **G-9 P7 预算**：真 provider 用例是否允许跑（key + 花费），还是只做「无 key 时 `UNVERIFIABLE` + exit 2」骨架——**用户裁决前置**。
- **G-10 P2/P3 消费方**：是否存在真实机器判定消费方（客户端结构化渲染 / cron 机器判定 / goal story 判定）——方案文档自陈「无消费方则属能力储备」，本步未在本仓找到已声明的消费方。
- **G-11 P4 阈值基准**：「最长合法静默」的实测分布未取（决定默认值，取值错会误杀长工具）。
- **G-12 判据文件存在性**：`tests/test_sandbox_docker.py` **存在**；`tests/test_output_contract.py` / `test_completion_signal.py` / `test_run_idle_watchdog.py` / `test_run_commits.py` 均**不存在**（宿主 2026-12-10 实测）⇒ 方案文档的判据路径对「新增测试文件」是待建状态，不是既有文件。

## 需求总结

本节与 `brief.md` 的「总结的需求（Derived Requirements）」逐字一致。「事实」与「假设」逐条标注；用户原话未作任何改写。

1. **R1（事实：需求来源）** 本 goal 的需求来源是用户原话指名的方案文档 `todo/solutions/T-20261130-5_外部参考借鉴清单.md`（更新于 2026-12-10）的**正文**；其末尾附录（首轮 dsh 对标研究，2026-11-30 已裁定「全归档、不启动」）不在本 goal 范围内。
2. **R2（范围）** 需处理的对象是正文的 7 条采纳项：**P1** `.git` 元数据只读挂载、**P2** 结构化输出、**P3** 完成信号短路、**P4** 空闲看门狗、**P5** 容器会话复用、**P6** run 级 commit/branch 记录、**P7** verify world（隔离世界 + 残留台账）。「处理」的验收含义是：每条要么按 R3/R4 落地并具备可执行判据，要么按 R7 留下书面取舍理由；不存在第三种终态。
3. **R3（判据先于实现）** 每条采纳项进入实现之前，必须先写定验收判据（一条命令或一条可断言行为），并说明该判据在「实现未生效」时会失败。判据先定、实现后补；不得先写实现再倒推判据。
4. **R4（判据质量）** 判据须能区分「生效」与「未生效」，且必须成对包含「旧行为不变」项：凡带默认关闭开关的采纳项（P2/P3/P4/P5 均属此型），须有一条「关闭档逐字/逐字节不变或零额外调用」的回归判据。
5. **R5（边界：11 条不重启）** 方案文档「不采纳」表的 11 条在本 goal 内**不得重启**：agent provider 抽象、多沙箱 provider（含云沙箱后端）、prompt 模板内联 shell 命令、branch strategy 三档 + worktree 生命周期、会话 fork、`.changeset` + `lint-shrink`、`.out-of-scope/` 每篇一裁决形态、新增生命周期 hooks、新的 run log 形态、容器 env 三源合并、provider 错误重试。实现中若发现某条必须触碰，须先回写该表并取得用户裁决。
6. **R6（边界：不动既有口径与执行链）** 任何采纳项都不得绕开固定工具执行链（`PolicyEngine.evaluate()` → `ToolExecutor` → `SafetyGuard.check()` → handler），不得在提示词里内联执行命令。P5 若被采纳，必须与 `docs/sandbox.md`「每条命令都是一台新的一次性容器」这条成文口径**同批**改文档；口径未同批更新的实现视为需求未满足。
7. **R7（假设：不预设全做）** 「P1–P7 一次全做」不是本 goal 的前置假设。排序与取舍（含方案文档建议的 `P1 → P6 → P3 → P2 → P4 → P5 → P7`）留待后续步骤裁定；裁掉的项必须留下理由与证据路径，不得静默消失。
8. **R8（须订正的事实错误）** 方案文档存在计数不一致，须在本 goal 内订正：正文三处写「八条 / 8 条采纳项」，而实列采纳项为 **P1–P7 共 7 条**；「规模」行的「S×3 / M×4 / L×1」与实表不符——实表为 S = P1/P3/P6（3 条）、M = P2/P4（2 条，P7 标 M–L）、L = P5（1 条）。订正目标为「7 条 + 实表规模」，且不得改动任何采纳项判据与任何不采纳裁决。
9. **R9（用户裁决前置项）** 三项属用户裁决、未定之前不得当作已确定范围：① P5 是否接受「同一 run 共享可写容器」的隔离弱化；② P7 是否允许真 provider 调用（key + 花费）；③ P2/P3 是否存在真实机器判定消费方（无消费方则按能力储备排序）。此外 P4 默认阈值依赖「最长合法静默」实测基准，取不到基准时不得硬编码猜测值。

## 开放问题

1. **Q1（须订正的计数）** 方案文档三处写「八条 / 8 条采纳项」，实列 7 条；规模行 S×3/M×4/L×1 与实表不符。**假设**：这个「8」可能来自「验收判据」节的 8 个编号行（P1–P7 七条 + 「整体」一条），非有第 8 条采纳项；该假设未经作者确认，不得据此改写范围。订正只动措辞与规模行，判据与不采纳裁决不动。
2. **Q2（P5 隔离弱化）** 接受「同一 run 共享可写容器」（换来 `pip install` 跨命令可见、省冷启动），还是维持一次性容器 + 镜像预装依赖？无论选哪条，`docs/sandbox.md:218` 口径都要保一致。
3. **Q3（P7 预算）** 真 provider 用例是否允许跑（key + 花费）？若不允许，P7 收敛为「骨架 + 无 key 时 `UNVERIFIABLE` + exit 2」，则「一次真 run 是否干净」这一层判据在本 goal 内不成立，需在票面显式承认。
4. **Q4（P2/P3 消费方）** 是否有已声明的机器判定消费方？无则 P2/P3 属能力储备，应按方案文档建议排在 P1/P6 之后。
5. **Q5（P4 阈值与既有兜底）** 分钟级看门狗与 `run_stale_idle_hours=6.0`、`http_max_inflight_runs=1` 如何分工与宣告？两套阈值不得互相打架；默认阈值需「最长工具超时 + 余量」的实测基准（G-11）。
6. **Q6（不采纳表里的一处半开缝）** 方案文档「多沙箱 provider」一行写「真正缺的是**能力矩阵文档**（哪档挡什么），可并入 `docs/sandbox.md`」——既非采纳项也非纯不采纳，是否纳入本 goal 范围需裁决（若纳入即第 8 件交付物，与 Q1 计数订正相关）。
7. **Q7（P1 覆盖面）** 只读挂载清单是否照抄 sandcastle 的 8 类元数据？本仓 `goal/worktree.py` 会产生 worktree 形态、`git worktree add` 需写 `.git/worktrees`，该冲突必须在判据里显式处理。

## 来源清单（发布日期 / 访问日期均为 2026-12-10 抓取）

| 来源 | 用途 |
| --- | --- |
| `https://api.github.com/repos/mattpocock/sandcastle` | 体量、活跃度、许可、分支 |
| `https://registry.npmjs.org/-/package/@ai-hero/sandcastle/dist-tags` | 版本成熟度（0.19.0 / v1-next） |
| `docs/guide/where-commits-land.md`（main） | `.git` 元数据只读挂载清单、宿主 git 忽略仓库 hooks、`RunResult.commits`/`branch`、branch strategy 三档 |
| `docs/guide/loops-tasks-and-timeouts.md`（main） | 完成信号 `<promise>COMPLETE</promise>`、idle timeout / completion timeout、`AbortSignal` |
| `docs/guide/sessions-and-structured-output.md`（main） | agent session 捕获与 resume/fork、`Output.object` 结构化输出与同会话重问 |
| `docs/guide/kinds-of-sandbox.md`（main） | 四类沙箱的「挡什么、放什么」、`NativeSandboxUnavailableError` 不兜底 |
| `docs/guide/sandboxes-docker.md`（main） | 容器命名、挂载点、`runArgs` 旗标白名单 |
| 本仓工作树（2026-12-10） | `tools/sandbox/docker.py`、`engine/store.py`、`engine/ledger.py`、`goal/worktree.py`、`config/__init__.py`、`docs/sandbox.md`、`scripts/`、`tests/` |
