"""运行态存储不传路径时的落点：当前项目的运行态数据根，不是 cwd 相对的 ``.heagent/…``。

漏口的判据是生产调用方：``cli/console.py`` 启动期的记忆自动归档不传路径，缺省值若还指向
``.heagent/memory/MEMORY.md``，运行态迁到用户目录后它读的就是一个不存在的文件——功能静默
失效、不报任何错。
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from heagent.config import Settings
from heagent.context.session import SessionStore
from heagent.cron.jobs import JobStore
from heagent.engine.checkpoint import WorkflowCheckpointStore
from heagent.engine.ledger import ExecutionLedger
from heagent.engine.store import RunStore
from heagent.memory.auto_archive import maybe_archive_old_facts
from heagent.memory.facts import FactStore
from heagent.memory.profile import ProfileStore
from heagent.pub.workspace import WorkspacePaths


@pytest.mark.parametrize(
    ("factory", "attr", "expected_attr"),
    [
        (RunStore, "_base", "runs"),
        (ExecutionLedger, "_base", "ledger"),
        (WorkflowCheckpointStore, "base_dir", "checkpoints"),
        (SessionStore, "_base", "sessions"),
        (JobStore, "_path", "cron_file"),
        (FactStore, "_path", "memory_file"),
        (ProfileStore, "_path", "profile_file"),
    ],
    ids=[
        "RunStore",
        "ExecutionLedger",
        "WorkflowCheckpointStore",
        "SessionStore",
        "JobStore",
        "FactStore",
        "ProfileStore",
    ],
)
def test_store_without_a_path_defaults_to_the_runtime_data_root(
    factory: Callable[[], object], attr: str, expected_attr: str
) -> None:
    """不传路径 = 落在 ``WorkspacePaths`` 给当前项目（进程 cwd）派生的对应目录 / 文件。"""
    expected = getattr(WorkspacePaths.from_root(Path.cwd()), expected_attr)

    assert getattr(factory(), attr) == expected  # noqa: SLF001 - 存储的落点本身就是被断言的事实


def test_default_store_writes_under_the_runtime_data_root() -> None:
    """落点不是只记在属性上：不传路径的写入必须真的落进运行态数据根。"""
    memory_file = WorkspacePaths.from_root(Path.cwd()).memory_file

    assert FactStore().add("缺省落点的事实") is True

    assert "缺省落点的事实" in memory_file.read_text(encoding="utf-8")


def test_startup_archive_acts_on_the_memory_file_the_loop_uses() -> None:
    """启动期归档不传路径时，处理的必须是 loop 实际读写的那份 MEMORY.md（数据根下）。"""
    memory_file = WorkspacePaths.from_root(Path.cwd()).memory_file
    memory_file.parent.mkdir(parents=True, exist_ok=True)
    memory_file.write_text("- 最早的事实\n- 较新的事实\n", encoding="utf-8")
    settings = Settings(
        memory_archive_trigger_bytes=len("- 较新的事实\n".encode()), memory_archive_min_interval_seconds=0
    )

    result = maybe_archive_old_facts(settings=settings)

    assert result["skipped"] is False
    assert result["archived"] == 1
    assert memory_file.read_text(encoding="utf-8") == "- 较新的事实\n"
