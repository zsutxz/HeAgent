# 沙箱机制导读

> **定位**：导读，不是权威。运行行为以 `src/` 为准；架构权威在
> [`架构总纲`](../architecture/README.md)（DockerRunner 段、已知缺口）；配置表在 [`architecture/config.md`](../architecture/config.md)（`sandbox_*` 键）。
> 本文补三件 `架构总纲` 未成篇的内容：**端到端调用链**、**四档后端的行为差异**、
> **`container` 档（2026-10-21）相对旧形态的变化**。
>
> **维护触发**：改沙箱后端、档位分级、容器旗标、会话目录约定时同步本文。

## 0. 一句话结论

- HeAgent 的「沙箱」= **`shell` 工具的一个可替换执行后端**（`CommandRunner`）。
- 默认后端 = `PassthroughRunner`：直接 `create_subprocess`，**零隔离**。
- 要真隔离必须换后端：`firejail`（本机 namespace，Linux/macOS）或 `docker`（每命令一次性容器）。
- **所有后端都只覆盖 `shell` 路径**——文件工具、HTTP 工具、MCP 子进程都不在其中。
- 安全口径（三层非边界 / OS 级沙箱兜底 / 本地与对外两种模式 / 端点可见性）见同目录 [`架构总纲`](../architecture/README.md) 的「安全口径（canonical）」（§4.18）；本文件不重复论证。

## 1. 端到端调用链

```
LLM tool_call(shell)
   │
   ▼
AgentLoop
   │
   ▼
ToolExecutor.execute(call, verdict, guard, handler, run_context)
   │  ├─ PolicyEngine.evaluate() → PolicyVerdict.mode
   │  │     DIRECT / SANDBOX_REQUIRED / APPROVAL_REQUIRED / BLOCKED
   │  ▼
   ├─ _dispatch()  四路分发
   │     SANDBOX_REQUIRED ↓
   │
  ▼
_execute_in_sandbox()
   ① 二次授权复核  _sandbox_granted(call, run_context, verdict)
   ② SafetyGuard.check()
   ③ execute_in_sandbox(profile, handler, run_context)   ← 默认可被覆写
        bind_command_runner(runner)        # contextvar 注入
        bind_sandbox_profile(profile)
        bind_sandbox_workspace(dir)        # 仅 FR-1 开关开启时
        │
        ▼
    handler = tools/builtins/shell.py::shell()
        session = get_sandbox_session()              # 会话优先（B1 成文）
        有会话 → SandboxSession.run(cmd)   # runner 构造期注入；包 cd + marker + rc 回填
        无会话 → CommandRunner.run(cmd, timeout)  # 全局 runner 兜底
        │
        ▼
    PassthroughRunner / FirejailBackend / WinJobBackend / DockerRunner
        │
        ▼
    ToolResult(content="exit_code=…\nstdout:…\nstderr:…")
```

关键缝（monkeypatch 与测试的落点）：

| 缝 | 位置 |
| --- | --- |
| 策略裁决 | `engine/policy.py::PolicyEngine.evaluate` |
| 四路分发 | `engine/executor.py::ToolExecutor._dispatch` |
| 沙箱执行（可被库消费者覆写） | `engine/executor.py::ToolExecutor.execute_in_sandbox` |
| 后端注入 | `tools/sandbox/process.py::bind_command_runner` 等 `RuntimeSlot` |
| handler 取后端 | `tools/builtins/shell.py::shell` → `get_command_runner()` |
| 后端实现 | `tools/sandbox/{process,firejail,winjob,docker}.py` |

## 2. 四个决定点（谁决定「走不走沙箱」）

1. **策略**（`PolicyEngine`）
   - `sandbox_tools`：哪些工具名走沙箱；`sandbox_profiles`：工具 → profile 名映射；
   - `sandbox_mcp_tools`：MCP 工具是否走 `__mcp__` profile；
   - `sandbox_mode`：`read-only`（非只读工具一律 BLOCKED，fail-closed）/ `workspace-write`（默认）/ `danger-full-access`（跳过围栏与凭证 deny）。
2. **授权**（`EngineContainer.create_run_context`）
   - **仅在 `sandbox_runner is not None` 时**才把 `sandboxed_tools` 写进 run metadata；
   - 后端缺席（passthrough）不写 ⇒ 策略要求沙箱时按「未授权即拒绝」处理，**不伪造已在沙箱里跑**。
