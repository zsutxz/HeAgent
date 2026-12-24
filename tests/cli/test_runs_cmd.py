"""``heagent runs auto-resume``（E81-S04 / A83②）：已收尾快照的只读重算判据。

四条判据对准本命令的三条承诺：

- **清单口径**：盘上 FAILED 且无自动续跑痕迹 ⇒ 可续；``cancelled`` / 已带 ``auto_resume`` 痕迹 ⇒
  进 ``skipped`` 且 ``reason`` 逐字对得上；
- **只读自证**：同一目录连跑两次输出逐字相同，且全部 ``*.json`` 的 ``sha256`` 与 ``mtime``、目录
  文件集前后不变（注入口任何写盘动作都会让这例转红）；
- **两个出口**：``--json`` 可 ``json.loads`` 且带 ``candidates`` / ``skipped`` / ``closing_summary``；
  runs 目录不存在 ⇒ 退出码 2 + 人读提示。

第 5 例直接打判据函数本身（补 ``in_flight_tool`` / ``already_completed`` / ``not_closed`` 三条分支，
它们走 CLI 端到端要么造消息、要么造 COMPLETED 快照，直接调纯函数更省且口径不变）。
"""

from __future__ import annotations

import hashlib
import io
import json
import logging
import os
import pathlib
import subprocess
import sys
from typing import TYPE_CHECKING, Any

import pytest
from click.testing import CliRunner

from heagent.agent.auto_resume import (
    AUTO_RESUME_METADATA_KEY,
    REASON_ALREADY_RESUMED,
    REASON_CANCELLED,
    REASON_COMPLETED,
    REASON_IN_FLIGHT_TOOL,
    REASON_NOT_CLOSED,
    REASON_OK,
    RESUMED_FROM_ITERATION_KEY,
    judge_closed_auto_resume,
)
from heagent.cli.runs_cmd import EXIT_UNUSABLE, runs_cmd
from heagent.engine import RunStatus
from heagent.engine.context import RunContext
from heagent.engine.store import RunSnapshot, RunStore
from heagent.pub.types import Message, Role, ToolCall
from heagent.pub.workspace import WorkspacePaths

if TYPE_CHECKING:
    from pathlib import Path

SUMMARY = "auto-resume report: resumable=1 skipped=2 scanned=3/3"


# ── 夹具 ──


def _snapshot(
    run_id: str,
    *,
    status: RunStatus = RunStatus.FAILED,
    iteration: int = 3,
    metadata: dict[str, Any] | None = None,
    messages: list[Message] | None = None,
) -> RunSnapshot:
    """造一份与 ``RunStore.save`` 同形的快照（无需构造 engine）。"""
    context = RunContext(run_id=run_id, status=status, iteration=iteration, metadata=metadata or {})
    return RunSnapshot(context=context, prompt="hi", messages=list(messages or []))


