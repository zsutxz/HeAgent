# Step 03 · analyze-requirements（需求分析）

- goal：`docs/Goal-6`
- 输入：`brief.md`（R1–R9）、`step-01-market-research/report.md`、`step-02-brainstorm-options/report.md`（收敛轮：排序 + 最小可行契约 + 三项裁决）
- 执行说明：首个 Step 03 子会话取证阶段超迭代上限（`Exceeded 15 iterations`）未回报 ⇒ 宿主按 Goal-5 同型处置，以「事实给定」的收窄任务重跑通过（子会话零工具调用直接成稿）；本报告的事实全部由宿主 2026-12-10 实测复核。

## 需求简报

### 干系人

| 干系人 | 关心点 |
| --- | --- |
| 宿主开发者 | 7 条各自可独立验证、可单独回滚，不破既有门禁与架构契约（依赖方向 / 单文件 1000 行 / 工具执行链） |
| 容器内 agent | P1 的只读面别封掉正常工具用法（工作区其余照常可写）；P4 的看门狗别把仍在跑的长工具判死 |
| 客户端与运维 | P6 新字段不破坏既有快照读取方；P7 的残留台账能被脚本判读而非 grep 日志；P4 收尾不另起一条失败路径 |
| 未来重启 P5 的人 | 「为什么不共享容器」的理由与实测证据在文档里逐条可读，不必重做调研 |

### 事实

1. `tools/sandbox/docker.py::_mount_spec` 返回 `f"{workspace.as_posix()}:/workspace"`（无 `:ro`）；`build_run_argv` 顺序 = `run --rm --pull=never --name … --network …` → `hardening_flags` → 挂载 → `[image, "sh", "-c", command]`；硬化旗标必须在 IMAGE 前；MCP stdio 复用同一 `hardening_flags`。
2. `engine/store.py::RunSnapshot` 现有七字段；`close_stale_running` 在 `:335`；`run_idle_timeout_seconds` / `completion_signal` / `output_tag` 全仓零命中 ⇒ 纯新增配置键（须同步 catalog 白名单/上界表、`.env.example`、`docs/frame/config.md`）。
3. `scripts/verify_baseline.py` / `scripts/quality_gate.py` 存在，`scripts/verify_world.py` 不存在；`docs/sandbox.md` §3.2 派生镜像 `heagent-sandbox:3.11-gates` 已跑通八门，`:218`「每条命令都是一台新的一次性容器」是 P5 反向断言的成文对象。

### 假设

1. 7 条之间除「P7 骨架先落、P2 的消费方后接」外无隐藏耦合，可按执行序单线推进。
2. `engine/ledger.py:264` 的 120s 租约 heartbeat 足以作为 P4 的「有进展」信号，P4 只读复用、不新增心跳通道。
3. 三个新键默认值（`0` / 关 / 关）即「不配置 = 逐字旧行为」，不需要迁移脚本或兼容分支。

### 7 条达成后的世界

| 项 | 达成后 |
| --- | --- |
| P1 | 容器内 `.git` 危险元数据写不动、工作区其余照常可写 ⇒ 「诱导容器改 git 配置」这条路消失 |
| P6 | 每条 run 快照直接可读 `commits` / `dirty_files` ⇒ 复盘不必猜当时的代码状态 |
| P7 | 有了体检脚本：四子命令自证环境，`ledger` 对残留给 CLEAN / LEAK / UNVERIFIABLE 并可退出码判读 |
| P2 | 开启后终态回答带可解析结构化 JSON，不合规只在同一 run 内重问 |
| P3 | 开启后结尾段命中完成标记即短路迭代（默认关 ⇒ 零变化） |
| P4 | 无进展超阈值按**既有**失败收尾落 FAILED，长工具不误杀；挂死不再只能等 6h |
| P5 | 文档留下「不共享容器」的取舍 + 一条派生镜像实测记录 |

## 验收标准