3. **强制**（`Settings.sandbox_enforce`，默认 True）
   - 探测到真实后端时自动把 `shell` 加进 `policy.sandbox_tools` 并授权本 run；
   - 无真实后端时零行为变更。
4. **装配事实**（`SandboxDecision`）
   - 装配期（`EngineContainer.default`）算好 `requested_backend` / `effective_backend` /
     `filesystem_isolation` / `network_isolation` / `reason`，写入 run metadata；
   - `effective_backend` 是**能力探测结果**，不是用户要求的字符串：请求 `docker` 但 daemon 不可达 ⇒
     降级 `passthrough` 且 `reason` 如实标注。

## 3. 四档后端

`SandboxTier` 强度序：`passthrough`(0) < `job`(1) < `firejail`(2) < `container`(3)。

| 档 | 实现 | 文件系统隔离 | 网络隔离 | 资源限额 | 平台 |
| --- | --- | --- | --- | --- | --- |
| `passthrough` | `PassthroughRunner` | 无 | 无 | 无 | 全平台 |
| `job` | `WinJobBackend` | 无（仅目录约定作 cwd） | 无 | Job Object（内存 / CPU 时间 / 进程数） | Windows |
| `firejail` | `FirejailBackend` | `--private=<ws>` | `--net=none`（`SANDBOX_NETWORK=False`） | `--rlimit-as` / `--rlimit-cpu` / `--rlimit-nproc` | Linux/macOS |
| `container` | `DockerRunner` | 仅挂 workspace → `/workspace` | `--network=none`（`SANDBOX_NETWORK=True` 才 bridge） | `--memory` / `--pids-limit`（`cpu_seconds` 无诚实映射） | 需 Docker daemon |

`container` 档的硬化与语义（`tools/sandbox/docker.py`）：

- 每命令 `docker run --rm --pull=never --name heagent-<hex>`；
- `--cap-drop=ALL` + `--security-opt no-new-privileges` + `--user sandbox`（非 root）；
- 命令沙箱只注入固定的技能挂载路径，不透传宿主环境变量；
- 资源限额旗标**必须排在 IMAGE 之前**（排在镜像名之后会被 `docker run` 当成容器内命令参数，静默失效）；
- `sandbox_docker_digest` 非空 ⇒ 首 run 前 `docker image inspect` 校验 repo digest，不符显性拒绝；
- 超时 / 取消 ⇒ `docker kill -- <name>` → 校验 `.State.Running` → 仍活着则 `rm -f` 兜底；
- 镜像缺席**不隐式拉取**（`--pull=never`）；镜像内只装 `git` + `ca-certificates`，需要联网的
  `pip install` 会显性失败（D2 的设计立场）。想让容器里能跑门禁，用派生镜像（§3.2）。
- **危险 git 元数据只读覆盖挂载**（AD-84-1 / AD-84-2）：`.git/config`、`.git/config.worktree`、
  `.git/hooks`、`.git/info`、`.git/commondir` 与 `.git/worktrees/*/{config.worktree,gitdir,commondir}`
  以 `:ro` 覆盖挂载注入（宿主路径不存在则跳过、不凭空造文件）；`.git` 其余部分（`index` / `refs` /
  `objects`）**仍可写** ⇒ 容器**就地改这 8 类路径**（写 `core.hooksPath` / `alias.*`、塞 hook）被内核拒，
  而 `git add` / `git commit` / `git worktree add` 不受影响；代价是 `git config --local` /
  `git remote add` / `git submodule add` 也会被拒（都写 `.git/config`，设计如此）。清单单处决定在
  `tools/sandbox/docker.py::_git_metadata_mounts`，MCP stdio 容器复用同一函数（§3.1）。
  **覆盖面边界**（台账 A89 待用户裁决 / A90 目录型已封 / A91 宿主凭证）：① 锁的是「已存在的那 8 类
  路径的**就地**写入」，不锁 `.git` 目录本身——经 rw 的 workspace 挂载改名 / 替换 `.git` 再重建同名目录，
  仍能让宿主 git 执行容器写的 hook（整目录 ro 会让 git 在 `.git/` 根创建的 `index.lock` / `config.lock`
  写不进去 ⇒ 容器内 `git add` / `commit` 必失败；bind mount 无 overlay 语义 ⇒ 归 A89 裁定）；
  ② `.git` **整个不存在**（非 git 工作区、或仓库根指错）时零挂载：容器可经 rw 的 workspace 整份伪造
  `.git/`，宿主此后任何 git 命令都会读它——这是「非 git 工作区 argv 逐字节不变」的代价，别读成「已隔离」；
  ③ `.git` 是**文件**时（linked worktree / submodule 工作树）元数据在 workspace 之外，**零覆盖**
  （每次启动一条 INFO）；④ 宿主 `core.hooksPath` 指向 workspace 内某目录时不在覆盖面；⑤ submodule 的
  `.git/modules/*` 不在白名单；⑥ 受保护项在宿主**不存在**时：**目录型**（`hooks` / `info`）挂**可写**
  `tmpfs` 占位——容器写入落 tmpfs 并随容器销毁、**不落宿主**（A90 目录型已封）；**文件型**（`config` /
  `config.worktree` / `commondir` / `worktrees/*/{config.worktree,gitdir,commondir}`）无等价手段
  （tmpfs 只能挂目录），与 ① 同归 A89 裁定。

