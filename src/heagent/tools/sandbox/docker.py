"""Docker 容器沙箱短命命令后端（``SandboxTier.CONTAINER`` 档首个实现）。

把 ``shell`` 工具的每条命令包进一次性容器（``docker run --rm``）：workspace 读写挂载到
容器内固定路径 ``/workspace`` 并作为命令工作目录——shell 工具的既有契约就是「在 workspace
里改文件」，不给写挂载等于把工具做残；隔离由「workspace 之外不可见」达成（容器内只见
挂载点与镜像在，宿主其余路径零可见）。网络默认 ``--network=none``（brief D2 冻结决策：
工具执行不需要网；bridge 须显式配置开启——配置面见台账 53-2，本模块只吃构造参数）。

⚠ 边界口径：OS 级强隔离兜底，**非绝对边界**（宿主内核 / Docker daemon 自身的逃逸风险
仍在）。env 隔离发生在**容器边界**：``docker run`` 只设置固定的容器路径，不透传宿主
环境变量（宿主侧 docker CLI 进程继承宿主 env 与既有后端一致，不是暴露面——载荷在容器内）。

降级立场：``available=False``（CLI 缺席 / daemon 不可达）⇒ WARNING + 退 Passthrough
（与 winjob 同口径）；**运行期 docker 错误不降级**——被选中却不工作就该显性失败（容器
以非零码退出，stdout/stderr 经 ``_format_result`` 如实回传），静默退回透传会伪造「已在
沙箱里跑」的假象。

容器硬化与限额：``--cap-drop=ALL`` + ``no-new-privileges`` +
非 root ``sandbox`` 用户（Dockerfile 同名创建，防 root-in-container）；资源限额
``memory_limit_mb`` → ``--memory``、``nproc_limit`` → ``--pids-limit``（0=关闭，默认零
旗标）；``cpu_seconds`` 无诚实映射（``--cpus`` 是速率上限不是 CPU 时间上限，硬映射会伪装
成已生效）——由 resolver 在配置了的时候打**诚实提示**而非假装生效。kill 失败升级 WARNING
并 ``docker rm -f`` 兜底（孤儿容器带 workspace 写挂载是真实暴露面）。运行期 digest pin：
构造时传 ``digest=`` 则首 run 前 ``docker image inspect`` 校验本地 tag 的 repo digest，
不符显性拒绝（本地 tag 可被 retag 静默换载荷）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil

# 容器后端只启动固定的 docker 命令行调用，不经 shell 解析。
import subprocess  # nosec B404
import sys
import time
import uuid
from typing import TYPE_CHECKING, Any

from heagent.pub.persist import is_link_or_junction
from heagent.tools.sandbox.contracts import SandboxTier
from heagent.tools.sandbox.process import (
    _REAP_WAIT_TIMEOUT,
    _TIMEOUT_RESULT,
    PassthroughRunner,
    _format_result,
    sandbox_launch_workspace,
)

if TYPE_CHECKING:
    from pathlib import Path

logger = logging.getLogger(__name__)

# 与 Settings.sandbox_docker_image 默认一致（tests/test_sandbox_docker.py 交叉校验钉住双真源）。
DEFAULT_IMAGE = "heagent-sandbox:3.11"
# 容器内固定工作目录：宿主 Windows 盘符路径无法镜像进 Linux 容器，挂载点即工作目录。
CONTAINER_WORKDIR = "/workspace"
# 容器内非 root 用户（docker/sandbox/Dockerfile 同名创建）：命令默认以其运行。
CONTAINER_USER = "sandbox"

# daemon 心跳探测的复用窗口（秒）：健康时最多每 30s 付一次 ``docker version``（Windows 约
# 150–300ms），换来「daemon 挂起后下一次调用 5s 内失败」而不是白等满命令超时。
_HEALTH_PROBE_TTL_SECONDS = 30.0
# 探测的逐次 CLI 超时预算（秒）：Docker Desktop 在负载下有数秒级卡顿，且 WSL2 backend 在长时间
# 无 docker 活动后会「冷启动」——实测：9 分钟无 docker 活动后三条并行 shell 的
# 探针全部耗尽旧预算（5s×2，每条 duration≈10.5s）、判死并熔断 120s，而 2 分钟后同一 daemon 的
# 单条 shell 只有 610ms。慢 ≠ 死，故逐次递增预算（3s 快判 → 8s 吸收冷启动），总预算 11.5s。
_HEALTH_PROBE_TIMEOUTS: tuple[float, ...] = (3.0, 8.0)
_HEALTH_PROBE_RETRY_DELAY_SECONDS = 0.5
# 判定「daemon 不可用」后的熔断窗口（秒）：期间不 spawn 容器，直接返回显性诊断——历史形态是
# 每条命令都实测 timeout + 40s 清理链才回报（实测 3 次共 ~305s）。
# 只有**硬失败**才进窗：探针 CLI 明确报错（连接被拒 / daemon 未启动）或命令超时后清理链整体
# 挂起。**探针超时不算**——那是「慢」，见 ``DockerRunner.run`` 的放行分支。
_DEGRADED_COOLDOWN_SECONDS = 120.0

# 探针判定：``ok`` / ``timeout``（CLI 不应答，慢） / ``unavailable``（CLI 明确报错或缺失）。
_PROBE_OK = "ok"
_PROBE_TIMEOUT = "timeout"
_PROBE_UNAVAILABLE = "unavailable"
# 清理链全超时（命令已 spawn 且 CLI 整体挂起）——证据强于单次探针超时，按整窗处理。
_PROBE_HUNG = "hung"

# 熔断期内**未执行**命令的返回（保留 ``Command timed out`` 前缀，goal/evidence 的超时归类不漂移）。
# 文案只覆盖**硬失败**：这种形态重试不会自愈，重启 Desktop 才是可操作建议。探针超时（慢、
# 可能冷启动）不进熔断、命令照常执行，故不需要单独的「慢」文案。
_DAEMON_PAUSED_RESULT = (
    "exit_code=-1\n"
    "stderr: Command timed out after 0s (NOT executed): container sandbox paused — docker daemon "
    "unresponsive; retrying in ~{retry_in}s. Restart Docker Desktop, or rerun with "
    "--sandbox passthrough. Do not retry in a loop."
)
# 超时后发现清理链全线不应答时追加的诊断（区分「命令慢」与「daemon 挂」）。
_DAEMON_HINT = (
    "\n[daemon-unresponsive] docker CLI did not answer within the cleanup budget, so this was not a "
    "slow command — the container sandbox is paused for {cooldown}s. Restart Docker Desktop or rerun "
    "with --sandbox passthrough; do not retry in a loop."
)


# docker CLI 子进程不继承服务进程的终端句柄：用户终端启动的实例里 docker.exe 曾在
# daemon 之前挂死，换 Git Bash 父进程即愈；stdin 断开、Windows 上不挂控制台，二者都只改句柄继承，
# 不改命令语义（不带 -i 的 docker 命令本就不读 stdin）。模块导入时算好，测试替换 subprocess 模块也不受影响。
_CLI_ISOLATION: dict[str, Any] = {"stdin": subprocess.DEVNULL}
if sys.platform == "win32":
    _CLI_ISOLATION["creationflags"] = subprocess.CREATE_NO_WINDOW


def _probe_daemon_reason(docker_path: str) -> str:
    """探测一次 daemon 并返回**失败原因**（``ok`` / ``timeout`` / ``unavailable``）。

    逐次用递增预算 ``_HEALTH_PROBE_TIMEOUTS``：单次超时不足以区分「daemon 挂了」与
    「Docker Desktop 冷启动卡了几秒」，而误判的代价是整窗全停。

    两类失败语义不同：
    - **超时**（``TimeoutExpired``）= CLI 不应答但进程还在 ⇒ 慢，可能自愈 ⇒ 调用方**不**进熔断；
    - **明确报错**（非零返回 / ``OSError``，典型 ``Cannot connect to the Docker daemon``）
      = 重试也不会自愈 ⇒ 立即返回，省下后面的超时预算（真挂时 1s 内判死）。
    混合场景（先超时、后明确报错）取更强证据 = ``unavailable``。
    """
    if shutil.which(docker_path) is None:
        return _PROBE_UNAVAILABLE
    last_reason = _PROBE_TIMEOUT
    for attempt, timeout in enumerate(_HEALTH_PROBE_TIMEOUTS):
        try:
            probe = subprocess.run(  # nosec B603 - 参数为内部构造的固定列表，不经命令解释器 # noqa: S603
                [docker_path, "version", "--format", "{{.Server.Version}}"],
                capture_output=True,
                **_CLI_ISOLATION,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            last_reason = _PROBE_TIMEOUT
        except OSError:
            return _PROBE_UNAVAILABLE
        else:
            if probe.returncode == 0:
                return _PROBE_OK
            return _PROBE_UNAVAILABLE
        if attempt + 1 < len(_HEALTH_PROBE_TIMEOUTS):
            time.sleep(_HEALTH_PROBE_RETRY_DELAY_SECONDS)
    return last_reason


def _docker_available(docker_path: str) -> bool:
    """可用性闸：CLI 在 PATH **且** daemon 应答（纯探测、无缓存；原因细节见 _probe_daemon_reason）。"""
    return _probe_daemon_reason(docker_path) == _PROBE_OK


def docker_available(docker_path: str = "docker") -> bool:
    """公共可用性闸（供 MCP stdio 进容器等旁路复用；语义同 :func:`_docker_available`）。"""
    return _docker_available(docker_path)


def _skill_mount_spec(skill_root: Path | None) -> str | None:
    """技能包根目录 → 容器内只读挂载值。"""
    if skill_root is None:
        return None
    return f"{skill_root.as_posix()}:/opt/heagent/skills/loop:ro"


def _mount_spec(workspace: Path | None) -> str | None:
    """宿主 workspace 路径 → ``docker -v`` 挂载值；未 bind 会话目录时 ``None``（纯函数可测缝）。

    用 ``as_posix()``：Windows 盘符路径的 posix 形态（``E:/x:/workspace``）Docker Desktop
    直收，且跨 shell 无反斜杠转义歧义；POSIX 宿主上即普通绝对路径。
    """
    if workspace is None:
        return None
    return f"{workspace.as_posix()}:{CONTAINER_WORKDIR}"


# 容器内 `.git` 挂载根：宿主盘符路径无法镜像进容器，容器侧一律落这里。
_GIT_MOUNT_ROOT = f"{CONTAINER_WORKDIR}/.git"
# 「决定 git 会执行什么」的元数据白名单（相对 `.git`，AD-84-2）：`config` / `config.worktree` 里的
# `core.hooksPath`、`alias.*`、`core.pager` 能把任意命令塞进 git 调用链；`hooks` / `info` 是命令入口；
# `commondir` 与 `worktrees/*/gitdir` 是元数据**重定向指针**（写它们等于改写宿主 git 的行为）。
# **不**挂整个 `.git`：全量只读会让容器内 `git status`（写 `index.lock`）/ `git add` /
# `git worktree add` 全失效，这一档就退化成「容器里 git 不可用」。`*` 展开为排序后的目录列表。
# 缺失受保护项用 tmpfs 覆盖占位——只对**目录型**成立（tmpfs 不能覆盖文件路径）。
# 语义：容器在该路径上的写入落 tmpfs（随容器销毁）、**不落宿主** ⇒ 封住「宿主缺 .git/hooks 时容器自建
# hook、宿主下次 git 执行它」这条通道；宿主文件系统零改动。文件型缺失项（config / config.worktree /
# commondir / worktrees/*/gitdir）无等价手段，归台账 A89 的裁定。
_GIT_PLACEHOLDER_DIRS: tuple[str, ...] = ("hooks", "info")
# `worktrees/*` 展开上限：每个 worktree 3 条只读 + 若干 rw，逐条 `exists()` 在 9p / 网络盘上是毫秒级。
_MAX_WORKTREES = 64
_GIT_METADATA_WHITELIST: tuple[str, ...] = (
    "config",
    "config.worktree",
    "hooks",
    "info",
    "commondir",
    "worktrees/*/config.worktree",
    "worktrees/*/gitdir",
    "worktrees/*/commondir",
)


def _git_metadata_mounts(workspace: Path | None) -> list[list[str]]:
    """宿主 workspace 的 git 危险元数据 → 只读覆盖挂载的 argv 片段（清单**单处**决定，AD-84-1）。

    每个内层元素是一条完整 argv 片段 ``["-v", "<posix host>:<posix container>:ro"]``；调用方
    （``build_run_argv`` 与 MCP stdio 容器）直接拼进 argv，不得自己维护第二份清单。

    语义（AD-84-2）：
    - 只列 :data:`_GIT_METADATA_WHITELIST`，**不**挂整个 ``.git``（会挡掉 ``git worktree add``）；
    - 逐条 ``exists()`` 判定，不存在就跳过——**不** mkdir / touch（不凭空造宿主文件）；
    - 单条 ``OSError``（权限不足、枚举过程中被删的竞态）只跳过该条，不抛出、不中断其余条目：
      这是环境噪声，抛出去会让整个 run 起不来（fail-soft 而非 fail-loud），但**每条跳过都打一条
      WARNING**（含相对路径与异常）——安全面降级必须可对账，不能静默变成「零挂载」；
    - ``workspace`` 为 ``None`` 或没有 ``.git`` ⇒ ``[]``（非 git 工作区是常态，不打 WARNING）；
    - ``.git`` 是**文件**（worktree / submodule 的 ``gitdir:`` 指针）⇒ ``[]`` + 一条 INFO：其元数据
      在 workspace 之外，本机制不覆盖，留痕便于对账；
    - 目录型受保护项（``hooks`` / ``info``）在宿主**缺失**时追加 ``tmpfs`` 占位：容器写入落 tmpfs、不落宿主
      （宿主零改动），封住「宿主缺该目录 ⇒ 容器自建 hook」通道；文件型缺失项无等价手段（见 A89）；
    - 非空时打一条 INFO 计数（``N read-only + M placeholder(s)``）：安全面挂了几条必须可对账；
    - 宿主段一律 ``as_posix()``（Windows 盘符 posix 形态 ``E:/repo/.git/config``），容器段固定
      ``<CONTAINER_WORKDIR>/.git/<相对>``；``:ro`` 只在末尾单处拼一次。
    """
    if workspace is None:
        return []
    git_dir = workspace / ".git"
    if git_dir.is_file():
        logger.info(
            "git metadata mounts skipped for %s: .git is a file (worktree or submodule pointer), "
            "its metadata lives outside the workspace",
            workspace,
        )
        return []
    if not git_dir.is_dir():
        return []

    # ``worktrees/*`` 展开为排序后的目录列表（输出稳定 ⇒ 逐 run 的 argv 可比对）。
    # 先判目录存在再枚举：绝大多数仓库没有 ``worktrees/``，靠异常接住会给每个 run 留一份无意义 traceback
    # （把「不存在」与「读不了」混成一条日志）。
    worktrees: list[str] = []
    worktree_root = git_dir / "worktrees"
    try:
        worktree_root.stat()  # 不用 ``is_dir()``：它把 OSError 吞成 False，等于静默零挂载
    except FileNotFoundError:
        pass  # 绝大多数仓库没有 worktrees/，是常态
    except OSError as exc:
        logger.warning("cannot stat %s; worktree metadata not mounted: %s", worktree_root, exc, exc_info=True)
    else:
        try:
            worktrees = sorted(item.name for item in worktree_root.iterdir() if item.is_dir())
        except OSError as exc:
            logger.warning("cannot enumerate %s; worktree metadata not mounted: %s", worktree_root, exc, exc_info=True)
        if len(worktrees) > _MAX_WORKTREES:
            logger.warning(
                "too many worktrees under %s (%d); mounting the first %d only",
                worktree_root,
                len(worktrees),
                _MAX_WORKTREES,
            )
            worktrees = worktrees[:_MAX_WORKTREES]

    mounts: list[list[str]] = []
    for pattern in _GIT_METADATA_WHITELIST:
        relatives = [pattern.replace("*", name) for name in worktrees] if "*" in pattern else [pattern]
        for relative in relatives:
            try:
                host = git_dir / relative
                if not host.exists():
                    continue
                if not _inside_workspace(host, workspace):
                    logger.warning("git metadata mount skipped for %s: resolves outside the workspace", relative)
                    continue
            except OSError as exc:
                # fail-soft：坏条目只跳过自己（见 docstring），但**安全面降级必须留痕**——
                # 「本该挂却挂不上」的 run 与正常态在 argv 上逐字节无法区分，只有日志能对账
                # （framework §8.4：空 catch 具名；不写这一行就是静默把控制关掉）。
                logger.warning("git metadata mount skipped for %s: %s", relative, exc, exc_info=True)
                continue
            mounts.append(["-v", f"{host.as_posix()}:{_GIT_MOUNT_ROOT}/{relative}:ro"])

    mounts += _placeholder_mounts(git_dir)
    if mounts:
        placeholders = sum(1 for fragment in mounts if "type=tmpfs" in fragment[-1])
        logger.info("git metadata mounts: %d read-only + %d placeholder(s)", len(mounts) - placeholders, placeholders)
    return mounts


def _inside_workspace(host: Path, workspace: Path) -> bool:
    """``host`` 解析符号链接后是否仍在 ``workspace`` 内（解析失败 ⇒ 视为出界，跳过该条）。

    `.git/hooks -> ~/.githooks` 这类链接会让挂载源变成 workspace **之外**的宿主目录：容器于是获得
    本来不可见的只读文件，且「只挂 workspace 里的东西」这条心智模型失效。出界一律跳过 + WARNING。
    """
    try:
        if not is_link_or_junction(host):
            return True
        resolved = host.resolve(strict=True)
        root = workspace.resolve(strict=True)
    except OSError:
        return False
    return resolved == root or root in resolved.parents


def _placeholder_mounts(git_dir: Path) -> list[list[str]]:
    """缺失的**目录型**受保护项 → `tmpfs` 占位片段（写入落 tmpfs、不落宿主）。"""
    placeholders: list[list[str]] = []
    for name in _GIT_PLACEHOLDER_DIRS:
        try:
            if (git_dir / name).exists():
                continue
        except OSError:  # 读不了 ⇒ 当作缺失：占位不伤宿主，反而是更保守的一侧
            pass
        placeholders.append(["--mount", f"type=tmpfs,destination={_GIT_MOUNT_ROOT}/{name}"])
    return placeholders


def hardening_flags(*, user: str, memory_limit_mb: int = 0, pids_limit: int = 0) -> list[str]:
    """``docker run`` 硬化旗标段（cap-drop / no-new-privileges / --user / 限额），单处决定。

    命令沙箱（:func:`build_run_argv`）与 MCP stdio 容器（``tools/mcp/stdio_sandbox.py``）
    共用同一份安全硬化口径——两处手抄会在维护中各自漂移，安全旗标尤其如此。
    **必须排在 IMAGE 之前**：`docker run` 的选项只在镜像名之前被解析，排在镜像名之后
    会变成容器内命令的参数（限额静默失效，容器照跑；真实 daemon integration 用例钉住）。
    ``0`` = 关闭对应限额（零旗标，既有 argv 逐字节不变）；触发 = 容器被杀显性失败。
    """
    flags = ["--cap-drop=ALL", "--security-opt", "no-new-privileges", "--user", user]
    if memory_limit_mb > 0:
        flags += ["--memory", f"{memory_limit_mb}m"]
    if pids_limit > 0:
        flags += ["--pids-limit", str(pids_limit)]
    return flags


# 挂载后容器 UID 可能与宿主属主不同。只追加当前绑定的工作区，保留镜像已有的 Git 配置。
# 用户命令作为独立参数交给新的 sh，避免拼接脚本文本或改变命令的参数列表。
_WORKSPACE_SHELL = f'''n=${{GIT_CONFIG_COUNT:-0}}
case "$n" in *[!0-9]*|0?*) exec sh -c "$1" ;; esac
export "GIT_CONFIG_KEY_$n=safe.directory" "GIT_CONFIG_VALUE_$n={CONTAINER_WORKDIR}"
export GIT_CONFIG_COUNT=$((n + 1))
exec sh -c "$1"'''


def build_run_argv(
    *,
    docker_path: str,
    image: str,
    network: str,
    name: str,
    workspace: Path | None,
    command: str,
    skill_root: Path | None = None,
    memory_limit_mb: int = 0,
    nproc_limit: int = 0,
    user: str = CONTAINER_USER,
) -> list[str]:
    """组装 ``docker run`` argv——旗标与顺序**单处**决定（判据钉死在这里）。

    不透传宿主环境变量（见模块 docstring）。``--pull=never``：镜像缺席
    显性报错而非隐式拉取（隔离工具不制造网络依赖；镜像供给是 53-2 的配置面职责）。
    硬化旗标段复用 :func:`hardening_flags`（``--cap-drop=ALL`` + ``no-new-privileges`` +
    非 root ``user`` + 限额），与 MCP stdio 容器同源；``user`` 参数化供测试断言与未来逐 run 覆盖。
    """
    argv = [
        docker_path,
        "run",
        "--rm",
        "--pull=never",
        "--name",
        name,
        "--network",
        network,
    ]
    argv += hardening_flags(user=user, memory_limit_mb=memory_limit_mb, pids_limit=nproc_limit)
    mount = _mount_spec(workspace)
    if mount is not None:
        argv += ["-v", mount, "-w", CONTAINER_WORKDIR]
    skill_mount = _skill_mount_spec(skill_root)
    if skill_mount is not None:
        argv += ["-v", skill_mount, "--env", "HEAGENT_SKILL_ROOT=/opt/heagent/skills/loop"]
    # git 危险元数据只读覆盖挂载（AD-84-1 单处清单）：片段自带 `-v`，这里不再补第二个。
    # 顺序要求：workspace 挂载之后（覆盖优先级）、IMAGE 之前（镜像名后的选项会被当容器内命令参数）。
    for fragment in _git_metadata_mounts(workspace):
        argv += fragment
    argv += [image, "sh", "-c"]
    if mount is not None:
        argv += [_WORKSPACE_SHELL, "sh"]
    argv.append(command)
    return argv


def _docker_spawn(argv: list[str]) -> subprocess.Popen[bytes]:
    """启动 docker CLI 子进程——无 shell、不透传宿主 env 覆盖（可测缝，winjob 同型）。"""
    return subprocess.Popen(  # nosec B603 - 参数为内部构造的固定列表，不经命令解释器 # noqa: S603
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **_CLI_ISOLATION,
    )


def _is_gone(returncode: int, stderr: str | None) -> bool:
    """inspect 的 stderr 是否表示**容器已不存在**（``--rm`` 删除后的常态，非故障）。

    只认 daemon 的「无此对象」语义：容器已消失 = 清理目标已达成。其余 rc≠0（daemon 不可达、
    权限、超时）仍按「状态不确定」处理——**不能**把两者混为一谈，否则每发超时都会白等一次
    ``rm -f`` 并打出假 traceback。
    """
    if returncode == 0 or not stderr:
        return False
    text = stderr.strip().lower()
    return "no such object" in text or "no such container" in text


def _docker_kill(docker_path: str, name: str) -> bool:
    """按容器名精确 ``docker kill -- <name>``——杀 CLI 进程**不会**停容器，超时/取消必须显式杀。

    kill 后（无论成功与否）**始终**做一次 ``inspect`` 确认容器存活状态：``--rm`` 容器被杀后
    自行删除，inspect 返回 ``No such object`` 即清理已达成，直接返回，不走 ``rm -f``（否则
    会撞上 daemon 的删除锁白等满 ``_REAP_WAIT_TIMEOUT`` 并打出假 traceback）。
    kill 失败时也先 inspect：Windows 命名管道并发压力下 kill 常超时但容器早已消失；跳过
    inspect 直接 ``rm -f`` 会额外浪费一个 ``_REAP_WAIT_TIMEOUT`` 周期。
    仍活着或状态真不确定 → WARNING + ``docker rm -f`` 兜底；兜底也失败只 warning 留痕。

    返回值 = 「daemon 无响应」判定（**不是**清理是否成功）：任一 docker CLI 调用撞
    ``TimeoutExpired`` 即为真。调用方据此熔断沙箱——daemon 整段挂起时
    每次超时都要白等满 4×10s 清理链，且模型无从知道该重启 Docker Desktop。
    kill **与** inspect 双双超时 ⇒ 省掉必然也超时的 ``rm -f``（再省 10s）。
    """
    unresponsive = False
    kill_timed_out = False
    try:
        subprocess.run(  # nosec B603 - 参数为内部构造的固定列表，不经命令解释器 # noqa: S603
            [docker_path, "kill", "--", name],
            capture_output=True,
            **_CLI_ISOLATION,
            timeout=_REAP_WAIT_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        logger.debug("docker kill %s timed out; will inspect to confirm state", name, exc_info=True)
        unresponsive = kill_timed_out = True
    except OSError:
        logger.debug("docker kill %s failed (CLI error); will inspect to confirm state", name, exc_info=True)

    # 无论 kill 成功与否，inspect 给出最终答案——避免对已消失容器重复 rm -f。
    fallback = False
    try:
        probe = subprocess.run(  # nosec B603 - 参数为内部构造的固定列表，不经命令解释器 # noqa: S603
            [docker_path, "inspect", "-f", "{{.State.Running}}", "--", name],
            capture_output=True,
            **_CLI_ISOLATION,
            text=True,
            encoding="utf-8",
            timeout=_REAP_WAIT_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        logger.warning("docker kill left container %s state uncertain; daemon not answering inspect", name)
        if kill_timed_out:
            # kill 与 inspect 双超时 = CLI 整体挂起；``rm -f`` 必然同样超时，不再白等一个周期。
            return True
        fallback = True
    except OSError:
        logger.warning("docker kill left container %s state uncertain; removing as fallback", name)
        fallback = True
    else:
        # ``--rm`` 容器被杀后自行删除，inspect 必然 ``No such object``（rc=1）——清理已达成。
        if _is_gone(probe.returncode, probe.stderr):
            return unresponsive
        fallback = probe.returncode != 0 or probe.stdout.strip() != "false"

    if not fallback:
        return unresponsive
    logger.warning("docker kill left container %s alive or uncertain; issuing docker rm -f fallback", name)
    try:
        subprocess.run(  # nosec B603 - 参数为内部构造的固定列表，不经命令解释器 # noqa: S603
            [docker_path, "rm", "-f", "--", name],
            capture_output=True,
            **_CLI_ISOLATION,
            timeout=_REAP_WAIT_TIMEOUT,
        )
    except subprocess.TimeoutExpired as exc:
        # 不带 exc_info：清理失败是兜底动作的留痕，打印整段 traceback 会让人误判成程序崩溃。
        logger.warning("docker rm -f %s also failed; container may be orphaned (%s: %s)", name, type(exc).__name__, exc)
        return True
    except OSError as exc:
        logger.warning("docker rm -f %s also failed; container may be orphaned (%s: %s)", name, type(exc).__name__, exc)
    return unresponsive


def _docker_inspect_digest(docker_path: str, image: str) -> str | None:
    """``docker image inspect`` 取镜像 repo digest（首个 ``@sha256:…``），不可得返回 None。

    可测缝（判据桩点）：运行期 digest pin 校验的唯一实现点。
    """
    try:
        proc = subprocess.run(  # nosec B603 - 参数为内部构造的固定列表，不经命令解释器 # noqa: S603
            [docker_path, "image", "inspect", "--format", "{{json .RepoDigests}}", "--", image],
            capture_output=True,
            **_CLI_ISOLATION,
            text=True,
            encoding="utf-8",
            timeout=_REAP_WAIT_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    try:
        digests = json.loads(proc.stdout.strip() or "[]")
    except json.JSONDecodeError:
        return None
    for entry in digests:
        idx = entry.find("sha256:")
        if idx >= 0:
            return str(entry)[idx:]
    return None


class DockerRunner:
    """Docker 容器沙箱后端：每命令一次性容器，短命命令捕获形状（``sh -c`` 收尾）。

    生命周期与既有后端同型：构造时持有配置，``available`` 缓存探测，``run`` 执行 +
    超时/取消双路清理（超时杀容器后有界回收管道；取消同型，对称语义）。
    """

    tier = SandboxTier.CONTAINER

    def __init__(
        self,
        *,
        docker_path: str = "docker",
        image: str = DEFAULT_IMAGE,
        network: str = "none",
        workspace: Path | None = None,
        skill_root: Path | None = None,
        digest: str | None = None,
        memory_limit_mb: int = 0,
        nproc_limit: int = 0,
        max_cleanup_concurrency: int = 2,
    ) -> None:
        self._docker_path = docker_path
        self._image = image
        self._network = network
        self._workspace = workspace
        self._skill_root = skill_root
        self._digest = digest
        self._memory_limit_mb = memory_limit_mb
        self._nproc_limit = nproc_limit
        self._probe_cache: bool | None = None
        self._digest_checked = False
        # daemon 健康心跳与熔断：``_last_health_probe`` 是最近一次探测的
        # ``monotonic()`` 时刻；``_degraded_until`` 之前不再 spawn（直接返回显性诊断）。
        # ``_last_probe_reason`` 记录该次探测的判定（ok/timeout/unavailable），供并发折叠复用；
        # 只有硬失败（unavailable / 清理链挂起）才把 ``_degraded_until`` 推后。
        self._last_health_probe = 0.0
        self._last_probe_reason = _PROBE_UNAVAILABLE
        self._degraded_until = 0.0
        # 探测 single-flight：模型常在同一 tool batch 并行发多条 shell，
        # 每条都会走心跳；无折叠时 N 路并行 probe 同时打 Docker CLI（Windows 命名管道 + WSL2
        # 转发），既互相拖慢也让同一判定重复落日志。锁内二次检查 TTL 使一轮并发只付一次探针。
        self._probe_lock = asyncio.Lock()
        # 限制同时进行的 docker kill/rm-f 并发数：Windows 命名管道并发压力下多个清理操作
        # 同时排队会让每条都等满超时；串行清理避免堆积（2 条并发是合理上限，单条显著慢）。
        self._cleanup_sem = asyncio.Semaphore(max_cleanup_concurrency)

    @property
    def available(self) -> bool:
        """CLI 在 PATH 且 daemon 应答；单实例缓存（daemon 重启后新实例重新探测）。

        同步探测（与 winjob 装配期探测同型）；``run()`` 内的首触探测走线程池，不在事件循环上阻塞。
        """
        if self._probe_cache is None:
            reason = _probe_daemon_reason(self._docker_path)
            self._probe_cache = reason == _PROBE_OK
            self._last_probe_reason = reason
            self._last_health_probe = time.monotonic()
        return self._probe_cache

    @property
    def image(self) -> str:
        """当前镜像引用（tag 或 tag@digest 形态）——判据与诊断用。"""
        return self._image

    @property
    def workspace(self) -> Path | None:
        """默认挂载回退目录（resolver 传入的 workspace_root）；FR-1 会话目录优先于它。"""
        return self._workspace

    def isolates_network(self) -> bool:
        """容器网络是否隔离（``--network=none``）——SandboxDecision docker 档的事实源。"""
        return self._network == "none"

    async def _probe_daemon(self) -> str:
        """真探测一次 daemon（线程池执行），并记录时刻与判定。

        single-flight 语义：拿锁后若心跳已被同批的其它协程刷新（TTL 内），直接复用其结论，
        不再 spawn 第二个 ``docker version``。
        """
        async with self._probe_lock:
            if time.monotonic() - self._last_health_probe < _HEALTH_PROBE_TTL_SECONDS:
                return self._last_probe_reason
            reason = await asyncio.to_thread(_probe_daemon_reason, self._docker_path)
            self._last_health_probe = time.monotonic()
            self._last_probe_reason = reason
            return reason

    async def _health_check(self) -> str | None:
        """daemon 健康心跳：``_HEALTH_PROBE_TTL_SECONDS`` 内复用上次结论；``None`` = 健康。

        探测失败**不**改 ``_probe_cache``：那是装配期的可用性闸（False ⇒ 退 Passthrough），
        运行期的 daemon 抖动不该触发静默透传——只用于熔断与显性诊断。
        """
        if time.monotonic() - self._last_health_probe < _HEALTH_PROBE_TTL_SECONDS:
            return None
        reason = await self._probe_daemon()
        return None if reason == _PROBE_OK else reason

    def _pause(self, reason: str) -> None:
        """进入熔断窗口：下次 :meth:`run` 起一跳内不再 spawn 容器。

        窗口长度恒为 ``_DEGRADED_COOLDOWN_SECONDS``；``reason`` 供调用方落日志（``unavailable`` /
        ``hung``）——**慢**（探针超时）根本不进这里。日志留在调用点，
        因为那里才知道上下文（容器名 / 是否半开复探）。
        """
        logger.warning(
            "container sandbox paused for %ss (reason=%s)",
            _DEGRADED_COOLDOWN_SECONDS,
            reason,
        )
        self._degraded_until = time.monotonic() + _DEGRADED_COOLDOWN_SECONDS

    def _paused_result(self) -> str:
        """熔断期内**未执行**命令的返回文案（含剩余窗口，供人/模型决定下一步）。"""
        remaining = max(0.0, self._degraded_until - time.monotonic())
        return _DAEMON_PAUSED_RESULT.format(retry_in=max(1, int(remaining) + 1))

    async def _admit_within_cooldown(self) -> str | None:
        """熔断窗口内的一次放行判定：``None`` = 可以执行，否则返回「未执行」结果文案。

        - 不在窗口内 ⇒ ``None``（走正常健康心跳）；
        - 窗口内且心跳新鲜 ⇒ 直接拒绝，不付探针；
        - 窗口内但心跳过期 ⇒ **半开复探**：daemon 恢复则解除熔断并放行；复探只是**超时**
          同样放行——窗口由硬失败建立，而「慢」不足以继续否决命令（见 :meth:`run`）；
          仍**明确报错**才顺延窗口。
        """
        if time.monotonic() >= self._degraded_until:
            return None
        if time.monotonic() - self._last_health_probe < _HEALTH_PROBE_TTL_SECONDS:
            return self._paused_result()
        reason = await self._probe_daemon()
        if reason == _PROBE_OK:
            logger.info("docker daemon answered again; container sandbox resumed")
            self._degraded_until = 0.0
            return None
        if reason == _PROBE_TIMEOUT:
            logger.warning(
                "docker daemon probe timed out after the hard failure; sandbox resumed and running this "
                "command anyway (slow CLI, not necessarily dead)"
            )
            self._degraded_until = 0.0
            return None
        self._pause(reason)
        return self._paused_result()

    async def is_available(self) -> bool:
        """会话选取包装方式和执行命令共用探测缓存，首次探测不阻塞事件循环。"""
        if self._probe_cache is None:
            return await asyncio.to_thread(lambda: self.available)
        return self.available

    async def run(self, command: str, *, timeout: int) -> str:
        """在容器里执行一条 shell 命令并返回输出（镜像、挂载与资源限额由本档位 profile 决定）。"""
        if not await self.is_available():
            logger.warning(
                "DockerRunner not available (CLI missing or daemon unreachable); falling back to Passthrough"
            )
            return await PassthroughRunner().run(command, timeout=timeout)

        # 熔断窗口内直接失败：daemon 挂起时每条命令白等满 timeout + 清理链是纯浪费，
        # 且模型会把「超时」误读成「命令慢」而重试（实测连续 3 次共 ~305s）。
        # 窗口内的半开复探见 ``_admit_within_cooldown``。
        paused = await self._admit_within_cooldown()
        if paused is not None:
            return paused
        failure = await self._health_check()
        if failure is not None and failure != _PROBE_TIMEOUT:
            self._pause(failure)
            return self._paused_result()
        if failure == _PROBE_TIMEOUT:
            # 慢不否决：探针 11.5s 都没应答说明 docker CLI 卡（Windows 进程
            # 创建 + WSL2 唤醒 + 9p 挂载），而**同一份卡顿也会拖慢 ``docker run``**——把命令跳过
            # 等于替它放弃；实测该形态下命令往往能跑完（探针后的命令 519ms/781ms），而
            # cron 作业曾被 0ms 跳过。故放行本次命令，让它的 timeout 与
            # 清理链兜底（真挂 ⇒ 清理链整体超时 ⇒ ``_PROBE_HUNG`` 整窗）。
            logger.warning(
                "docker daemon probe timed out (slow CLI, not necessarily dead); running this command anyway"
            )

        # 运行期 digest pin：配置了 digest 则首 run 前校验本地 tag 的 repo
        # digest，不符显性拒绝——本地 tag 可被 retag 静默换载荷。
        if self._digest and not self._digest_checked:
            actual = await asyncio.to_thread(_docker_inspect_digest, self._docker_path, self._image)
            if actual is None or not actual.endswith(self._digest):
                raise RuntimeError(
                    f"docker image digest mismatch for {self._image}: "
                    f"configured {self._digest!r}, present {actual!r}; refusing to run"
                )
            self._digest_checked = True

        name = f"heagent-{uuid.uuid4().hex[:12]}"
        # 挂载兜底：会话目录优先，其次运行项目，最后回落 resolver 传入的 workspace_root
        # ——不给「无挂载、写入随 --rm 蒸发还报成功」的静默形态（firejail --private 同型语义）。
        workspace = sandbox_launch_workspace() or self._workspace
        argv = build_run_argv(
            docker_path=self._docker_path,
            image=self._image,
            network=self._network,
            name=name,
            workspace=workspace,
            command=command,
            skill_root=self._skill_root,
            memory_limit_mb=self._memory_limit_mb,
            nproc_limit=self._nproc_limit,
        )
        proc = await asyncio.to_thread(_docker_spawn, argv)

        async def kill_and_reap(catch: type[BaseException], label: str) -> bool:
            """清理容器；返回「daemon 无响应」判定（任一 docker CLI 调用超时）。"""
            # 串行化清理：并发清理操作在 Windows 命名管道上互相拖慢，限流后排队执行。
            async with self._cleanup_sem:
                try:
                    unresponsive = bool(await asyncio.to_thread(_docker_kill, self._docker_path, name))
                except catch:
                    logger.debug("%s cleanup: kill failed", label, exc_info=True)
                    return False
                if unresponsive:
                    # daemon 不应答时 CLI 子进程也不会退出：白等一个周期不如直接放弃
                    # 并让调用方熔断（每个周期 10s）。poll 只做句柄回收。
                    proc.poll()
                    return True
                try:
                    await asyncio.wait_for(asyncio.to_thread(proc.wait), timeout=_REAP_WAIT_TIMEOUT)
                except catch:
                    logger.debug("%s cleanup: wait failed", label, exc_info=True)
                return False

        try:
            stdout, stderr = await asyncio.wait_for(
                asyncio.to_thread(proc.communicate),
                timeout=timeout,
            )
            return _format_result(proc.returncode, stdout, stderr)
        except TimeoutError:
            unresponsive = await kill_and_reap(Exception, "timeout")
            if not unresponsive:
                return _TIMEOUT_RESULT.format(timeout=timeout)
            # 命令超时 + 清理链全线超时 = daemon 挂了，不是命令慢：熔断并给出可操作的诊断。
            self._pause(_PROBE_HUNG)
            logger.warning("docker CLI did not answer during cleanup of %s", name)
            return _TIMEOUT_RESULT.format(timeout=timeout) + _DAEMON_HINT.format(
                cooldown=int(_DEGRADED_COOLDOWN_SECONDS)
            )
        except asyncio.CancelledError:
            await kill_and_reap(BaseException, "cancel")
            raise

    def __repr__(self) -> str:
        return f"DockerRunner(image={self._image!r}, network={self._network!r}, available={self.available})"