def _seed(base: Path, snapshot: RunSnapshot) -> Path:
    """按 ``RunStore`` 的落盘形态（``model_dump(mode="json")`` + 2 空格缩进）写一份快照。"""
    base.mkdir(parents=True, exist_ok=True)
    path = base / f"{snapshot.context.run_id}.json"
    path.write_text(json.dumps(snapshot.model_dump(mode="json"), ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def _fingerprint(base: Path) -> dict[str, tuple[str, int]]:
    """``base`` **整树**每个文件的 ``(sha256, mtime_ns)``，外加目录条目全集自证无新文件。

    必须 ``rglob``：调用方传的是 ``tmp_path`` 而快照摆在 ``tmp_path/runs/`` 子目录里 —— 用
    ``glob("*")`` + ``is_file()`` 会滤掉整个子目录、指纹恒为 ``{}``，于是「两次运行盘面不变」
    这条只读自证恒真（E81 三审镜头二 #11 实测：往快照里重写一遍内容仍是绿）。键用相对路径，
    这样新增 / 删除任一层的文件都能被认出来。
    """
    return {
        str(path.relative_to(base)): (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
        for path in sorted(base.rglob("*"))
        if path.is_file()
    }


def _run(base: Path, *extra: str) -> Any:
    return CliRunner().invoke(runs_cmd, ["auto-resume", "--runs-dir", str(base), *extra])


def _row_lines(output: str) -> list[str]:
    """只留清单行：去掉末尾汇总行与 ``[runs] …`` 诊断行（``CliRunner`` 默认把 stderr 混进 output）。"""
    return [line for line in output.splitlines() if line and not line.startswith(("auto-resume report:", "[runs] "))]


# ── 判据 1：清单口径 ──


def test_reports_resumable_and_skipped_with_reasons(tmp_path: Path) -> None:
    """1 可续 + 2 被拒，且两条 ``reason`` 逐字正确（``cancelled`` / ``already_resumed``）。"""
    base = tmp_path / "runs"
    _seed(base, _snapshot("r-resumable", iteration=7))
    _seed(base, _snapshot("r-cancelled", metadata={"cancelled": True}))
    _seed(base, _snapshot("r-auto", metadata={AUTO_RESUME_METADATA_KEY: True}))

    result = _run(base)

    assert result.exit_code == 0, result.output
    lines = _row_lines(result.output)
    assert len(lines) == 3
    assert result.output.splitlines()[-1] == SUMMARY
    by_id = {line.split("  ")[0]: line for line in lines}
    assert by_id["r-resumable"] == "r-resumable  @7  failed  resumable"
    assert by_id["r-cancelled"].endswith(f"failed  {REASON_CANCELLED}")
    assert by_id["r-auto"].endswith(f"failed  {REASON_ALREADY_RESUMED}")


# ── 判据 2：只读自证（连跑两次逐字相同 + 盘面不变）──


def test_second_run_is_byte_identical_and_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: Any
) -> None:
    """只读承诺：两次输出相同、``tmp_path`` **整树**不变、且不往日志系统写任何 WARNING。

    为什么把取证面扩到 ``tmp_path`` 整树：只盯 ``runs/`` 会漏掉「越界写」（cwd / ``logs/`` /
    ``.heagent/*.lock``）。``monkeypatch.chdir(tmp_path)`` 把默认落点与任何相对路径写都关进同一
    棵树里；``caplog`` 断言零 WARNING 则把「只读命令不走日志系统（不污染 ``logs/``）」变成可执行判据
    —— 否则把 ``click.echo`` 改成 ``logger.warning`` 不会有任何用例转红。
    """
    base = tmp_path / "runs"
    _seed(base, _snapshot("r-resumable"))
    _seed(base, _snapshot("r-cancelled", metadata={"cancelled": True}))
    _seed(base, _snapshot("r-auto", metadata={AUTO_RESUME_METADATA_KEY: True}))
    monkeypatch.chdir(tmp_path)
    before = _fingerprint(tmp_path)

    with caplog.at_level(logging.WARNING):
        first = _run(base, "--json")
        second = _run(base, "--json")

    assert first.exit_code == 0, first.output
    assert second.exit_code == 0, second.output
    assert first.output == second.output
    assert _fingerprint(tmp_path) == before
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []


# ── 判据 3：``--json`` 结构 ──


def test_json_output_is_parseable_and_has_three_keys(tmp_path: Path) -> None:
    """``--json`` 输出可 ``json.loads``，三键齐备；RUNNING 快照落 ``skipped`` 的 ``not_closed``。"""
    base = tmp_path / "runs"
    _seed(base, _snapshot("r-resumable", iteration=2))
    _seed(base, _snapshot("r-running", status=RunStatus.RUNNING))
    _seed(base, _snapshot("r-resumed", metadata={RESUMED_FROM_ITERATION_KEY: 0}))

    result = _run(base, "--json")

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert set(payload) >= {"candidates", "skipped", "closing_summary"}
    assert payload["closing_summary"] == SUMMARY
    assert [entry["run_id"] for entry in payload["candidates"]] == ["r-resumable"]
    assert payload["candidates"][0]["resumed_from_iteration"] == 2
    assert payload["candidates"][0]["reason"] == REASON_OK
    skipped = {entry["run_id"]: entry["reason"] for entry in payload["skipped"]}
    assert skipped == {"r-resumed": REASON_ALREADY_RESUMED, "r-running": REASON_NOT_CLOSED}


# ── 判据 4：runs 目录不存在 ──


def test_missing_runs_dir_exits_two(tmp_path: Path) -> None:
    """目录不存在 ⇒ 退出码 2，且提示落在 stderr（不能在 stdout 里混进清单）。"""
    missing = tmp_path / "nope"
    result = _run(missing)

    assert result.exit_code == EXIT_UNUSABLE
    assert "runs directory not found" in result.output + (result.stderr or "")


# ── 判据 5：判据函数本身的三条分支 ──


@pytest.mark.parametrize(
    ("snapshot", "messages", "expected"),
    [
        (
            _snapshot("r-inflight"),
            [
                Message(
                    role=Role.ASSISTANT,
                    content="",
                    tool_calls=[ToolCall(id="call-1", name="shell", arguments={})],
                ),
            ],
            f"{REASON_IN_FLIGHT_TOOL}:call-1",
        ),
        (_snapshot("r-completed", status=RunStatus.COMPLETED), [], REASON_COMPLETED),
        (_snapshot("r-running", status=RunStatus.RUNNING), [], REASON_NOT_CLOSED),
        (_snapshot("r-ok", iteration=5), [], REASON_OK),
    ],
)
def test_judge_closed_auto_resume_branches(
    snapshot: RunSnapshot,
    messages: list[Message],
    expected: str,
) -> None:
    """纯函数面：在途证据优先于状态、COMPLETED 幂等拒、RUNNING 不认作已收尾。"""
    verdict = judge_closed_auto_resume(snapshot, messages)

    assert verdict.reason == expected
    assert verdict.resumable is (expected == REASON_OK)
    assert verdict.resumed_from_iteration == snapshot.context.iteration


# ── 判据 5：``--limit`` 截断必须可见（不能把「只扫了一部分」报成「盘上就这么多」）──


def test_limit_truncation_is_visible_in_summary_and_stderr(tmp_path: Path) -> None:
    """``--limit`` 小于盘上份数时：只扫最新的，且 stderr + 汇总行都写明「扫了多少 / 共多少」。"""
    base = tmp_path / "runs"
    for run_id in ("r-old", "r-mid", "r-new"):
        path = _seed(base, _snapshot(run_id))
        # 拉开 mtime，让「最新两份」是确定的（文件系统 mtime 精度足够，仍显式错开）
        path.touch()
    os.utime(base / "r-old.json", (1_600_000_000, 1_600_000_000))
    os.utime(base / "r-mid.json", (1_700_000_000, 1_700_000_000))
    os.utime(base / "r-new.json", (1_800_000_000, 1_800_000_000))

    result = _run(base, "--limit", "2")

    assert result.exit_code == 0, result.output
    assert "scanned=2/3" in result.output, result.output
    assert "raise --limit" in result.output, result.output
    scanned = {line.split("  ")[0] for line in _row_lines(result.output)}
    assert scanned == {"r-mid", "r-new"}, scanned


# ── 判据 6：``stat()`` 竞态（并发 prune 删掉快照）不得把整条命令打崩 ──


def test_snapshot_vanishing_between_glob_and_stat_is_skipped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """glob 与 stat 之间被 ``RunStore.prune`` 删掉的快照只跳过该份，退出码仍是 0。

    没有这层降级时该竞态会抛 ``FileNotFoundError`` ⇒ traceback + 退出码 1，破坏模块 docstring
    的「只有 0 / 2」退出码契约（live daemon 下 prune 与只读命令并发是常态，不是罕见路径）。
    """
    base = tmp_path / "runs"
    _seed(base, _snapshot("r-kept"))
    victim = _seed(base, _snapshot("r-vanished"))

    real_stat = pathlib.Path.stat

    def _flaky_stat(self: pathlib.Path, *args: Any, **kwargs: Any) -> Any:
        if self.name == victim.name:
            raise FileNotFoundError(str(self))
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "stat", _flaky_stat)

    result = _run(base)

    assert result.exit_code == 0, result.output
    assert "scanned=1/1" in result.output, result.output
    assert {line.split("  ")[0] for line in _row_lines(result.output)} == {"r-kept"}


# ── 判据 7：单份坏档只跳过该份（plan 里写了，这里补成判据）──


def test_unreadable_snapshot_is_skipped_with_a_stderr_hint(tmp_path: Path) -> None:
    """坏 JSON ⇒ 退出码 0、stderr 一行跳过提示、其余快照照常出清单。"""
    base = tmp_path / "runs"
    _seed(base, _snapshot("r-good"))
    (base / "r-broken.json").write_text("{not json", encoding="utf-8")

    result = _run(base)

    assert result.exit_code == 0, result.output
    assert "skip unreadable snapshot r-broken.json" in result.output, result.output
    assert {line.split("  ")[0] for line in _row_lines(result.output)} == {"r-good"}


def test_each_snapshot_is_stated_exactly_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """每份快照只 ``stat`` 一次：排序键从同一趟里取 ``mtime``，不再二次 ``stat``（E81 三审 F2）。

    为什么这条是牙：两次 ``stat`` 之间 live daemon 的 ``RunStore.prune`` 可能 unlink 掉快照，
    第二次 stat 抛 ``FileNotFoundError`` ⇒ traceback + 退出码 1，破坏「只有 0 / 2」的契约。
    既有「恒抛 stat」用例只覆盖第一趟（受保护那段），排序那一趟永远测不到。
    """
    import pathlib

    base = tmp_path / "runs"
    first = _seed(base, _snapshot("r-a"))
    second = _seed(base, _snapshot("r-b"))

    counts: dict[str, int] = {}
    real_stat = pathlib.Path.stat

    def _counting_stat(self: Path, *args: Any, **kwargs: Any) -> Any:
        counts[str(self)] = counts.get(str(self), 0) + 1
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "stat", _counting_stat)
    result = _run(base)

    assert result.exit_code == 0, result.output
    assert counts[str(first)] == 1
    assert counts[str(second)] == 1


