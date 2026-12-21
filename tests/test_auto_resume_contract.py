"""自动续跑的契约零破坏判据（E80-S05 / R5 + AD-80-7 / INV-2 / INV-5）。

本文件只钉**契约**（宽而稳），不断言具体行为 —— 行为判据在
``test_auto_resume_{judge,scan,visibility}.py``。六条口径：

- **事件面零新增**：SSE 的 ``RunEventKind``（7 档）与引擎事件全集 ``KNOWN_KINDS`` 各钉一份值集合
  快照；``run_resumed`` 仍在（暂停/恢复语义，与续跑无关）且仍是唯一带 ``resume`` 的 kind，
  自动续跑的两条路径**只发** ``run_started``（``trigger="auto"`` 走 details）。
- **状态面零新增**：``RunStatus`` 恒三档 —— 取消路径刻意保持 ``RUNNING``（可 ``resume()``），
  所以没有 ``CANCELLED``。
- **线协议零漂移**：``SCHEMA_VERSION == "2"``（JSONL 字段集未动，黄金样本无需改）。
- **快照向后兼容**：``RunSnapshot`` 只有 ``context`` / ``prompt`` 两项必填 —— 新增字段必须自带
  默认值，否则旧快照一律加载失败。
- **INV-2 依赖方向**：``engine/`` 不导入 ``heagent.agent``、不含 ``auto_resume`` 域字样
  —— 续跑语义住在 agent 侧，engine 侧不认识它（架构契约文件是并行 lane 的互撞点，故守卫落这里）。
- **旧快照可用**：``fixtures/run_snapshots/snapshot-v2-legacy.json`` 是按现行 v2 字段集写的
  崩溃前快照（无 80.x 新增的 ``metadata.auto_resume`` / ``resumed_from_iteration``），
  能校验、能落盘、能走通 ``AgentLoop.resume()``。

白名单是**故意钉死**的：新增事件类型 / 状态值 / 快照必填字段必须同时改本文件，让「顺手加一档」
变成一次显式决策（R5）。钉的是**值集合**而非成员顺序 —— ``StrEnum`` 的迭代序不属契约。
"""

from __future__ import annotations

import ast
import json
import logging
import re
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic_core import PydanticUndefined

from heagent.agent import auto_resume as ar
from heagent.agent.loop import AgentLoop
from heagent.engine import EngineContainer, RunStatus
from heagent.engine.context import RunContext
from heagent.engine.store import RunSnapshot, RunStore
from heagent.events import protocol as event_protocol
from heagent.network.http_protocol import RunEventKind
from heagent.pub.types import Message, ProviderResponse, Role, TokenUsage

# ── 落点（``__file__`` 锚定，与启动 CWD 无关） ──

_TESTS_ROOT = Path(__file__).resolve().parent
_PACKAGE_ROOT = _TESTS_ROOT.parent / "src" / "heagent"
_ENGINE_DIR = _PACKAGE_ROOT / "engine"
_AGENT_DIR = _PACKAGE_ROOT / "agent"
#: 旧快照夹具：现行 v2 字段集、无 80.x 新增 metadata 键。静态数据只读，测试内复制到临时 store。
_LEGACY_SNAPSHOT = _TESTS_ROOT / "fixtures" / "run_snapshots" / "snapshot-v2-legacy.json"

# ── 白名单（R5 的判据本体） ──

#: SSE 事件类型（``RunEventKind``）：客户端按它分派渲染，加一档就是客户端契约变更。
_SSE_EVENT_KINDS = frozenset({"text", "tool_call", "tool_result", "done", "error", "cancelled", "timed_out"})

