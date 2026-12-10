# 架构 spine · 外部参考借鉴：sandcastle 采纳项落地（P1–P7）

- goal：`docs/Goal-6` ｜ Step 05 产出 ｜ 2026-12-10
- 采纳方式：E84–E87 四个 epic 把本文件记进 `sources:`；spine 不改任何 epic 的 `Done when`
- 宿主订正记录（相对 Step 05 子会话初稿）：① 脚本子命令按方案文档 = `create / doctor / ledger / cleanup`（不是 `world/env/all`）；② 配置键按 Step 03 决定取 4 个（P2 的 schema 内置固定，不开放自定义）；③ 计数订正的对象是**方案文档**（`todo/solutions/T-20261130-5_外部参考借鉴清单.md`），不是 `_bmad-output` 台账。

## 决策（AD-84-1 … AD-84-9）

### AD-84-1 P1 只读挂载的注入点
- **决策**：新纯函数 `_git_metadata_mounts(workspace: Path) -> list[list[str]]` 住 `tools/sandbox/docker.py`，是「git 元数据只读挂载清单」的**单处决定点**，每个内层元素是一条完整 argv 片段（如 `["-v", "C:/repo/.git/config:/workspace/.git/config:ro"]`）；`build_run_argv` 在 workspace 挂载之后、IMAGE 之前追加；`tools/mcp/stdio_sandbox.py` 复用同一函数，**不复制清单**。
- **理由**：清单分叉会让工具沙箱与 MCP stdio 的 git 行为不一致；`-v` 必须排在 IMAGE 之前（IMAGE 之后全进容器命令）。
- **影响面**：`tools/sandbox/docker.py`（新增函数 + 一处插入）、`tools/mcp/stdio_sandbox.py`（改调用）；`build_run_argv` 签名与调用点不变。
- **谁守着**：`tests/test_sandbox_docker.py` 的 argv 索引断言（所有 `-v` 索引 < IMAGE 索引）+ 清单集合断言；`tests/test_architecture_contracts.py` 保 `tools/mcp` ↔ `tools/sandbox` 同层引用合法。

### AD-84-2 只读清单的边界
- **决策**：只列「决定 git 会执行什么」的元数据 —— `.git/config`、`.git/config.worktree`、`.git/hooks`、`.git/info`、`.git/commondir`、`.git/worktrees/*/{config.worktree,gitdir,commondir}`；**路径不存在则跳过**（不 mkdir / 不 touch）；宿主段 `Path.as_posix()`，`:ro` 单处拼一次；**不挂整个 `.git`**。
- **理由**：全量只读会让容器内 `git status`（写 `index.lock`）、`git worktree add`、`refs/objects` 写入全失效 ⇒ P1 变成「容器里 git 不可用」。
- **影响面**：容器内读配置/hook 正常；写 index/refs/objects 仍可用。
- **谁守着**：argv 断言「git 只读路径 ⊆ 白名单」+「不出现 `/workspace/.git:/workspace/.git:ro` 整目录项」；`git worktree add` 可用靠宿主冒烟。

### AD-84-3 P6 采集层归属
- **决策**：新建 `engine/vcs_state.py`（无隐藏状态、幂等、一次性只读 `git` subprocess，超时常量自持 `_VCS_TIMEOUT_SECONDS = 120.0`，不入配置）；`engine/` **不得导入** `agent/` 或 `goal/worktree.py`。`RunSnapshot` 新增 `commits: list[str] = []`、`dirty_files: int | None = None`、`base_head: str | None = None`，全部带默认值。
- **理由**：采集在 run 收尾（`agent/run_persist.py`）被调用 ⇒ 必须在 agent 的下层；三字段全默认 ⇒ 旧七字段快照仍可 `model_validate`。`dirty_files=None`（未采集/非 git）与 `0`（干净）语义分开。
- **影响面**：`engine/store.py`、`agent/run_persist.py`；配置面零新增键。
- **谁守着**：`tests/test_architecture_contracts.py`（engine ↛ agent/goal）+ `tests/test_run_commits.py` 的旧快照用例。

