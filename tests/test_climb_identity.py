"""E95-S01 运行身份与启动准入。"""

import asyncio
from dataclasses import replace
from pathlib import Path

import pytest

from heagent.agent.loop import AgentLoop
from heagent.engine import EngineContainer, RunContext
from heagent.engine.hooks import SESSION_START, HookManager
from heagent.pub.exceptions import AgentResumeError
from heagent.pub.persist import file_lock
from heagent.pub.types import ToolCall, ToolSchema
from heagent.tools.registry import ToolRegistry
from tests.test_agent_loop import StubProvider, _final, _tool_resp


@pytest.fixture
def engine() -> EngineContainer:
    return EngineContainer(sandbox_session_workspace=False)


def test_legacy_start(engine: EngineContainer) -> None:
    context = engine.create_run_context(session_id="old")
    assert context.status == "running"
    assert context.source == "unknown"


def test_independent_runs(engine: EngineContainer) -> None:
    first = engine.create_run_context(session_id="same")
    second = engine.create_run_context(session_id="same")
    assert first.run_id and second.run_id and first.run_id != second.run_id
    assert engine.create_run_context(run_id="http-1").run_id == "http-1"
    with pytest.raises(ValueError, match="run_id"):
        first.run_id = second.run_id


async def test_parent_must_be_live_in_the_same_engine(engine: EngineContainer) -> None:
    parent = engine.create_run_context()
    role_engine = replace(engine)
    child = role_engine.create_run_context(parent_run_id=parent.run_id)
    assert child.parent_run_id == parent.run_id != child.run_id
    with pytest.raises(ValueError, match="parent_run_id"):
        engine.create_run_context(parent_run_id="missing")
    with pytest.raises(ValueError, match="parent_run_id"):
        engine.create_run_context(parent_run_id=parent.run_id, run_id=parent.run_id)
    await engine.close_run(parent)
    with pytest.raises(ValueError, match="parent_run_id"):
        role_engine.create_run_context(parent_run_id=parent.run_id)


def test_supplied_source_and_legacy_kind(engine: EngineContainer) -> None:
    assert engine.create_run_context(source="cli").source == "cli"
    cron = engine.create_run_context(metadata={"kind": "cron"}, workspace_root="")
    assert cron.source == "cron"
    assert cron.workspace_root == str(Path.cwd())


@pytest.mark.parametrize("field", ["workspace_root", "run_id"])
def test_blank_required_field(engine: EngineContainer, field: str) -> None:
    with pytest.raises(ValueError, match=field):
        engine.create_run_context(**{field: "  "})


def test_live_id_cannot_be_replaced(engine: EngineContainer) -> None:
    parent = engine.create_run_context(run_id="existing")
    with pytest.raises(ValueError, match="run_id"):
        engine.create_run_context(run_id=parent.run_id)
    assert engine.create_run_context(parent_run_id=parent.run_id).parent_run_id == parent.run_id


@pytest.mark.parametrize("field", ["workspace_root", "run_id", "parent_run_id"])
async def test_injected_context_rejected_before_tools(engine: EngineContainer, field: str, tmp_path: Path) -> None:
    effects: list[str] = []
    registry = ToolRegistry()
    registry.register(
        ToolSchema(name="record", description="record", parameters={}), lambda value: effects.append(value)
    )
    call = ToolCall(id="1", name="record", arguments={"value": "called"})
    provider = StubProvider([_tool_resp([call]), _final("done")])
    # model_copy(update=...) 不做字段校验，模拟入口收到不完整的预置上下文。
    context = RunContext().model_copy(update={field: "missing" if field == "parent_run_id" else ""})
    loop = AgentLoop(provider, registry=registry, engine=engine, run_context=context, max_iterations=1)
    with pytest.raises(ValueError, match=field):
        engine.register_run_context(context)
    with pytest.raises(ValueError, match=field):
        await loop.run("record")
    assert provider.calls == []
    assert effects == []
    valid = AgentLoop(provider, registry=registry, engine=engine, context_dir=str(tmp_path))
    assert await valid.run("record") == "done"
    assert effects == ["called"]


@pytest.mark.parametrize("resume", [False, True], ids=["new", "resumed"])
async def test_parent_can_delegate(tmp_path: Path, resume: bool) -> None:
    engine = EngineContainer.default(workspace_root=str(tmp_path))
    call = ToolCall(id="1", name="task_delegate", arguments={"task": "child work", "role": "coder"})
    provider = StubProvider([_tool_resp([call]), _final("child done"), _final("parent done")])
    loop = AgentLoop(provider, engine=engine, context_dir=str(tmp_path))
    if resume:
        saved = RunContext(workspace_root=str(tmp_path))
        await engine.run_store.start(saved, prompt="delegate")
        assert await loop.resume(saved.run_id) == "parent done"
    else:
        assert await loop.run("delegate") == "parent done"
    parent = loop.last_run_context
    assert parent is not None and parent.status == "completed"
    if resume:
        assert parent.run_id == saved.run_id
    assert parent.source == "unknown"
    (root,) = await engine.run_store.build_run_tree(root_id=parent.run_id)
    (child,) = root.children
    snapshot = await engine.run_store.load(child.run_id)
    assert snapshot is not None and snapshot.final_answer == "child done"
    assert snapshot.context.parent_run_id == parent.run_id != child.run_id
    assert snapshot.context.source == "subagent"
    assert snapshot.context.status == "completed"


