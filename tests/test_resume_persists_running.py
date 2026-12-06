"""续跑入口的盘面不变量：``resume()`` 进主循环**之前**先把 RUNNING 落盘并刷新 ``updated_at``。

另一个进程只能从盘面判断「这条 run 有没有人在跑」：自动续跑批次锁内重判读 :func:`judge_closed_auto_resume`，
陈旧收尾读 :meth:`RunStore.close_stale_running`。首个 provider 响应要等首次循环内检查点才再落盘，
这段窗口内若盘上还是 FAILED / 陈旧 RUNNING，同一条 run 会被另一进程再续一遍或被收尾。
"""

from __future__ import annotations

import asyncio
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from heagent.agent import auto_resume as ar
from heagent.agent.loop import AgentLoop
from heagent.engine import EngineContainer, RunStatus
from heagent.engine.context import RunContext
from heagent.engine.store import RunStore
from heagent.pub.types import Message, ProviderResponse, Role, TokenUsage


class _GatedProvider:
    """首个响应被闸门卡住的 provider 替身：闸门放开前，续跑正处于「provider 在途」窗口。"""

    def __init__(self) -> None:
        self.entered = asyncio.Event()
        self.release = asyncio.Event()

    async def send(self, messages: Any, *, tools: Any = None) -> Any:
        self.entered.set()
        await self.release.wait()
        return ProviderResponse(
            content="done",
            usage=TokenUsage(prompt_tokens=0, completion_tokens=0, total_tokens=0),
            model="stub",
            finish_reason="stop",
        )

    async def stream(self, messages: Any, *, tools: Any = None) -> Any:
        yield await self.send(messages, tools=tools)

    def get_metadata(self) -> Any:
        from heagent.providers.base import ProviderMetadata

        return ProviderMetadata(name="stub", model="stub")


async def _seed(store: RunStore, *, status: RunStatus) -> str:
    """写一份带一条消息的快照，返回 ``run_id``；RUNNING 的那份「最后活动于 48 小时前」。"""
    ctx = RunContext(iteration=1, metadata={})
    if status is RunStatus.RUNNING:
        ctx.updated_at = (datetime.now() - timedelta(hours=48)).isoformat(timespec="seconds")
    else:
        ctx.mark_terminal(status)
    await store.start(ctx, prompt="p", system="s")
    await store.checkpoint(ctx, prompt="p", system="s", messages=[Message(role=Role.USER, content="hi")], results=[])
    return ctx.run_id


@pytest.mark.asyncio
async def test_failed_snapshot_is_running_on_disk_while_the_first_provider_call_is_in_flight(
    tmp_path: Path,
) -> None:
    """provider 未响应时盘上必须已是 RUNNING——另一进程的锁内重判因此落 ``not_closed``。"""
    store = RunStore(base_dir=str(tmp_path / "runs"))
    provider = _GatedProvider()
    loop = AgentLoop(provider, engine=EngineContainer(run_store=store), context_dir=str(tmp_path))
    run_id = await _seed(store, status=RunStatus.FAILED)

    task = asyncio.create_task(loop.resume(run_id))
    try:
        await asyncio.wait_for(provider.entered.wait(), timeout=5)
        on_disk = await store.load(run_id)
        assert on_disk is not None, "续跑在途，快照不该消失"
        assert on_disk.context.status is RunStatus.RUNNING
        verdict = ar.judge_closed_auto_resume(on_disk, on_disk.messages)
        assert (verdict.resumable, verdict.reason) == (False, ar.REASON_NOT_CLOSED)
    finally:
        provider.release.set()
        assert await task == "done"


@pytest.mark.asyncio
async def test_stale_running_snapshot_is_not_swept_while_the_resume_is_in_flight(tmp_path: Path) -> None:
    """陈旧 RUNNING 被手工续跑后，另一进程的陈旧收尾不得把它当成无人认领的 run 收走。"""
    store = RunStore(base_dir=str(tmp_path / "runs"))
    provider = _GatedProvider()
    loop = AgentLoop(provider, engine=EngineContainer(run_store=store), context_dir=str(tmp_path))
    run_id = await _seed(store, status=RunStatus.RUNNING)

    task = asyncio.create_task(loop.resume(run_id))
    try:
        await asyncio.wait_for(provider.entered.wait(), timeout=5)
        # 只考 ``updated_at`` 这条判据：把文件 mtime 拨回 7 小时前，绕开 sweep 的 mtime 粗筛。
        stale = time.time() - 7 * 3600
        os.utime(tmp_path / "runs" / f"{run_id}.json", (stale, stale))
        assert await store.close_stale_running() == []
    finally:
        provider.release.set()
        assert await task == "done"
