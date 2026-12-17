"""Cron 创建入口与运行期字段解析回归。"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

import pytest

from heagent.cron.expr import cron_matches, parse_field
from heagent.cron.jobs import JobStore
from heagent.tools.builtins.cron import bind_cron_tools, cron_add


@pytest.mark.parametrize("raw", ["", "  ", ",1", "1,", "1,,2", "1, ,2", "*,"])
def test_empty_segment_raises(raw: str) -> None:
    with pytest.raises(ValueError, match="Invalid cron field"):
        parse_field(raw)


@pytest.mark.parametrize(
    ("schedule", "field"),
    [
        ("60 * * * *", 1),
        ("0 23-24 * * *", 2),
        ("0 0 0 * *", 3),
        ("0 0 1 1-13/2 *", 4),
        ("0 0 1 1 8", 5),
        ("9-2 * * * *", 1),
        ("9-2/3 * * * *", 1),
        ("*/ * * * *", 1),
        ("1-5/ * * * *", 1),
        ("1-5/0 * * * *", 1),
        ("5/ * * * *", 1),
        ("0,,1 * * * *", 1),
        ("0 0 1 1 1,", 5),
        ("15 9 * * 1,", 5),  # 前面的时间字段不匹配也必须检查周字段
    ],
)
async def test_invalid_field_rejected_before_creation(schedule: str, field: int) -> None:
    store = Mock(spec=JobStore)
    with bind_cron_tools(store):
        result = await cron_add("test", schedule)
    assert result.startswith(f"Error: Invalid cron field {field}:")
    store.create_job.assert_not_called()
    store.add.assert_not_called()
    with pytest.raises(ValueError):
        cron_matches(schedule, datetime(2024, 1, 1))


async def test_wrong_field_count_keeps_tool_prefix() -> None:
    store = Mock(spec=JobStore)
    with bind_cron_tools(store):
        result = await cron_add("test", "0 9 *")
    assert result.startswith("Error: Invalid cron schedule: expected 5 fields, got 3")
    store.create_job.assert_not_called()
    store.add.assert_not_called()


async def test_valid_list_range_step_and_sunday(tmp_path: Path) -> None:
    store = JobStore(str(tmp_path / "jobs.json"))
    schedule = "0,15-45/15 */3 1-31 1,12 5-7"
    with bind_cron_tools(store):
        result = await cron_add("test", schedule)
    assert result.startswith("Cron job created:")
    (job,) = store.list_jobs()
    assert job.cron == schedule
    assert cron_matches(job.cron, datetime(2024, 1, 7, 9, 30))
    assert not cron_matches(job.cron, datetime(2024, 1, 7, 9, 31))


async def test_gui_rejects_invalid_then_accepts_corrected_schedule() -> None:
    pytest.importorskip("textual")
    from textual.app import App
    from textual.widgets import Input, Label

    from heagent.gui.screens.cron_add import CronAddModal

    store = Mock(spec=JobStore)
    refresh = Mock()
    modal = CronAddModal(store, refresh)
    app = App[None]()
    async with app.run_test() as pilot:
        await app.push_screen(modal)
        modal.query_one("#input-prompt", Input).value = "test"
        schedule = modal.query_one("#input-schedule", Input)
        for invalid in ("", "0 24 * * *", "0,,1 * * * *", "1-5/ * * * *"):
            schedule.value = invalid
            modal._do_create()
            assert "Invalid cron" in str(modal.query_one("#add-error", Label).render())
            assert app.screen is modal
            store.create_job.assert_not_called()
            store.add.assert_not_called()
            refresh.assert_not_called()

        schedule.value = "*/15 9-17 * * 1,3,5"
        modal._do_create()
        await pilot.pause()
        store.create_job.assert_called_once_with("test", schedule.value)
        store.add.assert_called_once_with(store.create_job.return_value)
        refresh.assert_called_once_with()
        assert app.screen is not modal


async def test_gui_empty_prompt_shows_error_instead_of_silent_return() -> None:
    """空提示词与非法表达式同面反馈：写 #add-error，不无声 return。"""
    pytest.importorskip("textual")
    from textual.app import App
    from textual.widgets import Input, Label

    from heagent.gui.screens.cron_add import CronAddModal

    store = Mock(spec=JobStore)
    refresh = Mock()
    modal = CronAddModal(store, refresh)
    app = App[None]()
    async with app.run_test():
        await app.push_screen(modal)
        modal.query_one("#input-prompt", Input).value = "  "
        modal.query_one("#input-schedule", Input).value = "0 9 * * *"
        modal._do_create()
        assert "提示词不能为空" in str(modal.query_one("#add-error", Label).render())
        assert app.screen is modal
        store.create_job.assert_not_called()
        refresh.assert_not_called()
