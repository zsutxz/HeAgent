"""run 收尾时的 VCS 事实采集（vcs_state）。

本模块属于 ``engine/`` 运行时治理层（见 ``docs/frame/engine.md`` 4.12）：用**一次性只读**的 git
子命令，回答「这次 run 改了什么、提交了什么」，结果由 ``agent/run_persist.py`` 在收尾时写进
``RunSnapshot`` 的 run 事实三字段（``commits`` / ``dirty_files`` / ``base_head``，见 ``engine/store.py``）。

设计约束（E85-R2 / AD-84 同风格的 engine 治理口径）：

- **幂等、无隐藏状态**：不缓存、不建索引、不写盘，每次调用都从磁盘现读；
- **失败只告警不阻断**：非 git / 无 git / 超时 / 非零退出一律返回确定性空值 + 一条
  ``vcs_state event=collect_failed reason=<…>`` 的 WARNING——采集是收尾路径上的**附属**信息，
  不能因为「这台机器没装 git」就让一次已经跑完的 run 变成失败；
- **起点只取 sha**：``current_head()`` 是 ``collect_vcs_state()`` 的「只要区间左端」特化（一条
  ``rev-parse``），供 run 起点记基线，避免为一个大仓 ``status`` 付整份采集的钱；
- **非 git 不 spawn**：先判 ``<root>/.git`` 是否存在（worktree / submodule 里 ``.git`` 是**文件**，
  所以用 ``exists()`` 而非 ``is_dir()``），不存在就直接返回空值、**不**打 WARNING（那不是故障，
  是「这个工作区不受版本控制」这一正常事实）；
- **依赖方向**：只 import stdlib，不 import ``agent/`` / ``goal/`` / ``cli/``（INV-2）。

``dirty_files`` 的三态语义由本模块承兑：``None`` = **未采集**（非 git / 采集失败 / 旧快照缺键），
``0`` = **采集成功且工作树确实干净**。失败路径绝不许写成 ``0``，否则下游 ledger 会把「没采集到」
误报成「干净」。
"""

from __future__ import annotations

import logging
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

#: 单条只读 git 命令的超时（秒）。刻意做成模块常量而不是配置项：它是「别让收尾卡死」的
#: 兜底上限，用户没有按机器调它的正当理由（大仓的 ``status`` 首跑可能要几十秒，120s 留足余量）。
_VCS_TIMEOUT_SECONDS = 120.0

#: ``collect_failed`` 的具名 reason：超时 / 宿主没有 git / 其余（损坏仓库、非零退出、权限……）。
#: 三个值都是稳定字面量，供日志 grep 与测试断言使用，不跟着异常类名漂。
_REASON_TIMEOUT = "timeout"
_REASON_NO_GIT = "no_git"
_REASON_ERROR = "error"


@dataclass(frozen=True)
class VcsState:
    """一次采集的 VCS 事实（快照三字段的来源）。

    - ``commits``：``base_head..HEAD`` 区间内的提交行，形如 ``"<sha>\\t<subject>"``，**按时间序**
      （老 → 新）。未给基线时为空列表。
    - ``dirty_files``：``git status --porcelain`` 的行数（未提交改动的文件数）；``None`` = 未采集，
      ``0`` = 采集成功且干净。
    - ``base_head``：本次区间的基线 commit sha；实际未给基线时退化为「采集时的 HEAD」。
    """

    commits: list[str] = field(default_factory=list)
    dirty_files: int | None = None
    base_head: str | None = None


