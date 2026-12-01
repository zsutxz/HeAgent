"""委派子任务「先验证再动手」前置的判据。

回归背景：arXiv 2611.33893（2026-11-25）实测——并行子代理相对单 agent 只把隐藏测试通过率
抬高约 1–5 个百分点、成本最高 3.8 倍；而给单 agent 一句「先探测参考实现」即可回收其中大部分收益。
因此该前置必须对**所有**子 Agent 生效（无 system / role.system / 显式 system 三态），
且只追加、不改写调用方原文——否则等于悄悄替换了角色提示词。

判据取「子 Agent 交给子 loop 的 system」（``AgentLoop.run_stream`` 的入参）而不是内部字段，
与 ``test_subagent_budget.py`` 捕获 ``max_iterations`` 的口径一致：测公开可观测行为。
"""

from __future__ import annotations

from pathlib import Path

from heagent.agent.loop import AgentLoop
from heagent.agent.sub import SELF_CHECK_BEFORE_ACT, SubAgent
from heagent.providers.base import ProviderMetadata
from heagent.pub.roles import RoleSpec
from heagent.pub.types import Message, ProviderResponse, TokenUsage


class _OneShotProvider:
    """第一轮即返回最终答案的 provider：子 loop 立刻收尾，判据不依赖轮数。"""

    async def send(self, messages: list[Message], *, tools=None) -> ProviderResponse:  # noqa: ANN001, ARG002
        return ProviderResponse(content="done", usage=TokenUsage(), model="stub", finish_reason="stop")

    async def stream(self, messages: list[Message], *, tools=None):  # noqa: ANN001, ARG002
        yield ProviderResponse(content="done", usage=TokenUsage(), model="stub", finish_reason="stop")

    def get_metadata(self) -> ProviderMetadata:
        return ProviderMetadata(name="stub", model="stub")


def _capture_child_system(monkeypatch) -> list[str | None]:  # noqa: ANN001
    """捕获子 Agent 交给子 loop 的 system（``run_stream`` 的实际入参）。"""
    seen: list[str | None] = []
    original = AgentLoop.run_stream

    def spy(self, prompt, **kwargs):  # noqa: ANN001, ANN202
        seen.append(kwargs.get("system"))
        return original(self, prompt, **kwargs)

    monkeypatch.setattr(AgentLoop, "run_stream", spy)
    return seen


async def test_plain_subagent_still_gets_the_directive(monkeypatch, tmp_path: Path) -> None:  # noqa: ANN001
    """无 system、无 role 的子 Agent 也必须带前置（原来这里是 None，等于裸跑）。"""
    seen = _capture_child_system(monkeypatch)

    await SubAgent(_OneShotProvider(), context_dir=str(tmp_path)).run("task")

    assert seen == [SELF_CHECK_BEFORE_ACT]


async def test_explicit_system_is_preserved_and_extended(monkeypatch, tmp_path: Path) -> None:  # noqa: ANN001
    """显式 system 原样保留在前，前置追加在后（不许替换调用方原文）。"""
    seen = _capture_child_system(monkeypatch)

    await SubAgent(_OneShotProvider(), context_dir=str(tmp_path), system="be terse").run("task")

    assert seen[0] is not None
    assert seen[0].startswith("be terse\n\n")
    assert seen[0].endswith(SELF_CHECK_BEFORE_ACT)


async def test_role_system_is_preserved_and_extended(monkeypatch, tmp_path: Path) -> None:  # noqa: ANN001
    """role.system 同样只追加不覆盖——角色语义不被悄悄改写。"""
    seen = _capture_child_system(monkeypatch)
    role = RoleSpec(name="custom", system="be terse", max_iterations=3)

    await SubAgent(_OneShotProvider(), context_dir=str(tmp_path), role=role).run("task")

    assert seen[0] is not None
    assert seen[0].startswith("be terse\n\n")
    assert seen[0].endswith(SELF_CHECK_BEFORE_ACT)


async def test_explicit_system_still_wins_over_role(monkeypatch, tmp_path: Path) -> None:  # noqa: ANN001
    """前置不改变优先级：显式 system 仍覆盖 role.system（两者不叠加成两段）。"""
    seen = _capture_child_system(monkeypatch)
    role = RoleSpec(name="custom", system="role says this", max_iterations=3)

    await SubAgent(_OneShotProvider(), context_dir=str(tmp_path), role=role, system="explicit").run("task")

    assert seen[0] is not None
    assert seen[0].startswith("explicit\n\n")
    assert "role says this" not in seen[0]


async def test_directive_bytes_are_stable_across_runs(monkeypatch, tmp_path: Path) -> None:  # noqa: ANN001
    """前置是常量字节：同一提示词两次构造逐字节相同（保 prompt cache 前缀稳定）。

    断言写死期望值而不是「两次彼此相等」——后者在没有前置时也成立，是恒真判据。
    """
    seen = _capture_child_system(monkeypatch)

    await SubAgent(_OneShotProvider(), context_dir=str(tmp_path), system="be terse").run("task")
    await SubAgent(_OneShotProvider(), context_dir=str(tmp_path), system="be terse").run("task")

    expected = f"be terse\n\n{SELF_CHECK_BEFORE_ACT}"
    assert seen == [expected, expected]
