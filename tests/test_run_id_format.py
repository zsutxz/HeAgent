"""``RunContext.run_id`` 的格式校验。

run_id 直通快照文件名、rollout 目录与沙箱目录名：入口层钉 id（``create_run_context(run_id=…)``）时
传进越界片段或分隔符，必须在校验层显性失败，而不是落成一个文件名。
"""

from __future__ import annotations

import uuid

import pytest
from pydantic import ValidationError

from heagent.engine import EngineContainer, RunContext


def test_generated_and_entry_style_ids_are_accepted() -> None:
    """默认工厂与各入口的写法都要过：uuid 十六进制、``run-1``、``parent_2``、上限长度。"""
    assert RunContext(workspace_root=".").run_id
    for run_id in (uuid.uuid4().hex, "run-1", "parent_2", "a" * 128):
        assert RunContext(workspace_root=".", run_id=run_id).run_id == run_id


@pytest.mark.parametrize(
    "run_id",
    ["", "../escape", "a/b", "a\\b", ".hidden", "-lead", "_lead", "run id", "a" * 129],
)
def test_unsafe_run_ids_are_rejected_at_the_model(run_id: str) -> None:
    """空串、越界片段、分隔符、首字符非字母数字、超长：一律在校验层失败。"""
    with pytest.raises(ValidationError):
        RunContext(workspace_root=".", run_id=run_id)


def test_pinning_an_unsafe_run_id_fails_loud_at_the_engine_boundary() -> None:
    """HTTP 入口钉 id 的那条路同样过这道校验。"""
    engine = EngineContainer()

    with pytest.raises(ValidationError):
        engine.create_run_context(run_id="../escape")


def test_model_and_read_side_guard_share_one_pattern() -> None:
    """模型校验与回读守卫（``cli/run_history.py``）用同一份模式，避免两处各改各的。"""
    from heagent.cli.run_history import _RUN_ID_PATTERN
    from heagent.engine.context import RUN_ID_PATTERN

    assert _RUN_ID_PATTERN.pattern == RUN_ID_PATTERN
