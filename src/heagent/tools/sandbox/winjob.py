"""Windows Job Objects 沙箱后端（进程级隔离，Windows-only）。

Job Object API 包裹子进程：句柄关闭或父进程退出时 OS 经
``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`` 自动终止全部子进程。不可用时优雅降级
Passthrough。收尾语义（``_format_result`` / ``_TIMEOUT_RESULT``）复用
:mod:`.process` 内核。

⚠ 非完美边界：仅进程级隔离，无文件系统 / 网络隔离，须 OS 级沙箱兜底（见 CLAUDE.md）。
"""

from __future__ import annotations

import asyncio
import logging

# Job Object 后端只启动固定形态的解释器子进程。
import subprocess  # nosec B404
import sys
from typing import TYPE_CHECKING

from heagent.tools.sandbox.contracts import SandboxTier
from heagent.tools.sandbox.process import (
    _REAP_WAIT_TIMEOUT,
    _TIMEOUT_RESULT,
    PassthroughRunner,
    _env_allowlist,
    _format_result,
    sandbox_launch_workspace,
    scrub_sensitive_env,
)

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Any


logger = logging.getLogger(__name__)


def _winjob_spawn(command: str, workspace: Path | None) -> subprocess.Popen[bytes]:
    """启动 WinJob 子进程——**单处**决定 ``cwd`` 是否传入（E40-D3 的可测缝）。

    未 bind 会话目录时与改动前逐字段一致（不传 ``cwd``，不改既有进程语义）。抽成模块级
    纯函数（不触任何 Windows 内核 API）使该决定能在非 Windows 平台被断言：原实现把它写在
    ``run()`` 的两条 ``subprocess.Popen`` 分支里，Linux CI 上无法覆盖（测试整段跳过）。

    ⚠ 目录约定而非安全边界：``cwd`` 只决定子进程工作目录，WinJob 不提供任何文件系统 /
    网络隔离（仅进程级 Job Objects），须 OS 级沙箱兜底。
    """
    # noqa 依据：``command`` 就是 ``shell`` 工具的用户/LLM 命令（不可信是本模块的前提），
    # 隔离由 Job Objects + OS 级沙箱兜底承担，而非靠这里「检查输入」；``cmd`` 为 Windows
    # 系统内置解释器，无绝对路径可给（沿用改动前的调用形态）。
    if workspace is None:
        return subprocess.Popen(  # nosec B603 B607  # noqa: S603
            ["cmd", "/c", command],  # nosec B607 - 系统命令按可执行路径检索，非用户输入 # noqa: S607
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=scrub_sensitive_env(allowlist=_env_allowlist()),
        )
    return subprocess.Popen(  # nosec B603 B607  # noqa: S603
        ["cmd", "/c", command],  # nosec B607 - 系统命令按可执行路径检索，非用户输入 # noqa: S607
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=str(workspace),
        env=scrub_sensitive_env(allowlist=_env_allowlist()),  # Phase 4 V1：与 asyncio 路径同一卫生基线
    )


def _winjob_platform_available() -> bool:
    """平台探测：非 Windows 即不可用；Windows 上经 ctypes 探针确认 Job Object API。"""
    if sys.platform != "win32":
        return False
    try:
        import ctypes

        _ = ctypes.windll.kernel32.CreateJobObjectW
        return True
    except (ImportError, AttributeError, OSError):
        return False


def _load_kernel32() -> Any:
    """Windows-only kernel32 加载单点（Linux 不调用；经 Any 返回避开 typeshed 平台桩）。

    ``use_last_error=True``：``ctypes.get_last_error()`` 只在独立 ``WinDLL`` 实例上返回
    本模块调用后的真实错误码——共享 ``windll`` 实例不捕获线程本地错误，失败日志恒 0
    （诊断失效）。模块级函数即测试缝：用例 monkeypatch 本名顶替 kernel32，不再 patch
    共享 windll 单例（全局状态，波及面大）。
    """
    import ctypes

    # `ctypes.WinDLL` 只存在于 Windows（typeshed 按平台条件声明）⇒ 静态属性访问会在
    # Linux 上报 `attr-defined`（容器与 Linux CI 必红），故按名字取。B009「常量 getattr」
    # 的通用告警在这里正是平台差异所需，就地豁免。
    kernel32: Any = getattr(ctypes, "WinDLL")("kernel32", use_last_error=True)  # noqa: B009
    return kernel32


