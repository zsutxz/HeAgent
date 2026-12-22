"""``heagent runs recent`` 只读当前项目最近五次运行，缺少快照目录时按空项目处理。
``heagent runs show RUN_ID`` 按完整 ID 回看当前项目快照，未找到时退出码为 1。

``heagent runs auto-resume``：盘上已收尾快照的可续清单只读重算（E81-S04 / A83②）。

为什么需要独立入口：``AutoResumeScanner.scan_once`` 的入参只能来自 engine sweep 的返回清单
（AD-80-1），而 sweep 收尾当场就把快照改写成 FAILED —— 那个清单只在本进程「首个新 run 启动」的
一刻求值一次，日志轮转或当时没人盯屏就再也拿不回来（台账 A83②）。本命令换一条路：直接读
``<runs-dir>/<run_id>.json``，用 :func:`heagent.agent.auto_resume.judge_closed_auto_resume` 对
**已收尾**快照重跑判据，产出与 ``report`` 档同形的清单（``run_id`` + 重放起点 + ``reason``）。

只读承诺（判据 ``tests/cli/test_runs_cmd.py``）：本模块**不**写盘、不执行 run、不发事件、不构造
``AgentLoop`` / ``EngineContainer`` / ``AutoResumeScanner``；同一目录连跑两次输出逐字相同，
快照的 ``sha256`` 与 ``mtime`` 前后不变，目录里的文件集不变。也不走日志系统（只读命令不该在
``logs/`` 里留 WARNING）——诊断信息一律 ``click.echo(..., err=True)``。

退出码（与 ``heagent audit`` / ``heagent cron`` 同一约定）：

- ``0``：正常产出报告（含 0 候选）；
- ``2``：参数或 runs 目录不可用（无法列目录，或 auto-resume 的目录不存在）。

分层：入口层（``heagent/cli/``）。``heagent.engine.store`` 与 ``heagent.agent.auto_resume`` 都在
**函数内**延迟导入 —— 只读命令不该让每次 ``heagent`` 启动都把运行栈拉进入口层。
"""

from __future__ import annotations

import heapq
import json
import os
import re
import stat
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple

import click
from pydantic import BaseModel

from heagent.pub.types import ResumeCandidate

if TYPE_CHECKING:
    from collections.abc import Iterator

    from heagent.engine.store import RunSnapshot

#: 退出码（见模块 docstring）。
EXIT_OK = 0
EXIT_UNUSABLE = 2

#: 默认扫描条数上限；按 mtime 新→旧取，避免老快照把新故障挤出视野。
DEFAULT_LIMIT = 50

#: recent 目标摘要的字符上限，包含末尾省略号。
_GOAL_SUMMARY_LIMIT = 80

#: 人读输出里「可续」那一栏的文案（``reason`` 在可续时为 ``ok``，读出来不像结论）。
RESUMABLE_LABEL = "resumable"


def _default_runs_dir() -> Path:
    """``--runs-dir`` 缺省落点：当前工作区的项目声明区 ``<root>/.heagent/runs``（与 RunStore 同源派生）。"""
    from heagent.pub.workspace import WorkspacePaths  # noqa: PLC0415 —— 只读命令保持启动零重依赖

    return WorkspacePaths.from_root(Path.cwd()).runs


class _Row(NamedTuple):
    """一条报告行：判定产物（``ResumeCandidate``）+ 渲染用的快照状态与可续标记。"""

    candidate: ResumeCandidate
    status: str
    resumable: bool


def _runs_dir(path: Path | None) -> Path:
    """``--runs-dir`` 优先，否则按当前工作区的默认落点。"""
    return path if path is not None else _default_runs_dir()


def _ensure_readable(base: Path) -> None:
    """目录不存在 / 列不动时按模块契约以退出码 2 显性退出（对齐 ``audit_cmd`` 的前置检查）。

    只判「能不能列目录」这一步：单个快照损坏不算目录不可用（那是逐文件的降级，见 :func:`_load`）。
    """
    if not base.exists():
        click.echo(f"[runs] runs directory not found: {base}", err=True)
        raise SystemExit(EXIT_UNUSABLE)
    try:
        next(iter(base.iterdir()), None)
    except OSError as exc:
        click.echo(f"[runs] runs directory is unreadable ({type(exc).__name__}: {exc}): {base}", err=True)
        raise SystemExit(EXIT_UNUSABLE) from exc