#: **已登记**的引擎事件名（``events.protocol.KNOWN_KINDS``）。注意：该模块自述 kind 是**开集**、
#: ``KNOWN_KINDS`` 只作文档与黄金测试依据、不作过滤 ⇒ 本白名单钉的是「登记表」，不是「全部发射点」。
#: 真正的「事件面零新增」由下面 ``test_auto_resume_paths_emit_only_run_started`` 的**发射集上界**兜住。
_ENGINE_EVENT_KINDS = frozenset(
    {
        # run 生命周期
        "run_started",
        "run_paused",
        "run_resumed",
        "run_completed",
        "run_failed",
        # 迭代 / provider
        "iteration_started",
        "provider_call_started",
        "provider_call_completed",
        # 上下文
        "context_compressed",
        "window_reset",
        "history_window_trimmed",
        # 工具执行
        "tool_call_started",
        "tool_call_completed",
        "tool_call_failed",
        "tool_call_blocked",
        # workflow 步骤
        "workflow_step_started",
        "workflow_step_completed",
        "workflow_step_failed",
        "workflow_story_batch_scheduled",
        "workflow_write_audit",
        "workflow_approved",
        "workflow_rejected",
        "workflow_amended",
        "workflow_gate_evaluated",
        # 记忆巩固 / cron
        "dream_start",
        "dream_end",
        "cron_job_started",
        "cron_job_completed",
        "cron_job_failed",
    }
)

#: ``RunStatus`` 三档。取消路径落 ``RUNNING``（快照可续跑）而不是新加一档。
_RUN_STATUSES = frozenset({"running", "completed", "failed"})

#: ``RunSnapshot`` 的必填字段：其余字段一律必须有默认值（旧快照才可加载）。
_SNAPSHOT_REQUIRED_FIELDS = frozenset({"context", "prompt"})

#: ``engine/`` 里不得出现的续跑域记号（INV-2 文本面）。
_ENGINE_FORBIDDEN_TOKENS = ("auto_resume", "auto-resume", "run_resumed")


# ── 源码取证辅助（AST 优先：注释与 docstring 里自述约束是**正确**的，文本匹配会误判） ──


