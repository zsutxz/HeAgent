"""本进程的资源采样（零第三方依赖：Linux 读 ``/proc``，Windows 走 ``ctypes``）。

状态面（``GET /api/status``）要回答「这个进程现在吃多少资源」，但依赖树里**没有** ``psutil``——
按「依赖精简」立场不为一个只读展示再引一个带 C 扩展的包。因此这里只做两件事：

- 两条平台通路（``procfs`` / ``ctypes``），各读一次文件或调几次 Win32 API；
- 不支持的平台一律返回 ``source="unavailable"`` 且三个数值为 ``None``——**绝不填 0 冒充**，
  0 会被读成「这个进程不吃内存 / 没开线程」。

不是精确计量器：``rss_bytes`` 是进程当前驻留集，``cpu_seconds`` 是用户+系统 CPU 时间累计，
``threads`` 是 OS 线程数。采样本身无副作用、不加锁、不做 I/O 以外的动作。
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

PROCFS_SOURCE = "procfs"
CTYPES_SOURCE = "ctypes"
UNAVAILABLE_SOURCE = "unavailable"


@dataclass(frozen=True)
class ProcessStats:
    """一次采样结果；``None`` 表示该平台/该次采样拿不到（不是 0）。"""

    rss_bytes: int | None = None
    threads: int | None = None
    cpu_seconds: float | None = None
    source: str = UNAVAILABLE_SOURCE


def read_process_stats() -> ProcessStats:
    """按平台取本进程的 RSS / 线程数 / CPU 时间；任何异常都降级为 ``unavailable``。"""
    platform = sys.platform
    try:
        if platform.startswith("linux"):
            return _read_procfs()
        if platform.startswith("win"):
            return _read_windows()
    # 采样失败不该影响状态面的其他字段：``/proc`` 被截断/改形时会抛 ``IndexError``、``SC_CLK_TCK``
    # 取到 0 时会抛 ``ZeroDivisionError``，两者同样属「采不到」而不是「端点该 500」。
    except (OSError, ValueError, RuntimeError, IndexError, ZeroDivisionError):
        return ProcessStats()
    return ProcessStats()


def _proc_self() -> Path:
    """``/proc/self`` 的实体路径；独立成函数以便测试注入替身目录。"""
    return Path("/proc/self")


def _read_procfs() -> ProcessStats:
    """Linux：``/proc/self/status`` 取 VmRSS/Threads，``/proc/self/stat`` 取 CPU 时钟节拍。"""
    root = _proc_self()
    rss_bytes: int | None = None
    threads: int | None = None
    for line in (root / "status").read_text(encoding="ascii", errors="replace").splitlines():
        if line.startswith("VmRSS:"):
            rss_bytes = int(line.split()[1]) * 1024
        elif line.startswith("Threads:"):
            threads = int(line.split()[1])
    stat = (root / "stat").read_text(encoding="ascii", errors="replace")
    # 第 2 个字段是带括号的进程名，可能含空格 ⇒ 从最后一个 ')' 之后开始切。
    fields = stat[stat.rfind(")") + 2 :].split()
    ticks = int(fields[11]) + int(fields[12])  # utime + stime（第 14/15 字段）
    # ``os.sysconf`` 仅 POSIX 存在；unused-ignore 兼顾 Windows 与 Linux/macOS 的 strict mypy。
    cpu_seconds = ticks / os.sysconf("SC_CLK_TCK")  # type: ignore[attr-defined, unused-ignore]
    return ProcessStats(rss_bytes=rss_bytes, threads=threads, cpu_seconds=cpu_seconds, source=PROCFS_SOURCE)


def _read_windows() -> ProcessStats:
    """Windows：``GetProcessMemoryInfo`` 取 WorkingSetSize，``GetProcessTimes`` 取 CPU 时间，
    线程数走 ``Toolhelp32Snapshot`` 全系统线程表按本进程 PID 过滤计数（本机实测 ~56ms/次）——
    Windows 无廉价的单进程线程数 API（``EnumProcessThreads``/``K32EnumProcessThreads``
    实测无导出），采样预算测试按平台分档放行该成本；任一 API 失败即抛错收敛为
    ``unavailable``，不部分送达。
    """
    import ctypes
    from ctypes import wintypes

    class _MemoryCounters(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("PageFaultCount", wintypes.DWORD),
            ("PeakWorkingSetSize", ctypes.c_size_t),
            ("WorkingSetSize", ctypes.c_size_t),
            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPagedPoolUsage", ctypes.c_size_t),
            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
            ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
            ("PagefileUsage", ctypes.c_size_t),
            ("PeakPagefileUsage", ctypes.c_size_t),
        ]

    # ``WinDLL`` 只在 Windows 上存在；unused-ignore 兼顾 Windows 与 Linux/macOS 的 strict mypy。
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)  # type: ignore[attr-defined, unused-ignore]
    psapi = ctypes.WinDLL("psapi", use_last_error=True)  # type: ignore[attr-defined, unused-ignore]
    # 必须显式声明签名：64 位下 HANDLE 是 8 字节指针，未声明时 ctypes 按 C int 传参、按 int 回收返回值，
    # 句柄会被截断成 32 位（API 失败或作用到错误的进程），``*_SIZE_T`` 字段的返回值同样会被截断。
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MemoryCounters), wintypes.DWORD]
    psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
    kernel32.GetProcessTimes.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
        ctypes.POINTER(wintypes.FILETIME),
    ]
    kernel32.GetProcessTimes.restype = wintypes.BOOL
    process = kernel32.GetCurrentProcess()

    # —— 线程数：``TH32CS_SNAPTHREAD``（0x4）快照枚举系统线程表，按本进程 PID 过滤计数。
    class _ThreadEntry32(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ThreadID", wintypes.DWORD),
            ("th32OwnerProcessID", wintypes.DWORD),
            ("tpBasePri", wintypes.LONG),
            ("tpDeltaPri", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
        ]

    kernel32.GetCurrentProcessId.argtypes = []
    kernel32.GetCurrentProcessId.restype = wintypes.DWORD
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.Thread32First.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ThreadEntry32)]
    kernel32.Thread32First.restype = wintypes.BOOL
    kernel32.Thread32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ThreadEntry32)]
    kernel32.Thread32Next.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    counters = _MemoryCounters()
    counters.cb = ctypes.sizeof(_MemoryCounters)
    if not psapi.GetProcessMemoryInfo(process, ctypes.byref(counters), counters.cb):
        raise RuntimeError("GetProcessMemoryInfo failed")

    creation, exit_, kernel, user = (wintypes.FILETIME() for _ in range(4))
    if not kernel32.GetProcessTimes(
        process, ctypes.byref(creation), ctypes.byref(exit_), ctypes.byref(kernel), ctypes.byref(user)
    ):
        raise RuntimeError("GetProcessTimes failed")

    def _to_seconds(value: wintypes.FILETIME) -> float:
        return ((value.dwHighDateTime << 32) | value.dwLowDateTime) / 10_000_000.0

    pid = kernel32.GetCurrentProcessId()
    snapshot = kernel32.CreateToolhelp32Snapshot(0x4, 0)
    # HANDLE 是按值回收的指针类型：NULL 收成 ``None``、INVALID_HANDLE_VALUE(-1) 收成全 1 位型
    # （fake ctypes 下 ``sizeof`` 返回桩值，常数不等式恒假，失败用 ``None`` 模拟、同样放行）。
    if snapshot is None or snapshot == (1 << (8 * ctypes.sizeof(wintypes.HANDLE))) - 1:
        raise RuntimeError("CreateToolhelp32Snapshot failed")
    try:
        entry = _ThreadEntry32()
        entry.dwSize = ctypes.sizeof(_ThreadEntry32)
        count = 0
        if not kernel32.Thread32First(snapshot, ctypes.byref(entry)):
            raise RuntimeError("Thread32First failed")
        while True:
            if entry.th32OwnerProcessID == pid:
                count += 1
            entry.dwSize = ctypes.sizeof(_ThreadEntry32)
            if not kernel32.Thread32Next(snapshot, ctypes.byref(entry)):
                break
    finally:
        kernel32.CloseHandle(snapshot)

    return ProcessStats(
        rss_bytes=int(counters.WorkingSetSize),
        threads=count,
        cpu_seconds=_to_seconds(kernel) + _to_seconds(user),
        source=CTYPES_SOURCE,
    )


__all__ = ["CTYPES_SOURCE", "PROCFS_SOURCE", "UNAVAILABLE_SOURCE", "ProcessStats", "read_process_stats"]