def _snapshot_paths(base: Path, limit: int) -> tuple[list[Path], int]:
    """列出待扫描的快照文件：按 mtime 新→旧取前 ``limit`` 个，再按文件名排序保证输出稳定。

    为什么二次排序：``mtime`` 可能相等（同一批写入），若按 mtime 序输出则两次运行可能出现不同
    行序；而「连跑两次输出逐字相同」是只读自证的一部分。
    ``*.json`` 不会命中 ``<run_id>.json.lock`` 与心跳文件（后者不是 ``.json`` 后缀）。

    两个刻意的降级：① ``stat()`` 无保护的话，live daemon 的 ``RunStore.prune`` 在 glob 与 stat
    之间 unlink 掉某份快照就会抛 ``FileNotFoundError`` ⇒ traceback + 退出码 1，破坏模块
    docstring 的「只有 0 / 2」契约，故单份 stat 失败（``OSError``）只跳过该路径；② 返回值带
    ``total``（截断前条数）—— 默认 ``--limit 50`` 在万级 runs 目录上只覆盖极少一部分，汇总行
    必须能读出「这次扫了多少 / 盘上共有多少」，否则「可续 4 条」会被误读成「真的只有 4 条」。

    降级 ① 要求 **stat 只做一次**：``mtime`` 与文件名都从那一趟取，排序键不再二次 ``stat()``。
    否则 prune 在「glob 之后、排序之前」删掉某份快照时，异常会从排序键里逃出去 —— 那正是降级 ①
    想挡住的那条 traceback（E81 三审 F2）。
    """
    entries: list[tuple[float, str, Path]] = []
    for path in base.glob("*.json"):
        try:
            entries.append((path.stat().st_mtime, path.name, path))
        except OSError:
            continue  # 并发 prune 已删：跳过这一份，不让整条命令崩
    entries.sort(key=lambda entry: (entry[0], entry[1]), reverse=True)
    total = len(entries)
    selected = [path for _, _, path in entries[:limit]]
    selected.sort(key=lambda p: p.name)
    return selected, total


def _load(path: Path) -> RunSnapshot | None:
    """读回一份快照；单份损坏只打一行 stderr 并跳过，不让整份清单消失。"""
    from heagent.engine.store import RunSnapshot

    try:
        return RunSnapshot.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        click.echo(f"[runs] skip unreadable snapshot {path.name} ({type(exc).__name__}: {exc})", err=True)
        return None


def _evaluate(paths: list[Path]) -> list[_Row]:
    """逐快照重算可续判定（纯读 + 纯函数；不碰 store、不碰扫描器）。"""
    from heagent.agent.auto_resume import judge_closed_auto_resume

    rows: list[_Row] = []
    for path in paths:
        snapshot = _load(path)
        if snapshot is None:
            continue
        verdict = judge_closed_auto_resume(snapshot, snapshot.messages)
        rows.append(
            _Row(
                candidate=ResumeCandidate(
                    run_id=snapshot.context.run_id,
                    resumed_from_iteration=verdict.resumed_from_iteration,
                    in_flight_tool=verdict.in_flight_tool,
                    reason=verdict.reason,
                ),
                status=str(snapshot.context.status),
                resumable=verdict.resumable,
            )
        )
    return rows


def _render_line(row: _Row) -> str:
    """一行人读视图：``<run_id>  @<重放起点>  <status>  <reason|resumable>``。"""
    reason = RESUMABLE_LABEL if row.resumable else row.candidate.reason
    return f"{row.candidate.run_id}  @{row.candidate.resumed_from_iteration}  {row.status}  {reason}"


def _render_json(row: _Row) -> dict[str, Any]:
    """一条 JSON 条目：判定字段原样 + 快照状态（``resumable`` 由所在栏表达，不重复进条目）。"""
    payload = row.candidate.model_dump()
    payload["status"] = row.status
    return payload


@click.group("runs")
def runs_cmd() -> None:
    """Inspect persisted run snapshots (read-only)."""


def _valid_run_id(run_id: str) -> bool:
    from heagent.engine.context import RUN_ID_PATTERN

    return re.fullmatch(RUN_ID_PATTERN, run_id) is not None


