"""E94 interactive chat contracts."""

import asyncio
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


def test_edit_preview_and_multiline():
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


def test_edit_clipboard_inserts_saved_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("heagent.cli.chat_input.clipboard_png", lambda: PNG)
    text = edit(SlashRegistry(), iter("see \x16\r"))
    (image,) = Path(".heagent/clipboard").glob("*.png")
    assert text == f"see {image.as_posix()}"
    assert image.read_bytes() == PNG


def test_clipboard_symlink_loop_preserves_draft_and_cursor(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("heagent.cli.chat_input.clipboard_png", lambda: PNG)
    folder = Path(".heagent/clipboard")
    folder.parent.mkdir()
    try:
        folder.symlink_to(folder.name, target_is_directory=True)
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1314:
            pytest.skip("创建符号链接需要 Windows 权限")
        raise

    assert edit(SlashRegistry(), iter("草稿\x1b[D\x16新\r")) == "草新稿"
    assert "[图片]" in capsys.readouterr().out
    assert folder.is_symlink()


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
        for bad, data, message in (
            ("../bad.png", PNG, "请选择工作区内的图片文件"),
            ("bad.png", b"x", "只支持 PNG 或 JPEG 图片"),
            ("huge.png", PNG.ljust(1024 * 1024 + 1, b"x"), "图片超过 1 MiB"),
        ):
            Path(bad).write_bytes(data)
            await commands.dispatch("send-image", bad)
            assert capsys.readouterr().err.strip() == f"[image] {message}"
            assert events == hub.published_events
    finally:
        interactive._CLI_HUB.reset(token)
    await commands.dispatch("send-image", path)
    assert capsys.readouterr().err.strip() == "[image] CLI WS 未启用"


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


def test_history_backspace_reenables_completion():
    commands = SlashRegistry()
    commands.register("help", "", AsyncMock())
    commands.history = ["/hex"]
    assert edit(commands, iter("\x1b[A\x7f\t\r")) == "/help"


@pytest.mark.parametrize("command", ["/help", "/HELP"])
def test_unique_exact_command_allows_history(command):
    commands = SlashRegistry()
    commands.register("help", "", AsyncMock())
    commands.history = ["previous"]
    assert edit(commands, iter(command + "\x1b[A\r")) == "previous"


def test_midline_tab_preserves_cursor():
    assert edit(SlashRegistry(), iter("ab\x1b[D\tX\r")) == "aXb"


@pytest.mark.parametrize("plain", ["O", "[", "OK", "[x", "O2K", "[2x"])
def test_escape_preserves_plain_prefix_and_enter(plain):
    keys = iter(f"a\x1b{plain}\rnext\r")
    assert edit(SlashRegistry(), keys) == "a" + plain
    assert edit(SlashRegistry(), keys) == "next"


def test_escape_preserves_key_sequences_and_filters_controls():
    keys = "ab\x1bOD\x1bOP\x1b[15~\x1b[Z\x1b[K\x1b[?25lX\x1b[C!\r"
    assert edit(SlashRegistry(), iter(keys)) == "aXb!"
    assert edit(SlashRegistry(), iter("a\x1b[\x1b[Db\r")) == "ab["
    with pytest.raises(EOFError):
        edit(SlashRegistry(), iter("a\x1bO\x03\r"))


def test_escape_keeps_next_plain_key():
    assert edit(SlashRegistry(), iter("a\x1bb\r")) == "ab"


def test_bracketed_paste_preserves_unicode_joiners():
    text = "👩\u200d💻 می\u200cخواهم"
    assert edit(SlashRegistry(), iter(f"\x1b[200~{text}\x1b[201~\r")) == text


class RecordingProvider:
    def __init__(self):
        self.prompts = []

    def get_metadata(self):
        from heagent.providers.base import ProviderMetadata

        return ProviderMetadata(name="local", model="test", supports_streaming=True)

    async def send(self, messages, *, tools=None):
        from heagent.pub.types import ProviderResponse, TokenUsage

        self.prompts.append(messages[-1].content)
        if self.prompts[-1] == "失败":
            from heagent.pub.exceptions import ProviderAuthError

            raise ProviderAuthError("测试失败")
        if self.prompts[-1] == "中断":
            raise asyncio.CancelledError
        return ProviderResponse(
            content="已完成",
            model="test",
            usage=TokenUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
            finish_reason="stop",
        )

    async def stream(self, messages, *, tools=None):
        yield await self.send(messages, tools=tools)


async def run_chat_keys(tmp_path, monkeypatch, keys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("COLUMNS", "100")
    provider = RecordingProvider()
    inputs = iter(keys)
    previews = []

    def read_input(prompt, commands):
        previews.append(commands.preview)
        return edit(commands, iter(next(inputs, "\x04")))

    monkeypatch.setattr(interactive, "terminal_input", read_input)
    await interactive._run_chat(provider, None, 2, no_http=True, no_ws=True)
    return provider.prompts, previews


async def test_accepted_preview_is_edited_before_single_submission(tmp_path, monkeypatch):
    prompts, previews = await run_chat_keys(tmp_path, monkeypatch, ["检查\r", "\t\x7f项\n  第二行  \r"])
    assert previews[1] == "针对「检查」，检查改动和遗漏的边界情况"
    assert prompts == ["检查", "针对「检查」，检查改动和遗漏的边界情项\n  第二行  "]


@pytest.mark.parametrize("second", ["", "/help", "/clear", "失败", "中断"])
async def test_preview_expires_after_next_input(tmp_path, monkeypatch, second):
    prompts, previews = await run_chat_keys(tmp_path, monkeypatch, ["检查\r", second + "\r", "\t\r"])
    assert previews[1]
    assert previews[2:] == ["", ""]
    assert prompts == (["检查", second] if second in ("失败", "中断") else ["检查"])


async def test_direct_input_replaces_preview_without_extra_requests(tmp_path, monkeypatch):
    prompts, previews = await run_chat_keys(tmp_path, monkeypatch, ["检查\r", "新主题\r"])
    assert prompts == ["检查", "新主题"]
    assert "检查" in previews[1]
    assert "新主题" in previews[2]