协议契约（`contracts.py`，四后端全实现）：`tier` / `available` / `run` / `isolates_network`。
`SandboxTier.can_relax_approval` 仅 `container` 为 True（弱后端不得因档位跳过审批）。

**审批降级接入（期二 D53-2 / Story 53-4，2026-11-03）**：`PolicyEngine` 第 5 步的审批判定
接入该信号——四条全成立才放松：① 工具在 `sandbox_tools` 内且非 MCP（宿主工具与尚未进容器的
MCP stdio 不放松）；② 后端 `tier.can_relax_approval` 为真；③ 后端 `available` 为真（`DockerRunner.tier`
是类属性恒 `container`，降级 Passthrough 时若不看可用性会把宿主裸跑当容器隔离）；④ 读取后端状态
未抛错。放松落 `PolicyVerdict.approval_relaxed=True` + WARNING 留痕，**不**绕过沙箱授权
（`SANDBOX_REQUIRED` 照旧），判据 `tests/test_sandbox_approval_relax.py`。

## 3.1 MCP stdio 进容器（期二 D53-1 / Story 53-5，2026-11-03）

`SANDBOX_BACKEND=docker` 时，`.mcp.json` 里每个 stdio server 都经**同一镜像容器**拉起：

- 形状：把 SDK 的 stdio 子进程换成 **docker CLI** —— `docker run -i --rm --pull=never
  --cap-drop=ALL --security-opt no-new-privileges --user sandbox --network <none|bridge>
  [--memory/--pids-limit] [-e KEY…] [-v <ws>:/workspace -w /workspace]
  [-v <ws>/.git/<项>:/workspace/.git/<项>:ro …] <image> <cmd> <args…>`；
  `-i` 保持 stdin ⇒ 容器内进程的 stdin/stdout 就是 JSON-RPC 管道（**长命双向**，刻意不复用
  `CommandRunner` 的 `sh -c` 短命形状）。实现在 `tools/mcp/stdio_sandbox.py`，接入点
  `client.default_transport_opener(stdio_sandbox=…)`；git 只读片段与 `DockerRunner` **同源**
  （同一函数、同一白名单，见 §3 的覆盖面边界）。
- env：只对 `.mcp.json` 里该 server **显式声明**的 env 名发 `-e KEY`（不带值 ⇒ docker 从 CLI
  进程 env 取值；**值不进 argv**，`ps` 不可见）；宿主其它变量不进容器。
- 降级（用户 2026-11-03 裁定 = **显性降级**）：CLI 缺席 / daemon 不应答 / 探测抛错 ⇒ 仍按原样
  在**宿主**拉起 server，但**每次连接**都打 WARNING，绝不静默假装已隔离（探测本身按 30s TTL 复用）。