def _emitted_kinds(path: Path) -> set[str]:
    """抽出该模块全部 ``x._emit("<kind>", …)`` / ``x.emit("<kind>", …)`` 的常量 kind。

    为什么走 AST 而不是 grep：``auto_resume.py`` 的 docstring 明写「不复用 ``run_resumed``」，
    文本匹配会把这条自述当成违规。第一实参不是字面量（变量拼接 / 具名常量）时静态判不出，
    此处静默跳过 —— 判据宁可漏报怪写法，也不误报正确写法。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    kinds: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else None
        if name not in {"_emit", "emit"} or not node.args:
            continue
        first = node.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            kinds.add(first.value)
    return kinds


def _imported_modules(path: Path) -> set[str]:
    """抽出该模块的全部导入目标（``import a.b`` → ``a.b``；``from a.b import c`` → ``a.b`` 与 ``a.b.c``）。"""
    return _imported_modules_of_source(path.read_text(encoding="utf-8"))


def _imported_modules_of_source(source: str) -> set[str]:
    """同上，但输入是**源码文本**——便于注入反证：不必落盘就能验这道守卫有牙。

    ``from heagent import agent`` 只给出 ``heagent``，但语义上它就是 ``heagent.agent`` 的导入；
    不展开这条写法，守卫对「换个 import 形态」恒真（E80 三审镜头二 F5 的注入反证实测漏判）。
    """
    tree = ast.parse(source)
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module)
            modules.update(f"{node.module}.{alias.name}" for alias in node.names if alias.name != "*")
    return modules


def _engine_sources() -> list[Path]:
    """``src/heagent/engine/`` 下的全部模块（``__init__.py`` 也算：再导出同样能成反向依赖）。"""
    sources = sorted(_ENGINE_DIR.rglob("*.py"))
    assert sources, f"没找到 engine 模块：{_ENGINE_DIR}（路径锚定失效会让文本守卫恒真）"
    return sources


# ── 替身与夹具（复制自 test_auto_resume_visibility.py：测试模块之间不互相 import） ──


def _config(*, enabled: bool = True, mode: str = "resume") -> SimpleNamespace:
    return SimpleNamespace(run_auto_resume_enabled=enabled, run_auto_resume_mode=mode)


class _StubProvider:
    """最小 provider 替身：一次回答即终局（不起工具轮）。"""

    async def send(self, messages: Any, *, tools: Any = None) -> Any:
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


def _stale_ctx(
    *, iteration: int = 2, metadata: dict[str, Any] | None = None, status: RunStatus | None = None
) -> RunContext:
    """构造一个「最后活动于 48 小时前」的上下文（真时钟，不依赖夹具时点）。"""
    ctx = RunContext(iteration=iteration, metadata=dict(metadata or {}))
    ctx.updated_at = (datetime.now() - timedelta(hours=48)).isoformat(timespec="seconds")
    if status is not None:
        ctx.mark_terminal(status)
    return ctx


async def _seed(store: RunStore, ctx: RunContext) -> str:
    """写一份带一条消息的快照，返回 ``run_id``。"""
    await store.start(ctx, prompt="p", system="s")
    await store.checkpoint(
        ctx,
        prompt="p",
        system="s",
        messages=[Message(role=Role.USER, content="hi")],
        results=[],
    )
    return ctx.run_id


# ── R5 ①：事件类型零新增 ──


def test_sse_event_kind_set_is_pinned() -> None:
    """``RunEventKind`` 值集合快照：新增/删除/改名一律红（客户端按它分派渲染）。"""
    assert {kind.value for kind in RunEventKind} == _SSE_EVENT_KINDS


def test_engine_event_kind_set_is_pinned() -> None:
    """``KNOWN_KINDS`` 值集合快照：自动续跑全程没有新增引擎事件类型（AD-80-7）。"""
    assert set(event_protocol.KNOWN_KINDS) == _ENGINE_EVENT_KINDS


def test_run_resumed_is_kept_and_not_repurposed() -> None:
    """``run_resumed`` 仍在（暂停/恢复语义），且没有第二个带 ``resume`` / ``auto`` 的 kind。

    「挪用 ``run_resumed`` 表达自动续跑」是 AD-80-7 明确禁止的：暂停/恢复与崩溃重放对消费方
    是两件事，共用一个 kind 会让「谁恢复的」在事件流里彻底不可辨。
    """
    assert "run_resumed" in event_protocol.KNOWN_KINDS
    assert {kind for kind in event_protocol.KNOWN_KINDS if "resume" in kind} == {"run_resumed"}
    assert {kind for kind in event_protocol.KNOWN_KINDS if "auto" in kind} == set()


# ── R5 ②：状态与线协议零新增 ──


def test_run_status_keeps_exactly_three_values() -> None:
    """``RunStatus`` 恒三档；取消路径落 ``RUNNING``（可续跑），故刻意没有 ``CANCELLED``。"""
    assert {status.value for status in RunStatus} == _RUN_STATUSES
    assert not hasattr(RunStatus, "CANCELLED")


def test_events_schema_version_stays_two() -> None:
    """JSONL 线协议版本不变 ⇒ 事件黄金样本无需改动（改字段须 bump 版本）。"""
    assert event_protocol.SCHEMA_VERSION == "2"


# ── AD-80-7：可见性只走既有通道 ──


def test_auto_resume_paths_emit_only_run_started() -> None:
    """续跑段只发 ``run_started``；``trigger="auto"`` 走 details，扫描器本身不发任何事件。

    阳性控制（防恒真守卫）：同一个抽取器必须在 ``message_ports.py`` 上检出 ``run_resumed``
    —— 它在那儿是**合法的**暂停/恢复发射点。若抽取器失效，这条先红。
    """
    pauser = _emitted_kinds(_AGENT_DIR / "message_ports.py")
    assert "run_resumed" in pauser, "阳性控制失败：抽取器没认出已知的 run_resumed 发射点"

    lifecycle = _emitted_kinds(_AGENT_DIR / "run_lifecycle.py")
    scanner = _emitted_kinds(_AGENT_DIR / "auto_resume.py")

    assert "run_started" in lifecycle, "续跑段的 run_started 必须仍从 run_lifecycle 发出"
    assert "run_resumed" not in lifecycle | scanner
    assert scanner == set(), f"扫描器不得自己发事件（可见性只走 details / metadata / 日志）：{scanner}"
    # 上界：续跑段的发射面只允许落在**已登记**的事件名里 —— 只断言「发了 run_started」
    # 挡不住「顺手再加一个 auto_resume_step」，那才是 R5 说的「事件面零新增」。
    assert lifecycle <= _ENGINE_EVENT_KINDS, f"续跑段出现了未登记的事件类型：{lifecycle - _ENGINE_EVENT_KINDS}"
    assert pauser <= _ENGINE_EVENT_KINDS, f"message_ports 出现未登记的事件类型：{pauser - _ENGINE_EVENT_KINDS}"


def test_auto_trigger_value_has_a_single_source() -> None:
    """``trigger`` 的值只认 ``auto_resume.AUTO_RESUME_TRIGGER``，读侧不手写字面量。"""
    assert ar.AUTO_RESUME_TRIGGER == "auto"
    source = (_AGENT_DIR / "run_lifecycle.py").read_text(encoding="utf-8")
    assert "AUTO_RESUME_TRIGGER" in source, "读侧必须引用唯一真源常量"
    assert '"trigger": "auto"' not in source, "出现了手写取值：值变更会静默漂移"


# ── R5 ③：快照模型向后兼容 ──


def test_run_snapshot_requires_only_context_and_prompt() -> None:
    """必填字段恒为 ``context`` / ``prompt``；其余字段必须自带默认值。

    这是「旧快照仍可加载」的**结构性**前提：给 ``RunSnapshot`` 加一个裸字段，80.x 之前写下的
    快照会一律 ``ValidationError``，而崩溃现场的旧快照正是自动续跑唯一的输入。
    """
    required = {name for name, field in RunSnapshot.model_fields.items() if field.is_required()}
    assert required == _SNAPSHOT_REQUIRED_FIELDS

    for name, field in RunSnapshot.model_fields.items():
        if name in _SNAPSHOT_REQUIRED_FIELDS:
            continue
        assert field.default is not PydanticUndefined or field.default_factory is not None, (
            f"RunSnapshot.{name} 成了必填字段：旧快照会加载失败（R5 向后兼容）"
        )


# ── INV-2：engine 侧不认识续跑（依赖方向 + 域字样） ──


def test_engine_never_imports_the_agent_layer() -> None:
    """``engine/`` 不得导入 ``heagent.agent``（含 ``__init__`` 再导出：同样能构成反向依赖）。

    走 AST 而不看文本：engine 的 docstring 里有 ``:class:`~heagent.agent.loop.AgentLoop```
    这类**跨层说明**（讲清上层怎么用我），那是正确写法，不该判红。
    """
    offenders: dict[str, list[str]] = {}
    for path in _engine_sources():
        bad = sorted(m for m in _imported_modules(path) if m == "heagent.agent" or m.startswith("heagent.agent."))
        if bad:
            offenders[path.name] = bad
    assert not offenders, f"engine 反向依赖 agent 层（INV-2）：{offenders}"


def test_engine_carries_no_auto_resume_domain() -> None:
    """``engine/`` 全文不得出现 ``auto_resume`` / ``auto-resume`` / ``run_resumed``。

    为什么可以整文件文本查（不剔除注释与 docstring）：这三个记号在 engine 里**一处都没有**，
    包括自述性注释。出现的 ``resume`` 全是 workflow 状态机自己的 ``resume()`` 与「快照可恢复」
    的历史说明，属 engine 既有语义，不在本守卫范围（范围外扩会把合法注释判红）。
    """
    for path in _engine_sources():
        text = path.read_text(encoding="utf-8")
        for token in _ENGINE_FORBIDDEN_TOKENS:
            assert token not in text, f"{path.name} 出现续跑域字样 {token!r}：续跑语义应住 agent 侧（INV-2）"


# ── R5 ④：旧快照夹具可加载并走通续跑 ──


#: E80 期旧快照的七个字段（夹具必须**恰好**覆盖它们，见下方双向断言）。
_LEGACY_SNAPSHOT_FIELDS = {"context", "prompt", "system", "messages", "results", "final_answer", "error"}
#: run 事实字段（E85 起）；旧快照夹具必须不带它们。加字段时与 `tests/test_run_commits.py` 同批扩。
_RUN_FACT_FIELDS = {"commits", "dirty_files", "base_head"}


def test_legacy_snapshot_matches_the_current_v2_field_set(fixtures_dir: Path) -> None:
    """夹具字段集 == 现行 v2（``model_fields``），且不含 80.x 新增的两个 metadata 键。"""
    assert fixtures_dir / "run_snapshots" / _LEGACY_SNAPSHOT.name == _LEGACY_SNAPSHOT, "夹具必须住 fixtures 数据宿"

    payload = json.loads(_LEGACY_SNAPSHOT.read_text(encoding="utf-8"))
    # 夹具是 E80 期的**旧快照**：允许它是现行字段集的**子集**（缺新键 ⇒ 取默认，那正是「旧快照仍可读」
    # 的承兑面），但绝不允许出现现行模型没有的键（那意味着字段被删 / 夹具漂了）。E85-S01 加 run 事实
    # 三字段后这里从「逐键相同」放宽为「子集」，兼容判据由 `tests/test_run_commits.py` 承接。
    assert set(payload) <= set(RunSnapshot.model_fields), "夹具出现现行模型没有的键：字段被删或夹具漂了"
    # 反方向也要有牙：等值放宽成子集后，若有人从夹具里删掉 `system` / `error` 这类可空键，
    # `model_validate` 仍会绿 ⇒ 夹具可以退化成「残缺旧快照」而无人发觉。
    assert set(payload) >= _LEGACY_SNAPSHOT_FIELDS, "旧快照夹具缺键：它必须就是 E80 期那份七字段快照"
    # run 事实三字段必须**缺席**（夹具承兑的正是「缺键取默认」）；加第四个 run 事实字段时
    # 记得同步 `_RUN_FACT_FIELDS` 与 `tests/test_run_commits.py` 的 `_FACT_FIELDS`。
    assert _RUN_FACT_FIELDS.isdisjoint(payload), "旧快照夹具不得带 run 事实字段——它承兑的正是「缺键取默认」"

    snapshot = RunSnapshot.model_validate(payload)
    assert snapshot.context.status is RunStatus.RUNNING, "崩溃快照停在 running（sweep 的输入形状）"
    assert set(payload["context"]["metadata"]) == {"progress_summary"}, "旧快照的 metadata 只该有既有进度摘要"
    assert set(payload["messages"][0]) == set(Message.model_fields), "消息字段集漂了：旧快照按现行 Message 形状写的"
    assert ar.AUTO_RESUME_METADATA_KEY not in snapshot.context.metadata
    assert ar.RESUMED_FROM_ITERATION_KEY not in snapshot.context.metadata
    assert not ar.is_auto_resume(snapshot.context), "旧快照的读侧判定必须落在手工路径"


@pytest.mark.asyncio
async def test_legacy_snapshot_resumes_through_the_manual_path(tmp_path: Path) -> None:
    """旧快照写进真 ``RunStore`` 后被 ``AgentLoop.resume()`` 走通，且**不**带 ``trigger``。

    这是「不改变快照形状也能续跑」的端到端承兑：夹具没有 80.x 的任何新键，走的是手工
    ``resume()`` 路径，故 ``run_started.details`` 只有既有 ``resume`` / ``stream`` 两键。
    """
    run_root = tmp_path / "runs"
    run_root.mkdir(parents=True, exist_ok=True)
    run_id = json.loads(_LEGACY_SNAPSHOT.read_text(encoding="utf-8"))["context"]["run_id"]
    shutil.copyfile(_LEGACY_SNAPSHOT, run_root / f"{run_id}.json")  # copyfile：9p 上 copy2 必报 EPERM

    engine = EngineContainer(run_store=RunStore(base_dir=str(run_root)))
    loop = AgentLoop(_StubProvider(), engine=engine, context_dir=str(tmp_path), max_iterations=10)

    assert await loop.resume(run_id) == "done"

    started = [e for e in engine.events.recent_events if e.event_type == "run_started" and e.run_id == run_id]
    assert started, "旧快照续跑必须发 run_started（既有通道，不新增事件类型）"
    assert started[-1].details["resume"] is True
    assert set(started[-1].details) == {"resume", "stream"}, "手工路径的 details 键集恰是既有两键"
    assert "trigger" not in started[-1].details, "旧快照天然是手工路径，不该被标成自动续跑"

    snapshot = await engine.run_store.load(run_id)
    assert snapshot is not None
    assert snapshot.context.status is RunStatus.COMPLETED
    assert snapshot.final_answer == "done"


# ── 收口记录项（80.4 审查归本条）：「续跑失败不打断全新 run」的端到端判据 ──


@pytest.mark.asyncio
async def test_auto_resume_failure_does_not_disturb_the_new_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: Any
) -> None:
    """标记步骤抛错 ⇒ 本轮自动续跑降级成 ``resume_failed``，当前新 run 一切照旧。

    80.4 收口时这条只有**结构**保证（``_schedule_auto_resume`` 恒不 await + done-callback 兜异常）；
    这里把它升级成判据：后台任务的任何失败都不得改写新 run 的答案、``run_started`` 或终态。
    失败点选 ``_mark_auto_resume``（真实现里是 ``RunStore.save`` 的落盘口，最可能真炸的一步）。
    """
    from heagent.config import get_settings, resolve_runtime_config

    monkeypatch.chdir(tmp_path)
    engine = EngineContainer(run_store=RunStore(base_dir=str(tmp_path / "runs")))
    stale_id = await _seed(engine.run_store, _stale_ctx(status=RunStatus.FAILED))

    async def _boom(self: Any, run_id: str, verdict: Any) -> None:
        raise RuntimeError("mark blew up")

    monkeypatch.setattr(ar.AutoResumeScanner, "_mark_auto_resume", _boom)

    # 任务引用经 submit 替身抓取：不靠 sleep 轮询判「后台跑完了没有」。
    tasks: list[Any] = []
    real_submit = ar.AutoResumeScanner.submit

    def _submit(self: Any, candidate_ids: Any) -> Any:
        task = real_submit(self, candidate_ids)
        if task is not None:
            tasks.append(task)
        return task

    monkeypatch.setattr(ar.AutoResumeScanner, "submit", _submit)

    loop = AgentLoop(
        _StubProvider(),
        engine=engine,
        context_dir=str(tmp_path),
        max_iterations=10,
        runtime_config=resolve_runtime_config(
            get_settings(), run_auto_resume_enabled=True, run_auto_resume_mode="resume"
        ),
    )

    async def _fake_sweep() -> list[str]:
        return [stale_id]

    monkeypatch.setattr(loop.engine, "close_stale_runs_once", _fake_sweep)

    with caplog.at_level(logging.WARNING):
        answer = await loop.run("hi")

    # ① 当前新 run 完好：答案、run_started、无自动标记
    assert answer == "done"
    assert loop.last_run_context is not None
    new_run_id = loop.last_run_context.run_id
    started = [e for e in engine.events.recent_events if e.event_type == "run_started" and e.run_id == new_run_id]
    assert started, "后台续跑失败不得吞掉当前新 run 的 run_started"
    assert "trigger" not in started[-1].details
    new_snapshot = await engine.run_store.load(new_run_id)
    assert new_snapshot is not None and new_snapshot.context.status is RunStatus.COMPLETED

    # ② 失败被收成一条 skipped：不重试、占位保留（INV-7）
    assert len(tasks) == 1
    report = await tasks[0]
    assert report.executed == []
    assert [(c.run_id, c.reason) for c in report.skipped] == [(stale_id, ar.REASON_RESUME_FAILED)]
    assert ar.attempted_run_ids() == frozenset({stale_id})

    # ③ 被续跑的旧快照不被失败污染：仍是 sweep 写的 FAILED，标记没落盘
    stale_snapshot = await engine.run_store.load(stale_id)
    assert stale_snapshot is not None
    assert stale_snapshot.context.status is RunStatus.FAILED
    assert ar.AUTO_RESUME_METADATA_KEY not in stale_snapshot.context.metadata
    assert any(ar.REASON_RESUME_FAILED in record.getMessage() for record in caplog.records)


# ── 跨产物与跨域判据（E80 三审落改：把「文档抄本」与「两份真源」变成可执行判据） ──


def test_import_guard_sees_the_from_package_form() -> None:
    """守卫有牙：``from heagent import agent``（含别名）必须展开成 ``heagent.agent``。

    三审镜头二 F5 的注入反证：旧实现只收 ``ImportFrom.module``，这条写法实测漏判
    （``offenders == []``），守卫对「换个 import 形态」恒真。
    """
    assert "heagent.agent" in _imported_modules_of_source("from heagent import agent\n")
    assert "heagent.agent" in _imported_modules_of_source("from heagent import agent as A\n")
    # 阴性对照：包内其它符号不得被误解成子层导入（否则守卫开始误报 engine 合法导入）
    assert "heagent.agent" not in _imported_modules_of_source("from heagent import pub\n")
    assert "heagent.agent" not in _imported_modules_of_source("from heagent.pub.types import Message\n")


def test_auto_resume_modes_match_the_settings_literal() -> None:
    """``AUTO_RESUME_MODES`` 与 ``Settings.run_auto_resume_mode`` 的 ``Literal`` 必须同域（双向）。

    ``effective_mode`` 用前者判合法、配置面用后者约束写入口；只改一侧时另一侧会静默错
    （加第四档而 ``effective_mode`` 认不出 ⇒ 合法值被归 ``off``，属 fail-silent）。
    """
    from typing import get_args

    from heagent.config import Settings

    annotation = Settings.model_fields["run_auto_resume_mode"].annotation
    assert set(get_args(annotation)) == set(ar.AUTO_RESUME_MODES)


def test_documented_reject_reasons_match_the_code() -> None:
    """跨产物：``docs/architecture/agent.md`` 的拒绝面枚举必须与 ``REASON_*`` 常量逐项相等。

    行号锚会漂、散文抄本会旧（三审镜头二 F8 注入反证：删文档枚举里一项时无用例转红）⇒
    把「文档枚举」变成可执行判据，真机 ``grep`` 读到的 ``reason=`` 才不会再和文档对不上。
    """
    root = Path(__file__).resolve().parents[1]
    lines = (root / "docs/architecture/agent.md").read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("**拒绝面（`reason` 枚举）**"))
    paragraph: list[str] = []
    for line in lines[start:]:
        if not line.strip():
            break
        paragraph.append(line)
    enumerated = "\n".join(paragraph).split("。", 1)[0]  # 只取枚举那一句，避免把下文 `error` 等词收进来
    documented = {tok.split(":", 1)[0] for tok in re.findall(r"`([a-z_][a-z_:<>]*)`", enumerated)}
    documented.discard("reason")  # 该行标题自身引用的键名，不是 reason 取值
    coded = {v for name, v in vars(ar).items() if name.startswith("REASON_") and v != ar.REASON_OK}
    assert documented == coded, (
        f"文档枚举与 REASON_* 常量不一致：文档多 {sorted(documented - coded)} / 代码多 {sorted(coded - documented)}"
    )
