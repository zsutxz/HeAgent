"""E89-S10 核对请求快照和当前目录中的规则原名。"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from heagent.cli.rules_command import RulesCommand
from heagent.config import Settings
from heagent.context.rules_state import set_rule_disabled
from tests.test_context_rules import _controls_command, _controls_request, _prompt, _rule_project, _write

_SINGLE = "team/a b.md"
_DOUBLE = "team/a  b.md"
_NON_CANONICAL_TAIL = b"  \n"


@pytest.fixture
def root(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    with _rule_project(monkeypatch, "89.10") as project:
        yield project


def _state_files(root: Path) -> dict[str, bytes]:
    directory = root.parent / "home/rules-state"
    return {path.name: path.read_bytes() for path in directory.glob("*.json")}


@pytest.mark.parametrize("existing", [False, True], ids=["absent", "existing"])
@pytest.mark.parametrize(
    ("before", "after", "source", "reason"),
    [
        ((_SINGLE,), (_DOUBLE,), "project", "未修改设置"),
        ((_DOUBLE,), (_SINGLE,), "project", "未修改设置"),
        ((_SINGLE, _DOUBLE), (_SINGLE,), "project", "歧义"),
        ((_SINGLE,), (_SINGLE, _DOUBLE), "project", "歧义"),
        ((_SINGLE,), (), "project", "未找到"),
        ((), (_SINGLE,), "project", "未找到"),
        ((_SINGLE,), (_SINGLE,), "system", "未找到"),
    ],
    ids=["expand", "collapse", "snapshot-ambiguous", "directory-ambiguous", "removed", "added", "system-off"],
)
async def test_rejected_controls_preserve_disk_state(
    root: Path,
    capsys: pytest.CaptureFixture[str],
    existing: bool,
    before: tuple[str, ...],
    after: tuple[str, ...],
    source: str,
    reason: str,
) -> None:
    rules = root.parent / "home/rules" if source == "system" else root / ".heagent/rules"
    for name in before:
        _write(rules / name, "规则正文")
    if existing:
        set_rule_disabled(root, ("project", "keep.md"), disabled=True)
        (state,) = (root.parent / "home/rules-state").glob("*.json")
        state.write_bytes(state.read_bytes() + _NON_CANONICAL_TAIL)
    original = _state_files(root)
    assert bool(original) == existing
    command = RulesCommand()
    if source == "system":
        with command.request():
            _prompt(root, Settings.model_construct(context_rules_system_enabled=False))
        assert command.report is not None and not command.report.system_enabled
    else:
        _controls_request(root, command)
    assert command.report is not None
    expected = set(before) if source == "project" else set()
    assert {name for src, name, _ in command.report.rows if src == source} == expected

    if len(before) == len(after) == 1 and before != after:
        (rules / before[0]).rename(rules / after[0])
    else:
        for name in set(before) - set(after):
            (rules / name).unlink()
        for name in set(after) - set(before):
            _write(rules / name, "新增规则")

    for action in ("disable", "enable"):
        await _controls_command(command, f"{action} {source} {_SINGLE}")
        assert _state_files(root) == original
        assert reason in capsys.readouterr().err


async def test_unique_double_space_original_key_and_next_request(root: Path) -> None:
    _write(root / ".heagent/rules" / _DOUBLE, "双空格正文")
    command = RulesCommand()
    assert "双空格正文" in _controls_request(root, command)
    for action, status in (("disable", "disabled"), ("enable", "loaded")):
        await _controls_command(command, f"{action} project {_SINGLE}")
        (data,) = _state_files(root).values()
        assert json.loads(data) == ([["project", _DOUBLE]] if action == "disable" else [])
        prompt = _controls_request(root, command)
        assert ("双空格正文" in prompt) == (status == "loaded")
        assert command.report is not None
        assert ("project", _DOUBLE, status) in command.report.rows