# ── runs recent（E92-S01）──


def _history_fingerprint(base: Path) -> tuple[set[Path], dict[str, tuple[str, int]]]:
    return {path.relative_to(base) for path in base.rglob("*")}, _fingerprint(base)


def _history_snapshot(root: Path, run_id: str, day: int) -> RunSnapshot:
    context = RunContext(
        run_id=run_id,
        workspace_root=str(root.resolve()),
        started_at=f"2026-12-{day:02d}T08:00:00",
        status=RunStatus.COMPLETED if day % 2 == 0 else RunStatus.FAILED,
    )
    return RunSnapshot(context=context, prompt=f"目标\n  {day}")


def _runs_after_restart(root: Path, *args: str) -> str:
    src = pathlib.Path(__file__).resolve().parents[2] / "src"
    return subprocess.run(  # noqa: S603
        [sys.executable, "-B", "-m", "heagent", "runs", *args],
        cwd=root,
        env={**os.environ, "PYTHONPATH": str(src), "PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        encoding="utf-8",
        timeout=30,
        check=True,
    ).stdout


async def test_recent_after_restart_lists_five_local_runs_read_only(tmp_path: Path) -> None:
    a, b = tmp_path / "A", tmp_path / "B"
    for root, days in ((a, range(6, 0, -1)), (b, range(7, 8))):
        store = RunStore(base_dir=str(WorkspacePaths.from_root(root).runs))
        for day in days:
            path = await store.save(_history_snapshot(root, f"{root.name}-{day}", day))
            mtime_opposite_to_run_order = 100 - day
            os.utime(path, (mtime_opposite_to_run_order, mtime_opposite_to_run_order))

    before = _history_fingerprint(tmp_path)
    assert _runs_after_restart(a, "recent").splitlines() == [
        "2026-12-06T08:00:00  目标 6  completed  A-6",
        "2026-12-05T08:00:00  目标 5  failed  A-5",
        "2026-12-04T08:00:00  目标 4  completed  A-4",
        "2026-12-03T08:00:00  目标 3  failed  A-3",
        "2026-12-02T08:00:00  目标 2  completed  A-2",
    ]
    assert _history_fingerprint(tmp_path) == before


@pytest.mark.parametrize("existing_dir", [False, True])
def test_recent_empty_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, existing_dir: bool) -> None:
    monkeypatch.chdir(tmp_path)
    base = WorkspacePaths.from_root(tmp_path).runs
    if existing_dir:
        base.mkdir(parents=True)
    before = _history_fingerprint(tmp_path)
    result = CliRunner().invoke(runs_cmd, ["recent"])
    assert result.exit_code == 0, result.output
    assert result.output.strip() == "当前项目暂无运行记录。"
    assert base.exists() == existing_dir
    assert _history_fingerprint(tmp_path) == before