def _snapshot_opener(name: str, flags: int) -> int:
    # 字节接口不暴露 fd。复用同一安全打开内核，让调用方在读取前核对 fd 身份。
    from heagent.tools import path_safety

    path = Path(name)
    root = path.parents[2]  # <workspace>/.heagent/runs/<id>.json
    try:
        resolved = path_safety.resolve_under_root(name, root)
    except RuntimeError as exc:  # Python 3.11 遇到循环链接
        raise ValueError("snapshot path cannot be resolved") from exc
    if resolved != path:
        raise ValueError("snapshot path changed")
    flags |= getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0)
    nofollow = getattr(os, "O_NOFOLLOW", None)
    if nofollow is not None:
        flags |= nofollow
        if path_safety._WALK_SUPPORTED:
            return path_safety._open_walked(root, path.relative_to(root).parts, flags, nofollow=nofollow)
    return path_safety._open_resolved(resolved, flags, nofollow=nofollow)


def _single_file(info: os.stat_result) -> bool:
    return stat.S_ISREG(info.st_mode) and info.st_nlink == 1


def _same_snapshot(path: Path, opened: os.stat_result) -> bool:
    from heagent.pub.persist import is_link_or_junction

    if any(is_link_or_junction(entry) for entry in (path.parent.parent, path.parent, path)):
        return False
    current = path.lstat()
    return _single_file(current) and os.path.samestat(current, opened)


class _HistoryContext(BaseModel):
    # 归属必须显式存储。其余字段只在对应视图使用时判断类型。
    workspace_root: str
    run_id: str
    started_at: object = None
    status: object = None
    metadata: object = None


class _HistorySnapshot(BaseModel):
    """只投影历史展示字段，避免旧消息或无关结果的格式影响回看。"""

    context: _HistoryContext
    prompt: object = None
    final_answer: object = None
    error: object = None
    commits: object = None
    base_head: object = None
    dirty_files: object = None

    @property
    def status(self) -> str | None:
        from heagent.engine.context import RunStatus

        value = self.context.status
        if isinstance(value, str):
            try:
                return RunStatus(value)
            except ValueError:
                return None
        return None


def _read_project_snapshot(path: Path) -> _HistorySnapshot | None:
    """即使平台没有 O_NOFOLLOW，也只从核验过的同一文件描述符读取。"""
    from heagent.pub.persist import is_link_or_junction

    before = path.lstat()
    if not _single_file(before) or is_link_or_junction(path):
        return None
    with open(path, "rb", opener=_snapshot_opener) as stream:
        opened = os.fstat(stream.fileno())
        if not _single_file(opened) or not os.path.samestat(before, opened) or not _same_snapshot(path, opened):
            return None
        data = stream.read()
        if not _same_snapshot(path, opened):
            return None
    return _HistorySnapshot.model_validate_json(data, strict=True)


def _project_snapshots(run_id: str | None = None) -> Iterator[_HistorySnapshot]:
    """按目录项筛选完整 ID，输入不参与路径构造。"""
    from heagent.pub.persist import is_link_or_junction
    from heagent.pub.workspace import WorkspacePaths

    workspace = WorkspacePaths.from_root(Path.cwd())
    base = workspace.runs
    try:
        if is_link_or_junction(workspace.state_dir) or is_link_or_junction(base):
            return
        paths = list(base.iterdir())
    except FileNotFoundError:
        return
    except OSError as exc:
        click.echo("[runs] runs directory is unreadable", err=True)
        raise SystemExit(EXIT_UNUSABLE) from exc

    for path in paths:
        if run_id is not None and path.stem != run_id:
            continue
        if path.suffix != ".json" or not _valid_run_id(path.stem):
            continue
        try:
            snapshot = _read_project_snapshot(path)
        except (OSError, ValueError):
            # 校验错误可能包含其他项目的原文，不能将异常内容打印到终端。
            continue
        if snapshot is None:
            continue
        context = snapshot.context
        if Path(context.workspace_root) == workspace.root and context.run_id == path.stem:
            yield snapshot


def _recent_entries() -> Iterator[tuple[float, str, _HistorySnapshot]]:
    """按开始时间倒序，同一时刻按 ID 升序。"""
    for snapshot in _project_snapshots():
        context = snapshot.context
        started_at = context.started_at
        if not isinstance(started_at, str) or not started_at.isprintable():
            continue
        # fromisoformat 会给纯日期补午夜，不能据此推断开始时刻。
        if not re.search(r"[Tt ]\d{2}", started_at):
            continue
        try:
            # 无偏移沿用 RunContext 的本地时间语义，带偏移按实际时刻比较。
            started = datetime.fromisoformat(started_at).timestamp()
        except (OSError, OverflowError, ValueError):
            continue
        yield -started, context.run_id, snapshot


