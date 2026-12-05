"""终端键盘监听：运行期间按两次 Esc（双击）打断当前 run。

``KeyInterruptMonitor`` 在后台线程监听标准输入，检测到 Esc（0x1B）后经
``loop.call_soon_threadsafe`` 置位 ``asyncio.Event``，供 CLI 交互模式取消当前
正在执行的 ``AgentLoop.run_stream`` 并回到输入状态（程序不退出）。

需在 ``DOUBLE_PRESS_INTERVAL`` 秒内连按两次 Esc 才触发打断（单次不打断），
用于降低误触概率。

按 Esc 暂停当前 run，按 Enter 恢复；双击 Esc 打断（暂停不取消 run）。

跨平台实现：
- Windows：经 ``PeekConsoleInputW`` 窥视输入队列队首，只对「键按下」记录 ``getwch``
  （ConPTY 合成的焦点/鼠标等非按键记录会被 ``kbhit`` 误报为可读而 ``getwch`` 不消费，
  盲读会在队首非按键记录上永久阻塞）；
- POSIX：``select`` + 原始终端模式（关 ICANON/ECHO/IXON）。

关 IXON 以禁用 XON/XOFF 流控，避免运行期间按 Ctrl+S 冻结输出流。仅改输入标志、
保留 OPOST，流式输出排版不受影响。

非 tty 标准输入（管道/重定向）时自动停用（``active=False``），run 正常跑完。
"""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import logging
import os
import sys
import threading
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from asyncio import AbstractEventLoop
    from collections.abc import Iterator
    from typing import Any

logger = logging.getLogger(__name__)

# Esc = 0x1B（27）。POSIX raw 模式下，方向键/功能键以 ESC 开头的转义序列（如 ESC [ A）
# 也以 0x1B 作为首字节，故需探测后续字节区分「单独 Esc」与转义序列（见 _read_key_posix）。
# Windows msvcrt.getwch 对 Esc 返回 \x1b，方向键返回 \x00 / \xe0 前缀，天然可区分。
ESC = 27

# Enter 键码：Windows msvcrt.getwch 对 Enter 返回 \r（13）；POSIX raw 模式（ICRNL 开启）
# 下 Enter 键的 CR 被转换为 \n（10）。两种都认，避免跨平台差异。
ENTER = 13  # \r（CR）
LF = 10  # \n（NL）

# 双击 Esc 的最大间隔（秒）：间隔内连按两次 Esc 判定为「双击打断」；
# 超过间隔无第二次按键则判定为「单击暂停」。同一值承担消歧窗口与暂停响应延迟。
DOUBLE_PRESS_INTERVAL = 1.0


def _stdin_is_tty() -> bool:
    """标准输入是否为交互式终端（非管道/重定向）。"""
    return hasattr(sys.stdin, "isatty") and bool(sys.stdin.isatty())


@contextlib.contextmanager
def _unix_raw_mode() -> Iterator[None]:
    """临时切 stdin 为非 canonical、无回显、关 IXON；退出时恢复原属性。"""
    import termios

    # termios 是 POSIX 专属模块：typeshed 在非 POSIX 平台不暴露其属性，
    # 统一经 Any 访问避免跨平台 mypy 误报（与 engine/persist.py 处理 fcntl 同法）。
    t: Any = termios
    fd = sys.stdin.fileno()
    old = t.tcgetattr(fd)
    new = t.tcgetattr(fd)
    new[0] &= ~t.IXON  # c_iflag：关输出流控（禁用 XON/XOFF）
    new[3] &= ~(t.ICANON | t.ECHO)  # c_lflag：关 canonical/回显
    t.tcsetattr(fd, t.TCSANOW, new)
    try:
        yield
    finally:
        t.tcsetattr(fd, t.TCSADRAIN, old)


# ── Windows 控制台输入队列窥视 ──
# ConPTY（VS Code 终端 / Windows Terminal）会向输入队列合成焦点、鼠标、窗口尺寸
# 等非按键记录：kbhit() 对任何待决记录都返回 True，而 getwch() 只消费按键记录，
# 队首滞留非按键记录时直接 getwch() 会永久阻塞。故读键前先窥视队首事件，只认
# 「键按下」记录，其余逐条丢弃。

_KEY_EVENT = 0x0001  # Win32 INPUT_RECORD.EventType：按键事件


