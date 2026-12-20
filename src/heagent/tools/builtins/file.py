"""File read / write / edit tools scoped to the current workspace.

编辑护栏（实现见 :mod:`heagent.tools.edits`）：

- ``file_read`` 与 ``file_edit`` 共用**同一份文本形态**（去 BOM、行尾归一为 ``\n``），
  保证「读到的片段可直接拿去匹配」，不会因隐形 BOM 或 CRLF 而匹配失败；
- ``file_write`` / ``file_edit`` 落盘走 ``write_bytes``（不触发平台行尾翻译），写前留
  快照、写后回 ``+N -M`` diff 回执——旧版 ``file_write`` 只回 ``wrote N chars``，
  模型与用户都无法自证「实际改了什么」。
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import contextmanager
from typing import TYPE_CHECKING

from heagent.tools.decorator import tool
from heagent.tools.edits import (
    _BOM,
    MAX_DIFF_SOURCE_BYTES,
    read_text_file,
    render_diff,
    render_new_file,
    snapshot_before_write,
    write_text_file,
)
from heagent.tools.path_safety import (
    WorkspacePathError,
    check_read_denied,
    check_write_denied,
    resolve_workspace_path,
    workspace_root,
)
from heagent.tools.runtime import RuntimeSlot

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

#: 大文件进度阈值（**字节**）：超过该大小的读 / 写才上报进度，小文件走零回调路径。
FILE_PROGRESS_MIN_BYTES = 10 * 1024 * 1024
#: 分块读写的块大小（**字节**）：既是分块 I/O 的粒度，也是进度上报粒度。
FILE_PROGRESS_CHUNK_BYTES = 1024 * 1024

#: 进度上报签名：``(已处理字节, 计划总量字节)``——只交换原始整数，tools 侧不感知展示层类型。
FileProgressReporter = Callable[[int, int], None]

_RULE_PATHS: RuntimeSlot[set[Path]] = RuntimeSlot("heagent_file_rule_paths")


@contextmanager
def collect_file_paths(paths: set[Path] | None) -> Iterator[None]:
    """并行工具共享请求内的集合，嵌套运行单独绑定。"""
    with _RULE_PATHS.bind(paths):
        yield


def _record_path(resolved: Path) -> None:
    paths = _RULE_PATHS.get()
    if paths is not None:
        paths.add(resolved)


_FILE_PROGRESS: RuntimeSlot[FileProgressReporter] = RuntimeSlot("heagent_file_progress")


@contextmanager
def file_progress(reporter: FileProgressReporter | None) -> Iterator[None]:
    """在当前上下文绑定大文件读写进度上报器（``None`` = 解绑）。

    与 ``heagent.context.compressor.compression_progress`` 同形态：只做上下文内绑定，不改进程
    默认值。``asyncio.to_thread`` 会复制上下文，因此工作线程里的分块 I/O 读到同一个 reporter。
    """
    with _FILE_PROGRESS.bind(reporter):
        yield


def _progress_reporter(planned: int) -> FileProgressReporter | None:
    """计划量不足阈值时直接返回 ``None``：小文件因此零回调开销。"""
    if planned <= FILE_PROGRESS_MIN_BYTES:
        return None
    return _FILE_PROGRESS.get()


def _writable(path: str) -> Path | str:
    """解析可写目标并做写 deny 检查；失败时返回错误消息（字符串），成功返回路径。

    ``check_write_denied`` 显式带运行时绑定根：项目声明区（``<root>/.heagent/{runs,cron,memory}``）
    随根走，不传根时它回落 cwd —— 从子目录启动或 HTTP 多项目服务时会锚到错的项目。读侧
    （``file_read`` / ``file_search``）一直是 ``workspace_root()``，写侧此前漏传，两档口径由此对齐。
    """
    try:
        resolved = resolve_workspace_path(path)
    except WorkspacePathError as exc:
        return f"Error: {exc}"
    reason = check_write_denied(path, workspace_root())
    if reason is not None:
        return f"Error: {reason}"
    _record_path(resolved)
    return resolved


def _read_for_diff(path: Path) -> str | None:
    """读旧内容供 diff 回执使用；不存在 / 超限 / 不可解码 → ``None``（回执退化为计数）。"""
    try:
        if not path.is_file() or path.stat().st_size > MAX_DIFF_SOURCE_BYTES:
            return None
        return read_text_file(path).text
    except (OSError, UnicodeDecodeError):
        return None


# file_read 的字节上限：对齐 content_search 的 10MB（大文件全量
# 解码进内存 + 整段进 LLM 上下文）。file_edit/diff 的源回执仍走各自的既有上限。
_FILE_READ_MAX_BYTES = 10 * 1024 * 1024


def _read_bytes_bounded(path: Path, cap: int) -> tuple[bytes, bool]:
    """分块读取至多 ``cap`` 字节（多读 1 字节仅供判截断），返回 ``(原始字节, 是否截断)``。

    与一次 ``fh.read(cap + 1)`` 返回**完全相同的字节**；区别只是读被切成
    ``FILE_PROGRESS_CHUNK_BYTES`` 大小的块，并在文件本身超过 ``FILE_PROGRESS_MIN_BYTES`` 时逐块上报
    （阈值按**文件大小**判，进度总量按**计划读取量** ``min(文件大小, cap)`` 报——大文件被读上限截断，
    以文件大小当总量会让进度永远到不了 100%）。
    """
    try:
        size = path.stat().st_size
    except OSError:  # 取不到文件大小时不上报，读本体照旧（错误由调用方统一收敛）
        size = 0
    planned = min(size, cap)
    report = _progress_reporter(size)
    limit = cap + 1
    buf = bytearray()
    with path.open("rb") as fh:
        while len(buf) < limit:
            chunk = fh.read(min(FILE_PROGRESS_CHUNK_BYTES, limit - len(buf)))
            if not chunk:
                break
            buf += chunk
            if report is not None:
                report(min(len(buf), planned), planned)
    return bytes(buf), len(buf) > cap


def _read_text_bounded(path: Path, cap: int | None = _FILE_READ_MAX_BYTES) -> tuple[str, bool]:
    """字节上限内的读取，与 ``read_text_file`` 同一文本形态（去 BOM、行尾归一 ``\n``）。

    返回 ``(text, truncated)``。``cap=None`` 放开字节上限（显式 offset/limit 分页径——
    截断发生在行切分前会让「用 offset/limit 读后续行」的指引不可达）。截断边界可能落在
    多字节 UTF-8 字符中间 ⇒ 仅截断读用 ``errors="replace"``；完整读保持严格解码。
    """
    if cap is None:
        raw = path.read_bytes()
        has_bom = raw.startswith(_BOM)
        if has_bom:
            raw = raw[len(_BOM) :]
        return raw.decode("utf-8").replace("\r\n", "\n"), False
    raw, truncated = _read_bytes_bounded(path, cap)
    if truncated:
        raw = raw[:cap]
    has_bom = raw.startswith(_BOM)
    if has_bom:
        raw = raw[len(_BOM) :]
    text = raw.decode("utf-8", errors="replace" if truncated else "strict")
    return text.replace("\r\n", "\n"), truncated


def _write_text_progress(path: Path, content: str) -> None:
    """把 ``content`` 以 UTF-8 分块写入 ``path``。

    落盘字节与 ``path.write_bytes(content.encode("utf-8"))`` **逐字节相同**（含空内容建空文件），
    超过 ``FILE_PROGRESS_MIN_BYTES`` 时按块上报进度。
    """
    data = content.encode("utf-8")
    report = _progress_reporter(len(data))
    with path.open("wb") as fh:
        written = 0
        for offset in range(0, len(data), FILE_PROGRESS_CHUNK_BYTES):
            fh.write(data[offset : offset + FILE_PROGRESS_CHUNK_BYTES])
            written += min(FILE_PROGRESS_CHUNK_BYTES, len(data) - offset)
            if report is not None:
                report(written, len(data))


def _receipt(header: str, body: str, snapshot: str | None) -> str:
    """拼装统一回执：``header`` + diff ``body`` +（可选）快照行。"""
    lines = [header]
    if body:
        lines.append(body)
    if snapshot:
        lines.append(f"snapshot: {snapshot}")
    return "\n".join(lines)


@tool(read_only=True)
async def file_read(
    path: str,
    offset: int | None = None,
    limit: int | None = None,
) -> str:
    """Read the contents of a file, optionally with line range.

    When ``offset`` and/or ``limit`` are provided, the file is read line-by-line
    (1-indexed).  The returned string includes the selected lines joined with
    newlines, with a tail note if lines were omitted.

    The returned text is the same form ``file_edit`` matches against (BOM stripped,
    line endings normalised to ``\\n``), so a snippet copied from here can be passed
    to ``file_edit`` verbatim.

    Parameters
    ----------
    path:
        Path to the file (relative to workspace or absolute).
    offset:
        1-based starting line number.  ``None`` (default) means start of file.
    limit:
        Maximum number of lines to return.  ``None`` (default) means all lines
        from ``offset`` to end of file.

    读取上限 10 MB 只作用于无分页参数的整读：超限文件只返回前 10 MB 并附尾注
    （与 ``content_search`` 同一上限口径）；带 ``offset`` / ``limit`` 时按整文件分页。
    ``file_edit`` 的匹配仍作用于完整文件，不受此上限影响。
    """
    try:
        resolved = resolve_workspace_path(path)
        denied = check_read_denied(path, workspace_root())
        if denied is not None:
            return f"Error: {denied}"
        _record_path(resolved)
        if not resolved.exists():
            return f"Error: file not found: {path}"
        if resolved.is_dir():
            return f"Error: path is a directory: {path}"

        # 阻塞读经线程卸载（项目全异步纪律，同 memory/skills 工具范式）；
        # exists()/is_dir() 等控制流用的廉价元数据调用有意不包。
        # 10MB 字节上限只作用于无分页参数的整读；带 offset/limit 时放开上限按整文件分页
        # （截断发生在行切分前会让「用 offset/limit 读后续行」的指引不可达）。
        text, file_truncated = await asyncio.to_thread(
            _read_text_bounded,
            resolved,
            None if (offset is not None or limit is not None) else _FILE_READ_MAX_BYTES,
        )

        if offset is None and limit is None:
            if file_truncated:
                mb = _FILE_READ_MAX_BYTES // (1024 * 1024)
                text += f"\n\n(truncated — file exceeds the {mb} MB read cap; use offset/limit to read later lines)"
            return text

        lines = text.splitlines()
        total = len(lines)

        # offset：从 1 开始，钳到 [1, total]
        start = (offset - 1) if offset is not None else 0
        if start < 0:
            start = 0
        if start >= total:
            return f"Error: offset {offset} exceeds file length ({total} lines)"

        # limit：行数
        end = start + limit if limit is not None and limit >= 0 else total
        if end > total:
            end = total

        selected = lines[start:end]
        result = "\n".join(selected)

        # 发生截断时追加尾部提示
        if start > 0 or end < total or file_truncated:
            notes: list[str] = []
            if start > 0:
                notes.append(f"{start} lines above")
            if end < total:
                notes.append(f"{total - end} lines below")
            if file_truncated:
                mb = _FILE_READ_MAX_BYTES // (1024 * 1024)
                notes.append(f"file exceeds the {mb} MB read cap")
            result += f"\n\n(truncated — {', '.join(notes)}, use offset/limit to navigate)"

        return result
    except WorkspacePathError as e:
        return f"Error: {e}"
    except Exception as e:
        return f"Error reading file: {e}"


@tool
async def file_write(path: str, content: str) -> str:
    """Write content to a file (full overwrite), creating parent directories as needed.

    Returns a ``+N -M`` diff summary of what changed, and leaves a pre-write snapshot
    for existing files.  For a targeted change prefer ``file_edit``: it rewrites only
    the matched snippet, so the rest of the file cannot be lost by truncation.

    Parameters
    ----------
    path:
        Path to the file (relative to workspace or absolute).
    content:
        Full new content of the file (written verbatim; line endings are not translated).
    """
    resolved = _writable(path)
    if isinstance(resolved, str):
        return resolved
    try:
        await asyncio.to_thread(resolved.parent.mkdir, parents=True, exist_ok=True)
    except OSError as exc:
        return f"Error writing file: {exc}"

    existed = await asyncio.to_thread(resolved.is_file)
    previous = await asyncio.to_thread(_read_for_diff, resolved)
    snapshot = await asyncio.to_thread(snapshot_before_write, resolved, op="write")
    try:
        await asyncio.to_thread(_write_text_progress, resolved, content)
    except OSError as exc:
        return f"Error writing file: {exc}"

    if not existed:
        body = render_new_file(content)
    elif previous is None:
        body = f"{len(content)} chars; diff unavailable (previous content too large or not UTF-8)"
    else:
        body = render_diff(previous, content)
    return _receipt(f"OK: wrote {path} ({len(content)} chars)", body, snapshot)


@tool
async def file_edit(
    path: str,
    old_string: str,
    new_string: str,
    replace_all: bool = False,
) -> str:
    """Replace an exact snippet inside a file (surgical edit; everything else is untouched).

    ``old_string`` must match the file content exactly — indentation, blank lines and
    surrounding characters included.  Copy it verbatim from ``file_read``.  It must match
    **exactly once** unless ``replace_all`` is true.  A missing or ambiguous match returns
    an error and changes nothing on disk.  Returns a ``+N -M`` diff summary and leaves a
    pre-edit snapshot for rollback.

    Parameters
    ----------
    path:
        Path to the file (relative to workspace or absolute).
    old_string:
        Exact existing snippet to replace (must be unique unless ``replace_all``).
    new_string:
        Replacement text (may be empty to delete the snippet).
    replace_all:
        Replace every occurrence instead of requiring a unique match.
    """
    if not old_string:
        return "Error: old_string must not be empty (use file_write to create a new file)."
    if old_string == new_string:
        return "Error: file_edit is a no-op — old_string and new_string are identical."

    resolved = _writable(path)
    if isinstance(resolved, str):
        return resolved
    if resolved.is_dir():
        return f"Error: path is a directory: {path}"
    if not resolved.is_file():
        return f"Error: file not found: {path}"
    try:
        current = await asyncio.to_thread(read_text_file, resolved)
    except UnicodeDecodeError:
        return f"Error: {path} is not valid UTF-8 text; file_edit only handles text files."
    except OSError as exc:
        return f"Error reading file: {exc}"

    needle = old_string.replace("\r\n", "\n")
    matches = current.text.count(needle)
    if matches == 0:
        return (
            f"Error: old_string not found in {path}. Read the file with file_read and copy the "
            "snippet verbatim — indentation and blank lines must match exactly."
        )
    if matches > 1 and not replace_all:
        return (
            f"Error: old_string matches {matches} locations in {path}. Include more surrounding "
            "context to make it unique, or pass replace_all=true to replace every occurrence."
        )

    replacement = new_string.replace("\r\n", "\n")
    updated = current.text.replace(needle, replacement, -1 if replace_all else 1)
    snapshot = await asyncio.to_thread(snapshot_before_write, resolved, op="edit")
    try:
        await asyncio.to_thread(write_text_file, resolved, updated, newline=current.newline, has_bom=current.has_bom)
    except OSError as exc:
        return f"Error writing file: {exc}"

    header = f"OK: edited {path} ({matches} replacements)" if replace_all else f"OK: edited {path}"
    return _receipt(header, render_diff(current.text, updated), snapshot)
