# Step 02 · brainstorm-options（发散构思）

- goal：`docs/Goal-6`
- 轮次：**轮 0（已呈报，等用户回答）**
- 立场：`Creative Partner`（既提问也出主意）— 待用户确认，未确认即按推荐执行
- memlog：`.heagent/tmp/brainstorm-Goal-6/round-0.md`（草稿态，非持久产物）

## 轮 0 · 复合问题

**一句话提问**：这 7 条采纳项（P1–P7）你希望本 goal 以哪个交付边界收口——同时告诉我你选它的理由重点是「先证安全价值」「尽快看到能跑的东西」还是「一次把方向结清」，我据此定方向与排序。

| 选项 | 范围 | 规模 | 风险 |
| --- | --- | --- | --- |
| **A. 7 条全做** | P1/P3/P6（S）+ P2/P4（M）+ P7（M–L）+ P5（L） | 最大：4 个**待建**测试文件（G-12）、新模块 `context/output_contract.py`、新脚本 `scripts/verify_world.py`、P5 新会话容器模块，外加三处成文口径同批改（`docs/sandbox.md:218`、`docs/frame/tools.md`、`CLAUDE.md` 安全声明第 2 条，R6 强制） | 唯一**削弱隔离**的 P5 与唯一**花钱**的 P7 同时进范围 ⇒ Q2/Q3 变阻塞前置；P1 在 Windows + Docker Desktop 下无一手证据（G-6），判红则返工压在 L 项之后 |
| **B. 只做 P1 + P6（推荐）** | 两条 S 项；其余 5 条按 R7 留书面取舍 | S×2，零默认值变化、零花费、零成文口径改动、零执行链改动 | 只关掉「前堵后查」的安全半扇门；P5 下次仍从裁决开始。好处：最快把「这个方向值不值得继续」变成可观测结论，不触碰任何用户裁决前置项 |
| **C. 只做 P1** | 单条 S 项 | S×1，判据仅真容器 integration | 单点依赖过高：G-6 若判红可能**无交付物**、goal 收口为空；P6 缺席时「写了 `.git` 以外的东西」事后仍无从追查 |

## 立场推荐

`Creative Partner`。理由：7 条已有方案正文 + 行号级取证，纯 `Facilitator` 会把写清的东西再问一遍；`Ideate for me` 会撞上三条只有用户能定的前置（P5 隔离弱化、P7 花费、P2/P3 消费方）。`Creative Partner` 能给出方案文档没写的组合（把 P1 与 P6 视为同一链的两半；用 `http_max_inflight_runs=1` 这个放大因子重估 P4 的代价），同时把裁决位留给用户。

## 技法批次

- **第一批（轮 1）Pre-mortem → 最小可行契约**：假设本 goal 半年后已被判「做了但没用」，反推死因（P1 装了却漏覆盖宿主侧路径 / P2/P3 无消费方变能力储备 / P5 改了口径没改安全声明）；再把每条方向当场压成「一条命令判据 + 一条旧行为不变项」，直接对齐 R3/R4。
- **第二批（轮 2 或收敛前）Inversion → 约束加码**：不问「怎么让 P1 生效」，问「怎么让 P1 形同虚设」（只读清单漏项、盘符形态、父挂载 rw 覆盖顺序）⇒ 直接产出 G-6 的判据形态；再把约束推到极值回看优先级（P5 被否后 L 项归零，A/B/C 的差别还剩什么；P4 取不到实测基准就禁硬编码，是否退成观察项）。
- 两批合计 4 种不同性质技法，超过「至少两种」要求。

## 主追问（本轮唯一问题）

**在同一 run 内让多条命令共享同一台可写容器（换来依赖跨命令可见、省冷启动），这条隔离弱化你接受吗？**

选它而不选 P7 花费问题：① P5 是 7 条中唯一**削弱**隔离的项，且与已冻结的 R6 直接冲突（`docs/sandbox.md:218` 与 `CLAUDE.md` 安全声明第 2 条必须同批改），它的答案会**改变整个选项空间的形状**——P5 被否则 L 项归零；② P7 花费只影响 P7 单条实现深度，且有安全默认降级（骨架 + `UNVERIFIABLE` + exit 2），不答也能推进；③ P5 被接受还要连带回答 Q6（沙箱能力矩阵文档是否进范围），早问早收敛。

## 用户输入