class _INPUT_RECORD(ctypes.Structure):
    """Win32 INPUT_RECORD 的只读近似：只需 EventType 与 KEY_EVENT_RECORD.bKeyDown。"""

    _fields_ = [
        ("EventType", ctypes.c_ushort),
        ("_pad", ctypes.c_ushort),  # 真实布局中 Event 联合体 4 字节对齐，起始于偏移 4
        ("bKeyDown", ctypes.c_int32),  # 仅 KEY_EVENT 下有效（KEY_EVENT_RECORD 首字段）
        ("_event_tail", ctypes.c_ubyte * 12),  # 占位撑到真实记录大小（16 字节）以上
    ]


def _console_input_handle() -> int:
    """标准输入对应的控制台输入缓冲句柄；取不到时返回无效句柄（窥视按队列空处理）。"""
    import msvcrt

    msvcrt_mod: Any = msvcrt  # Linux 平台 typeshed 不暴露 msvcrt 属性（同 _unix_raw_mode）
    try:
        handle: int = msvcrt_mod.get_osfhandle(sys.stdin.fileno())
    except (OSError, ValueError):
        return -1  # INVALID_HANDLE_VALUE
    return handle


def _front_is_key_or_drop(handle: int) -> bool:
    """窥视输入队列队首：「键按下」记录返回 True；非按键记录逐条丢弃；队列空返回 False。

    PeekConsoleInputW 只看不取；非按键记录（焦点/鼠标/窗口尺寸/键释放）经
    ReadConsoleInputW 取走丢弃，getwch 由此只会面对真正的按键记录。窥视或丢弃
    失败一律按「无按键」处理——宁可漏键也不回到阻塞挂死。
    """
    kt: Any = ctypes  # typeshed 仅在 Windows 暴露 windll（CI mypy 在 Ubuntu），经 Any 访问
    kernel32 = kt.windll.kernel32
    while True:
        record = _INPUT_RECORD()
        read = ctypes.c_ulong(0)
        if (
            not kernel32.PeekConsoleInputW(ctypes.c_void_p(handle), ctypes.byref(record), 1, ctypes.byref(read))
            or read.value == 0
        ):
            return False
        if record.EventType == _KEY_EVENT and record.bKeyDown:
            return True
        if (
            not kernel32.ReadConsoleInputW(ctypes.c_void_p(handle), ctypes.byref(record), 1, ctypes.byref(read))
            or read.value == 0
        ):
            return False  # 丢弃失败：保守当作无按键，避免死循环