### AD-84-4 P7 脚本边界
- **决策**：`scripts/verify_world.py` 四子命令 `create / doctor / ledger / cleanup`；退出码 **0 CLEAN / 1 LEAK / 2 UNVERIFIABLE**；world 根 `<data_root>/tmp/verify/<run_id>/`（**不在容器挂载面内**）；复用 `verify_baseline.py` 的 `VERDICT` 词汇并新增 `LEAK`；`~/.heagent` 真实数据根靠 `HEAGENT_HOME` 密封（脚本内**不得** `from heagent.config import GLOBAL_CONFIG_DIR`——import 期常量，env 改不到）；`ledger` 只比对本 world 声明过的路径；**不跑真 provider**。
- **理由**：「测不了」必须是一等结论（exit 2）而不是失败；world 放在容器不可见面才能区分「写进世界」与「写进宿主」。
- **影响面**：新增脚本（不入 `heagent/cli/`，不触发 `cli/*.py` 白名单）。
- **谁守着**：`tests/test_verify_world.py`（三档码值互斥）+ 脚本头注释声明与 `verify_baseline.py` 的分工。

### AD-84-5 P2 契约层归属
- **决策**：`agent/output_contract.py` 纯函数 `extract_tagged_json(text, tag) -> dict | None`；schema **内置固定**（`{tag: str, payload: object}`，不开放自定义）；重问在**同一 run 内**追加一条 user 纠正消息（不做 session resume、**不用** provider `response_format`）；结果落 `RunSnapshot.structured_output: dict | None`；`output_tag` 默认空 = 关。
- **理由**：provider 矩阵对 `response_format` 支持不一；tagged text 在所有 provider 上等价；同 run 内纠正不触碰「续跑不拥有会话」的不变量。
- **影响面**：`agent/` 新文件（独立小模块）；`RunSnapshot` 加一个可空字段；唯一消费方 = `verify_world.py ledger`。
- **谁守着**：`tests/test_output_contract.py`（7 例 + 关闭档零额外调用）+ `tests/test_config_catalog.py` 字面同步。

### AD-84-6 P3 判定位置
- **决策**：只看最后一条 assistant 文本**结尾段（最后 200 字符）**是否含 `completion_signal` 配置的标记；命中即走既有 `finish_run` 并写 `RunContext.metadata["completion_signal"]`；标记默认空串 ⇒ **不扫描**。判定函数 `detect_marker(text, markers)` 与 P2 同住 `agent/output_contract.py`（同源：文本 → 信号）。
- **理由**：结尾段限定防「计划里提到标记」误判；不新增第五条收尾通道，标记只是证据。
- **影响面**：`agent/run_lifecycle.py` 在 `finish_run` 前取一次最后 assistant 文本；`metadata` 多一个可选键（无 schema 迁移）。
- **谁守着**：`tests/test_completion_signal.py`（命中 / 中段不触发 / 关闭不扫描 / 关闭档逐迭代不变）。

### AD-84-7 P4 与既有三层超时（一张表，不新增第四套语义）

| 层 | 谁判 | 判什么 | 默认值 | 失败后状态 |
| --- | --- | --- | --- | --- |
| 陈旧兜底 | `engine/store.py::close_stale_running` | 快照 `updated_at` ≥ `run_stale_idle_hours` 且无 `.alive` 心跳 | 6.0 h | 只写 FAILED，不推 `updated_at` |
| 跨进程租约 | `engine/ledger.py::heartbeat(lease_seconds=120)` | 占位持有者是否仍心跳 | 120 s | 租约过期⇒他方可取，不改 run 状态 |
| 单次工具 | 工具自身 timeout | 一次工具调用墙钟 | 工具自持 | 结果转错误文本回注，run 继续 |
| run 内看门狗（P4） | `agent/run_lifecycle.py` 起的 asyncio 任务 | 「无进度」间隔（最近一次进度点至今；进度点含工具调用开始 / 工具结果 / 流式 chunk / 每轮 LLM 调用前） | `run_idle_timeout_seconds=0`（关） | 走既有 `on_run_failed`，文本 `idle timeout after <N>s (no progress)` |