- 轮 0「用户输入」：未交互（原因：轮 0 由宿主呈报，用户尚未回答）。已有用户原话只有选题指令「新开一个goal 处理e:\AI\HeAgent\todo\solutions\T-20261130-5_外部参考借鉴清单.md 这个文档的内容.」与「严格按契约处理本命令参数并自主驱动流程」，二者均不构成对构思问题的实质回答。
- 轮 1「用户输入」（逐字）：`a` ⇒ 判定为**选项 A：P1–P7 共 7 条全部进范围**；主追问「P5 隔离弱化是否接受」**未回答**，轮 1 原样重报，未替用户作接受 / 否决。

出口：任一轮说「跳过 / 你来定」即提前进收敛轮。

---

# 轮 1（2026-12-10，Pre-mortem → 最小可行契约）

## 轮 1 · Pre-mortem（假设半年后判「7 条都做了但没用」）

1. **P2/P3 造出没人消费的机器判定面**：`output_tag` / `completion_signal` 成 `.env.example` 死键，四份新测试只证明「开关能开」，仓库无一处真读 `structured_output` 或 `metadata["completion_signal"]`（cron prompt 是自然语言、goal 判定走 `tickets.py mark`、客户端读 `final_answer`）。**防御**：Step 03 定判据时每条必须点出一个**当期仓库内真实消费方**，点不出就改成「能力储备 + 不接线」并写进 `brief.md` 取舍行。
2. **P4 看门狗与既有三层静默兜底打架被现场关掉**：`run_stale_idle_hours=6.0` + `ledger.heartbeat`（120s）+ 工具 timeout 已切三段；P4 再定独立阈值 ⇒ 长思考 / 长 `shell` 落进合法静默被误杀 ⇒ 现场 `run_idle_timeout_seconds=0`。**防御**：形态钉成「把 6h 兜底 / 租约 / 工具超时 / 分钟级看门狗收进**一张静默三档表**」，判据同时断言「6h 档口径不变」。
3. **P5 做了 `per_run` 但收益被派生镜像吃掉，安全口径白稀释两次**：`docs/sandbox.md` §6 已写明依赖持久化的官方解法是派生镜像，现场已在用 `heagent-sandbox:3.11-gates`（容器内能跑八门门禁）⇒ P5 核心收益「`pip install` 跨命令可见」大幅缩水，代价是三处成文口径同批改 + `docker.py` 双档 argv。**防御**：先做一条实测（派生镜像内跑完整门禁是否够用），够用则 P5 形态改为「书面取舍 + 派生镜像判据」。
4. **P6/P7 变成只在故障后被想起的东西**：P6 加两字段没人读；P7 无 key 只打 `UNVERIFIABLE` exit 2，与 `scripts/verify_baseline.py` 职责重叠、谁都不跑。**防御**：消费点前置写进判据——P6 必须有用户可见面判据（`heagent runs` 或 `GET /api/runs/{id}` 能看到提交数与脏文件数）；P7 必须在 Step 03 声明调用点（进门禁或明确标手工工具 + 使用口径）。

## 轮 1 · 方向（4 条，互斥点明确）

| 方向 | 分批形态 | 风险 | 仍需证据 |
| --- | --- | --- | --- |
| D1 不确定性前置 | P5+P1 同批（同一处 `docker.py` 挂载/容器形态）→ P7 → P6 → P4 → P2+P3 末位 | P5 裁决悬着则前两批全重排；把唯一改安全口径的项放最前，返工在最贵位置 | P5「隔离弱化 vs 派生镜像」实测对照；用户裁决原文 |
| D2 持久化面同批 | P6+P2+P3 同批（同一份 `RunSnapshot` / `finish_run` 族）→ P1 → P4 → P7 → P5 | 一批里两件是无消费方默认关闭项，等于一次欠两份「做完没用」的债 | R9 ③ 消费方判定；P6 的 git 子进程在大仓耗时（`_GIT_TIMEOUT_SECONDS=120` 是否够） |
| D3 验收地基前置 | P7 骨架打头（`create/doctor/ledger/cleanup`）→ P1 → P6 → P2/P3（真跑判据复用 world）→ P4 → P5 末位 | 首个可交付被推后；P7 真 provider 半场取决于 R9 ②，骨架易被误读成「P7 已交付」 | 骨架子命令边界；真 provider 预算；`<data_root>/tmp/verify/` 是否真不在容器挂载面（否则 ledger 自污染） |
| D4 扩范围（按族推进） | 安全族 P1+Q6 文档+P5 同批 → 可核族 P6+P2+P3 → 可靠性族 P4 → 验收族 P7 | **明确扩范围**（A 只定 7 条），需用户显式追加；Q6 易退化成第二份真相 | 用户是否接第 8 件；`docs/sandbox.md` §3.2 档位表与四份后端旗标是否一致 |

