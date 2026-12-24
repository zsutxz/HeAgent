"""交互终端编辑、图片引用和本地下一步建议。"""

from __future__ import annotations

import base64
import os
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path
from typing import TYPE_CHECKING

import click

from heagent.cli.slash import complete_slash_names
from heagent.network.http_protocol import MAX_EVENT_TEXT_CHARS

if TYPE_CHECKING:
    from collections.abc import Iterator

    from heagent.cli.slash import SlashRegistry
    from heagent.network.cli_event_hub import CliEventHub

_CSI_FINALS = "@ABCDEFGHIJKLMNOPQRSTUVWXZ`abcdefghilmnprsu~"
_SS3_FINALS = "ABCDEFHMPQRSjklmnopqrstuvwxy"
_MAX_IMAGE = 1024 * 1024
_PNG = b"\x89PNG\r\n\x1a\n"


def clipboard_png() -> bytes:
    """读取系统剪贴板的图片格式，不把剪贴板文本当作文件名或命令。"""
    if sys.platform == "win32":
        script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "$i=[Windows.Forms.Clipboard]::GetImage(); if ($i) {"
            "$s=New-Object IO.MemoryStream; $i.Save($s,[Drawing.Imaging.ImageFormat]::Png); "
            "$s.WriteTo([Console]::OpenStandardOutput()) }"
        )
        command = ["powershell.exe", "-NoProfile", "-STA", "-NonInteractive", "-Command", script]
    elif sys.platform == "darwin":
        command = ["osascript", "-e", "the clipboard as «class PNGf»"]
    elif os.environ.get("WAYLAND_DISPLAY"):
        command = ["wl-paste", "--no-newline", "--type", "image/png"]
    else:
        command = ["xclip", "-selection", "clipboard", "-t", "image/png", "-o"]
    with tempfile.TemporaryFile() as output:
        subprocess.run(  # noqa: S603  # nosec B603 - 参数固定，剪贴板内容仅作为输出读取
            command, stdout=output, stderr=subprocess.DEVNULL, timeout=5, check=True
        )
        output.seek(0)
        if sys.platform == "darwin":
            raw = output.read(_MAX_IMAGE * 2 + 64).decode().strip()
            return bytes.fromhex(raw.removeprefix("«data PNGf").removesuffix("»"))
        return output.read(_MAX_IMAGE + 1)


def save_clipboard() -> str:
    data = clipboard_png()
    if not data.startswith(_PNG) or len(data) > _MAX_IMAGE:
        raise ValueError("需要不超过 1 MiB 的 PNG 剪贴板图片")
    folder = Path(".heagent/clipboard")
    try:
        resolved = folder.resolve()
    except RuntimeError as exc:  # Python 3.11 的 pathlib 用 RuntimeError 报告符号链接循环。
        raise ValueError("剪贴板目录存在循环符号链接") from exc
    if not resolved.is_relative_to(Path.cwd()):
        raise ValueError("剪贴板目录超出工作区")
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(dir=folder, suffix=".png", delete=False) as target:
        target.write(data)
        return Path(target.name).relative_to(Path.cwd()).as_posix()


def image_markdown(filename: str) -> str:
    path = Path(filename.strip().strip('"')).resolve(strict=True)
    if not path.is_relative_to(Path.cwd()) or not path.is_file():
        raise ValueError("请选择工作区内的图片文件")
    with path.open("rb") as stream:
        data = stream.read(_MAX_IMAGE + 1)
    if len(data) > _MAX_IMAGE:
        raise ValueError("图片超过 1 MiB")
    if data.startswith(_PNG):
        mime = "image/png"
    elif data.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    else:
        raise ValueError("只支持 PNG 或 JPEG 图片")
    return f"![image](data:{mime};base64,{base64.b64encode(data).decode('ascii')})"


def send_image(hub: CliEventHub | None, filename: str) -> None:
    if hub is None or hub.closing:
        click.echo("[image] CLI WS 未启用", err=True)
        return
    try:
        markdown = image_markdown(filename)
    except (OSError, RuntimeError, ValueError) as exc:
        click.echo(f"[image] {exc}", err=True)
        return
    hub.begin_run()
    try:
        for start in range(0, len(markdown), MAX_EVENT_TEXT_CHARS):
            hub.publish_text(markdown[start : start + MAX_EVENT_TEXT_CHARS])
        hub.publish_done("")
    finally:
        hub.end_run()
    click.echo(f"[image] 已发布到 CLI WS，当前订阅数 {hub.subscriber_count}")


def predict(prompt: str, answer: str) -> str:
    """只使用刚完成的对话生成下一步，不调用模型，不执行回答中的命令。"""
    topic = " ".join("".join(c if c.isprintable() else " " for c in prompt[:256]).split())[:32]
    if not topic or not answer.strip():
        return ""
    tail = answer[-800:].lower()
    if any(word in tail for word in ("失败", "报错", "failed", "error")):
        action = "定位失败原因，修复后重新验证"
    elif any(word in tail for word in ("未测试", "未运行", "未验证", "未执行", "尚未", "not run", "untested")):
        action = "运行相关测试并汇报结果"
    elif any(word in tail for word in ("方案", "计划", "建议", "plan", "proposal")):
        action = "按上述方案实施并验证"
    elif any(word in tail for word in ("完成", "通过", "passed", "implemented")):
        action = "检查改动和遗漏的边界情况"
    else:
        action = "列出下一步和验证方法"
    limit = shutil.get_terminal_size().columns - 4
    while topic and _width(f"针对「{topic}」，{action}") > limit:
        topic = topic[:-1]
    if topic:
        return f"针对「{topic}」，{action}"
    return action if _width(action) <= limit else ""