def collect_vcs_state(
    root: str | Path,
    *,
    base_head: str | None = None,
    timeout_seconds: float = _VCS_TIMEOUT_SECONDS,
) -> VcsState:
    """采集 ``root`` 这一个工作区的 VCS 事实（只读；失败 ⇒ 空值 + WARNING，绝不抛）。

    ``base_head`` 是「本 run 开始时的 HEAD」：收尾采集时一并传进来，``commits`` 才能限成
    「这轮 run 内的提交」（``<base>..HEAD``）。不传时区间退化为 ``HEAD..HEAD`` ⇒ ``commits`` 为空，
    ``base_head`` 取采集时的 HEAD——这样「只想知道脏文件数」的调用方不必先读一次 HEAD。

    ``timeout_seconds <= 0`` **不**降级为「不超时」，而是抛 :class:`ValueError`：收尾路径上的
    「永不超时」几乎总是调用方写错了参数，静默接受等于埋一个可能永挂的钩子（fail-loud）。
    """
    if timeout_seconds <= 0:
        raise ValueError(f"timeout_seconds must be positive, got {timeout_seconds!r}")

    root_path = Path(root)
    # 非 git：0 次 spawn、不打 WARNING（`worktree add` / submodule 的 `.git` 是文件，故用 exists()）。
    if not root_path.is_dir() or not (root_path / ".git").exists():
        return VcsState()

    head, reason = _run_git(root_path, ("rev-parse", "HEAD"), timeout_seconds)
    if head is None:
        return _failed(reason)
    head = head.strip()

    status_out, reason = _run_git(root_path, ("status", "--porcelain"), timeout_seconds)
    if status_out is None:
        return _failed(reason)

    # 未给基线时把区间收缩成 head..head：`git log HEAD..HEAD` 为空，不需要特判分支。
    base = (base_head or "").strip() or head
    # `%x09` 才是 TAB（`%t` 在 pretty-format 里是 abbreviated tree hash）；`--reverse` 给时间序。
    log_out, reason = _run_git(root_path, ("log", "--reverse", "--format=%H%x09%s", f"{base}..{head}"), timeout_seconds)
    if log_out is None:
        return _failed(reason)

    return VcsState(
        commits=[line for line in log_out.splitlines() if line.strip()],
        dirty_files=sum(1 for line in status_out.splitlines() if line.strip()),
        base_head=base,
    )


def _run_git(root: Path, args: tuple[str, ...], timeout_seconds: float) -> tuple[str | None, str]:
    """跑一条只读 git 子命令，返回 ``(stdout, "")`` 或 ``(None, reason)``（不抛）。

    ``-c safe.directory=<root>`` 是刻意的：采集常在 9p / 属主不一致的工作区里发生（容器挂载、
    Windows 宿主 + WSL），git 的 dubious-ownership 检查会把**纯只读**命令也判死；这条 ``-c``
    只放宽「谁拥有这个目录」的判定，不改变只读语义（``rev-parse`` / ``status`` / ``log`` 都不写索引）。
    """
    command = ["git", "-c", f"safe.directory={root}", "-C", str(root), *args]
    try:
        completed = subprocess.run(  # noqa: S603  # nosec B603 - argv 由本模块构造，不经 shell，路径只作参数
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None, _REASON_TIMEOUT
    except FileNotFoundError:  # 宿主没有 git（PATH 里找不到可执行文件）
        return None, _REASON_NO_GIT
    except OSError:  # 权限 / 资源耗尽 / 解释器层面的其它 IO 失败
        return None, _REASON_ERROR
    if completed.returncode != 0:
        return None, _REASON_ERROR
    return completed.stdout, ""


def _warn_failure(reason: str) -> None:
    """失败路径的唯一告警出口（具名 reason，供 grep 与测试断言）。"""
    logger.warning("vcs_state event=collect_failed reason=%s", reason)


def _failed(reason: str) -> VcsState:
    """失败路径的唯一出口：一条具名 WARNING + 全新空 ``VcsState``（不共享可变默认）。"""
    _warn_failure(reason)
    return VcsState()


def current_head(root: str | Path, *, timeout_seconds: float = _VCS_TIMEOUT_SECONDS) -> str | None:
    """只取 ``HEAD`` 的 sha（一条 ``rev-parse``）；非 git / 失败 ⇒ ``None``（失败仍打 WARNING）。

    为什么单列一个函数：run **起点**只需要区间左端，而 :func:`collect_vcs_state` 还要跑一次
    ``status --porcelain``（大仓 / 9p 挂载上可达秒级）——起点是提交延迟敏感路径，不该为了
    记一个 sha 付整份采集的钱。``timeout_seconds <= 0`` 与采集器同口径：抛 ``ValueError``。
    """
    if timeout_seconds <= 0:
        raise ValueError(f"timeout_seconds must be positive, got {timeout_seconds!r}")
    root_path = Path(root)
    if not root_path.is_dir() or not (root_path / ".git").exists():
        return None
    head, reason = _run_git(root_path, ("rev-parse", "HEAD"), timeout_seconds)
    if head is None:
        _warn_failure(reason)
        return None
    return head.strip() or None


__all__ = [
    "VcsState",
    "collect_vcs_state",
    "current_head",
]