> 互斥点：D1 把 P5 放最前；D2 把「写快照的三件」绑一批；D3 把 P7 放最前；D4 增第 8 件交付物。不存在「同一顺序微调」的伪差异。

## 轮 1 · 排序短名单（对方案文档 `P1→P6→P3→P2→P4→P5→P7` 的实质重排）

1. **P1 `.git` 元数据只读** —— 唯一不依赖任何裁决与消费方就成立的项，且关的是真实「沙箱内写 → 沙箱外执行」通路（`_mount_spec` 现无 `:ro`）；先落它让 `docker.py` 挂载段有单一真源，供 P5 参照。
2. **P6 run 级 commit/branch 记录** —— 紧跟 P1（同一条「让 git 事实可信」链的两个半场），且必须早于 P2/P3（后两者要改同一份快照与同一条收尾路径）。
3. **P7 verify world（先落骨架）** —— 提前到第三位是本轮主要改动：它一旦存在，后面四条的「真容器 / 真 run」判据不必各写一套；且天然是 P2 的第一个真实消费方（ledger 要确定性判定而非正则），顺手解掉死因 1。
4. **P2 结构化输出** —— 排在 P7 之后才有真实消费方可指，判据能写成「消费方读得到」而非「开关能开」。
5. **P3 完成信号短路** —— 与 P2 共用「迭代收尾扫描点 + 默认关闭型成对判据」，排其后评审成本最低；自身消费方仍属 R9 ③ 未决。
6. **P4 空闲看门狗** —— 必须晚于 P2/P3（三者共用失败收尾口），且阈值须与 6h 合成一张表。
7. **P5 容器会话复用** —— 末位：① 唯一改安全成文口径的项（R6 三处同批），需等 P7 台账能证「run 结束零容器残留」；② 收益需先与派生镜像做实测对照（死因 3）。

（R8 的计数订正不占上述位置，但它是判据的引用源，宜与第 1 位同批落。）

## 轮 1 · 主追问（P5 隔离弱化，原样重报）

**P5（容器会话复用）是否接受「同一 run 内多条命令共享同一台可写容器」这一隔离弱化**——接受之后，一条命令写坏的环境会直接影响同 run 的下一条命令，run 内不再是「每条命令一台一次性容器」？

（信息，不是第二个问题）**接受** ⇒ P5 维持第 7 位，形态 = `per_command` 默认档逐字节不变 + `per_run` 新档 + 三处文档同批改，验收依赖 P7 台账；**不接受** ⇒ P5 仍在范围内（按 R2 落「书面取舍 + 判据」），第 7 位产出物从代码变成「派生镜像实测 + 为何不做 `per_run` 的记录」，因此不必等 P7 台账，可前移到第 6 位（P4 之后），第 1–6 位相对次序不动。

## 待回答的问题

1. **P5 隔离弱化**：接受「同一 run 内多条命令共享同一台可写容器」，还是不接受？（唯一待答项，不作默认推定）
2. 已登记、本轮不追问（一条消息只问一个问题）：R9 ② P7 是否允许真 provider 调用（key + 花费）；R9 ③ P2/P3 是否存在真实机器判定消费方（轮 1 方向 3 提出「让 P7 的 ledger 成为 P2 第一个消费方」，该提案待认可）。

## 待回答的问题

1. **交付边界**：A（7 条全做）/ B（P1+P6，其余挂账）/ C（只做 P1），或自述第四种；并说明判断重心（安全价值 / 尽快可用 / 一次结清）。
2. **主追问**：P5「同一 run 内多条命令共享同一台可写容器」的隔离弱化是否接受。
3. （次，留轮 1）P7 是否允许真 provider 调用（key + 花费），或收敛为「骨架 + `UNVERIFIABLE` + exit 2」。
4. （次，留轮 1）P2/P3 是否存在已声明的机器判定消费方（G-10）；无则按能力储备排序。
5. （次，留轮 1）Q6：「沙箱能力矩阵文档可并入 `docs/sandbox.md`」这条半开缝是否纳入本 goal 范围（纳入即第 8 件交付物，与 R8 计数订正相关）。
6. 立场 `Creative Partner` 与技法批次是否照推荐执行（不答即默认照推荐，不算未答轮次）。