def _keys() -> Iterator[str]:
    while True:
        if sys.platform == "win32":
            import msvcrt

            key = msvcrt.getwch()
            if key in ("\0", "\xe0"):
                key = {"H": "\x1b[A", "P": "\x1b[B", "K": "\x1b[D", "M": "\x1b[C"}.get(msvcrt.getwch(), "")
        else:
            key = sys.stdin.read(1)
            if not key:
                raise EOFError
        yield from key


def _decoded_keys(keys: Iterator[str]) -> Iterator[str]:
    for key in keys:
        while key == "\x1b":
            key = next(keys)
            if key not in ("[", "O"):
                continue
            prefix = key
            params = ""
            key = next(keys)
            while " " <= key <= "?" and len(params) < 32:  # noqa: PLR2004
                params += key
                key = next(keys)
            # CSI 与 SS3 的单字节结束符不同，普通文本仍按原顺序交给编辑器。
            finals = _CSI_FINALS if prefix == "[" else _SS3_FINALS
            if key in finals:
                key = "\x1b" + params + key
                break
            yield from prefix + params
        yield key


def _paste(keys: Iterator[str]) -> str:
    chars: list[str] = []
    while True:
        char = next(keys)
        if char == "\x1b201~":
            break
        if char in "\r\n\t\u200c\u200d" or char.isprintable():
            chars.append(char)
    return "".join(chars).replace("\r\n", "\n").replace("\r", "\n")


def _width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text if not unicodedata.combining(c))


def _draw(text: str, cursor: int, hint: str) -> None:
    # 单行视窗用 ↵ 区分真实换行，避免长文本跨屏重画时覆盖上一轮回答。
    limit = max(4, shutil.get_terminal_size().columns - 4)
    left = text[max(0, cursor - limit) : cursor].replace("\n", "↵").expandtabs(4)
    while _width(left) > limit - 2:
        left = left[1:]
    right = text[cursor : cursor + limit].replace("\n", "↵").expandtabs(4)
    hint = "".join(c for c in hint[:limit] if c.isprintable())
    rest = (right + hint)[:limit]
    while _width(rest) > limit - _width(left):
        rest = rest[:-1]
    suffix = rest[len(right) :]
    sys.stdout.write(f"\r\x1b[2K> {left}{rest[: len(right)]}\x1b[2m{suffix}\x1b[0m\r\x1b[{2 + _width(left)}C")
    sys.stdout.flush()


def _edit_matches(registry: SlashRegistry, text: str, cursor: int, index: int, offset: int) -> list[str]:
    if cursor != len(text) or index != len(registry.history):
        return []
    matches = complete_slash_names(registry, text)
    if matches == [text.lower()]:
        return []
    return matches[offset:] + matches[:offset]


def edit(registry: SlashRegistry, keys: Iterator[str]) -> str:
    keys = _decoded_keys(keys)
    text = draft = notice = ""
    cursor = 0
    offset = 0
    index = len(registry.history)
    while True:
        matches = _edit_matches(registry, text, cursor, index, offset)
        hint = "  " + "  ".join(matches) if matches else (registry.preview if not text else "")
        _draw(text, cursor, notice or hint)
        notice = ""
        key = next(keys)
        previous, offset = offset, 0
        if key == "\r":
            return text
        if key in ("\x03", "\x04"):
            raise EOFError
        if key == "\t" and (matches or not text):
            text = matches[0] if matches else registry.preview
            cursor = len(text)
            continue
        if key in ("\x08", "\x7f"):
            if cursor:
                text = text[: cursor - 1] + text[cursor:]
                cursor -= 1
                index = len(registry.history)
            continue
        if key.startswith("\x1b"):
            code = key[1:]
            if matches and code in ("A", "B"):
                offset = (previous + (1 if code == "B" else -1)) % len(matches)
                continue
            if code in ("A", "B"):
                if index == len(registry.history):
                    draft = text
                index = max(0, min(len(registry.history), index + (1 if code == "B" else -1)))
                text = draft if index == len(registry.history) else registry.history[index]
                cursor = len(text)
            elif code in ("C", "D"):
                cursor = max(0, min(len(text), cursor + (1 if code == "C" else -1)))
            key = _paste(keys) if code == "200~" else ""
        elif key == "\x16":
            try:
                key = save_clipboard()
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                notice = f"  [图片] {exc}"
                continue
        elif key != "\n" and not key.isprintable():
            continue
        index = len(registry.history) if key else index
        text = text[:cursor] + key + text[cursor:]
        cursor += len(key)


def terminal_input(prompt: str, registry: SlashRegistry) -> str:
    if not sys.stdin.isatty() or not sys.stdout.isatty() or os.environ.get("TERM") == "dumb":
        return input(prompt)
    readline = sys.modules.get("readline")
    if readline and not registry.history:
        count = readline.get_current_history_length()
        for i in range(max(1, count - 999), count + 1):
            item = readline.get_history_item(i)
            if item and item.isprintable():
                registry.history.append(item)
    click.echo(prompt.removesuffix("> "), nl=False)
    with click.termui.raw_terminal():
        try:
            sys.stdout.write("\x1b[?2004h")
            text = edit(registry, _keys())
        finally:
            sys.stdout.write("\x1b[?2004l\r\x1b[2K")
    click.echo("> " + text)
    if text.strip():
        if readline and "\n" not in text:
            readline.add_history(text)
        registry.history.append(text)
        del registry.history[:-1000]
    return text