class KeyInterruptMonitor:
    """后台监听按键：Esc 置位 ``pause_toggle``（暂停）；Enter 置位 ``resume``（恢复）；双击 Esc 置位 ``interrupted``（打断）。"""

    def __init__(self) -> None:
        self.interrupted: asyncio.Event = asyncio.Event()
        self.pause_toggle: asyncio.Event = asyncio.Event()
        self.resume: asyncio.Event = asyncio.Event()
        self._active = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._stack: contextlib.ExitStack | None = None
        # POSIX 读键用的一字节回退缓冲：peek 到转义序列后续字节 / 双击的第二个 Esc 时先放回这里，
        # 下次 _read_key_posix 优先从这里取，避免字节丢失。
        self._pending: list[int] = []

    @property
    def active(self) -> bool:
        """是否真正在监听（非 tty 时为 False）。"""
        return self._active

    def start(self, loop: AbstractEventLoop) -> None:
        """启动监听。非 tty 时静默跳过（不置 active）。"""
        if not _stdin_is_tty():
            return
        self._stop.clear()
        self._stack = contextlib.ExitStack()
        if os.name == "posix":
            self._stack.enter_context(_unix_raw_mode())
        self._drain_pending_keys()
        self._active = True
        self._thread = threading.Thread(
            target=self._poll,
            args=(loop,),
            name="heagent-key-monitor",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        """停止监听并恢复终端状态；幂等，可安全多次调用。"""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=0.5)
            self._thread = None
        if self._stack is not None:
            self._stack.close()
            self._stack = None
        self._active = False

    # ── 内部 ──

    def _drain_pending_keys(self) -> None:
        """丢弃监听启动前残留在输入缓冲的按键。

        不排空的话，残留按键会被监听线程立即读走、误打断刚启动的 run。
        Windows 经事件窥视排空（kbhit 会把 ConPTY 合成的非按键记录误报为可读，
        不能用它驱动循环）；POSIX 须在 raw 模式下排空（canonical 模式 select
        只对完整行报告可读）。
        """
        if os.name == "nt":
            import msvcrt

            # 经 Any 访问：msvcrt 是 Windows 专属模块，Linux 平台（CI 的 mypy 在 Ubuntu）
            # typeshed 不暴露其属性——与 _unix_raw_mode 的 termios 同法。
            msvcrt_mod: Any = msvcrt
            handle = _console_input_handle()
            while _front_is_key_or_drop(handle):
                msvcrt_mod.getwch()
        else:
            import select

            while True:
                ready, _, _ = select.select([sys.stdin], [], [], 0)
                if not ready:
                    break
                if not sys.stdin.buffer.read(1):
                    break

    def _poll(self, loop: AbstractEventLoop) -> None:
        """后台线程主循环：Esc 置位暂停；Enter 置位恢复；双击 Esc 置位打断。"""
        try:
            while not self._stop.is_set():
                key = self._read_key()
                if key is None:
                    return  # stop 置位
                if key == ESC:
                    # 消歧：在 DOUBLE_PRESS_INTERVAL 内再读一键。
                    # 读到第二个 Esc → 双击打断；超时（无键）→ 单击暂停；
                    # 消歧窗口内读到 Enter → 一并置位恢复（Esc+Enter 快速连按）。
                    second = self._read_key(timeout=DOUBLE_PRESS_INTERVAL)
                    if second == ESC:
                        loop.call_soon_threadsafe(self.interrupted.set)
                        return
                    loop.call_soon_threadsafe(self.pause_toggle.set)
                    if second in (ENTER, LF):
                        loop.call_soon_threadsafe(self.resume.set)
                elif key in (ENTER, LF):
                    loop.call_soon_threadsafe(self.resume.set)
        except Exception as exc:  # 终端关闭 / stdin 不可读：静默退出，不影响主流程
            logger.debug("Key monitor poll aborted: %s", exc)

    def _read_key(self, *, timeout: float | None = None) -> int | None:
        """阻塞直到读到一键 / stop / 超时；返回键码（int）或 None（stop/超时）。

        ``timeout=None`` 表示无限等待；否则超时后返回 None。
        """
        if os.name == "nt":
            return self._read_key_windows(timeout)
        return self._read_key_posix(timeout)

    def _read_key_windows(self, timeout: float | None = None) -> int | None:
        import msvcrt

        msvcrt_mod: Any = msvcrt  # Linux 平台下 typeshed 不暴露其属性（同 _drain_pending_keys）
        deadline = None if timeout is None else time.monotonic() + timeout
        handle = _console_input_handle()
        while not self._stop.is_set():
            # 只在队首确为「键按下」记录时才 getwch：kbhit 对非按键记录也报 True，
            # 直接读会在队首非按键记录上永久阻塞（模块头 ConPTY 说明）。
            if _front_is_key_or_drop(handle):
                return ord(msvcrt_mod.getwch())
            if deadline is not None and time.monotonic() >= deadline:
                return None
            time.sleep(0.02)
        return None

    def _read_key_posix(self, timeout: float | None = None) -> int | None:
        import select

        deadline = None if timeout is None else time.monotonic() + timeout
        while not self._stop.is_set():
            # 优先返回被 peek 放回的字节（转义序列后续 / 双击的第二个 Esc）。
            if self._pending:
                return self._pending.pop(0)
            wait = 0.05
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                wait = min(0.05, remaining)
            ready, _, _ = select.select([sys.stdin], [], [], wait)
            if not ready:
                continue
            data = sys.stdin.buffer.read(1)
            if not data:
                # EOF：stdin 恒就绪但 read 恒空——不 sleep 就是紧循环烧 CPU。
                time.sleep(0.05)
                continue
            key = data[0]
            if key == ESC:
                # 读到 Esc：探测 0.05s 内是否紧跟字节，区分「转义序列」与「双击 Esc」。
                # - 无后续字节 → 单独 Esc（单击暂停）；
                # - 后续是 Esc → 双击打断：返回本 Esc，第二个 Esc 放回 pushback 交给 _poll 消歧；
                # - 后续是其他字节（[ / O 等）→ 方向键/功能键转义序列：跳过本 Esc，后续字节放回继续读。
                ready2, _, _ = select.select([sys.stdin], [], [], 0.05)
                if ready2:
                    nxt = sys.stdin.buffer.read(1)
                    if nxt:
                        self._pending.append(nxt[0])
                        if nxt[0] == ESC:
                            return ESC
                        continue
                return ESC
            return key
        return None
