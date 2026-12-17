"""CronAddModal — 添加 Cron 任务的弹窗。"""

from __future__ import annotations

from typing import TYPE_CHECKING

from rich.markup import escape
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Static, Switch

from heagent.cron.expr import validate_schedule
from heagent.cron.jobs import JobStoreError

if TYPE_CHECKING:
    from collections.abc import Callable

    from textual.app import ComposeResult

    from heagent.cron.jobs import JobStore


class CronAddModal(ModalScreen[None]):
    """添加 Cron 任务弹窗。"""

    CSS = """
    CronAddModal {
        align: center middle;
    }
    #add-box {
        width: 50;
        height: auto;
        background: $panel;
        border: solid $primary;
        padding: 1 2;
    }
    """

    def __init__(self, store: JobStore | None, refresh_cb: Callable[[], None]) -> None:
        super().__init__()
        self._store = store
        self._refresh = refresh_cb

    def compose(self) -> ComposeResult:
        with Vertical(id="add-box"):
            yield Static("[bold]添加 Cron 任务[/]")
            yield Label("提示词")
            yield Input(placeholder="Agent 要执行的提示词", id="input-prompt")
            yield Label("Cron 表达式")
            yield Input(placeholder="如: 0 9 * * *", id="input-schedule")
            yield Label("启用")
            yield Switch(value=True, id="switch-enabled")
            yield Label("", id="add-error")
            yield Button("创建", id="btn-create", variant="primary")
            yield Button("取消", id="btn-cancel")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "btn-cancel":
            self.dismiss()
        elif event.button.id == "btn-create":
            self._do_create()

    def _do_create(self) -> None:
        prompt = self.query_one("#input-prompt", Input).value.strip()
        schedule = self.query_one("#input-schedule", Input).value.strip()
        enabled = self.query_one("#switch-enabled", Switch).value
        if not prompt:
            self.query_one("#add-error", Label).update("[red]提示词不能为空[/]")
            return
        error = validate_schedule(schedule)
        if error is not None:
            self.query_one("#add-error", Label).update(f"[red]{escape(error)}[/]")
            return
        if self._store:
            job = self._store.create_job(prompt, schedule)
            job.enabled = enabled
            try:
                self._store.add(job)
            except JobStoreError as exc:
                # jobs.json 解析不了时写路径显性拒绝（fail-closed）：留在弹窗并给用户看原因，
                # 不让异常炸穿 Textual 事件面。异常文本可能含文件内容 → 先 escape 再进 markup。
                self.query_one("#add-error", Label).update(f"[red]{escape(str(exc))}[/]")
                return
        self._refresh()
        self.dismiss()