- 已知边界：镜像里没有的二进制（典型 `npx` / node）会显性失败——镜像供给属配置面职责；
  容器档仍**不是绝对边界**（宿主内核 / daemon 逃逸面见 §4.18）。判据 `tests/test_mcp_stdio_sandbox.py`；
  整链探针 `scripts/mcp_stdio_container_probe.py`（`--mode fake` 走替身 docker CLI 打通 argv→握手→工具调用；
  `--mode docker` 需在**宿主**跑，容器沙箱内无 docker CLI / socket）。

## 3.2 门禁派生镜像（`Dockerfile.gates`，2026-12-09）

基础镜像刻意只装 `git` + `ca-certificates`，容器又固定 `--network=none` ⇒ **基础镜像**内跑不了
`pytest` / `ruff` / `mypy`（缺包装不上），门禁此前只能在宿主跑。派生镜像在**构建期**（有网）把
`requirements.lock` 装进镜像，运行期仍无网：**隔离语义不变，只换容器内工具链**（与
`sandbox_docker_image` 的「换镜像=换工具链，不改隔离语义」同口径）。

**覆盖面 = Python 三件 + 文档门**：`pytest` / `ruff` / `mypy`，以及 `mkdocs build --strict`
（`mkdocs` / `mkdocstrings[python]` 声明在 `pyproject.toml` 的 `docs` extra，经 lock 进镜像；
构建脚本自检 `mkdocs --version` 验在位）。镜像里没有的只剩非 Python 工具（典型 `npx` / node）。

三件事：

1. **构建（宿主一次）**：`powershell -ExecutionPolicy Bypass -File scripts\build_sandbox_gates.ps1`
   —— 幂等：镜像 label 里记着构建时的 `requirements.lock` 摘要，摘要一致即跳过，**不一致自动重建**
   （lock 改过 / 老镜像没有该 label 都算不一致）；`-Force` 无条件重建。构建后以 `--network=none`
   跑两段自检：① `pytest --version && ruff --version && mypy --version && mkdocs --version`（工具真在镜像里）；
   ② `-v <repo>:/workspace -w /workspace python -c "import heagent"`（挂载 + `PYTHONPATH` 那半边设计）。
   退出码：0 = 就绪 / 1 = 前置或构建失败 / 2 = 自检失败。
   容器内既无 docker CLI 也无 socket，所以构建只能宿主执行，但**只需一次**：容器每次新建、镜像长期复用。
2. **切换**：`.env` 写 `SANDBOX_DOCKER_IMAGE=heagent-sandbox:3.11-gates`，并**清空**
   `SANDBOX_DOCKER_DIGEST`（digest 钉的是旧镜像的 repo digest），改完重启 heagent 进程
   （`get_settings()` 进程级缓存）。**连带面**：这个键同时喂 MCP stdio 容器
   （`cli/console.py` → `StdioSandboxSpec.image`），所以 MCP server 也会跑在 gates 镜像里
   （更大、且多一个 `PYTHONPATH`，无挂载故无实际影响）。
3. **依赖真源 = `requirements.lock`**，不在 Dockerfile 里复制 `pyproject.toml` 的版本窗口
   （复制会让「区间约束」与「镜像里的实际版本」各存一份真相）。`pyproject.toml` 依赖变过 ⇒
   先按 `scripts/lock_requirements.py` 的流程重生成 lock，再重跑构建脚本（摘要比对会自动重建）。

边界与代价：

- 镜像体积约 150MB → 700MB 级，每个容器启动多几百毫秒（估算值，首次构建后以 `docker image ls` 实测为准）。
- 跑全量回归仍受 9p 挂载拖慢（宿主原生约 500s，容器内更久）——门禁**能跑**不等于**快**。
- 源码不进镜像：靠 `ENV PYTHONPATH=/workspace/src` 指向挂载的工作区（构建期源码不在上下文里，
  `pip install -e .` 只会装出空壳）。注意这是**镜像级** ENV：经该镜像跑的每条 shell 命令都带它，不只门禁。
- 镜像里没有的二进制（典型 `npx` / node）仍显性失败——
  镜像供给属配置面职责，本镜像只补 Python 工具链。