---

# 收敛轮（2026-12-10 用户原话 `你来定` ⇒ 提前进收敛轮，三项裁决委托宿主）

## 收敛轮 · 最终排序短名单

顺序 = **P1 → P6 → P7骨架 → P2 → P3 → P4 → P5取舍**（P1 第一、P5 最后；P5 采「取舍形态」但仍居末位，理由是取舍证据最省事的落点是 P1 的挂载判据与 P7 的 ledger/cleanup 口径，先把容器判据立起来，P5 只需一次记录）。

| # | 条目 | 范围一句话 | 风险 | 仍需证据 | 谁读它 |
|---|---|---|---|---|---|
| 1 | P1 `.git` 元数据只读 | 已知危险 git 元数据以只读覆盖挂进容器，非 git 工作区挂载形态逐字节不变 | 只读面过大挡掉 `git worktree add` 等合法操作 ⇒ 只挂已知危险文件 | 宿主侧真容器一例：容器内改 `.git/hooks/pre-commit` 被拒、`git add/commit` 仍成功 | 容器内 agent / 宿主 git / `docs/frame/tools.md` + `docs/sandbox.md` 各一句 |
| 2 | P6 run 级 commit 记录 | 快照补「提交了什么 + 剩多少未提交」，只读、git 失败只 WARNING | 大仓 `git status` 慢；子进程需超时（复用 `_GIT_TIMEOUT_SECONDS`） | 真仓库有/无提交两档 + 非 git 目录 + 旧快照反序列化 | `heagent runs` 与 `GET /api/runs/{id}` |
| 3 | P7 verify world（骨架） | `create/doctor/ledger/cleanup` 四子命令，world 落 `<data_root>/tmp/verify/`（不在挂载面） | 与 `verify_baseline.py` 职责混淆；真实数据根被误伤（须 `HEAGENT_HOME` 密封） | 无 key ⇒ `UNVERIFIABLE` + exit 2；留容器 ⇒ exit 1 且点名；`cleanup` 后零残留 | 发布自检的人与后续 epic 收口 |
| 4 | P2 结构化输出 | 标签内 JSON + schema 校验，不合规同 run 内追加纠正重问，默认关 | 重试多一次 provider 调用；校验必须与 provider 无关（不用 `response_format`） | 7 例 + 消费方断言（ledger 读得出） | 快照 `structured_output` + P7 ledger |
| 5 | P3 完成信号短路 | 只看 assistant 文本结尾段是否含标记，命中即走既有收尾 | 提示词泄漏 ⇒ 结尾段限定 + 默认空；只产 `COMPLETED`，不可续，方向安全 | 4 例 + 快照字段断言 | **仅审计可读**（能力储备、不接线） |
| 6 | P4 空闲看门狗 | 分钟级「无进展」判据走既有失败收尾，默认 `0`=关 | 阈值小于最长合法静默会误杀 ⇒ 现场关掉；四套阈值打架 | 挂起档 + 长工具档不误杀 + 6h 档口径不变 | 失败终态的人与 `auto_resume` + `docs/frame/agent.md` |
| 7 | P5 取舍（不做 `per_run`） | **不做**共享容器；产出 = 派生镜像实测一条 + 书面取舍，`docs/sandbox.md:218` 逐字不变 | 只写理由不写证据则下次仍从裁决开始 | 派生镜像内「命令 A 装依赖对命令 B 不可见」+ 镜像内门禁可跑 | 未来重启该项的人与运维（`docs/sandbox.md` §3.2 记录行） |

不合并理由：P2 有真实消费方、P3 无 ⇒ 合并会把「已验证」与「只是能开」混进同一条判据。

## 最小可行契约表