async def test_resume_replaces_registered_snapshot_only_with_execution_lock(tmp_path: Path) -> None:
    engine = EngineContainer.default(workspace_root=str(tmp_path))
    parent = engine.create_run_context()
    saved = engine.create_run_context(parent_run_id=parent.run_id)
    await engine.run_store.start(saved, prompt="continue")
    provider = StubProvider([_final("done")])
    loop = AgentLoop(provider, engine=engine, context_dir=str(tmp_path))

    with pytest.raises(ValueError, match="run_id"):
        engine.register_run_context(saved.model_copy())
    async with file_lock(engine.run_store.execution_lock_path(saved.run_id), timeout=0):
        with pytest.raises(AgentResumeError):
            await loop.resume(saved.run_id)
    assert provider.calls == []
    child = engine.create_run_context(parent_run_id=saved.run_id)
    assert child.parent_run_id == saved.run_id
    await engine.close_run(child)
    engine.register_run_context(saved)

    assert await loop.resume(saved.run_id) == "done"
    resumed = loop.last_run_context
    assert resumed is not None and resumed is not saved
    assert resumed.run_id == saved.run_id and resumed.parent_run_id == parent.run_id
    with pytest.raises(ValueError, match="parent_run_id"):
        engine.create_run_context(parent_run_id=saved.run_id)


@pytest.mark.parametrize("field", ["parent_run_id", "workspace_root", "state_root", "session_id", "started_at"])
async def test_resume_cannot_reassign_registered_run(tmp_path: Path, field: str) -> None:
    engine = EngineContainer.default(workspace_root=str(tmp_path))
    parent = engine.create_run_context()
    other = engine.create_run_context()
    saved = engine.create_run_context(parent_run_id=parent.run_id)
    changed = saved.model_copy(update={field: other.run_id if field == "parent_run_id" else "changed"})
    await engine.run_store.start(changed, prompt="continue")
    provider = StubProvider([_final("done")])
    loop = AgentLoop(provider, engine=engine, context_dir=str(tmp_path))
    with pytest.raises(ValueError, match=field):
        await loop.resume(saved.run_id)
    assert provider.calls == []
    child = engine.create_run_context(parent_run_id=saved.run_id)
    assert child.parent_run_id == saved.run_id
    await engine.close_run(child)
    engine.register_run_context(saved)


@pytest.mark.parametrize("resume", [False, True], ids=["new", "resumed"])
@pytest.mark.parametrize("cancel", [False, True], ids=["error", "cancel"])
async def test_interrupted_init_revokes_parent(tmp_path: Path, resume: bool, cancel: bool) -> None:
    engine = EngineContainer.default(workspace_root=str(tmp_path))
    held: list[RunContext] = []

    class InterruptStart(HookManager):
        async def run_session(self, event: str, run_context: RunContext | None = None) -> None:
            assert event == SESSION_START and run_context is not None
            held.append(run_context)
            child = engine.create_run_context(parent_run_id=run_context.run_id)
            assert child.parent_run_id == run_context.run_id
            await engine.close_run(child)
            if cancel:
                task = asyncio.current_task()
                assert task is not None
                task.cancel()
                await asyncio.sleep(0)
            raise RuntimeError("interrupted session start")

    engine.hooks = InterruptStart([])
    provider = StubProvider([_final("done")])
    loop = AgentLoop(provider, engine=engine, context_dir=str(tmp_path))
    if resume:
        saved = engine.create_run_context()
        await engine.run_store.start(saved, prompt="start")
    attempt = loop.resume(saved.run_id) if resume else loop.run("start")
    with pytest.raises(
        asyncio.CancelledError if cancel else RuntimeError, match=None if cancel else "interrupted session start"
    ):
        await asyncio.create_task(attempt)
    (parent,) = held
    assert parent.status == "running"
    if resume:
        assert parent is not saved and parent.run_id == saved.run_id
    assert provider.calls == []
    with pytest.raises(ValueError, match="parent_run_id"):
        engine.create_run_context(parent_run_id=parent.run_id)


async def test_unregister_preserves_locked_successor(tmp_path: Path) -> None:
    engine = EngineContainer.default(workspace_root=str(tmp_path))
    original = engine.create_run_context()
    successor = original.model_copy()
    async with file_lock(engine.run_store.execution_lock_path(original.run_id), timeout=0):
        engine.register_run_context(successor, locked_resume=True)
        engine.unregister_run_context(original)
        child = engine.create_run_context(parent_run_id=successor.run_id)
        assert child.parent_run_id == successor.run_id
        await engine.close_run(child)
        with pytest.raises(ValueError, match="run_id"):
            engine.register_run_context(original)
        await engine.close_run(successor)


async def test_cancel_new_run_at_first_lock_wait(tmp_path: Path) -> None:
    engine = EngineContainer.default(workspace_root=str(tmp_path))
    parent = RunContext(workspace_root=str(tmp_path))
    loop = AgentLoop(StubProvider([]), engine=engine, run_context=parent, context_dir=str(tmp_path))
    task = asyncio.create_task(loop.run("start"))
    # 让新建运行登记并在执行锁的首次异步文件操作处让出控制权。
    await asyncio.sleep(0)
    child = engine.create_run_context(parent_run_id=parent.run_id)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert child.parent_run_id == parent.run_id
    await engine.close_run(child)
    with pytest.raises(ValueError, match="parent_run_id"):
        engine.create_run_context(parent_run_id=parent.run_id)