def test_recent_filters_before_limit_and_breaks_ties_by_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    base = WorkspacePaths.from_root(tmp_path).runs
    for run_id in ("z", "b", "a", "c", "e", "d"):
        _seed(base, _history_snapshot(tmp_path, run_id, 1))
    _seed(base, _history_snapshot(tmp_path / "other", "foreign", 9))
    _seed(base, _history_snapshot(tmp_path, "wrong", 9)).rename(base / "different.json")
    (base / "broken.json").write_bytes(b"\xff")
    for field in ("workspace_root", "started_at", "run_id"):
        snapshot = _history_snapshot(tmp_path, field, 9)
        (base / f"{field}.json").write_text(snapshot.model_dump_json(exclude={"context": {field}}), encoding="utf-8")
    invalid = _history_snapshot(tmp_path, "invalid", 9)
    invalid.context.started_at = "invalid"
    _seed(base, invalid)

    result = CliRunner().invoke(runs_cmd, ["recent"])
    assert result.exit_code == 0, result.output
    assert result.output.splitlines() == [f"2026-12-01T08:00:00  目标 1  failed  {key}" for key in "abcde"]


def test_recent_missing_status_still_counts_toward_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    base = WorkspacePaths.from_root(tmp_path).runs
    for day in range(1, 6):
        _seed(base, _history_snapshot(tmp_path, f"run-{day}", day))
    snapshot = _history_snapshot(tmp_path, "run-6", 6)
    (base / "run-6.json").write_text(snapshot.model_dump_json(exclude={"context": {"status"}}), encoding="utf-8")
    before = _history_fingerprint(tmp_path)
    result = CliRunner().invoke(runs_cmd, ["recent"])
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert lines[0] == "2026-12-06T08:00:00  目标 6  未知  run-6"
    assert [line.split()[-1] for line in lines] == ["run-6", "run-5", "run-4", "run-3", "run-2"]
    assert _history_fingerprint(tmp_path) == before


def test_recent_skips_date_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    base = WorkspacePaths.from_root(tmp_path).runs
    snapshot = _history_snapshot(tmp_path, "date-only", 6)
    snapshot.context.started_at = "2026-12-06"
    _seed(base, snapshot)
    result = CliRunner().invoke(runs_cmd, ["recent"])
    assert result.exit_code == 0, result.output
    assert result.output.strip() == "当前项目暂无运行记录。"


@pytest.mark.parametrize("link", ["state_dir", "runs", "snapshot", "hardlink"])
def test_recent_ignores_links(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, link: str) -> None:
    root = tmp_path / "A"
    root.mkdir()
    monkeypatch.chdir(root)
    local = WorkspacePaths.from_root(root)
    outside = WorkspacePaths.from_root(tmp_path / "B")
    snapshot_declaring_current_project = _history_snapshot(root, "linked", 1)
    source = _seed(outside.runs, snapshot_declaring_current_project)
    try:
        if link == "state_dir":
            local.state_dir.symlink_to(outside.state_dir, target_is_directory=True)
        elif link == "runs":
            local.state_dir.mkdir()
            local.runs.symlink_to(outside.runs, target_is_directory=True)
        else:
            local.runs.mkdir(parents=True)
            target = local.runs / source.name
            if link == "hardlink":
                target.hardlink_to(source)
            else:
                target.symlink_to(source)
    except (NotImplementedError, PermissionError):
        pytest.skip("当前环境不支持创建链接")
    result = CliRunner().invoke(runs_cmd, ["recent"])
    assert result.exit_code == 0, result.output
    assert result.output.strip() == "当前项目暂无运行记录。"


@pytest.mark.parametrize(
    ("suffix", "expected"),
    [("项" * 77, "项" * 77), ("项" * 78, "项" * 76 + "…"), ("项" * 100 + "省略内容", "项" * 76 + "…")],
)
def test_recent_legacy_snapshot_has_bounded_single_line_goal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, suffix: str, expected: str
) -> None:
    monkeypatch.chdir(tmp_path)
    base = WorkspacePaths.from_root(tmp_path).runs
    base.mkdir(parents=True)
    snapshot = _history_snapshot(tmp_path, "legacy", 1)
    snapshot.prompt = "处理\n\t" + suffix
    (base / "legacy.json").write_text(snapshot.model_dump_json(include={"context", "prompt"}), encoding="utf-8")
    result = CliRunner().invoke(runs_cmd, ["recent"])
    assert result.exit_code == 0, result.output
    assert result.output.splitlines() == [f"2026-12-01T08:00:00  处理 {expected}  failed  legacy"]


# ── runs show（E92-S02）──


