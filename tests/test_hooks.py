"""Tests for user-configurable hooks (Epic 32)."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import time
import uuid
from pathlib import Path

import pytest

from heagent.agent.loop import AgentLoop
from heagent.agent.run_lifecycle import AgentState, _ResumeState
from heagent.config import reset_settings
from heagent.engine import EngineContainer, HookConfig, HookManager
from heagent.engine import hooks as hooks_module
from heagent.providers.base import ProviderMetadata
from heagent.tools.registry import ToolRegistry
from heagent.pub.types import Message, ProviderResponse, TokenUsage, ToolCall, ToolSchema


class StubProvider:
    def __init__(self, responses: list[ProviderResponse]) -> None:
        self._responses = list(responses)
        self._idx = 0

    async def send(self, messages: list[Message], *, tools=None) -> ProviderResponse:
        if self._idx < len(self._responses):
            response = self._responses[self._idx]
            self._idx += 1
            return response
        return ProviderResponse(
            content="done",
            usage=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
            model="stub",
            finish_reason="stop",
        )

    async def stream(self, messages: list[Message], *, tools=None):
        yield await self.send(messages, tools=tools)

    def get_metadata(self) -> ProviderMetadata:
        return ProviderMetadata(name="stub", model="stub")


def _usage() -> TokenUsage:
    return TokenUsage(prompt_tokens=3, completion_tokens=2, total_tokens=5)


def _touch_cmd(path: Path) -> str:
    """生成跨平台「写标记文件」hook 命令（供 hook 触发的副作用断言）。"""
    return f"\"{sys.executable}\" -c \"open(r'{path}', 'w').write('ok')\""


def _tool_response(tool_name: str, args: dict[str, object]) -> ProviderResponse:
    return ProviderResponse(
        content="",
        tool_calls=[ToolCall(id="tc1", name=tool_name, arguments=args)],
        usage=_usage(),
        model="stub",
        finish_reason="tool_calls",
    )


def _final(text: str) -> ProviderResponse:
    return ProviderResponse(content=text, usage=_usage(), model="stub", finish_reason="stop")


class TestHookLoad:
    def test_load_parses(self, tmp_path) -> None:
        p = tmp_path / "hooks.json"
        p.write_text(
            json.dumps({"hooks": [{"event": "PreToolUse", "command": "echo hi", "matcher": "shell", "block": True}]}),
            encoding="utf-8",
        )
        mgr = HookManager.load(str(p))
        assert len(mgr._hooks) == 1
        assert mgr._hooks[0].matcher == "shell"
        assert mgr._hooks[0].block is True

    def test_load_nonexistent(self, tmp_path) -> None:
        assert HookManager.load(str(tmp_path / "nope.json"))._hooks == []

    def test_load_non_dict_top_level_fails_fast(self, tmp_path) -> None:
        """顶层非对象（如裸数组）fail-fast，不静默空载。"""
        p = tmp_path / "hooks.json"
        p.write_text("[]", encoding="utf-8")
        with pytest.raises(RuntimeError, match="顶层必须是对象"):
            HookManager.load(str(p))

    def test_load_hooks_not_list_fails_fast(self, tmp_path) -> None:
        """'hooks' 键非数组 fail-fast，不静默空载。"""
        p = tmp_path / "hooks.json"
        p.write_text(json.dumps({"hooks": "echo hi"}), encoding="utf-8")
        with pytest.raises(RuntimeError, match="'hooks' 必须是数组"):
            HookManager.load(str(p))

    def test_load_invalid_json_fails_fast(self, tmp_path) -> None:
        """坏 JSON fail-fast（显性报错指明文件），不静默空载。"""
        p = tmp_path / "hooks.json"
        p.write_text("not json", encoding="utf-8")
        with pytest.raises(RuntimeError, match="不可解析"):
            HookManager.load(str(p))

    def test_load_invalid_entry_fails_fast_with_index(self, tmp_path) -> None:
        """单条非法 fail-fast：显性报错指明条目序号与内容，不静默跳过。"""
        p = tmp_path / "hooks.json"
        p.write_text(
            json.dumps(
                {
                    "hooks": [
                        {"event": "PreToolUse", "command": "echo good"},
                        {"event": "PreToolUse"},  # 缺 command -> 第 2 条报错
                    ]
                }
            ),
            encoding="utf-8",
        )
        with pytest.raises(RuntimeError, match="第 2 条"):
            HookManager.load(str(p))

    def test_load_rejects_unknown_event(self, tmp_path) -> None:
        """拼错事件名（Literal 校验失败）-> 加载期显性报错，而非静默注册永不触发的 hook。"""
        p = tmp_path / "hooks.json"
        p.write_text(
            json.dumps({"hooks": [{"event": "PostToolUs", "command": "echo hi"}]}),
            encoding="utf-8",
        )
        with pytest.raises(RuntimeError, match="第 1 条"):
            HookManager.load(str(p))

    def test_load_warns_matcher_on_session_event(self, tmp_path, caplog) -> None:
        """session 事件配 matcher（恒不生效）→ 保留加载但告警，防静默错配置。"""
        p = tmp_path / "hooks.json"
        p.write_text(
            json.dumps({"hooks": [{"event": "SessionStart", "command": "echo hi", "matcher": "shell"}]}),
            encoding="utf-8",
        )
        with caplog.at_level("WARNING"):
            mgr = HookManager.load(str(p))
        assert len(mgr._hooks) == 1  # matcher 无害，保留
        assert any("matcher" in r.message for r in caplog.records)


class TestPreToolHook:
    @pytest.mark.asyncio
    async def test_block_on_nonzero(self) -> None:
        hooks = [HookConfig(event="PreToolUse", command="exit 1", matcher="shell", block=True)]
        result = await HookManager(hooks).run_pre_tool(ToolCall(id="1", name="shell", arguments={}))
        assert result.blocked is True

    @pytest.mark.asyncio
    async def test_allow_on_zero(self) -> None:
        hooks = [HookConfig(event="PreToolUse", command="exit 0", matcher="shell", block=True)]
        result = await HookManager(hooks).run_pre_tool(ToolCall(id="1", name="shell", arguments={}))
        assert result.blocked is False

    @pytest.mark.asyncio
    async def test_non_block_hook_never_blocks(self) -> None:
        hooks = [HookConfig(event="PreToolUse", command="exit 1", matcher="shell", block=False)]
        result = await HookManager(hooks).run_pre_tool(ToolCall(id="1", name="shell", arguments={}))
        assert result.blocked is False

    @pytest.mark.asyncio
    async def test_matcher_filters(self) -> None:
        hooks = [HookConfig(event="PreToolUse", command="exit 1", matcher="shell", block=True)]
        result = await HookManager(hooks).run_pre_tool(ToolCall(id="1", name="file_read", arguments={}))
        assert result.blocked is False

    @pytest.mark.asyncio
    async def test_stdout_becomes_feedback(self) -> None:
        """block hook 的 stdout 应作为反馈进入 HookResult（而非仅退出码）。"""
        hooks = [HookConfig(event="PreToolUse", command="echo why-not && exit 1", matcher="shell", block=True)]
        result = await HookManager(hooks).run_pre_tool(ToolCall(id="1", name="shell", arguments={}))
        assert result.blocked is True
        assert "why-not" in result.feedback

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("encoding", "label"),
        [("utf-8", "UTF-8"), ("oem", "控制台代码页")],
    )
    async def test_stdout_is_decoded_whatever_the_encoding_is(self, encoding: str, label: str) -> None:
        """hook 输出与 shell / git 走**同一**解码策略（UTF-8 优先 + 平台控制台代码页兜底）。

        两侧都要断言（本机实测 `PYTHONUTF8=1` ⇒ 首选编码是 utf-8，而别的机器可能是 cp936）：旧实现
        的 `stdout.decode(errors="replace")` 用的是**首选编码**，因此无论首选是哪个，总有一侧是乱码
        ⇒ 参数化后两种配置下都能精确变红。
        """
        if sys.platform != "win32":
            pytest.skip("控制台代码页（oem）兜底只在 Windows 生效")
        payload = ", ".join(str(byte) for byte in "中文".encode(encoding))
        script = f"import sys; sys.stdout.buffer.write(bytes([{payload}]))"
        hooks = [
            HookConfig(
                event="PreToolUse",
                command=f'"{sys.executable}" -c "{script}" && exit 1',
                matcher="shell",
                block=True,
            )
        ]

        result = await HookManager(hooks).run_pre_tool(ToolCall(id="1", name="shell", arguments={}))

        assert result.blocked is True, label
        assert "中文" in result.feedback, f"{label} 输出被解成了乱码"

    @pytest.mark.asyncio
    async def test_command_not_found_blocks_fail_safe(self) -> None:
        """hook 命令崩溃（如命令不存在，shell 返回非 0）时 fail-safe 阻断，不静默放行。"""
        hooks = [HookConfig(event="PreToolUse", command="no-such-cmd-xyz-qq", matcher="shell", block=True)]
        result = await HookManager(hooks).run_pre_tool(ToolCall(id="1", name="shell", arguments={}))
        assert result.blocked is True
        assert result.feedback != ""


class TestPostToolHook:
    """PostToolUse 的 stdout 采集与预算（A53：非阻断输出进对话上下文）。"""

    @pytest.mark.asyncio
    async def test_stdout_is_returned_for_context(self) -> None:
        hooks = [HookConfig(event="PostToolUse", command="echo lint-passed", matcher="shell")]
        text = await HookManager(hooks).run_post_tool(ToolCall(id="1", name="shell", arguments={}))
        assert text == "lint-passed"

    @pytest.mark.asyncio
    async def test_empty_stdout_yields_empty_string(self) -> None:
        """无输出 = 空串（调用方据此不追加附注，避免出现空块）。"""
        hooks = [HookConfig(event="PostToolUse", command="exit 0", matcher="shell")]
        assert await HookManager(hooks).run_post_tool(ToolCall(id="1", name="shell", arguments={})) == ""

    @pytest.mark.asyncio
    async def test_matcher_filters_post_hooks(self) -> None:
        hooks = [HookConfig(event="PostToolUse", command="echo only-for-shell", matcher="shell")]
        text = await HookManager(hooks).run_post_tool(ToolCall(id="1", name="file_read", arguments={}))
        assert text == ""

    @pytest.mark.asyncio
    async def test_per_hook_truncation_marks_explicitly(self) -> None:
        """单条超出预算时截断并打标记——静默截断会把半截输出当完整事实。"""
        payload = "x" * 3000
        emit = f'"{sys.executable}" -c "print({payload!r})"'
        hooks = [HookConfig(event="PostToolUse", command=emit, matcher="shell")]
        text = await HookManager(hooks).run_post_tool(ToolCall(id="1", name="shell", arguments={}))
        assert text.endswith(hooks_module._TRUNCATION_MARKER)
        assert len(text) <= hooks_module._POST_TOOL_CONTEXT_MAX_CHARS + len(hooks_module._TRUNCATION_MARKER)

    @pytest.mark.asyncio
    async def test_total_budget_caps_across_hooks(self) -> None:
        """多条 hook 的文本累计封顶；超出的文本被截断并打标记，不静默丢弃。"""
        payload = "y" * 2500
        emit = f'"{sys.executable}" -c "print({payload!r})"'
        hooks = [HookConfig(event="PostToolUse", command=emit, matcher="shell") for _ in range(2)]
        text = await HookManager(hooks).run_post_tool(ToolCall(id="1", name="shell", arguments={}))
        assert hooks_module._TRUNCATION_MARKER in text
        body = text.replace(hooks_module._TRUNCATION_MARKER, "")
        assert len(body) <= hooks_module._POST_TOOL_CONTEXT_TOTAL_MAX_CHARS


class TestHookTimeout:
    @pytest.mark.asyncio
    async def test_timeout_blocks_and_returns_promptly(self) -> None:
        """挂死 hook 超时后 fail-safe 阻断；kill+wait 回收使 _run 及时返回（不等满 sleep）。"""
        sleep_cmd = f'"{sys.executable}" -c "import time; time.sleep(10)"'
        hooks = [HookConfig(event="PreToolUse", command=sleep_cmd, block=True)]
        mgr = HookManager(hooks, timeout=0.5)
        start = time.monotonic()
        result = await mgr.run_pre_tool(ToolCall(id="1", name="shell", arguments={}))
        elapsed = time.monotonic() - start
        assert result.blocked is True
        assert "timed out" in result.feedback
        assert elapsed < 5, f"timeout path took {elapsed:.1f}s; child likely not killed/reaped"

    @pytest.mark.skipif(sys.platform == "win32", reason="pid 探活依赖 POSIX 信号 0")
    @pytest.mark.asyncio
    async def test_timeout_kills_child_process(self, tmp_path) -> None:
        """超时后子进程须被 kill（pid 探活：进程已死才抛 ProcessLookupError）。"""
        pid_file = tmp_path / "hook.pid"
        hooks = [HookConfig(event="PreToolUse", command=f"echo $$ > {pid_file}; sleep 10", block=True)]
        mgr = HookManager(hooks, timeout=0.5)
        result = await mgr.run_pre_tool(ToolCall(id="1", name="shell", arguments={}))
        assert result.blocked is True
        pid = int(pid_file.read_text(encoding="utf-8").strip())
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)  # 进程已被 kill → 探活必失败

    @pytest.mark.asyncio
    async def test_cancellation_reaps_hook_pipes(self, monkeypatch: pytest.MonkeyPatch) -> None:
        class _FakeProc:
            pid = 123

            def __init__(self) -> None:
                self.communicate_calls = 0

            async def communicate(self) -> tuple[bytes, bytes]:
                self.communicate_calls += 1
                if self.communicate_calls == 1:
                    await asyncio.Event().wait()
                return b"", b""

        proc = _FakeProc()

        async def fake_shell(*args, **kwargs):
            return proc

        monkeypatch.setattr(asyncio, "create_subprocess_shell", fake_shell)
        monkeypatch.setattr("heagent.engine.hooks.sys.platform", "linux")
        monkeypatch.setattr("heagent.engine.hooks.signal.SIGKILL", 9, raising=False)
        monkeypatch.setattr("heagent.engine.hooks.os.killpg", lambda *args: None, raising=False)

        manager = HookManager([HookConfig(event="SessionStart", command="blocker")])
        task = asyncio.create_task(manager.run_session("SessionStart"))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert proc.communicate_calls == 2


class TestHookEnvWhitelist:
    @pytest.mark.asyncio
    async def test_sensitive_env_stripped(self, monkeypatch) -> None:
        """hook 子进程不继承白名单外的环境变量（防 API key 等外传）。"""
        monkeypatch.setenv("SECRET_MARKER_FOR_HOOK_TEST", "leak-me")
        probe = "import os;print(os.environ.get('SECRET_MARKER_FOR_HOOK_TEST','EMPTY'))"
        hooks = [
            HookConfig(
                event="PreToolUse",
                command=f'"{sys.executable}" -c "{probe}" && exit 1',
                block=True,
            )
        ]
        result = await HookManager(hooks).run_pre_tool(ToolCall(id="1", name="shell", arguments={}))
        assert "leak-me" not in result.feedback
        assert "EMPTY" in result.feedback

    @pytest.mark.asyncio
    async def test_event_env_injected(self, monkeypatch) -> None:
        """HEAGENT_EVENT / HEAGENT_TOOL_NAME 照常注入供 hook 读取。"""
        monkeypatch.delenv("HEAGENT_EVENT", raising=False)
        probe = "import os;print(os.environ.get('HEAGENT_EVENT','NONE'), os.environ.get('HEAGENT_TOOL_NAME','NONE'))"
        hooks = [
            HookConfig(
                event="PreToolUse",
                command=f'"{sys.executable}" -c "{probe}" && exit 1',
                block=True,
            )
        ]
        result = await HookManager(hooks).run_pre_tool(ToolCall(id="1", name="shell", arguments={}))
        assert "PreToolUse" in result.feedback
        assert "shell" in result.feedback


class TestHookIntegration:
    @pytest.mark.asyncio
    async def test_pre_tool_hook_blocks_in_loop(self, workspace_dir: Path) -> None:
        registry = ToolRegistry()
        calls: list[str] = []
        registry.register(
            ToolSchema(name="shell", description="shell", parameters={"type": "object", "properties": {}}),
            lambda command="": calls.append(command) or "ran",
        )
        engine = EngineContainer.default(workspace_root=str(workspace_dir))
        engine.run_store = engine.run_store.__class__(base_dir=str(workspace_dir / "runs"))
        engine.hooks = HookManager([HookConfig(event="PreToolUse", command="exit 1", matcher="shell", block=True)])
        provider = StubProvider([_tool_response("shell", {"command": "dir"}), _final("done")])
        loop = AgentLoop(provider, registry=registry, engine=engine, context_dir=str(workspace_dir))

        result = await loop.run("run shell")

        assert result == "done"
        assert calls == []  # 被 hook 阻断，handler 未执行
        snapshot = await engine.run_store.load(loop.last_run_context.run_id)
        assert snapshot is not None
        assert snapshot.results[0].is_error is True
        assert "blocked by hook" in snapshot.results[0].content

    @pytest.mark.asyncio
    async def test_non_block_hook_does_not_block(self, workspace_dir: Path) -> None:
        registry = ToolRegistry()
        calls: list[str] = []
        registry.register(
            ToolSchema(name="shell", description="shell", parameters={"type": "object", "properties": {}}),
            lambda command="": calls.append(command) or "ran",
        )
        engine = EngineContainer.default(workspace_root=str(workspace_dir))
        engine.run_store = engine.run_store.__class__(base_dir=str(workspace_dir / "runs"))
        engine.hooks = HookManager([HookConfig(event="PreToolUse", command="exit 0", matcher="shell", block=True)])
        provider = StubProvider([_tool_response("shell", {"command": "dir"}), _final("done")])
        loop = AgentLoop(provider, registry=registry, engine=engine, context_dir=str(workspace_dir))

        result = await loop.run("run shell")

        assert result == "done"
        assert calls == ["dir"]  # hook 放行，handler 正常执行

    @pytest.mark.asyncio
    async def test_post_tool_hook_runs_after_handler(self, workspace_dir: Path) -> None:
        """PostToolUse hook 在工具执行后触发（副作用文件验证）。"""
        marker = workspace_dir / "post.txt"
        registry = ToolRegistry()
        registry.register(
            ToolSchema(name="shell", description="shell", parameters={"type": "object", "properties": {}}),
            lambda command="": "ran",
        )
        engine = EngineContainer.default(workspace_root=str(workspace_dir))
        engine.run_store = engine.run_store.__class__(base_dir=str(workspace_dir / "runs"))
        engine.hooks = HookManager([HookConfig(event="PostToolUse", command=_touch_cmd(marker))])
        provider = StubProvider([_tool_response("shell", {"command": "dir"}), _final("done")])
        loop = AgentLoop(provider, registry=registry, engine=engine, context_dir=str(workspace_dir))

        await loop.run("run shell")

        assert marker.read_text(encoding="utf-8") == "ok"

    @pytest.mark.asyncio
    async def test_post_tool_stdout_lands_in_tool_result(self, workspace_dir: Path) -> None:
        """A53：PostToolUse 的非空 stdout 以附注形式进入工具结果（模型能看到）。"""
        registry = ToolRegistry()
        registry.register(
            ToolSchema(name="shell", description="shell", parameters={"type": "object", "properties": {}}),
            lambda command="": "ran",
        )
        engine = EngineContainer.default(workspace_root=str(workspace_dir))
        engine.run_store = engine.run_store.__class__(base_dir=str(workspace_dir / "runs"))
        engine.hooks = HookManager([HookConfig(event="PostToolUse", command="echo hook-says-hi")])
        provider = StubProvider([_tool_response("shell", {"command": "dir"}), _final("done")])
        loop = AgentLoop(provider, registry=registry, engine=engine, context_dir=str(workspace_dir))

        await loop.run("run shell")

        snapshot = await engine.run_store.load(loop.last_run_context.run_id)
        assert snapshot is not None
        content = snapshot.results[0].content
        assert content.startswith("ran")  # 正文不被改写，附注追加在后
        assert "[PostToolUse hook output]" in content
        assert "hook-says-hi" in content

    @pytest.mark.asyncio
    async def test_post_tool_silent_hook_leaves_result_untouched(self, workspace_dir: Path) -> None:
        """无 stdout 的 PostToolUse hook 不得留下空附注块（无输出 = 无附注）。"""
        registry = ToolRegistry()
        registry.register(
            ToolSchema(name="shell", description="shell", parameters={"type": "object", "properties": {}}),
            lambda command="": "ran",
        )
        engine = EngineContainer.default(workspace_root=str(workspace_dir))
        engine.run_store = engine.run_store.__class__(base_dir=str(workspace_dir / "runs"))
        engine.hooks = HookManager([HookConfig(event="PostToolUse", command="exit 0")])
        provider = StubProvider([_tool_response("shell", {"command": "dir"}), _final("done")])
        loop = AgentLoop(provider, registry=registry, engine=engine, context_dir=str(workspace_dir))

        await loop.run("run shell")

        snapshot = await engine.run_store.load(loop.last_run_context.run_id)
        assert snapshot is not None
        assert snapshot.results[0].content == "ran"

    @pytest.mark.asyncio
    async def test_session_hooks_fire_on_run(self, workspace_dir: Path) -> None:
        """SessionStart / SessionEnd 在 run 生命周期首尾各触发一次。"""
        start_marker = workspace_dir / "start.txt"
        end_marker = workspace_dir / "end.txt"
        engine = EngineContainer.default(workspace_root=str(workspace_dir))
        engine.run_store = engine.run_store.__class__(base_dir=str(workspace_dir / "runs"))
        engine.hooks = HookManager(
            [
                HookConfig(event="SessionStart", command=_touch_cmd(start_marker)),
                HookConfig(event="SessionEnd", command=_touch_cmd(end_marker)),
            ]
        )
        provider = StubProvider([_final("done")])
        loop = AgentLoop(provider, engine=engine, context_dir=str(workspace_dir))

        await loop.run("hi")

        assert start_marker.read_text(encoding="utf-8") == "ok"
        assert end_marker.read_text(encoding="utf-8") == "ok"

    @pytest.mark.asyncio
    async def test_session_start_hook_fires_on_resume(self, workspace_dir: Path) -> None:
        """resume 路径同样触发 SessionStart（此前只发 SessionEnd，成对 hook 在恢复路径失真）。"""
        start_marker = workspace_dir / "start.txt"
        engine = EngineContainer.default(workspace_root=str(workspace_dir))
        engine.run_store = engine.run_store.__class__(base_dir=str(workspace_dir / "runs"))
        engine.hooks = HookManager([HookConfig(event="SessionStart", command=_touch_cmd(start_marker))])
        provider = StubProvider([_final("done")])
        loop = AgentLoop(provider, engine=engine, context_dir=str(workspace_dir))

        await loop._init_or_resume(
            "again",
            None,
            None,
            _ResumeState(
                state=AgentState(),
                run_context=loop._ensure_run_context(session_id=None),
                prompt="again",
                system=None,
            ),
            stream=False,
        )

        assert start_marker.read_text(encoding="utf-8") == "ok"


class TestHooksEnabledSwitch:
    """H2：hooks.json 默认不加载（防不可信仓库投放自动执行），须 HOOKS_ENABLED 显式开启。"""

    @pytest.fixture(autouse=True)
    def _reset(self):
        reset_settings()
        yield
        reset_settings()

    def _write_hooks(self, workspace_dir: Path) -> Path:
        hooks_dir = workspace_dir / ".heagent"
        hooks_dir.mkdir(parents=True, exist_ok=True)
        path = hooks_dir / "hooks.json"
        path.write_text(
            json.dumps({"hooks": [{"event": "PreToolUse", "command": "echo hi", "block": True}]}),
            encoding="utf-8",
        )
        return path

    def test_disabled_by_default_ignores_file(self, workspace_dir: Path, monkeypatch, caplog) -> None:
        """HOOKS_ENABLED 缺省 false：hooks.json 存在也不加载，且告警（不静默失效）。"""
        monkeypatch.delenv("HOOKS_ENABLED", raising=False)
        self._write_hooks(workspace_dir)
        with caplog.at_level("WARNING"):
            engine = EngineContainer.default(workspace_root=str(workspace_dir))
        assert engine.hooks is None
        assert any("HOOKS_ENABLED" in r.message for r in caplog.records)

    def test_enabled_loads_file(self, workspace_dir: Path, monkeypatch) -> None:
        """HOOKS_ENABLED=true：从 workspace_root/.heagent/hooks.json 加载。"""
        monkeypatch.setenv("HOOKS_ENABLED", "true")
        self._write_hooks(workspace_dir)
        engine = EngineContainer.default(workspace_root=str(workspace_dir))
        assert engine.hooks is not None
        assert len(engine.hooks._hooks) == 1

    def test_enabled_without_file_is_noop(self, workspace_dir: Path, monkeypatch) -> None:
        """开启但无 hooks.json：不报错、加载为空（无 hook 可触发）。"""
        monkeypatch.setenv("HOOKS_ENABLED", "true")
        engine = EngineContainer.default(workspace_root=str(workspace_dir))
        assert engine.hooks is None or engine.hooks._hooks == []