- **容器内门禁绿 ≠ 同一份收口证据**：容器跑的是挂载进来的、agent 可写的源码（`tests/conftest.py` 也在其中），
  且无 docker / 无网。2026-12-09 实测容器内 `scripts/quality_gate.py` 八门可全绿（`all gates passed`），
  但它用来缩短迭代回路；收口仍以宿主跑同一脚本为准（~~例外：`mkdocs build --strict` 只能宿主跑，缺 `mkdocstrings`~~ ——
  该结论**已过时**：lock 自 2026-12-10 起含 `mkdocs` / `mkdocstrings` / `mkdocs-autorefs` / `pymdown-extensions`，
  2026-12-11 实测容器内 `mkdocs build --strict` = exit 0 / 0 warning，文档门不再需要宿主）。
- 判据 `tests/test_sandbox_gates_image.py`（文本断言：只从 lock 装、不以 root 收尾、lock 摘要 label 与重建判据、
  自检含挂载 import、失败退出码可分、文档只承诺真能跑的覆盖面）。

### 3.3 P5 取舍：不做「同一 run 内共享一台可写容器」（2026-12-11）

结论先写：**不实现 `per_run` 共享容器**，维持「每条命令一台一次性容器」。下面是实测证据、理由与再评估条件。

**实测（本容器内可测的部分，2026-12-11，镜像 `heagent-sandbox:3.11-gates` / Debian 13 / Python 3.11.18）**

| 判据 | 命令 | 结果 |
| --- | --- | --- |
| 一次性容器口径成立（命令间无残留状态） | 命令 A：`echo x > /tmp/heagent-ephemeral-probe.txt && ls -l /tmp/heagent-ephemeral-probe.txt`；命令 B：`ls -l /tmp/heagent-ephemeral-probe.txt` | A 写出成功（19 B）；**B 报 `No such file or directory`** ⇒ 每条命令 = 一台新容器 |
| **命令 A 装的依赖对命令 B 不可见**（R1 的字面形态） | 命令 A：现造一个零依赖包 + `python -m pip install --no-index --no-build-isolation --no-deps --target /tmp/ephem-lib /tmp/ephem-pkg` + `PYTHONPATH=/tmp/ephem-lib python -c "import ephemmod"`；命令 B：同一条 `PYTHONPATH=… … -c "import ephemmod"` | A：`Successfully installed ephemmod-0.0.0` + `导入成功 VALUE = 42`；**B：`ModuleNotFoundError: No module named 'ephemmod'`，且 `/tmp/ephem-lib` 整个目录都不存在** ⇒ 「装进容器的东西随容器消失」是实测而非推断（无外网也能测：走本地 wheel 目录 + `--no-index`） |
| 镜像内已装依赖时门禁可跑 | `pip list` + 当日实跑 | `pytest 9.2.0` / `ruff 0.16.10` / `mypy 2.3.1` / `mkdocs 1.6.1` / `mkdocstrings 1.0.8` / `bandit 1.9.4` / `coverage 7.18.0` 均在镜像里；`python -m pytest -m "not integration and not benchmark" -q` = **6479 passed, 68 skipped, 1 xfailed**、`ruff check src tests` 通过、`mypy src` 251 files 无问题、`mkdocs build --strict` exit 0、`bandit -r src -ll` 0 Medium 0 High |

**宿主实测（2026-12-11，Windows 宿主 / Docker Desktop；容器内无 docker CLI 也无 socket ⇒ 这三项只能在宿主取）**

| 判据 | 命令 | 实测 |
| --- | --- | --- |
| 镜像规模 | `docker image ls --format '{{.Repository}}:{{.Tag}} {{.Size}}' heagent-sandbox:3.11-gates` | **728 MB** |
| 镜像层数 | `(docker history --no-trunc --format '{{.CreatedBy}}' heagent-sandbox:3.11-gates \| Measure-Object -Line).Lines` | **19 层**（PowerShell 无 `wc`，故取 `.Lines`） |
| 强制重建耗时 | `Measure-Command { powershell -ExecutionPolicy Bypass -File scripts\build_sandbox_gates.ps1 -Force } \| % TotalSeconds` | **3.97 s** |
| 容器冷启动 ×5 | `1..5 \| % { (Measure-Command { docker run --rm --network=none heagent-sandbox:3.11-gates python -c 'pass' }).TotalMilliseconds }` | 350.44 / **356.64** / 356.64 / 364.14 / 375.14 ms ⇒ **中位 356.6 ms**（极差 24.7 ms） |