def test_show_after_restart_reads_sixth_run_and_isolates_projects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b = tmp_path / "A", tmp_path / "B"
    base = WorkspacePaths.from_root(a).runs
    oldest = _history_snapshot(a, "A-1", 1)
    oldest.context.status = RunStatus.COMPLETED
    oldest.final_answer = "第一行\n第二行"
    oldest.commits = ["abcd123\t初版", "def4567\t修订"]
    oldest.dirty_files = 2
    _seed(base, oldest)
    for day in range(2, 7):
        _seed(base, _history_snapshot(a, f"A-{day}", day))
    foreign = _history_snapshot(b, "B-7", 7)
    foreign.error = "仅 B 可见"
    _seed(WorkspacePaths.from_root(b).runs, foreign)
    _seed(base, foreign)
    (base / "broken.json").write_bytes(b"{")
    _seed(base, _history_snapshot(a, "wrong", 8)).rename(base / "different.json")
    monkeypatch.chdir(a)
    before = _history_fingerprint(tmp_path)
    runner = CliRunner()
    recent = runner.invoke(runs_cmd, ["recent"])
    assert recent.exit_code == 0, recent.output
    assert [line.split()[-1] for line in recent.output.splitlines()] == ["A-6", "A-5", "A-4", "A-3", "A-2"]
    detail = _runs_after_restart(a, "show", "A-1")
    assert detail.splitlines() == [
        f"项目：{a.resolve()}",
        "运行 ID：A-1",
        "快照状态：completed",
        "最终回答：第一行",
        "第二行",
        "提交：",
        *oldest.commits,
        "未提交变更文件数：2",
    ]
    with pytest.raises(subprocess.CalledProcessError) as missing:
        _runs_after_restart(a, "show", "B-7")
    assert missing.value.returncode == 1
    assert missing.value.stdout == ""
    assert missing.value.stderr == "Error: 当前项目未找到该运行记录。\n"
    for run_id in ("missing", "B-7", "A-", "../B/.heagent/runs/B-7", "broken", "wrong", "different"):
        result = runner.invoke(runs_cmd, ["show", run_id])
        assert result.exit_code == 1
        assert result.output == "Error: 当前项目未找到该运行记录。\n"
    assert runner.invoke(runs_cmd, ["show", "A-1"]).output == detail
    assert _history_fingerprint(tmp_path) == before


def test_recent_and_show_without_execution(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import Mock

    from heagent.agent.loop import AgentLoop
    from heagent.network.http_server.service import HttpRunService
    from heagent.providers.router import RoutingProvider
    from heagent.providers.switchable import SwitchableProvider

    a, b = tmp_path / "A", tmp_path / "B"
    base = WorkspacePaths.from_root(a).runs
    foreign = _history_snapshot(b, "B-7", 7)
    foreign.error = "仅 B 可见"
    _seed(WorkspacePaths.from_root(b).runs, foreign)
    _seed(base, foreign)
    monkeypatch.chdir(a)
    failed = _history_snapshot(a, "A-3", 3)
    failed.error = "读取超时"
    failed.context.metadata["vcs_base_head"] = "abc123"
    failed.base_head = "abc123"
    failed.commits = []
    failed.dirty_files = 0
    _seed(base, failed)
    legacy = _history_snapshot(a, "A-4", 4)
    legacy.final_answer = "保留旧回答"
    (base / "A-4.json").write_text(
        legacy.model_dump_json(include={"context", "prompt", "final_answer"}), encoding="utf-8"
    )
    before = _history_fingerprint(tmp_path)
    submit, model = Mock(), Mock()
    monkeypatch.setattr(HttpRunService, "start_run", submit)
    monkeypatch.setattr(AgentLoop, "run", submit)
    monkeypatch.setattr(AgentLoop, "run_stream", submit)
    for provider in (RoutingProvider, SwitchableProvider):
        monkeypatch.setattr(provider, "send", model)
        monkeypatch.setattr(provider, "stream", model)
    runner = CliRunner()
    recent = runner.invoke(runs_cmd, ["recent"])
    assert recent.exit_code == 0, recent.output
    assert [line.split()[-1] for line in recent.output.splitlines()] == ["A-4", "A-3"]
    submit.assert_not_called()
    model.assert_not_called()
    assert _history_fingerprint(tmp_path) == before
    failure = runner.invoke(runs_cmd, ["show", "A-3"])
    assert failure.exit_code == 0
    assert failure.output.splitlines()[-3:] == ["失败原因：读取超时", "提交：无", "未提交变更文件数：0"]
    partial = runner.invoke(runs_cmd, ["show", "A-4"])
    assert partial.exit_code == 0
    assert partial.output.splitlines()[-3:] == ["最终回答：保留旧回答", "提交：未知", "未提交变更文件数：未知"]
    assert _runs_after_restart(a, "show", "A-3") == failure.output
    assert _runs_after_restart(a, "show", "A-4") == partial.output
    denied = runner.invoke(runs_cmd, ["show", "B-7"])
    assert denied.exit_code == 1
    assert denied.output == "Error: 当前项目未找到该运行记录。\n"
    submit.assert_not_called()
    model.assert_not_called()
    assert _history_fingerprint(tmp_path) == before


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (None, "最终结果：未知"),
        ("running", "最终结果：未知"),
        ("completed", "最终回答：未知"),
        ("failed", "失败原因：未知"),
    ],
)
def test_show_never_infers_terminal_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: str | None, expected: str
) -> None:
    monkeypatch.chdir(tmp_path)
    base = WorkspacePaths.from_root(tmp_path).runs
    snapshot = _history_snapshot(tmp_path, "partial", 1)
    snapshot.messages = [Message(role=Role.ASSISTANT, content="中间消息")]
    if status is None:
        snapshot.final_answer = "无终态的回答"
        path = _seed(base, snapshot)
        path.write_text(snapshot.model_dump_json(exclude={"context": {"status"}}), encoding="utf-8")
    else:
        snapshot.context.status = RunStatus(status)
        _seed(base, snapshot)
    result = CliRunner().invoke(runs_cmd, ["show", "partial"])
    assert result.exit_code == 0
    assert result.output.splitlines()[2:] == [
        f"快照状态：{status or '未知'}",
        expected,
        "提交：未知",
        "未提交变更文件数：未知",
    ]