| 条目 | 判据 | 成对回归项 | 判据文件 |
|---|---|---|---|
| P1 | `pytest tests/test_sandbox_docker.py -q`（有 `.git` / 无 `.git` / worktree / 盘符 posix 四组）+ 真容器一例 | 无 `.git` 时挂载参数与今日逐字节相等、不凭空造文件 | `tests/test_sandbox_docker.py`（已存在）+ `_integration.py`（已存在，宿主跑） |
| P6 | `pytest tests/test_run_commits.py -q`：有提交档非空、无提交档 `[]`、非 git 目录 `None` 不报错 | 旧快照可 `model_validate`；git 失败只 WARNING | `tests/test_run_commits.py`（待建） |
| P7 | `python scripts/verify_world.py ledger <run_id>`：CLEAN/exit 0；留容器 exit 1；无 key `UNVERIFIABLE`/exit 2 | `verify_baseline.py` 的 VERDICT 判读零改动（分工写进两者头注释） | `scripts/verify_world.py` + `tests/test_verify_world.py`（待建） |
| P2 | `pytest tests/test_output_contract.py -q` 7 例 + ledger 读得出 `structured_output` | 关闭档 StubProvider 调用计数与今日相等 | `tests/test_output_contract.py`（待建） |
| P3 | `pytest tests/test_completion_signal.py -q` 4 例 | 标记为空时逐迭代行为与今日一致 | `tests/test_completion_signal.py`（待建） |
| P4 | `pytest tests/test_run_idle_watchdog.py -q`：挂起档 3s 内 FAILED + 锁释放；长工具不误杀 | `run_stale_idle_hours=6.0` 判据照旧绿；默认 0 时零任务零告警 | `tests/test_run_idle_watchdog.py`（待建） |
| P5 | 反向断言：argv 逐字节相等 + 不存在容器模式切换参数 + 未新增配置键；附一条派生镜像实测记录 | `docs/sandbox.md:218` 与 `CLAUDE.md` 安全声明第 2 条逐字未改 | `tests/test_sandbox_docker.py` 扩展 + `docs/sandbox.md` §3.2 记录行 |
| R8 计数订正 | 方案文档正文不再有「八条 / 8 条」与「S×3/M×4/L×1」 | 11 条不采纳与各判据逐字不动 | `todo/solutions/T-20261130-5_外部参考借鉴清单.md` |

## 交付边界

范围 = 7 条（P1–P7），一条不多一条不少。**明确不做**：R5 的 11 条（agent provider 抽象 / 多沙箱 provider / prompt 内联 shell / branch strategy 三档 / 会话 fork / changeset+lint-shrink / `.out-of-scope` 形态 / 新增生命周期 hooks / 新 run log 形态 / 容器 env 三源合并 / provider 错误重试）+ 本轮新增两条不做：**`per_run` 容器档**（替代证据 = 派生镜像已跑通八门门禁 + 跨命令不可见实测）、**P7 真 provider 跑**（替代证据 = 无 key 时 `UNVERIFIABLE` + exit 2，与 `ws_manual_probe.py` 同族；有 key 时保留为手工工具，不进门禁）。Q6 沙箱能力矩阵文档不纳入本 goal（范围锁 7 条），只作为 P5 取舍记录里的「未来重启条件」。

## 风险登记（4 条死因 → 防御）

| 死因 | 防御 | 落到哪 |
|---|---|---|
| P2/P3 无人消费 | P2 消费方前置钉死为 P7 ledger，判据写成「消费方读得到」；P3 降为能力储备不接线，判据只到关闭档零变化 | P2 契约表消费方断言；`tests/test_completion_signal.py` 关闭档用例 |
| P4 与三层兜底打架被关掉 | 形态钉成**一张静默三档表**（6h 兜底 / 租约心跳 / 工具超时 / 分钟级看门狗），判据同时断言 6h 口径不变 + 长工具不误杀；取不到实测基准就保持默认 0 | `tests/test_run_idle_watchdog.py` + `docs/frame/agent.md` |
| P5 收益被派生镜像吃掉 | 直接不做 `per_run`；防御落成反向断言（argv 不变、无档位参数、口径逐字未改）；重启条件写进取舍记录 | 契约表 P5 行 + `docs/sandbox.md` §3.2 |
| P6/P7 只在故障后被想起 | P6 消费点前置到用户可见面（`heagent runs` / `GET /api/runs/{id}`）；P7 声明为手工工具 + 使用口径，并把 ledger 变成 P2 的验收步骤 | `tests/test_run_commits.py` 可见面断言；`scripts/verify_world.py` 头注释 + `docs/testing.md` 一行 |

## 用户输入（逐字）

- 轮 0：`a` ⇒ 选项 A（P1–P7 全做）
- 轮 1：未答主追问（P5 隔离弱化）
- 收敛轮：`你来定` ⇒ 三项裁决委托宿主，裁定 = **P5 不接受**（不做 `per_run`）、**P7 不跑真 provider**、**P2 消费方 = P7 ledger / P3 = 能力储备不接线**

## 待回答的问题

无。