**重建耗时那一行的口径**：`-Force` 只跳过脚本自己的 staleness 判断，`docker build` **不带 `--no-cache`**
（`scripts/build_sandbox_gates.ps1:86`）⇒ lock 未变时各层全部命中缓存，3.97 s 是「warm 强制重建」；
**含基座拉取与全量装依赖的冷建未单独计量**。下节阈值「重建 ≥ 5 min」指的是冷建，读这一行时别把两个口径混用。

**为什么不做共享容器（理由）**

1. **它会拆掉一次性口径本身**：`docs/guides/sandbox.md` 与 `tests/test_sandbox_gates_image.py`、会话目录（§4）都以
   「命令之间无残留状态」为不变量；共享容器让命令 B 看见命令 A 的半写入（`/tmp`、`site-packages`、进程内存），
   「复现一次失败」这件事从「跑同一条命令」变成「先复现前 N 条命令的历史」。
2. **与只读元数据挂载的前提冲突**：E84 的 8 项 `:ro` 覆盖是**每次 `docker run`** 建立的（`build_run_argv` 的
   `-v …:ro` 片段）；改成 `docker exec` 复用后，「这条命令看到的是哪一份挂载」取决于创建那一台容器的时刻，
   而 `_git_metadata_mounts` 的语义是「按**本次**命令的 workspace 现算」。
3. **租约与孤儿清理语义要重写**：ledger 的 120s 在途租约、`cleanup_orphan_containers.ps1`、`--name heagent-…`
   的一次性命名，全都假设「容器生命周期 ⊆ 一条命令」。共享容器要新增创建/复用/并发归属/超时/孤儿五套逻辑。
4. **收益只有冷启动**：共享容器省下的是每条命令几百毫秒（上表冷启动项实测后才有精确值），
   而代价是 1–3 条新增机制 + 全部 argv 判据重写（`tests/test_sandbox_docker.py` 的 26/27 系列按「一次性 argv」钉死）。
5. **与 A89 的机制上限纠缠**：可写上层的诉求（rename 免疫）一旦立项，会先引入 overlayfs/FUSE，那时「共享容器」
   才有第二个正当理由；现在做等于给一个待裁定项先加实现。

**再评估条件（三项**同时**满足才重开）**

| 项 | 阈值 | 依据 |
| --- | --- | --- |
| 冷启动成本 | 容器启动中位 **≥ 2 s**（实测 **356.6 ms**，2026-12-11） | 低于此值时，一个 run 里 10 条命令只省 ~5s，不值得新增五套生命周期逻辑 |
| 镜像规模/构建成本 | 层数 **≥ 25** 或冷建时间 **≥ 5 min**（实测 **19 层**；warm 强制重建 **3.97 s**，冷建未计量） | 重建变贵 ⇒ 「预热一台容器」的价值上升 |
| 摩擦证据 | 单 run 内 `shell` 调用中位 **≥ 10 次**，且其中 **≥ 50%** 依赖前一条命令留下的环境状态（实测 **中位 23 次** / p90 85 / max 225；381 份 run 快照里 `shell` 占工具调用 **76.3%**（13 070 / 17 127）、单 run ≥10 次的 run 占 69.0% ⇒ **前半已达标**；后半不可机测——一次性容器里状态本就留不住，摩擦表现为「每条命令重建 cwd / 环境」，仍需逐 run 人工抽查） | 只有「一次性口径」成为主要摩擦时才值得推翻它 |

**三项取数后的判定（2026-12-11）**：三项须**同时**满足才重开 —— ① 356.6 ms ≪ 2 s、② 19 层 < 25 且 warm 重建
3.97 s ≪ 5 min ⇒ **①② 均未触发**；③ 仅前半达标、后半待人工抽查 ⇒ **维持不做共享容器**。摩擦项已压在门槛上：
若 ① 或 ② 将来被触发，③ 不再是拦路项。

**判据**：`tests/test_sandbox_docker.py::test_run_argv_is_byte_exact_and_reuses_no_container`（固定输入下 `build_run_argv`
逐字节等于基线、无任何容器复用参数、`src/heagent` 里 `per_run` 零命中）。

## 4. 会话层（与安全无关，但影响可用性）

