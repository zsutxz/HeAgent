"""会话持久化 — 将对话历史保存/恢复为 JSON 文件。

存储路径：``<data_root>/sessions/{session_id}.json``（运行态数据根，默认
``~/.heagent/projects/<项目slug>/``；不传 ``base_dir`` 即取此落点，传了则覆盖）。
每个文件包含：session_id、时间戳、version、消息列表的序列化数据（以及可选的 title）。

接入路径：``cli.py`` 交互模式创建 → ``AgentLoop`` 持有；``run()`` 入口按 ``session_id``
调 ``load`` 恢复历史，结束时调 ``save`` 落盘（loop.py 流式/非流式双入口均已实现）。

**控制台侧的三件事——全部是增量，CLI 语义逐字节不变**：

- :meth:`SessionStore.save` 支持可选 ``expected_version``：磁盘版本不符即抛
  :class:`~heagent.pub.exceptions.SessionConflictError`，网页据此回 ``session_conflict`` 而不是静默
  覆盖（CLI 不传该参数 ⇒ 行为不变，脊柱 I11/I13）；
- :meth:`SessionStore.load_metadata` / :meth:`SessionStore.list_metadata` 供网页列会话——
  **元数据解析留在本模块**，网络层不得自己解析会话 JSON（脊柱「Never」项）；
- ``title`` 是会话文件的可选**顶层**字段：由 :meth:`SessionStore.rename` 拥有、由
  :meth:`SessionStore.save` **保留**（``save`` 只拥有对话内容）。标题绝不写进 ``messages``，
  CLI 的读取路径因此不受影响。
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import re
import time
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError

from heagent.pub.audit import fingerprint_file, record_operation
from heagent.pub.exceptions import SessionConflictError, SessionNotFoundError, SessionUnreadableError
from heagent.pub.persist import atomic_update_text, atomic_write_text, prune_entries_by_mtime, reap_dangling_locks
from heagent.pub.types import Message, Role
from heagent.pub.workspace import WorkspacePaths

logger = logging.getLogger(__name__)

# session_id 允许的字符集：字母数字 + 连字符/下划线，防止路径遍历（如 ../etc/passwd）。
# 用 ``\Z`` 而不是 ``$``：``$`` 还会匹配「末尾换行之前」⇒ ``"abc\n"`` 会被放行（实测），而带换行的名字
# 在 Windows 上直接 ``OSError(22)``（500），在 POSIX 上会写出一个谁也列不出来的文件。
_SESSION_ID_RE = re.compile(r"^[a-zA-Z0-9_-]+\Z")
# 合理长度上限：UUID hex 最大 32 字符，加上前缀/后缀留有余额，超过视为异常拒绝。
_MAX_SESSION_ID_LEN = 128
# Windows 保留设备名：**大小写不敏感**，且带扩展名同样被解析为设备（`NUL.json` 也是空设备）。
# id 字符集本身已很严（无点号、无空格），但 `NUL` / `CON` / `COM1` 恰好**全在合法字符集内** ⇒ 必须显式拒绝：
# 否则 Windows 上 `exists()` 恒真、读取得空串（伪装成「没有历史」）、写入被丢进空设备 ⇒ 整段对话静默消失。
# 字符集是路径遍历防线，**不得**为这条放宽；这里只在字符集之外**追加**拒绝（见活动台账同名条目冻结边界）。
WINDOWS_RESERVED_DEVICE_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
)

# 会话标题上限（字符）：标题进控制台列表、详情与页面，必须有界。
MAX_SESSION_TITLE_CHARS = 120
# list_metadata 元数据备忘录的容量上限；溢出按 FIFO 淘汰最旧一条（不清表，避免整轮重解析）。
# 适用范围：会话总数 ≤ 上限时全命中；略超（< 2×上限）时只重解析被挤掉的那几条；**远超**（> 2×上限）
# 时每轮仍要重解析大部分文件——本方法给扫到的**每个**文件都写缓存，与返回的 limit（200）无关，
# 故「上千份会话」的场景只能靠调大本上限或缩小 list_metadata 的写缓存范围，别指望 FIFO 兜住。
_META_CACHE_MAX_ENTRIES = 1024
# 派生标题上限：它是摘要而非用户设定的标题，刻意比可设标题更短。
MAX_DERIVED_TITLE_CHARS = 60
# 一次列表返回的会话数上限；会话数本身无上限（每次交互都新建一个 id）。
MAX_SESSION_LIST_LIMIT = 200
# 列表元数据读取的文件大小上限：超过则不数 ``message_count``（退化口径：详情才给）。
MAX_SESSION_METADATA_BYTES = 1_048_576
# 无可用内容时的会话标题；列表与详情共用同一常量，避免后端与 UI 各写一份文案。
UNNAMED_SESSION_TITLE = "未命名会话"
# 不可解析的会话文件在列表里的标题——它**不会**被丢掉（否则等于静默消失），而是显式标注。
UNREADABLE_SESSION_TITLE = "不可读会话"


def _complete_tool_transactions(messages: list[Message]) -> list[Message]:
    """返回只含完整工具调用事务的最长前缀。

    Chat Completions 要求每条 assistant ``tool_calls`` 消息之后紧跟每次调用各一条 TOOL 消息。
    否则被取消的 run 可能落在 assistant 消息之后、其工具结果之前，从而污染之后每一次
    恢复该会话的请求。
    """
    complete: list[Message] = []
    pending_ids: set[str] = set()
    transaction_start = 0

    for message in messages:
        if pending_ids:
            if message.role is not Role.TOOL or message.tool_call_id not in pending_ids:
                logger.warning("Discarding incomplete tool-call transaction from session history")
                return complete[:transaction_start]
            pending_ids.remove(message.tool_call_id)
            complete.append(message)
            continue

        if message.role is Role.TOOL:
            logger.warning("Discarding session history from orphaned tool result")
            return complete

        complete.append(message)
        if message.role is Role.ASSISTANT and message.tool_calls:
            call_ids = [call.id for call in message.tool_calls]
            if not all(call_ids) or len(set(call_ids)) != len(call_ids):
                logger.warning("Discarding session history from malformed tool-call transaction")
                return complete[:-1]
            pending_ids = set(call_ids)
            transaction_start = len(complete) - 1

    if pending_ids:
        logger.warning("Discarding incomplete tool-call transaction at end of session history")
        return complete[:transaction_start]
    return complete


def _read_head(path: Path, cap: int) -> str:
    """读取文件头部至多 ``cap`` 字节并**严格**解码（截断在多字节字符中间时只裁掉不完整的尾序列）。

    严格解码保持既有语义：编码坏掉的文件仍旧按「不可读」列出，而不是被静默降级成未命名会话。
    """
    with path.open("rb") as handle:
        head = handle.read(cap)
    if len(head) == cap:
        # UTF-8 单字符最多 4 字节 ⇒ 只可能差 1..3 字节；逐字节回退即可（真坏编码最后一次仍抛）。
        for trim in range(4):
            try:
                return (head[: len(head) - trim] if trim else head).decode("utf-8")
            except UnicodeDecodeError:
                continue
    return head.decode("utf-8")


# 元数据区的右边界：`_session_payload` 把 `messages` 排在所有元数据字段之后。
_MESSAGES_KEY = '"messages"'


def _extract_head_scalar(head: str, key: str) -> object | None:
    """从（可能是截断的）文件头部取出一个 JSON 标量字段；取不到 / 不是合法标量时返回 ``None``。

    **调用方必须先限定作用域**（见 :func:`_metadata_from_head`）：`cap` 窗口通常已越过
    ``messages`，而消息正文 / 工具参数里出现的 `"title"` 之类字面量是**数据**、不是元数据。
    """
    match = re.search(rf'"{re.escape(key)}"\s*:\s*("(?:[^"\\]|\\.)*"|[-+0-9.eE]+)', head)
    if match is None:
        return None
    try:
        value: object = json.loads(match.group(1))
    except json.JSONDecodeError:
        return None
    return value


def _metadata_from_head(session_id: str, head: str) -> SessionMetadata:
    """超 ``MAX_SESSION_METADATA_BYTES`` 的大会话：**有界**头部元数据，``message_count`` 恒为 ``None``。

    落盘键序（``_session_payload``）保证 ``session_id`` / ``version`` / ``timestamp`` / [``title``] 都排在
    ``messages`` 之前，故头部足以还原列表所需的一切，不必读整份文件、也不必解析 megabyte 级消息数组。
    标题取不到时退回 :data:`UNNAMED_SESSION_TITLE`（会话**照旧列出**，不静默消失）；时间戳取不到按既有
    口径退化为 0.0（沉底）。

    **与详情判据不同源（有意）**：大会话的 ``messages`` 结构**不在列表期校验**——畸形消息只会在读详情
    （:meth:`load_metadata` / :meth:`load`）时报 ``session_unreadable``。若要在列表期也标出，就必须读完整份
    文件，正是本条要消除的成本；故列表的 ``unreadable=False`` 只表示「文件读得到且头部可用」。
    """
    # 只在**元数据区**提取（`messages` 之前）：1 MiB 的窗口通常已包含若干条消息，
    # 而工具参数这类**未转义**的 `"title"` 键一旦命中就会被当成会话标题。
    messages_at = head.find(_MESSAGES_KEY)
    scope = head if messages_at < 0 else head[:messages_at]
    raw_title = _extract_head_scalar(scope, "title")
    title = (
        " ".join(raw_title.split())[:MAX_SESSION_TITLE_CHARS]
        if isinstance(raw_title, str) and raw_title.split()
        else UNNAMED_SESSION_TITLE
    )
    timestamp = _coerce_timestamp(_extract_head_scalar(scope, "timestamp"))
    return SessionMetadata(
        session_id=session_id,
        title=title,
        message_count=None,
        version=_coerce_version(_extract_head_scalar(scope, "version")),
        timestamp=timestamp,
        updated_at=_iso_timestamp(timestamp),
    )


def validate_session_id(session_id: str) -> None:
    """校验 session_id 可安全用作文件名，非法时抛 ``ValueError``。

    三道判据：非空 + 长度上限 + 字符集（路径遍历防线）+ **Windows 保留设备名**。保留名在字符集**之内**
    （`NUL` / `COM1` 都是合法字符），故只能显式拒绝——放行的后果是在 Windows 上读写空设备，既不报错
    也不落盘（静默丢整段对话）。公开此函数供入口层（CLI ``--resume``）在触碰文件系统前 fail-fast，
    存储自身的 7 处调用点走同一实现。
    """
    if not session_id or len(session_id) > _MAX_SESSION_ID_LEN or not _SESSION_ID_RE.match(session_id):
        raise ValueError(f"Invalid session_id: {session_id!r}")
    if session_id.upper() in WINDOWS_RESERVED_DEVICE_NAMES:
        raise ValueError(f"Invalid session_id (reserved device name): {session_id!r}")


def validate_title(title: str) -> str:
    """规范化并校验会话标题（折叠空白 + 长度上限），非法时抛 ``ValueError``。

    折叠内部空白既是「标题必须单行」的语义要求，也顺手挡掉「标题里塞换行伪造列表项」这类展示层
    注入；长度上限保证标题不会把控制台响应撑大。
    """
    normalized = " ".join(title.split())
    if not normalized or len(normalized) > MAX_SESSION_TITLE_CHARS:
        raise ValueError(f"Session title must be 1..{MAX_SESSION_TITLE_CHARS} characters")
    return normalized


def derive_title(messages: list[Message]) -> str:
    """从对话内容派生标题：首条**非空**用户消息（折叠空白 + 截断），否则固定回退文案。

    纯函数、可单测。只读消息内容，不触碰文件系统——网页列会话时对没有 ``title`` 的会话用它兜底。
    """
    for message in messages:
        if message.role is not Role.USER:
            continue
        collapsed = " ".join(message.content.split())
        if not collapsed:
            continue
        if len(collapsed) > MAX_DERIVED_TITLE_CHARS:
            return collapsed[: MAX_DERIVED_TITLE_CHARS - 1] + "…"
        return collapsed
    return UNNAMED_SESSION_TITLE


class SessionMetadata(BaseModel):
    """会话文件的轻量元数据（不构造 ``Message``，避免列表时校验整份历史）。

    ``message_count`` 为 ``None`` 表示「本次未统计」（文件超过
    :data:`MAX_SESSION_METADATA_BYTES`，按 D6 退化为详情才给），**不是** 0。
    ``unreadable=True`` 表示文件存在但无法解析：详情接口会对它回 ``session_unreadable``。
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    session_id: str
    title: str
    message_count: int | None = None
    version: int = 0
    timestamp: float = 0.0
    updated_at: str | None = None
    unreadable: bool = False


def _coerce_version(value: object) -> int:
    """把磁盘上的 ``version`` 收敛成非负整数（缺失/畸形一律按 0）。"""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return 0
    return value


def _coerce_timestamp(value: object) -> float:
    """把磁盘上的 ``timestamp`` 收敛成有限非负数（缺失/畸形一律按 0.0，排序时沉底）。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    number = float(value)
    if not math.isfinite(number) or number < 0:
        return 0.0
    return number


def _iso_timestamp(timestamp: float) -> str | None:
    """把 epoch 秒转成 ISO8601（UTC）；无可用时间时返回 ``None``（不发明时间）。"""
    if timestamp <= 0:
        return None
    try:
        return datetime.fromtimestamp(timestamp, tz=UTC).isoformat()
    except (OSError, OverflowError, ValueError):
        return None


def _read_header(raw: str) -> tuple[int, str | None]:
    """读磁盘会话头（``version`` / ``title``）；损坏或缺失按「无版本、无标题」处理。

    ``save`` / ``rename`` 的读改写闭包用它：**损坏的文件不阻断写入**（既有语义是 version 归 0 后
    继续写），否则一个坏文件会让该会话永远无法通过 CLI 保存。
    """
    try:
        current = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        return 0, None
    if not isinstance(current, dict):
        return 0, None
    title = current.get("title")
    return _coerce_version(current.get("version")), title if isinstance(title, str) else None


def _session_payload(
    session_id: str,
    version: int,
    timestamp: float,
    messages: list[Message],
    title: str | None,
) -> dict[str, object]:
    """组装落盘 JSON。**无 title 时键序保持原布局**（CLI 侧逐字节不变，见 story 负向验证）。"""
    payload: dict[str, object] = {"session_id": session_id, "version": version, "timestamp": timestamp}
    if title is not None:
        payload["title"] = title
    payload["messages"] = [m.model_dump() for m in _complete_tool_transactions(messages)]
    return payload


def _metadata_from_data(
    session_id: str,
    data: dict[str, object],
    *,
    count_messages: bool = True,
) -> SessionMetadata:
    """从已解析的会话文档构造元数据；``title`` 缺失时退回派生值。"""
    messages = data.get("messages")
    message_list = messages if isinstance(messages, list) else []
    raw_title = data.get("title")
    timestamp = _coerce_timestamp(data.get("timestamp"))
    if isinstance(raw_title, str) and " ".join(raw_title.split()):
        title = " ".join(raw_title.split())[:MAX_SESSION_TITLE_CHARS]
    else:
        # 消息项不合法（缺字段 / 旧 schema / 类型不符）与「JSON 坏了」同属「不可解析」：必须抛
        # :class:`SessionUnreadableError` 而不是让 pydantic 的 ``ValidationError`` 逃出去——否则
        # 一条畸形消息会让**整页会话列表** 500（与 :meth:`list_metadata` 的 fail-soft 承诺矛盾），
        # 详情接口也会退化成不透明 500 而不是稳定的 ``session_unreadable``。
        try:
            well_formed = [Message(**item) for item in message_list if isinstance(item, dict)]
        except ValidationError as exc:
            raise SessionUnreadableError(f"session {session_id!r} has invalid message entries") from exc
        title = derive_title(well_formed)
    return SessionMetadata(
        session_id=session_id,
        title=title,
        message_count=len(message_list) if count_messages else None,
        version=_coerce_version(data.get("version")),
        timestamp=timestamp,
        updated_at=_iso_timestamp(timestamp),
    )


def _metadata_from_raw(session_id: str, raw: str, *, count_messages: bool = True) -> SessionMetadata:
    """解析一份会话文件的内容为元数据；不可解析时抛 :class:`SessionUnreadableError`。"""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SessionUnreadableError(f"session {session_id!r} is not valid JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("messages"), list):
        raise SessionUnreadableError(f"session {session_id!r} has an unexpected structure")
    return _metadata_from_data(session_id, data, count_messages=count_messages)


def _unreadable_metadata(session_id: str, mtime: float) -> SessionMetadata:
    """损坏会话在列表里的占位元数据：显式标注而非从列表消失。"""
    return SessionMetadata(
        session_id=session_id,
        title=UNREADABLE_SESSION_TITLE,
        message_count=None,
        version=0,
        timestamp=mtime,
        updated_at=_iso_timestamp(mtime),
        unreadable=True,
    )


def _without_system(messages: list[Message]) -> list[Message]:
    """去掉 SYSTEM 投影——SYSTEM 由每次 run 重建、``load`` 时会被剔除，不参与「谁写了什么」的比对。"""
    return [m for m in messages if m.role is not Role.SYSTEM]


def _messages_from_raw(session_id: str, raw: str) -> list[Message] | None:
    """把锁内读到的原始文本解析成消息列表；**不可解析返回 ``None``**（绝不抛）。

    锁内绝不能因「文件坏了」而阻断写入：那与 ``_read_header`` 的既有立场（损坏的文件不阻断写入）
    矛盾，而且会把一次正常的保存变成异常。判别不出来时调用方回落到 last-write-wins。
    """
    if not raw.strip():
        return None
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("messages"), list):
        return None
    try:
        parsed = [Message(**item) for item in data["messages"] if isinstance(item, dict)]
    except ValidationError:
        return None
    return _complete_tool_transactions(parsed)


def _merge_concurrent_writes(
    disk: list[Message], base: list[Message], ours: list[Message]
) -> tuple[list[Message], int] | None:
    """并发写的**保守合并**：把我们新增的消息接在对方新增的消息之后（两侧都保留）。

    只在「三方的非 SYSTEM 投影构成**同一前缀**」时才合并——任何一条不成立（有人在共享前缀上
    改写、对方截断了历史、我们自己的基线不完整、对方只是重复写了同一条尾巴）都返回 ``None``，
    由调用方回落到 last-write-wins。这样最坏情况维持既有 last-write-wins 的**逐字结果**，
    而最常见的那种丢失（两个入口从同一份历史各自追加）被救回来。

    返回 ``(合并后的列表, 对方被保住的条数)``；列表已做过 ``_complete_tool_transactions``
    （两段各自完整 ⇒ 拼接后仍完整），调用方可以直接落盘（``_session_payload`` 会再跑一次，
    幂等且不会重复告警）。
    """
    shared = _without_system(base)
    on_disk = _without_system(disk)
    mine = _without_system(ours)
    if mine[: len(shared)] != shared:
        return None  # 我们的基线本身不成立（调用方给的 base 与写出的内容对不上）
    if on_disk[: len(shared)] != shared:
        # 磁盘上的共享前缀已被改写、或磁盘比基线**短**（历史被截断）——两种情况都判别不出谁丢了
        # 什么，交给 last-write-wins（切片比较同时覆盖「短」与「不同」：短列表的切片不可能等于
        # 更长的 shared）。
        return None
    other_added = on_disk[len(shared) :]
    my_added = mine[len(shared) :]
    if not other_added or other_added == my_added:
        return None  # 对方没追加 / 是同一条尾巴（重复写）：不值得改写磁盘
    head = [m for m in ours if m.role is Role.SYSTEM][:1]
    return head + on_disk + my_added, len(other_added)


_QUARANTINE_DIRNAME = "conflicts"


def _quarantine_concurrent_side(session_id: str, path: Path, raw: str, on_disk: list[Message]) -> Path | None:
    """把「判别不出该不该丢」的磁盘侧写进 sidecar，返回落点（写失败返回 ``None``）。

    落 ``<会话目录>/conflicts/<id>-<UTC stamp>-v<version>.json``：子目录 ⇒ 不会被
    ``*.json`` 的会话列表 / 回收面扫到。内容是**原样的磁盘侧消息**（含 SYSTEM），只做保真交付，
    不做任何合并或裁剪。写失败只记 WARNING——隔离是尽力而为，不能把一次正常保存变成失败。
    """
    version, title = _read_header(raw)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    target = path.parent / _QUARANTINE_DIRNAME / f"{session_id}-{stamp}-v{version}.json"
    payload = {
        "session_id": session_id,
        "quarantined_at": datetime.now(UTC).isoformat(),
        "disk_version": version,
        "title": title,
        "reason": "concurrent write could not be merged safely; last-write-wins applied to the live file",
        "messages": [message.model_dump(mode="json") for message in on_disk],
    }
    try:
        atomic_write_text(target, json.dumps(payload, ensure_ascii=False, indent=2))
    except OSError as exc:
        logger.warning("Session %r: could not quarantine the concurrent writer's side (%s)", session_id, exc)
        return None
    return target


def _resolve_concurrent_write(
    session_id: str, path: Path, raw: str, base: list[Message], ours: list[Message]
) -> list[Message]:
    """锁内决策：磁盘内容与我们的内容基线不一致时，尽量保住两边的消息（台账同名条目）。

    - 磁盘内容与基线**一致**（或判别不出磁盘内容）⇒ 没有别的写者，按原样写入（零开销快路径）；
    - 判别出对方追加了内容且能**安全**合并 ⇒ 返回合并结果并记一条 WARNING（点名条数）；
    - 判别出内容变了但**不能**安全合并 ⇒ 把磁盘上的**对方侧隔离**进
      ``<会话目录>/conflicts/`` 下的 sidecar（A34 裁定 = 隔离，不丢弃），本 writer 照常 last-write-wins。

    三条分支都不抛异常：合并 / 隔离都是为了少丢数据，不该把一次正常的保存变成失败。
    """
    on_disk = _messages_from_raw(session_id, raw)
    if on_disk is None or _without_system(on_disk) == _without_system(base):
        return ours
    outcome = _merge_concurrent_writes(on_disk, base, ours)
    if outcome is None:
        quarantined = _quarantine_concurrent_side(session_id, path, raw, on_disk)
        logger.warning(
            "Session %r: another writer changed it during this run and the two sides cannot be merged safely "
            "(the shared prefix no longer matches, so merging would be a guess); falling back to last-write-wins "
            "for the live file, and the disk side was preserved at %s",
            session_id,
            quarantined if quarantined is not None else "<quarantine failed: see the warning above>",
        )
        return ours
    merged, kept = outcome
    logger.warning(
        "Session %r: another writer appended %d message(s) during this run; kept both conversations.",
        session_id,
        kept,
    )
    return merged


class SessionStore:
    """会话存储管理器，支持对话历史的持久化和恢复。

    使用 :func:`atomic_write_text` 实现原子写，避免崩溃留下截断 JSON。
    version 字段递增，防止并发写覆盖。
    """

    def __init__(self, base_dir: str | None = None) -> None:
        self._base = Path(base_dir) if base_dir is not None else WorkspacePaths.from_root(Path.cwd()).sessions
        # list_metadata 的 (文件名, mtime_ns, size) → 元数据 备忘录。键含内容指纹
        # （原子替换写必换 mtime/size），故无需主动失效也正确；本店写点（save/create/
        # rename/delete）仍显式按名清除，收敛「同 tick 同尺寸改名」的碰撞窗口。溢出按
        # FIFO 淘汰最旧一条（列表页有条数硬上限，1024 足够覆盖；进程内多线程仅 get/set，
        # GIL 原子性足够）。
        self._meta_cache: dict[tuple[str, int, int], SessionMetadata] = {}
        # 备忘录是否已经饱和过（饱和说明会话总数 > 上限）：只告警一次，避免列表轮询刷屏。
        self._meta_cache_saturated = False

    async def prune(self, retention_days: int, *, min_interval_seconds: int = 0) -> int:
        """按 mtime 回收过期会话文件，返回删除数（``retention_days <= 0`` 禁用）。

        会话文件不回收则随使用单调增长（84 天实测 409 文件 / 83 MiB，最老 101 天），而老会话
        几乎不会被 ``--continue`` 再用。判定只看文件 mtime
        （会话每次保存都会刷新 mtime，故「在用的会话」不会被误删），不解析 JSON。
        单条删除失败不中断整批；``min_interval_seconds > 0`` 时走跨进程节流（见
        ``engine.persist.stamp_is_recent``）。序列实现在 ``prune_entries_by_mtime``
        （与 logs / edit-snapshots 共用，仅后缀不同）。

        顺带回收**孤儿锁**：记录被删后同名 ``.json.lock`` 失去回收方（会话写入刻意不删锁，见
        ``pub/persist``），故按「同名记录不存在 + 锁年龄超过保留期 + 非阻塞加锁证明无人持有」
        三判据交给 :func:`~heagent.pub.persist.reap_dangling_locks`；在用会话的锁两条门槛都不满足，
        绝不会被误删。
        """
        removed = await prune_entries_by_mtime(
            self._base, retention_days=retention_days, suffix=".json", min_interval_seconds=min_interval_seconds
        )
        if retention_days > 0:
            reaped = await asyncio.to_thread(reap_dangling_locks, self._base, min_age_seconds=retention_days * 86400)
            if reaped:
                logger.debug("Reaped %d dangling session lock file(s)", reaped)
        return removed

    def path_for(self, session_id: str) -> Path:
        """会话文件路径（校验 id 后给出；调用方可据此探测存在性，不写盘）。"""
        validate_session_id(session_id)
        return self._base / f"{session_id}.json"

    def save(
        self,
        session_id: str,
        messages: list[Message],
        *,
        expected_version: int | None = None,
        last_known_version: int | None = None,
        base: list[Message] | None = None,
    ) -> str:
        """保存对话历史到 JSON 文件（原子写 + version 递增）。

        返回保存的文件路径。``expected_version`` 是**增量**语义：``None``（缺省）= 既有的
        last-write-wins（CLI 与运行落盘用这条）；给了数字则要求磁盘 ``version`` 相等，否则抛
        :class:`SessionConflictError` 且**不写文件**（网页的显式冲突检测）。

        ``last_known_version`` 用于**可观测性**：如果提供且磁盘版本跳过了多个版本（说明有其他写者
        介入），会发出 WARNING 日志——针对台账条目「同一会话文件的两个写者会整份覆盖对方的
        历史」的一层防御；更有力的一层是下面的 ``base``。

        ``base`` 是**内容基线**：调用方 ``load`` 到的那份磁盘消息。给定时，若锁内发现磁盘内容与
        它不同（说明有别的写者介入了）：
        **不再整份覆盖**——把本 writer 新增的消息接在对方新增的消息之后，两段都保留（``_merge_concurrent_writes``）；
        无法**安全**合并时退回 last-write-wins 并记 WARNING（最坏情况维持既有 last-write-wins 逐字结果，绝不更坏）。
        缺省 ``None`` = 既有语义（CLI 单写者、测试与库调用方的现状）。

        触发场景（台账同名条目）：CLI 与网页入口共享同一 ``<data_root>/sessions``，且网页
        ``POST /api/projects/{id}/runs`` 不带 ``session_id`` 时会取**最近**会话——往往正是 CLI
        正在写的那个；两边各自 ``load → … → save``，后写者用整份消息列表替换掉对方的整轮对话。

        磁盘上已有的 ``title`` 会被原样保留（由 :meth:`rename` 拥有）——否则「重命名后再对话，
        标题被抹掉」。
        """
        validate_session_id(session_id)
        path = self._base / f"{session_id}.json"
        written_at = time.time()
        # 先把本 writer 要写的内容收敛成「完整工具事务的前缀」：合并判定与落盘必须基于同一份列表，
        # 否则「我要写的」与「我判定的」会漂移（也避免同一次截断被告警两遍）。
        finished = _complete_tool_transactions(messages)

        def update(raw: str) -> tuple[str, None]:
            version, title = _read_header(raw)
            if expected_version is not None and version != expected_version:
                raise SessionConflictError(
                    f"session {session_id!r} changed on disk (expected version {expected_version}, found {version})"
                )
            # 可观测性：检测版本跳跃（说明有其他写者介入）
            # 跳跃的定义：磁盘版本 > last_known_version + 1（说明中间有其他写入）
            if last_known_version is not None and version > last_known_version + 1:
                logger.warning(
                    "Session %r: version jumped from %d to %d (expected %d). "
                    "Another writer may have modified this session concurrently, and their changes will be overwritten.",
                    session_id,
                    last_known_version,
                    version,
                    last_known_version + 1,
                )
            to_write = finished
            if base is not None:
                to_write = _resolve_concurrent_write(session_id, path, raw, base, finished)
            payload = _session_payload(session_id, version + 1, written_at, to_write, title)
            return json.dumps(payload, ensure_ascii=False, indent=2), None

        atomic_update_text(path, update)
        self._invalidate_meta(session_id)
        return str(path)

    def create(self, session_id: str, *, title: str | None = None) -> SessionMetadata:
        """新建一个**空**会话文件（可选标题）并返回其元数据。

        已存在（非空文件）时抛 :class:`SessionConflictError`——新建绝不能覆盖既有对话。空文件
        （0 字节）视为「不存在」，与 :func:`atomic_update_text` 的「缺失即空串」语义一致。
        """
        validate_session_id(session_id)
        normalized = validate_title(title) if title is not None else None
        path = self._base / f"{session_id}.json"
        created_at = time.time()

        def update(raw: str) -> tuple[str, None]:
            if raw.strip():
                raise SessionConflictError(f"session {session_id!r} already exists")
            payload = _session_payload(session_id, 1, created_at, [], normalized)
            return json.dumps(payload, ensure_ascii=False, indent=2), None

        atomic_update_text(path, update)
        self._invalidate_meta(session_id)
        return SessionMetadata(
            session_id=session_id,
            title=normalized or UNNAMED_SESSION_TITLE,
            message_count=0,
            version=1,
            timestamp=created_at,
            updated_at=_iso_timestamp(created_at),
        )

    def load(self, session_id: str) -> list[Message]:
        """从 JSON 文件恢复对话历史。

        文件不存在时返回空列表。version 用于日志记录，不做合并冲突处理。

        **损坏文件仍返回空列表**（既有 CLI 语义，不改）；需要区分「损坏」与「空」的调用方走
        :meth:`load_metadata`（它抛 :class:`SessionUnreadableError`）。
        """
        validate_session_id(session_id)
        path = self._base / f"{session_id}.json"
        if not path.exists():
            return []
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return []
        if not isinstance(data, dict):
            return []
        try:
            messages = [Message(**m) for m in data.get("messages", [])]
        except ValueError:
            # pydantic ValidationError（条目形状畸形）按同一「损坏文件返回空列表」契约处理。
            return []
        return _complete_tool_transactions(messages)

    def load_metadata(self, session_id: str) -> SessionMetadata | None:
        """读单个会话的元数据；文件不存在返回 ``None``，不可解析抛 :class:`SessionUnreadableError`。"""
        validate_session_id(session_id)
        path = self._base / f"{session_id}.json"
        try:
            raw = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except (OSError, UnicodeError) as exc:
            raise SessionUnreadableError(f"session {session_id!r} cannot be read") from exc
        return _metadata_from_raw(session_id, raw)

    def list_metadata(self, *, limit: int = MAX_SESSION_LIST_LIMIT) -> list[SessionMetadata]:
        """列出会话元数据，按落盘 ``timestamp`` 降序，最多 ``limit`` 条。

        两条有界/容错口径：

        - **损坏文件不丢**：以 ``unreadable=True``（标题「不可读会话」、按文件 mtime 排序）出现在
          列表里，详情接口对它回 ``session_unreadable``；单条解析失败不拖垮整个列表（fail-soft）。
        - **大会话不数消息**：文件超过 :data:`MAX_SESSION_METADATA_BYTES` 时
          ``message_count=None``（D6：详情才给），避免列表逐文件解析数 MB JSON。

        A29③：未变更文件（``mtime_ns`` + ``size`` 未变）直接复用上次解析的
        元数据——列表页轮询与无显式 session 的 run POST 不再每次全量 parse 目录。
        """
        if not self._base.exists() or limit <= 0:
            return []
        entries: list[SessionMetadata] = []
        for path in self._base.glob("*.json"):
            try:
                info = path.stat()
            except OSError:
                continue
            cache_key = (path.name, info.st_mtime_ns, info.st_size)
            cached = self._meta_cache.get(cache_key)
            if cached is not None:
                entries.append(cached)
                continue
            try:
                if info.st_size > MAX_SESSION_METADATA_BYTES:
                    # 大会话：只读**头部**（键序保证元数据在前），不读整份文件、不解析消息数组。
                    meta = _metadata_from_head(path.stem, _read_head(path, MAX_SESSION_METADATA_BYTES))
                    entries.append(meta)
                    self._meta_cache[cache_key] = meta
                    continue
                raw = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                try:
                    mtime = path.stat().st_mtime
                except OSError:
                    continue
                meta = _unreadable_metadata(path.stem, mtime)
                entries.append(meta)
                self._meta_cache[cache_key] = meta
                continue
            try:
                meta = _metadata_from_raw(
                    path.stem,
                    raw,
                    count_messages=info.st_size <= MAX_SESSION_METADATA_BYTES,
                )
            except SessionUnreadableError:
                logger.warning("Session file %s is unreadable; listing it as unreadable", path.name)
                meta = _unreadable_metadata(path.stem, info.st_mtime)
            entries.append(meta)
            self._meta_cache[cache_key] = meta
            while len(self._meta_cache) > _META_CACHE_MAX_ENTRIES:
                # FIFO 淘汰最旧一条，而不是整表 clear()：清空会让下一轮列表把上千份会话
                # （含大会话只读头部的那些）重新解析一遍，形成一次冷启动尖峰。
                if not self._meta_cache_saturated:
                    # 饱和 = 会话总数超过了上限，被挤掉的尾部每轮都会重新解析：这是一次**可观测**
                    # 的性能拐点，只告警一次（列表页轮询会把逐轮告警刷成噪声）。
                    self._meta_cache_saturated = True
                    logger.warning(
                        "session event=metadata_memo_saturated entries=%d dir=%s",
                        _META_CACHE_MAX_ENTRIES,
                        self._base,
                    )
                self._meta_cache.pop(next(iter(self._meta_cache)))
        entries.sort(key=lambda item: (item.timestamp, item.session_id), reverse=True)
        return entries[:limit]

    def _invalidate_meta(self, session_id: str) -> None:
        """按会话名清除元数据备忘录（本店写点后调用；键含 mtime/size，此为碰撞窗收敛）。"""
        name = f"{session_id}.json"
        for key in [k for k in self._meta_cache if k[0] == name]:
            del self._meta_cache[key]

    def count_sessions(self) -> int:
        """返回会话文件总数（**不解析任何文件**）。

        网页端的规模提示把列表长度当总数，而 :meth:`list_metadata` 有
        ``MAX_SESSION_LIST_LIMIT`` 硬上限 ⇒ 超过该上限时页面会显示「共 200 个会话」
        并宣称「显示全部」（活动台账 A18）。真实规模只能数文件：本方法只列目录 + 计数。
        """
        if not self._base.exists():
            return 0
        return sum(1 for _ in self._base.glob("*.json"))

    def recent_session_ids(self, limit: int) -> list[str]:
        """返回最近 ``limit`` 个会话 ID（按文件 mtime 降序，同 mtime 按名字典序）。

        A29②：读一个 ``timestamp`` 字段就要全量 parse 目录内每个会话
        JSON（409 文件 / 83 MiB 时交互启动秒级阻塞）——本方法**零 JSON 解析**，按 mtime 排序。
        选型裁定（冻结边界要求的显性化）：mtime 与嵌入 ``timestamp`` 在「文件复制」场景
        分歧——复制入的旧会话 mtime 变新、ts 仍旧。消费方（DreamScheduler 巩固 / 交互
        恢复列表）要的是「最近活动的会话」：mtime 是活动时间的文件系统事实，且本店写路径
        （原子替换）天然刷新它，故取 mtime；复制入的旧会话按「最近被放进目录」参与排序，
        其内容随后照常被消费方 load。损坏文件按自身 mtime 参与排序（不按 ts=0 沉底；
        消费方 load 时照旧显性报错，与 :meth:`list_metadata` 的占位口径互不影响）。
        """
        if not self._base.exists() or limit <= 0:
            return []
        entries: list[tuple[float, str]] = []
        for p in self._base.glob("*.json"):
            try:
                entries.append((p.stat().st_mtime, p.stem))
            except OSError:
                continue  # 列举与 stat 之间被删除的文件直接跳过
        entries.sort(key=lambda e: (-e[0], e[1]))
        return [sid for _, sid in entries[:limit]]

    def rename(self, session_id: str, title: str, *, expected_version: int | None = None) -> SessionMetadata:
        """就地改写会话标题（**不动 ``messages``**），返回新元数据。

        - 会话不存在 → :class:`SessionNotFoundError`；不可解析 → :class:`SessionUnreadableError`；
        - ``expected_version`` 给定时与磁盘版本比对，不符 → :class:`SessionConflictError`（不写文件）；
        - 写入会**递增 version**（标题变更也是一次写入，客户端据此知道自己持有的版本已过期）；
        - ``messages`` 与文件里的未知键原样保留（只增/改 ``title``、``version`` 两个键）。
        """
        validate_session_id(session_id)
        normalized = validate_title(title)
        path = self._base / f"{session_id}.json"
        result: SessionMetadata | None = None

        def update(raw: str) -> tuple[str, None]:
            nonlocal result
            if not raw.strip():
                raise SessionNotFoundError(f"no session {session_id!r}")
            try:
                data = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise SessionUnreadableError(f"session {session_id!r} is not valid JSON") from exc
            if not isinstance(data, dict) or not isinstance(data.get("messages"), list):
                raise SessionUnreadableError(f"session {session_id!r} has an unexpected structure")
            version = _coerce_version(data.get("version"))
            if expected_version is not None and version != expected_version:
                raise SessionConflictError(
                    f"session {session_id!r} changed on disk (expected version {expected_version}, found {version})"
                )
            updated = {**data, "title": normalized, "version": version + 1}
            result = _metadata_from_data(session_id, updated)
            return json.dumps(updated, ensure_ascii=False, indent=2), None

        atomic_update_text(path, update)
        self._invalidate_meta(session_id)
        if result is None:
            raise RuntimeError("session rename completed without a result")
        return result

    def delete(self, session_id: str) -> bool:
        """删除指定会话文件。返回是否成功删除。

        删除是**敏感操作**：真删掉后落一条 ``session.delete`` 审计，``before`` 只带
        文件指纹与字节数（**不存**会话内容）。落点是 ``self._base`` 的父目录——会话库固定是
        ``<状态根>/sessions``，故父目录即状态根。审计 fail-soft：写不进去只是少一条记录，
        不影响本方法返回值。
        """
        validate_session_id(session_id)
        path = self._base / f"{session_id}.json"
        if path.exists():
            summary = fingerprint_file(path)
            path.unlink()
            self._invalidate_meta(session_id)
            record_operation(
                operation="session.delete",
                target=session_id,
                before=summary,
                after=None,
                state_dir=self._base.parent,
            )
            return True
        return False


__all__ = [
    "MAX_DERIVED_TITLE_CHARS",
    "MAX_SESSION_LIST_LIMIT",
    "MAX_SESSION_METADATA_BYTES",
    "MAX_SESSION_TITLE_CHARS",
    "UNNAMED_SESSION_TITLE",
    "UNREADABLE_SESSION_TITLE",
    "SessionMetadata",
    "SessionStore",
    "derive_title",
    "validate_title",
]