- **理由**：四者判的对象不同但共用「谁能改状态」这条线；排成一张表后新增阈值必须先回答「属哪一格」。秒级看门狗与小时级陈旧兜底时间尺度天然分离。
- **影响面**：`agent/run_lifecycle.py`（起/停任务 + `finally` 取消）、配置一键五处落点。
- **谁守着**：`tests/test_run_idle_watchdog.py`（挂死档 FAILED + 长工具不误杀 + 关闭档零任务零告警 + 6h 口径不变）；logger 名沿用 `heagent.agent.run_lifecycle`。

### AD-84-8 默认关的等价性契约
- **决策**：新增 4 个配置键，默认值共同构成「不配置 = 逐字旧行为」：`output_tag=""`（关）、`output_max_retries=1`、`completion_signal=""`（关）、`run_idle_timeout_seconds=0.0`（关）。回归判据分两组：
  - **A 组（默认关闭型）**：零额外 provider 调用（`provider_call_completed` 计数与旧基线相等）、零追加消息、零看门狗任务、零额外日志行。
  - **B 组（P6 不属默认关）**：非 git 工作区 **0 次** spawn（先判 `.git` 存在性）；git 工作区 **≤ 3 次** spawn 且受 120s 常量约束。
- **理由**：把 P6 混进「关闭档零子进程」会得出互斥的假判据。
- **影响面**：配置面五处（`config/__init__.py`、`catalog/groups.py`、`catalog/guards.py`、`.env.example`、`docs/frame/config.md`）+ `tests/test_config_catalog.py` 两处字面。
- **谁守着**：A/B 两组回归判据 + catalog 双向相等。

### AD-84-9 P5 的维护性决定
- **决策**：**不实现** `per_run` 共享/常驻容器；把「再评估条件」写进 `docs/sandbox.md`（镜像层数 / 构建时间 / 冷启动三项阈值），判据放**反向断言**（固定输入下 `build_run_argv` 输出与基线逐字节相等、无新增开关参数、`SANDBOX_BACKEND` 无新增档位）。
- **理由**：常驻容器会把「一条命令一个 `--rm` 容器」变成跨命令复用，直接冲击 AD-84-2 的只读元数据挂载与 AD-84-7 的租约语义；收益仅冷启动。
- **影响面**：零代码改动；文档一条 + 一条反向判据。
- **谁守着**：argv 逐字节相等断言（=`不实现` 的机器证据）；文档条目存在性由 `tests/test_docs_links.py` 兜住。

## 接口形状

| 模块 | 允许导入 | 禁止 |
| --- | --- | --- |
| `tools/sandbox/docker.py`（改） | stdlib | 运行栈 / 入口层 |
| `tools/mcp/stdio_sandbox.py`（改） | 同层 `tools.sandbox.*` | 运行栈 |
| `engine/vcs_state.py`（新） | stdlib（+ `pub`） | `agent/`、`goal/`、`cli/` |
| `agent/output_contract.py`（新） | stdlib、`pub` | `cli/`、`goal/` |
| `scripts/verify_world.py`（新） | stdlib + 读 `engine.store` 快照 | 不经 `heagent/cli/` |