- `SandboxSession`（`tools/sandbox/session.py`）：同一 run 内跨命令保持 cwd。
  - 包装形态：`cd <cwd> && { cmd; }` → 末尾 marker 行上报 `$PWD` 与真实退出码 → 回填。
  - 支持 `exit N`、含 `cd` 的复合命令；marker 行在返回前被剥离。
- docker 后端走 `_wrap_docker()`：cwd 用**容器侧**路径 `/workspace`（宿主路径在容器内不存在），
  且 `AgentLoop` 会把容器侧路径锚写进系统提示词，否则模型拿宿主路径写命令必然落空。
- 会话目录（FR-1，`SANDBOX_SESSION_WORKSPACE`）：`<workspace 的 data_root>/sandboxes/<run_id>/`
  （`~/.heagent/projects/<slug>/sandboxes/`），幂等创建；`run_id` 非法或目标为符号链接 ⇒ `ValueError`（防路径逃逸锚定）。
  - firejail 作 `--private` 根；winjob 仅作子进程 cwd；docker 作挂载源。
  - 清理：正常结束按 `SANDBOX_SESSION_KEEP` 决定；崩溃遗留由 `housekeeping.prune_sandbox_dirs`
    按 `SANDBOX_DIR_RETENTION_DAYS`（默认 7 天）回收。
- 目录约定**不是**安全边界（`session.py` docstring 明示）。

## 5. `container` 档相对旧形态的变化（2026-10-21）

三个提交：`ea301e7`（新增 DockerRunner）→ `2e6e043`（镜像 + 配置面）→ `03376e0`（硬化、限额、路径锚）。

| 项 | 之前 | 现在 |
| --- | --- | --- |
| 最高档 | `firejail`(2) | `container`(3) = `DockerRunner` |
| 启用方式 | `passthrough` / `firejail` / `winjob` | 多一个 `--sandbox docker` / `SANDBOX_BACKEND=docker` |
| 隔离单位 | 同一宿主上的子进程 | 一次性容器（宿主其余路径不可见） |
| 宿主环境变量 | 子进程继承 | 容器内看不到 |
| 默认网络 | 宿主网络 | `--network=none` |
| 容器硬化 | — | cap-drop / no-new-privileges / 非 root |
| 镜像防换 | — | 运行期 digest pin |
| 清理 | kill 子进程 | `docker kill` → 校验 → `rm -f` 兜底 |
| 会话 cwd | 宿主路径 | 容器侧 `/workspace`（`_wrap_docker`） |

**没有变的部分**（别按「已经默认上容器」理解）：

- `sandbox_backend` 默认仍是 `auto`，而 `auto` **只探 firejail**；`docker` 必须显式指定。
- 本节系 2026-10-21 快照；MCP stdio 子进程的容器接入已由期二于 2026-11-03 落地（见 §3.1）。
- 四档都只覆盖 `shell` 路径。

## 6. 本机实况（2026-10-21 实测：`container` 档**已在用**）

- HeAgent 进程跑在**宿主 Windows** 上；`shell` 工具的后端是 `DockerRunner`
  （`SANDBOX_BACKEND=docker` 或 CLI `--sandbox docker`）⇒ **每条命令都是一台新的一次性容器**。
- 本机已在 `.env` 显式钉 `SANDBOX_BACKEND=docker`（2026-10-21）：`auto` 只探 firejail，
  靠启动参数的话一旦忘带 `--sandbox docker` 就会**静默裸跑**；`.env` 固化后所有入口同档，
  需要裸跑时用 `--sandbox passthrough` 显式覆盖。
- 三条判据（同一会话内连续实测）：
  1. 三次 `hostname` 各不相同（`8987d93ceaab` / `a550a1ff5e23` / `35217c3af666`）；
  2. 容器内 `/proc/1/cmdline` = `sh -c <整条命令>` —— 正是 `docker run … IMAGE sh -c` 的形态；
  3. `python3 -V` = `3.11.17`，与 `docker/sandbox/Dockerfile` 的 `python:3.11-slim` 基座一致。