| 编号 | 归属 | 判据形态（可观察结论） |
| --- | --- | --- |
| AC1 | P1 | 容器内对 `.git` 危险元数据（hooks / config 一类）的写入被内核拒绝，宿主侧对应文件内容与 mtime 未变 |
| AC2 | P1 | 工作区其余路径在容器内仍可写（正常工具写文件成功），只读面不扩大到整个挂载面 |
| AC3 | P1 | 非 git 工作区（无 `.git`）启动容器不报错，argv 里不出现指向不存在路径的只读挂载项 |
| AC4 | P1 | argv 结构不回退：硬化旗标仍在 IMAGE 之前、挂载项与命令段相对位置不变；MCP stdio 路径同样带上只读面 |
| AC5 | P1 | 真容器 integration 在 docker 不可用时显性 skip（可辨认），不得静默通过 |
| AC6 | P6 | 终态快照可读到 `commits` / `dirty_files`；**旧快照（不含这两键）仍能反序列化**，缺键取确定性默认而非报错 |
| AC7 | P6 | 非 git 工作区或 git 采集失败/超时时写确定性空值且 run 不因此失败；超时口径与既有 120s 常量一致 |
| AC8 | P7 | `scripts/verify_world.py` 四子命令分发正确；`ledger` 三档退出码 **0 CLEAN / 1 LEAK / 2 UNVERIFIABLE**，证据不可得落 2、不误报 1 |
| AC9 | P2 | 开启 `output_tag` 时终态回答可被消费方（`verify_world.py ledger`）解析出结构化 JSON 并通过 schema 校验；不合规同 run 内重问，run 仍交付答案 |
| AC10 | P2 | 默认关时对 provider 调用序列零影响（次数、请求内容一致；无额外调用、无注入提示） |
| AC11 | P3 | 默认关时迭代数与终态逐字同旧行为；开启时结尾段命中即短路后续迭代，未命中照常跑满 |
| AC12 | P4 | `run_idle_timeout_seconds=0`（默认）时无看门狗定时器、无新增日志行；>0 超阈值落 **FAILED**、错误具名、走既有失败收尾（不新增收尾分支） |
| AC13 | P4 | 有在途工具（120s 租约持续续租）期间不判超时（长工具不误杀）；`run_stale_idle_hours=6.0` 陈旧判据口径不变 |
| AC14 | P5 | 反向断言全绿：`build_run_argv` 输出逐字节不变、无新增档位/共享容器参数、`docs/sandbox.md` 相关口径逐字未改；并有一条派生镜像实测记录入文档 |
| AC15 | R8 | 方案文档计数订正为「7 条 / S=3·M=2·M–L=1·L=1」，无「八条 / S×3·M×4·L×1」残留、规模标注自洽 |
| AC16 | P2/P3/P4 公共 | 三个新键同批完成五处落点（`config/__init__.py`、catalog `groups`、catalog `guards`、`.env.example`、`docs/frame/config.md`），配置目录守卫判据全绿 |

## 工作拆分建议（story 粒度，不落票树）

| 拟名 | 采纳项 | 依赖 | 风险 | 主要写集 |
| --- | --- | --- | --- | --- |
| `r8-count-fix` | R8 | — | 低：计数与规模分布两处字面须同步 | `todo/solutions/T-20261130-5_外部参考借鉴清单.md` |
| `p1-mount-spec-ro` | P1 | — | 低：`:ro` 拼在 POSIX 化后路径上（Windows 反斜杠会破挂载语法） | `src/heagent/tools/sandbox/docker.py` |
| `p1-argv-wire` | P1 | `p1-mount-spec-ro` | 中：硬化旗标仍在 IMAGE 前、挂载点顺序不动、MCP stdio 同源复用 | 同上 |
| `p1-unit-tests` | P1 | `p1-argv-wire` | 低：非 git / 无 `.git` 各一例 | `tests/test_sandbox_docker.py` |
| `p1-docker-integration` | P1 | `p1-argv-wire` | 中：依赖宿主 docker，缺 docker 必须显性 skip | `tests/test_sandbox_docker_integration.py` |
| `p6-snapshot-fields` | P6 | — | 中：旧快照反序列化必须仍通过（缺键取默认，不能标必填） | `src/heagent/engine/store.py` |
| `p6-git-collect` | P6 | `p6-snapshot-fields` | 中：**engine 不得导入 `goal/worktree.py`**（依赖方向），engine 侧自建只读实现、超时对齐 120s | `src/heagent/engine/store.py`、`src/heagent/engine/worktree_state.py`（建议新文件） |
| `p6-tests` | P6 | `p6-git-collect` | 低：含非 git 与旧快照两例 | `tests/test_run_commits.py` |
| `p7-verify-world-skeleton` | P7 | — | 低：四子命令分发 + `--json`，先不自判业务 | `scripts/verify_world.py` |
| `p7-ledger-tiers` | P7 | `p7-verify-world-skeleton` | 中：三档退出码语义不可混（2 不得退化成 1 或 0） | 同上 |
| `p7-tests` | P7 | `p7-ledger-tiers` | 中：需在无 docker 环境构造 UNVERIFIABLE 分支 | `tests/test_verify_world.py` |
| `p2-config-key` | P2 | — | 低：默认关 + 五处落点同批 | `src/heagent/config/__init__.py`、`config/catalog/{groups,guards}.py`、`.env.example`、`docs/frame/config.md` |
| `p2-tag-contract` | P2 | `p2-config-key` | 中：重问必须留在同一条 run 内、次数有上界 | `src/heagent/agent/output_contract.py`（新）、`src/heagent/agent/run_lifecycle.py` |
| `p2-consumer-wire` | P2 | `p2-tag-contract`、`p7-ledger-tiers` | 中：消费方读不到时须显性 UNVERIFIABLE 而非当 CLEAN | `scripts/verify_world.py`、`tests/test_output_contract.py` |
| `p3-completion-signal` | P3 | — | 低：默认关 + 五处落点；能力储备不接线 | 同 `p2-config-key` 五处 + 测试 |
| `p3-short-circuit` | P3 | `p3-completion-signal` | 中：只短路后续迭代，不改写终态答案与快照字段 | `src/heagent/agent/run_lifecycle.py`、`tests/test_completion_signal.py` |
| `p4-idle-signal` | P4 | — | 中：只读复用 120s 租约，不改续租语义 | `src/heagent/agent/run_lifecycle.py`、`src/heagent/engine/ledger.py` |
| `p4-watchdog` | P4 | `p4-idle-signal` | 高：必须走**既有**失败收尾，6h 兜底不受影响 | `src/heagent/agent/run_lifecycle.py`、`tests/test_run_idle_watchdog.py` |
| `p5-tradeoff-doc` | P5 | `p1-docker-integration`（取证来源） | 低：只加文档不碰 argv；反向断言与 P1 共用测试文件 | `docs/sandbox.md`、`tests/test_sandbox_docker.py` |