@pytest.mark.parametrize("replacement", ["regular", "snapshot", "runs", "state_dir"])
@pytest.mark.parametrize("fallback", [False, True])
def test_history_rechecks_paths_before_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, replacement: str, fallback: bool
) -> None:
    monkeypatch.chdir(tmp_path)
    workspace = WorkspacePaths.from_root(tmp_path)
    path = _seed(workspace.runs, _history_snapshot(tmp_path, "swap", 1))
    other = _seed(tmp_path / "outside", _history_snapshot(tmp_path, "swap", 2))
    if fallback:
        monkeypatch.delattr(os, "O_NOFOLLOW", raising=False)
    real_open = os.open
    replaced = False
    original = path.stat()
    opened: os.stat_result | None = None

    def swap_on_open(name: str, flags: int, *args: Any, **kwargs: Any) -> int:
        nonlocal opened, replaced
        if pathlib.Path(name).name != path.name:
            return real_open(name, flags, *args, **kwargs)
        for flag in ("O_BINARY", "O_NONBLOCK", "O_NOFOLLOW"):
            assert flags & getattr(os, flag, 0) == getattr(os, flag, 0)
        moved = tmp_path / "moved"
        try:
            if replacement == "state_dir":
                # 9p 不允许移动含打开文件的目录，移动后旧 dir_fd 也可能失效。
                # 先移动，再从新位置打开原文件，交还 fd 前才替换状态目录。
                runs = moved / workspace.runs.name
                runs.mkdir(parents=True)
                relocated = path.rename(runs / path.name)
                fd = real_open(relocated, flags)
                try:
                    opened = os.fstat(fd)
                    workspace.runs.rmdir()
                    workspace.state_dir.rmdir()
                    workspace.state_dir.symlink_to(moved, target_is_directory=True)
                except BaseException:
                    os.close(fd)
                    raise
                replaced = True
                return fd
            if replacement == "regular":
                other.replace(path)
            else:
                target = path if replacement == "snapshot" else workspace.runs
                target.rename(moved)
                target.symlink_to(moved, target_is_directory=target != path)
        except OSError as exc:
            # 避免读取器按单条快照错误吞掉夹具失败。
            pytest.fail(f"替换 {replacement} 失败：{exc}")
        replaced = True
        return real_open(name, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", swap_on_open)
    result = CliRunner().invoke(runs_cmd, ["recent"])
    assert result.exception is None, (result.exit_code, result.exception, result.output)
    assert replaced
    if replacement == "state_dir":
        assert workspace.state_dir.is_symlink()
        assert opened is not None and os.path.samestat(original, opened)
        assert os.path.samestat(path.stat(), opened) and opened.st_nlink == 1
    assert result.exit_code == 0, result.output
    assert result.output.strip() == "当前项目暂无运行记录。"


@pytest.mark.parametrize("fallback", [False, True])
@pytest.mark.parametrize("args", [["recent"], ["show", "swap"]])
def test_history_rejects_replacement_after_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: list[str], fallback: bool
) -> None:
    """读取完成后路径被替换时，读后身份复核仍拒绝快照。"""
    root = tmp_path / "A"
    path = _seed(WorkspacePaths.from_root(root).runs, _history_snapshot(root, "swap", 1))
    foreign = _history_snapshot(root, "swap", 2)
    foreign.prompt = foreign.final_answer = "读取后替换内容"
    replacement = _seed(tmp_path / "replacement", foreign)
    monkeypatch.chdir(root)
    if fallback:
        monkeypatch.delattr(os, "O_NOFOLLOW", raising=False)
    real_open = open
    swapped = False

    class ReadThenSwap:
        def __init__(self, stream: Any) -> None:
            self.stream = stream

        def __enter__(self) -> ReadThenSwap:
            self.stream.__enter__()
            return self

        def __exit__(self, *args: Any) -> Any:
            return self.stream.__exit__(*args)

        def read(self, *args: Any, **kwargs: Any) -> bytes:
            nonlocal swapped
            data = self.stream.read(*args, **kwargs)
            if not swapped:
                self.stream.close()  # Windows 上先释放文件句柄，再替换路径。
                replacement.replace(path)
                swapped = True
            return data

        def fileno(self) -> int:
            return self.stream.fileno()

    def open_after_read(name: Any, *args: Any, **kwargs: Any) -> Any:
        stream = real_open(name, *args, **kwargs)
        if pathlib.Path(name) == path:
            return ReadThenSwap(stream)
        return stream

    monkeypatch.setattr("builtins.open", open_after_read)
    result = CliRunner().invoke(runs_cmd, args)

    assert swapped
    if args == ["recent"]:
        assert result.exit_code == 0, result.exception
        assert result.output.strip() == "当前项目暂无运行记录。"
    else:
        assert result.exit_code == 1
        assert result.output == "Error: 当前项目未找到该运行记录。\n"
    assert "读取后替换内容" not in result.output