```
# tools/sandbox/docker.py
_git_metadata_mounts(workspace: Path) -> list[list[str]]
    # 内层元素 = 完整 argv 片段 ["-v", "<posix host>:<posix container>:ro"]
    # 不存在/不可读的条目直接不产出；单条异常只跳过该条，不抛
build_run_argv(...) -> list[str]
    # 签名不变；顺序：run --rm --pull=never --name … --network … → hardening_flags
    #   → -v <workspace> → [-v <git:ro>…] → IMAGE → sh -c <command>

# tools/mcp/stdio_sandbox.py：复用 _git_metadata_mounts，不复制清单、不加参数

# engine/vcs_state.py
@dataclass(frozen=True)
class VcsState:
    commits: list[str]
    dirty_files: int | None      # None=未采集/非 git；0=采集成功且干净
    base_head: str | None
_VCS_TIMEOUT_SECONDS = 120.0
collect_vcs_state(root: Path, *, timeout_seconds: float = _VCS_TIMEOUT_SECONDS) -> VcsState
    # 非 git（root/.git 不存在）⇒ 不 spawn，直接空 VcsState（不打 WARNING）
    # TimeoutExpired / OSError / 非零退出 ⇒ 空值 + WARNING vcs_state event=collect_failed reason=…
    # timeout_seconds <= 0 ⇒ ValueError（fail-loud）

# agent/output_contract.py
_MARKER_TAIL_CHARS = 200
extract_tagged_json(text: str, tag: str) -> dict | None   # 不抛；缺失/坏 JSON ⇒ None
validate_payload(payload: dict) -> list[str]              # 内置固定 schema；返回问题清单，空 = 合规
detect_marker(text: str, marker: str) -> str | None        # 只看 text[-200:]；marker 空 ⇒ 立即 None

# engine/store.py::RunSnapshot 新字段（全带默认值）
commits: list[str] = []
dirty_files: int | None = None
base_head: str | None = None
structured_output: dict | None = None

# scripts/verify_world.py（argparse 子命令在前）
verify_world.py create  --run-id <id> [--json]
verify_world.py doctor            [--json]
verify_world.py ledger  --run-id <id> [--json]
verify_world.py cleanup --run-id <id> [--json]
    # 退出码：0 CLEAN / 1 LEAK / 2 UNVERIFIABLE；公共输出 {"verdict": …, "world_root": …, "checks": [...]}

# config/__init__.py::Settings 新键
output_tag: str = ""                  # ""=关；非空=开启结构化输出契约
output_max_retries: int = 1           # 同 run 内重问预算
completion_signal: str = ""           # ""=关；非空=完成标记字面
run_idle_timeout_seconds: float = 0.0 # 0=不起看门狗
```

## 不变量（INV-1 … INV-6）

- **INV-1 argv 顺序**：所有硬化旗标与所有 `-v` 的索引必须小于 IMAGE 索引；workspace 挂载在 git 只读挂载之前。守者：`tests/test_sandbox_docker.py` 的索引断言。
- **INV-2 依赖方向**：`engine/vcs_state.py` 只 import stdlib（+`pub`）；engine 不 import `agent/`、`goal/`；`agent/output_contract.py` 不 import `cli/`。守者：`pytest tests/test_architecture_contracts.py`。
- **INV-3 旧快照可反序列化**：仅含原七字段的 run JSON 必须 `model_validate` 成功、新字段取默认；新字段一律不得为 required。守者：`tests/test_run_commits.py` 的旧快照用例。
- **INV-4 默认关零副作用**：四个新键默认时无额外 provider 调用 / 无追加消息 / 无看门狗任务 / 无额外日志行。守者：AD-84-8 A 组判据。
- **INV-5 `.git` 非全量只读**：git 只读挂载集合 ⊆ AD-84-2 白名单，且不得出现整目录 `.git:ro` 项。守者：argv 集合断言 + `git worktree add` 可用冒烟。
- **INV-6 `verify_world` 三档互斥**：任一段 LEAK ⇒ 1；否则任一段 UNVERIFIABLE ⇒ 2；否则 0。「实证问题」不得被「测不了」掩盖，反之亦然。守者：`tests/test_verify_world.py` 三档码值断言。

## 失败处理