## 分批可行性

| 并行组 | 成员 | 说明 |
| --- | --- | --- |
| A「容器 argv 面」 | `p1-mount-spec-ro` → `p1-argv-wire` → {`p1-unit-tests`, `p1-docker-integration`} | 头两步同文件必串行；两个测试文件不相交可并行 |
| B「快照 + 配置面」 | `p6-snapshot-fields` → `p6-git-collect` → `p6-tests`；`p2-config-key` / `p3-completion-signal` / `p4-idle-signal` 同批 | 两条子链写集不相交（`engine/` vs `config/`）可并行；三个配置键**必须同批**（同改白名单字面），否则守卫判据连红两次 |
| C「脚本面」 | `p7-verify-world-skeleton` → `p7-ledger-tiers` → `p7-tests` → `p2-consumer-wire` | 全串行；`p2-consumer-wire` 必须晚于 `p7-ledger-tiers` |
| D「文档 + 订正」 | `r8-count-fix`、`p5-tradeoff-doc` | 与 A/B/C 不相交，可全程并行；P5 实测取证等 `p1-docker-integration` |

**必须串行的硬点**：同文件 —— `tools/sandbox/docker.py`（P1 两步）、`engine/store.py`（P6 两步）、`scripts/verify_world.py`（P7 两步 + P2 消费方）、`agent/run_lifecycle.py`（P2 重问 / P3 短路 / P4 失败收尾三处同文件）、`config/__init__.py`（三个新键）、`tests/test_sandbox_docker.py`（P1 单测 + P5 反向断言）；同收尾路径 —— P6 → P2 → P3 → P4 顺序；带真容器 / 真 process 的门 —— `p1-docker-integration`、`p7-tests` 的残留判读、`p5-tradeoff-doc` 的派生镜像实测，同时段只跑一个。

## 开放问题

| # | 待裁点 | 默认处置 |
| --- | --- | --- |
| 1 | P6 采集面：全仓 `git log` 近 N 条 vs 仅 HEAD + 分支；失败写空还是 `null` + 错误串 | 仅记 HEAD 短 hash + 分支 + 脏文件路径（上限 50，超限标 `truncated`）；失败写空列表 + 不阻断 run |
| 2 | P4「无进展」定义：只看工具在途心跳还是也看 provider 流式增量 | 取宽松者：有在途工具以租约续租为准，无在途工具以「距上次事件」为准；provider 等超时交既有路径 |
| 3 | P2 的 schema 从哪来 | 内置固定（`tag` + `payload` 两键），不开放自定义，避免再长配置面 |
| 4 | P3 完成标记是固定字面还是可配正则 | 固定字面（结尾段独立一行），`completion_signal` 只作开关 |
| 5 | P7 两档同现（有残留证据但无 docker）给 1 还是 2 | 证据不可得优先 ⇒ exit 2，同时并列残留证据供人判读 |
| 6 | R8 订正范围 | 本轮只订正计数与规模分布；P5 相关表述待 `p5-tradeoff-doc` 落地后一并回写 |