def _goal_summary(prompt: object) -> str:
    """压缩换行和空白，移除终端控制字符。"""
    if not isinstance(prompt, str):
        return "未知"
    text = "".join(char for char in " ".join(prompt.split()) if char.isprintable())
    if len(text) > _GOAL_SUMMARY_LIMIT:
        return text[: _GOAL_SUMMARY_LIMIT - 1] + "…"
    return text or "(无目标)"


@runs_cmd.command("recent")
def runs_recent_cmd() -> None:
    """Show the five latest runs in the current workspace (read-only)."""
    recent = heapq.nsmallest(5, _recent_entries())
    if not recent:
        click.echo("当前项目暂无运行记录。")
        return
    for _, run_id, snapshot in recent:
        context = snapshot.context
        click.echo(f"{context.started_at}  {_goal_summary(snapshot.prompt)}  {snapshot.status or '未知'}  {run_id}")


def _detail_text(value: object) -> str:
    """保留多行回答，去除终端控制字符。"""
    if not isinstance(value, str):
        return "未知"
    text = "".join(char for char in value if char.isprintable() or char in "\n\t")
    return text if text.strip() else "未知"


def _show_commits(snapshot: _HistorySnapshot) -> None:
    commits = snapshot.commits
    if isinstance(commits, list) and commits:
        click.echo("提交：")
        for commit in commits:
            click.echo(_detail_text(commit))
        return
    # 采集失败也可能留下空列表，必须同时核实运行起点和快照基线。
    metadata = snapshot.context.metadata
    start = metadata.get("vcs_base_head") if isinstance(metadata, dict) else None
    if commits == [] and isinstance(start, str) and start.strip() and start == snapshot.base_head:
        click.echo("提交：无")
    else:
        click.echo("提交：未知")


@runs_cmd.command("show")
@click.argument("run_id")
def runs_show_cmd(run_id: str) -> None:
    """Show a current-workspace snapshot by full run ID (read-only)."""
    from heagent.engine.context import RunStatus

    snapshot = next(_project_snapshots(run_id), None) if _valid_run_id(run_id) else None
    if snapshot is None:
        raise click.ClickException("当前项目未找到该运行记录。")

    context = snapshot.context
    status = snapshot.status
    click.echo(f"项目：{_detail_text(context.workspace_root)}")
    click.echo(f"运行 ID：{context.run_id}")
    click.echo(f"快照状态：{status or '未知'}")
    if status == RunStatus.COMPLETED:
        click.echo(f"最终回答：{_detail_text(snapshot.final_answer)}")
    elif status == RunStatus.FAILED:
        click.echo(f"失败原因：{_detail_text(snapshot.error)}")
    else:
        click.echo("最终结果：未知")

    _show_commits(snapshot)
    count = snapshot.dirty_files
    valid = isinstance(count, int) and not isinstance(count, bool) and count >= 0
    click.echo(f"未提交变更文件数：{count if valid else '未知'}")


@runs_cmd.command("auto-resume")
@click.option(
    "--runs-dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="run snapshot directory (default: <workspace>/.heagent/runs, derived from the current workspace)",
)
@click.option(
    "--limit",
    type=click.IntRange(min=1),
    default=DEFAULT_LIMIT,
    show_default=True,
    help="max snapshots to scan, newest first",
)
@click.option("--json", "as_json", is_flag=True, help="emit one machine-readable JSON object")
def runs_auto_resume_cmd(runs_dir: Path | None, limit: int, as_json: bool) -> None:
    """Recompute the resumable list from closed run snapshots (read-only, writes nothing)."""
    base = _runs_dir(runs_dir)
    _ensure_readable(base)
    selected, total = _snapshot_paths(base, limit)
    if total > len(selected):
        click.echo(
            f"[runs] scanned {len(selected)}/{total} snapshots (newest first); raise --limit to widen",
            err=True,
        )
    rows = _evaluate(selected)
    resumable = [row for row in rows if row.resumable]
    skipped = [row for row in rows if not row.resumable]
    summary = f"auto-resume report: resumable={len(resumable)} skipped={len(skipped)} scanned={len(selected)}/{total}"
    if as_json:
        payload = {
            "candidates": [_render_json(row) for row in resumable],
            "skipped": [_render_json(row) for row in skipped],
            "closing_summary": summary,
        }
        click.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    for row in rows:
        click.echo(_render_line(row))
    click.echo(summary)


__all__ = ["DEFAULT_LIMIT", "EXIT_OK", "EXIT_UNUSABLE", "runs_cmd"]