- **P1**：① 挂载源不存在 ⇒ 跳过该条、不造文件；② Windows 冒号歧义 ⇒ 一律 `as_posix()`、内侧固定 POSIX、`:ro` 单处拼一次，断言每个 spec 恰好一个 `:ro` 结尾；③ `workspace/.git` 是**文件**（worktree / submodule 指针）⇒ 元数据在 workspace 外，本机制不覆盖：不追加 git 只读挂载 + 一条 INFO，并在 `_bmad-output/open-items.md` 记 A 号（取号 = 全台账 max+1）。
- **P6**：① git 缺失 / 超时 / 非零退出 ⇒ 空 `VcsState` + WARNING `vcs_state event=collect_failed reason=timeout|no_git|error`，收尾不阻断；② 非 git ⇒ 先判 `.git` 存在性，0 次 spawn，不打 WARNING；③ 采集期世界被并发改写 ⇒ 接受不一致（快照语义），不加锁。
- **P7**：① 无 docker CLI ⇒ UNVERIFIABLE(2)，不得报 LEAK；② 无 provider key ⇒ UNVERIFIABLE(2)（设计内结论）；③ 世界被写脏 ⇒ LEAK(1) 且逐条给 `{path, reason}`；④ `HEAGENT_HOME` 未密封 ⇒ 拒绝运行（2 + 明确文案）。
- **P2**：① 有标签但 JSON 坏 ⇒ 视为未产出，进重问（≤ `output_max_retries`）；耗尽 ⇒ `structured_output=None` + WARNING，run 正常收尾；② schema 不符 ⇒ 纠正消息只带逐条问题；③ 下游见 `None` ⇒ ledger 判 UNVERIFIABLE，不判 LEAK。
- **P3**：① 标记在中段 ⇒ 不命中、不告警；② 命中但仍有未完成工具调用 ⇒ 不改道，仍走既有 `finish_run`；③ 命中后 run 仍失败 ⇒ `metadata` 保留标记，供 ledger 区分「自称完成 vs 实际失败」。
- **P4**：① 阈值 < 长工具静默 ⇒ 必然误杀，口径写进 `docs/frame/config.md`（阈值 ≥ 最长静默工具的两倍），刷新点必须含「工具调用开始」；② 与用户 cancel 竞态 ⇒ 都走既有收尾，`finish_run` 幂等兜住；③ 任务泄漏 ⇒ `finally` 里 cancel + `gather(return_exceptions=True)`，判据 = 结束后 `asyncio.all_tasks()` 无残留。

## 刻意留开（deliberately open）

1. `commits` 的粒度与条数上限（`base_head..HEAD` 全量 vs 最近 N 条、是否 first-parent）——**Step 06 票面**钉字面。
2. `ledger` 的声明写集格式（字段名、路径规范化：相对/绝对、大小写、Windows 分隔符）——**Step 06 票面**钉进 P2 的 payload 契约。
3. `run_idle_timeout_seconds` 的推荐值——**用户裁决**（默认 0 是硬约束，推荐值属运维面）。
4. 看门狗「进度点」的完整清单——**实现期实测**收敛（流式 delta 与长工具静默只能实测）。
5. `world` 段如何区分「容器写的」与「宿主同时写的」——**实现期实测**（时间戳 + 台账双证可信度要在真容器量一次）。

## 采纳面

| epic | 采纳的 AD / INV | `sources:` 追加 |
| --- | --- | --- |
| E84（P1 + 计数订正） | AD-84-1、AD-84-2、AD-84-8(B)、INV-1、INV-5 | `docs/Goal-6/architecture-sandcastle-adoption/architecture-sandcastle-adoption.md` |
| E85（P6 + P7） | AD-84-3、AD-84-4、INV-3、INV-6 | 同上 |
| E86（P2 + P3 + P4） | AD-84-5、AD-84-6、AD-84-7、AD-84-8(A)、INV-4 | 同上 |
| E87（P5 取舍） | AD-84-9 | 同上 |

两条补充：① spine 不改任何 epic 的 `Done when`；若某条 AD 与 `Done when` 实质冲突，处置是回 Step 04 重写该句，不在票面就地放宽判据。② 计数订正的对象是**方案文档正文**（`todo/solutions/T-20261130-5_外部参考借鉴清单.md`），判据 = 该文件不再出现「八条 / 8 条」与「S×3 / M×4 / L×1」。
