"""E94 interactive chat contracts."""

import base64
import os
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from heagent.cli import interactive
from heagent.cli.chat_input import edit, predict, save_clipboard
from heagent.cli.slash import SlashRegistry, complete_slash_names
from heagent.network.cli_event_hub import CliEventHub
from heagent.skills.skill_store import SkillStore

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=")


def registry(skills=None):
    return interactive._build_slash_registry(None, None, None, "chat", None, None, skills=skills)


async def test_disk_skill_alias_and_fuzzy_dispatch(tmp_path, monkeypatch):
    folder = tmp_path / "suite-view"
    folder.mkdir()
    (folder / "SKILL.md").write_text("inspect $ARGUMENTS", encoding="utf-8")
    run = AsyncMock(return_value="preview")
    monkeypatch.setattr(interactive, "_run_prompt", run)
    commands = registry(SkillStore(tmp_path))
    assert commands.has("suite-view")
    assert "/suite:" in complete_slash_names(commands, "/")
    assert "/suite:view" in complete_slash_names(commands, "/stvw")
    assert "/suite:view" in complete_slash_names(commands, "/suite:vw")
    await interactive._handle_slash("/suite:view first\nsecond", commands)
    assert run.await_args.args[1] == "inspect first\nsecond"
    assert commands.preview == "preview"


def test_edit_preview_and_multiline(monkeypatch):
    commands = SlashRegistry()
    commands.register("suite:view", "", AsyncMock())
    commands.preview = "继续检查"
    assert edit(commands, iter("\t\r")) == "继续检查"
    assert edit(commands, iter("\r")) == ""
    commands.register("suite:check", "", AsyncMock())
    assert edit(commands, iter("/su\t\x1b[B\t\r")) == "/suite:view"
    assert edit(commands, iter("/stvw\t\r")) == "/suite:view"
    assert edit(commands, iter("x\ny\r")) == "x\ny"
    assert edit(commands, iter("\x1b[200~a\r\nb\x1b[201~\r")) == "a\nb"
    monkeypatch.setattr("heagent.cli.chat_input.save_clipboard", lambda: "photo.png")
    assert edit(commands, iter("see \x16\r")) == "see photo.png"


def test_predict():
    assert predict("修复输入", "已完成，尚未运行测试") != predict("分析设计", "已给出方案")
    assert "输入" in predict("修复输入", "已完成，尚未运行测试")
    assert not predict("hi", "")


async def test_image_roundtrip(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("heagent.cli.chat_input.clipboard_png", lambda: PNG)
    path = save_clipboard()
    assert Path(path).read_bytes() == PNG
    hub = CliEventHub()
    token = interactive._CLI_HUB.set(hub)
    try:
        commands = registry()
        await commands.dispatch("send-image", path)
        events = hub.published_events
        assert events[-1][1].kind == "done"
        markdown = "".join(event.text for _, event in events if event.kind == "text")
        assert base64.b64decode(markdown.split(",", 1)[1][:-1]) == PNG
        assert hub.active_run_id == ""
        for bad in ("../bad.png", "bad.png", "huge.png"):
            Path(bad).write_bytes(PNG if ".." in bad else (b"x" if bad == "bad.png" else PNG + b"x" * 2_000_000))
            await commands.dispatch("send-image", bad)
            assert events == hub.published_events
    finally:
        interactive._CLI_HUB.reset(token)
    await commands.dispatch("send-image", path)
    assert "WS" in capsys.readouterr().err


def test_history_and_modified_arrow_keys():
    commands = SlashRegistry()
    commands.register("help", "", AsyncMock())
    commands.history = ["hello", "/help"]
    assert edit(commands, iter("\x1b[A\x1b[A\r")) == "hello"
    assert edit(commands, iter("ab\x1b[1;5D\r")) == "ab"


def test_preview_fits_screen(monkeypatch, capsys):
    monkeypatch.setattr("shutil.get_terminal_size", lambda: os.terminal_size((80, 24)))
    commands = SlashRegistry()
    commands.preview = predict("问题" * 32, "尚未运行测试")
    assert "测试" in commands.preview
    assert edit(commands, iter("\r")) == ""
    assert commands.preview in capsys.readouterr().out


@pytest.mark.parametrize("completed", [True, False])
async def test_only_completed_stream_suggests(completed, monkeypatch):
    from unittest.mock import Mock
    from heagent.pub.types import StreamEvent

    async def stream(*args, **kwargs):
        yield StreamEvent(type="text", text="分析")
        if completed:
            yield StreamEvent(type="done", final_answer="尚未运行测试")

    loop = Mock(run_stream=stream)
    monkeypatch.setattr(interactive, "_print_usage", Mock())
    suggestion = await interactive._consume_stream(loop, "修改输入", None, "s", interactive._LineState())
    assert bool(suggestion) == completed