@pytest.mark.parametrize("fallback", [False, True])
@pytest.mark.parametrize("args", [["recent"], ["show", "swap"]])
def test_history_rejects_transient_replacement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: list[str], fallback: bool
) -> None:
    """打开时换入声明属于 A 的另一份快照，返回 fd 前恢复原文件。"""
    root = tmp_path / "A"
    path = _seed(WorkspacePaths.from_root(root).runs, _history_snapshot(root, "swap", 1))
    foreign = _history_snapshot(root, "swap", 2)
    foreign.prompt = foreign.final_answer = "替换内容"
    other = _seed(tmp_path / "B", foreign)
    monkeypatch.chdir(root)
    if fallback:
        monkeypatch.delattr(os, "O_NOFOLLOW", raising=False)
    real_open = os.open
    original = tmp_path / "original"

    def transient_open(name: str, flags: int, *args: Any, **kwargs: Any) -> int:
        if pathlib.Path(name).name != path.name:
            return real_open(name, flags, *args, **kwargs)
        if os.name == "nt":  # Windows 不允许重命名仍打开的文件，模拟返回替换文件的 fd。
            return real_open(other, flags)
        path.rename(original)
        other.rename(path)
        try:
            return real_open(name, flags, *args, **kwargs)
        finally:
            path.rename(other)
            original.rename(path)

    # 旧版在无 O_NOFOLLOW 时走 Path.read_bytes，经 io.open 做同一替换。
    real_io_open = io.open

    def transient_io_open(name: Any, *args: Any, **kwargs: Any) -> Any:
        return real_io_open(other if name == path else name, *args, **kwargs)

    monkeypatch.setattr(io, "open", transient_io_open)
    monkeypatch.setattr(os, "open", transient_open)
    result = CliRunner().invoke(runs_cmd, args)
    assert "替换内容" not in result.output
    if args == ["recent"]:
        assert result.exit_code == 0
        assert result.output.strip() == "当前项目暂无运行记录。"
    else:
        assert result.exit_code == 1
        assert result.output == "Error: 当前项目未找到该运行记录。\n"


def test_history_without_nofollow_reads_regular_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delattr(os, "O_NOFOLLOW", raising=False)
    _seed(WorkspacePaths.from_root(tmp_path).runs, _history_snapshot(tmp_path, "local", 1))
    result = CliRunner().invoke(runs_cmd, ["show", "local"])
    assert result.exit_code == 0, result.output
    assert "运行 ID：local" in result.output


@pytest.mark.parametrize("run_id", ["", "bad\n", "bad\x1b[31m", "bad\tname", "bad\x00", "a" * 129])
def test_history_rejects_invalid_ids(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, run_id: str) -> None:
    monkeypatch.chdir(tmp_path)
    base = WorkspacePaths.from_root(tmp_path).runs
    payload = _history_snapshot(tmp_path, "valid", 1).model_dump(mode="json")
    payload["context"]["run_id"] = run_id
    base.mkdir(parents=True)
    filename = run_id if os.name != "nt" and "\x00" not in run_id else "invalid"
    (base / f"{filename}.json").write_text(json.dumps(payload), encoding="utf-8")
    runner = CliRunner()
    recent = runner.invoke(runs_cmd, ["recent"])
    assert recent.exit_code == 0
    assert recent.output.strip() == "当前项目暂无运行记录。"
    detail = runner.invoke(runs_cmd, ["show", run_id])
    assert detail.exit_code == 1
    assert detail.output == "Error: 当前项目未找到该运行记录。\n"


@pytest.mark.parametrize("args", [["recent"], ["show", "local"]])
def test_history_directory_failure(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, args: list[str]) -> None:
    monkeypatch.chdir(tmp_path)
    base = WorkspacePaths.from_root(tmp_path).runs
    _seed(base, _history_snapshot(tmp_path, "local", 1))
    real_iterdir = pathlib.Path.iterdir

    def denied(path: Path) -> Any:
        if path == base:
            raise PermissionError("private path")
        return real_iterdir(path)

    monkeypatch.setattr(pathlib.Path, "iterdir", denied)
    result = CliRunner().invoke(runs_cmd, args)
    assert result.exit_code == EXIT_UNUSABLE
    assert result.output == "[runs] runs directory is unreadable\n"


def test_recent_sorts_by_instant_across_offsets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    base = WorkspacePaths.from_root(tmp_path).runs
    for run_id, started in (
        ("z", "2026-12-02T08:00:00+08:00"),
        ("latest", "2026-12-01T20:01:00-04:00"),
        ("a", "2026-12-02T00:00:00Z"),
    ):
        snapshot = _history_snapshot(tmp_path, run_id, 1)
        snapshot.context.started_at = started
        _seed(base, snapshot)
    result = CliRunner().invoke(runs_cmd, ["recent"])
    assert result.exit_code == 0, result.output
    assert [line.split()[-1] for line in result.output.splitlines()] == ["latest", "a", "z"]