class WinJobBackend:
    """Windows Job Objects 沙箱后端（进程级隔离，仅 Windows）。

    用 Windows Job Object API 包裹子进程：job 句柄关闭或父进程退出时，OS 会按
    ``JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE`` 自动终止所有子进程。

    平台不可用时优雅降级到 :class:`PassthroughRunner`。
    """

    tier = SandboxTier.JOB

    def __init__(self, memory_limit_mb: int = 0, cpu_seconds: int = 0, nproc_limit: int = 0) -> None:
        # 资源限额（0=关闭）：
        # JOB_OBJECT_LIMIT_JOB_MEMORY / PROCESS_TIME / ACTIVE_PROCESS。
        # 触发为显性失败（进程被终止 → 非零退出码）。
        self._memory_limit_mb = memory_limit_mb
        self._cpu_seconds = cpu_seconds
        self._nproc_limit = nproc_limit

    @property
    def available(self) -> bool:
        """当前平台是否可用 Windows Job Objects。"""
        return _winjob_platform_available()

    def isolates_network(self) -> bool:
        """Job Objects 无网络约束能力，恒 False（Protocol 契约，见 contracts.CommandRunner）。"""
        return False

    async def run(self, command: str, *, timeout: int) -> str:
        """经 Windows Job Object 执行 shell 命令（限制进程树与内存，超限整组杀）。"""
        if not self.available:
            logger.warning("WinJobBackend not available; falling back to Passthrough")
            return await PassthroughRunner().run(command, timeout=timeout)

        import ctypes
        from ctypes import wintypes

        ctypes_win: Any = ctypes  # get_last_error 经 Any 访问（typeshed 平台桩限制）
        # kernel32 经模块级缝 _load_kernel32() 加载（use_last_error=True，失败日志才能
        # 拿到真实错误码，见其 docstring）；Structure / byref / sizeof 等跨平台属性本地直用。
        kernel32 = _load_kernel32()

        # ── Job Object 常量 ──
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000

        class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_ulonglong),
                ("PerJobUserTimeLimit", ctypes.c_ulonglong),
                ("LimitFlags", ctypes.c_ulong),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", ctypes.c_ulong),
                ("Affinity", ctypes.c_ulonglong),
                ("PriorityClass", ctypes.c_ulong),
                ("SchedulingClass", ctypes.c_ulong),
            ]

        class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ("IoInfo", ctypes.c_byte * 48),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        # ── 创建 Job Object ──
        hJob = kernel32.CreateJobObjectW(None, None)
        if not hJob:
            err = ctypes_win.get_last_error()
            logger.error("CreateJobObject failed (err=%d), falling back to Passthrough", err)
            return await PassthroughRunner().run(command, timeout=timeout)

        try:
            # Configure job limits：KILL_ON_JOB_CLOSE 恒开；资源限额按配置叠加（0=关闭，
            # flags 与现状一致）。限额触发 → 进程被终止 → 非零退出码（显性失败）。
            # ⚠ 常量值以 Windows SDK（winnt.h）为准：PROCESS_TIME=0x2、ACTIVE_PROCESS=0x8。
            # 位写错的后果：把 PROCESS_TIME 误写成 0x8 时，配了 CPU 限额置位的是
            # ACTIVE_PROCESS 而 ActiveProcessLimit 仍为 0——时间限额没生效，反而施加了
            # 「活动进程上限 0」。
            JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
            JOB_OBJECT_LIMIT_PROCESS_TIME = 0x00000002
            JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
            info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
            if self._memory_limit_mb > 0:
                info.BasicLimitInformation.LimitFlags |= JOB_OBJECT_LIMIT_JOB_MEMORY
                info.JobMemoryLimit = self._memory_limit_mb * 1024 * 1024
            if self._cpu_seconds > 0:
                info.BasicLimitInformation.LimitFlags |= JOB_OBJECT_LIMIT_PROCESS_TIME
                # PerProcessUserTimeLimit 单位为 100ns。
                info.BasicLimitInformation.PerProcessUserTimeLimit = self._cpu_seconds * 10_000_000
            if self._nproc_limit > 0:
                info.BasicLimitInformation.LimitFlags |= JOB_OBJECT_LIMIT_ACTIVE_PROCESS
                info.BasicLimitInformation.ActiveProcessLimit = self._nproc_limit

            JobObjectExtendedLimitInformation = 9
            ret = kernel32.SetInformationJobObject(
                wintypes.HANDLE(hJob),
                JobObjectExtendedLimitInformation,
                ctypes.byref(info),
                ctypes.sizeof(info),
            )
            if not ret:
                err = ctypes_win.get_last_error()
                logger.error("SetInformationJobObject failed (err=%d)", err)

            # ── 启动子进程 ──
            proc = await asyncio.to_thread(_winjob_spawn, command, sandbox_launch_workspace())

            # 加入 Job Object（返回值必须检查：失败 = KILL_ON_JOB_CLOSE 对这棵进程树无效
            # 且限额不生效——显性留痕后走既有超时回收路径，不让失败静默）
            assigned = kernel32.AssignProcessToJobObject(
                wintypes.HANDLE(hJob),
                wintypes.HANDLE(int(proc._handle)),  # type: ignore[attr-defined]  # Windows 私有句柄属性
            )
            if not assigned:
                err = ctypes_win.get_last_error()
                logger.warning(
                    "AssignProcessToJobObject failed (err=%d); job limits/KILL_ON_JOB_CLOSE inactive for this tree",
                    err,
                )

            # ── 等待结束 ──
            async def kill_and_reap(catch: type[BaseException], label: str) -> None:
                # Phase 4 V2：有界回收——无界 wait 在孙进程持管道时可无限挂起（超时/取消两路对称）。
                try:
                    proc.kill()
                    await asyncio.wait_for(asyncio.to_thread(proc.wait), timeout=_REAP_WAIT_TIMEOUT)
                except catch:
                    logger.debug("%s cleanup: kill/wait failed", label, exc_info=True)

            try:
                stdout, stderr = await asyncio.wait_for(
                    asyncio.to_thread(proc.communicate),
                    timeout=timeout,
                )
                return _format_result(proc.returncode, stdout, stderr)
            except TimeoutError:
                await kill_and_reap(Exception, "timeout")
                return _TIMEOUT_RESULT.format(timeout=timeout)
            except asyncio.CancelledError:
                await kill_and_reap(BaseException, "cancel")
                raise

        finally:
            kernel32.CloseHandle(wintypes.HANDLE(hJob))

    def __repr__(self) -> str:
        return f"WinJobBackend(available={self.available})"