- 容器内可观察到的隔离事实（**属于沙箱容器，不是 HeAgent 的运行环境**）：
  - `CapEff=0`、`CapBnd=0`、`NoNewPrivs=1`、`Seccomp=2`（2 个过滤器）；
  - 网络只有 `lo`、无默认路由，外部 TCP 全部 `[Errno 101] Network is unreachable`（`--network=none`）；
  - `/workspace` 是宿主**整盘**（本例 `E:\`）的 9p 挂载；`/sys`、`/sys/fs/cgroup` 只读；无 `docker.sock`；
  - 用户 `sandbox`(uid 1000)，有 `git`，**无** `docker` CLI、**无** `heagent` 包。
- 由此产生的操作后果（写文档/跑工具时容易踩）：
  - 每条命令独立容器 ⇒ 容器内**不保留跨命令状态**（临时文件、`cd`、导出的变量都不跨命令）；
  - **基础镜像**内跑不了 `pytest`（无 `pydantic`、无网络装依赖）；2026-12-09 起切到
    `heagent-sandbox:3.11-gates` 后 `pytest` / `ruff` / `mypy` 均可直接跑（§3.2）。实测
    `python scripts/quality_gate.py` **八门全绿**（`6364 passed / 68 skipped / 408.76 s`，覆盖率 93.11%）；
    唯一仍需宿主的门是 `mkdocs build --strict`（缺 `mkdocstrings`）；
  - 文件工具的工作区根是宿主 Windows 路径，`/workspace/...` 这类绝对路径会被判 `outside workspace`，
    在工具里应使用相对路径；
  - 绑定工作区时，命令沙箱会为 Git 及其子进程追加 `safe.directory=/workspace`，兼容挂载后的 UID 差异。容器内仍需单独指定 Git 提交身份。

## 7. 从沙箱容器内**无法**验证的项

- `docker` CLI / daemon：容器内不可见 ⇒ 镜像构建与 digest 校验、`tests/test_sandbox_docker_integration.py`
  只能在宿主侧执行。
- `firejail` 路径：本机（Windows 宿主）不可用。
- `sandbox_backend=auto` 的选档：`auto` **只探 firejail**，在 Windows（或镜像内）永远落到 `passthrough`，
  **不会**自动选 `docker` / `winjob`；要用容器档必须显式配置。
- 「容器内门禁」的边界：§3.2 的派生镜像能跑 `pytest` / `ruff` / `mypy` / **`mkdocs build --strict`**
  （2026-12-11 起文档门也在镜像里，见 §3.2 的订正说明），但它 ① 跑的是挂载进来、agent 可写的源码
  （`tests/conftest.py` 也在其中）⇒ 绿不等于宿主门禁绿，收口仍走宿主 `scripts/quality_gate.py`；
  ② `docker` / `firejail` 探针与 `sandbox_backend=auto` 的选档在容器内**仍然不可验证**；§3.3 的派生镜像三项成本
  （build 时间 / 层数 / 冷启动）已在**宿主**实测并回填 §3.3（2026-12-11），容器内依旧测不到。

## 8. 判据位置

| 测试 | 钉住什么 |
| --- | --- |
| `tests/test_sandbox.py` | 档位分级、`can_relax_approval`、firejail argv、降级与清理 |
| `tests/test_sandbox_mode.py` | `sandbox_mode` 三档语义、强制开关装配、限额 argv |
| `tests/test_sandbox_docker.py` | 可用性探测、argv 形状（含限额**位置**断言）、digest、kill 兜底、双真源交叉校验 |
| `tests/test_sandbox_docker_integration.py` | 真实 daemon 端到端（不进默认回归） |
| `tests/test_sandbox_gates_image.py` | 门禁派生镜像（`Dockerfile.gates`）：只从 lock 装、非 root 收尾、lock 摘要 label 与重建判据、挂载后 `import heagent` 自检、失败退出码可分、文档只承诺真能跑的覆盖面 |
| `tests/test_coverage_sandbox.py` | 覆盖率补齐用例 |

## 9. 配置键

不在此重复。见 [`architecture/config.md`](../architecture/config.md) 配置表：`sandbox_backend` / `sandbox_mode` /
`sandbox_network` / `sandbox_enforce` / `sandbox_firejail_path` / `sandbox_docker_image` /
`sandbox_docker_digest` / `sandbox_session_workspace` / `sandbox_session_keep` /
`sandbox_dir_retention_days` / `sandbox_memory_limit_mb` / `sandbox_cpu_seconds` /
`sandbox_nproc_limit` / `sandbox_tool_profiles`。