@pytest.mark.skipif(os.name != "posix", reason="依赖子进程的 POSIX TZ 规则")
def test_recent_mixes_local_and_offset_times(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TZ", "UTC-8")  # POSIX 约定，本地时间为 UTC+08:00。
    base = WorkspacePaths.from_root(tmp_path).runs
    for run_id, started in (
        ("local", "2026-12-02T08:00:00"),
        ("later", "2026-12-01T20:01:00-04:00"),
        ("same", "2026-12-02T00:00:00Z"),
    ):
        snapshot = _history_snapshot(tmp_path, run_id, 2)
        snapshot.context.started_at = started
        _seed(base, snapshot)
    assert _runs_after_restart(tmp_path, "recent").splitlines() == [
        "2026-12-01T20:01:00-04:00  目标 2  completed  later",
        "2026-12-02T08:00:00  目标 2  completed  local",
        "2026-12-02T00:00:00Z  目标 2  completed  same",
    ]


def test_history_explicit_null_fields(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    base = WorkspacePaths.from_root(tmp_path).runs
    base.mkdir(parents=True)
    for field in ("run_id", "workspace_root", "started_at", "status"):
        invalid = _history_snapshot(tmp_path, field, 3).model_dump(mode="json")
        invalid["context"][field] = None
        (base / f"{field}.json").write_text(json.dumps(invalid), encoding="utf-8")
    partial = _history_snapshot(tmp_path, "partial", 2).model_dump(mode="json")
    partial.update(final_answer=None, base_head=None, dirty_files=None)
    (base / "partial.json").write_text(json.dumps(partial), encoding="utf-8")
    runner = CliRunner()
    recent = runner.invoke(runs_cmd, ["recent"])
    assert recent.exit_code == 0, recent.output
    assert recent.output.splitlines() == [
        "2026-12-03T08:00:00  目标 3  未知  status",
        "2026-12-02T08:00:00  目标 2  completed  partial",
    ]
    detail = runner.invoke(runs_cmd, ["show", "partial"])
    assert detail.exit_code == 0, detail.output
    assert detail.output.splitlines()[-3:] == ["最终回答：未知", "提交：未知", "未提交变更文件数：未知"]


@pytest.mark.parametrize(
    ("start", "base", "explicit", "expected"),
    [
        ("abc", "abc", True, "无"),
        (None, "abc", True, "未知"),
        ("abc", None, True, "未知"),
        ("abc", "def", True, "未知"),
        ("", "", True, "未知"),
        (" ", " ", True, "未知"),
        ("abc", "abc", False, "未知"),
    ],
)
def test_show_empty_commits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, start: str | None, base: str | None, explicit: bool, expected: str
) -> None:
    monkeypatch.chdir(tmp_path)
    snapshot = _history_snapshot(tmp_path, "local", 2)
    if start is not None:
        snapshot.context.metadata["vcs_base_head"] = start
    path = _seed(WorkspacePaths.from_root(tmp_path).runs, snapshot)
    data = snapshot.model_dump(mode="json", include={"context", "prompt"})
    if base is not None:
        data["base_head"] = base
    if explicit:
        data["commits"] = []
    path.write_text(json.dumps(data), encoding="utf-8")
    result = CliRunner().invoke(runs_cmd, ["show", "local"])
    assert result.exit_code == 0, result.output
    assert result.output.splitlines()[-2] == f"提交：{expected}"


@pytest.mark.parametrize("count", [True, False, -1, "2", 2.0, 1.5, [], {}])
def test_show_dirty_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, count: object) -> None:
    monkeypatch.chdir(tmp_path)
    snapshot = _history_snapshot(tmp_path, "local", 2)
    path = _seed(WorkspacePaths.from_root(tmp_path).runs, snapshot)
    data = snapshot.model_dump(mode="json")
    data.update(dirty_files=count, final_answer="已知回答", commits=["abc123"])
    path.write_text(json.dumps(data), encoding="utf-8")
    result = CliRunner().invoke(runs_cmd, ["show", "local"])
    assert result.exit_code == 0, result.output
    assert result.output.splitlines()[-4:] == ["最终回答：已知回答", "提交：", "abc123", "未提交变更文件数：未知"]


@pytest.mark.parametrize("day", [1, 2])
@pytest.mark.parametrize("missing_prompt", [False, True])
def test_history_legacy_fields(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, day: int, missing_prompt: bool) -> None:
    monkeypatch.chdir(tmp_path)
    snapshot = _history_snapshot(tmp_path, "legacy", day)
    path = _seed(WorkspacePaths.from_root(tmp_path).runs, snapshot)
    data = snapshot.model_dump(mode="json")
    data.update(messages=[{"role": "obsolete"}], results="旧格式")
    if missing_prompt:
        del data["prompt"]
    if day == 1:
        data.update(error="超时", final_answer={"text": "旧格式"})
        expected = "失败原因：超时"
    else:
        data.update(final_answer="保留回答", error=["旧格式"])
        expected = "最终回答：保留回答"
    path.write_text(json.dumps(data), encoding="utf-8")
    runner = CliRunner()
    recent = runner.invoke(runs_cmd, ["recent"])
    assert recent.exit_code == 0, recent.output
    goal = "未知" if missing_prompt else f"目标 {day}"
    assert recent.output.splitlines() == [f"{snapshot.context.started_at}  {goal}  {snapshot.context.status}  legacy"]
    detail = runner.invoke(runs_cmd, ["show", "legacy"])
    assert detail.exit_code == 0, detail.output
    assert detail.output.splitlines()[3] == expected
    assert "旧格式" not in detail.output


def test_show_prefilters_stem(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from importlib import import_module

    monkeypatch.chdir(tmp_path)
    base = WorkspacePaths.from_root(tmp_path).runs
    other = _seed(base, _history_snapshot(tmp_path, "local-2", 2))
    target = _seed(base, _history_snapshot(tmp_path, "local", 1))
    module = import_module("heagent.cli.runs_cmd")
    read = module._read_project_snapshot
    seen: list[Path] = []
    real_iterdir = pathlib.Path.iterdir

    def ordered(path: Path) -> Any:
        return iter((other, target)) if path == base else real_iterdir(path)

    def record(path: Path) -> Any:
        seen.append(path)
        return read(path)

    monkeypatch.setattr(pathlib.Path, "iterdir", ordered)
    monkeypatch.setattr(module, "_read_project_snapshot", record)
    runner = CliRunner()
    assert runner.invoke(runs_cmd, ["show", "missing"]).exit_code == 1
    assert seen == []
    assert runner.invoke(runs_cmd, ["show", "local"]).exit_code == 0
    assert seen == [target]
