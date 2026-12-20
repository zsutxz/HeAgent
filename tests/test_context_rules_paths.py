"""E89-S11 路径、规则根与实际读取文件的一致性。"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest

from heagent.config import Settings
from heagent.context.rules_discovery import RuleCandidate, discover_rules
from heagent.context.rules_match import relative_paths, rule_body
from heagent.context.rules_merge import merge_rules
from tests.test_context_rules import _link_directory, _rule_project, _write

if TYPE_CHECKING:
    from typing import TextIO


@pytest.fixture
def root(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    with _rule_project(monkeypatch, "89.11") as project:
        yield project.resolve()


@pytest.mark.skipif(os.name == "nt", reason="Windows 本机反斜杠是分隔符")
@pytest.mark.parametrize("name", [r"src\a.py", "C:local.py"])
def test_native_filename_is_one_segment(root: Path, name: str) -> None:
    _write(root / name, "sample")
    for path in (Path(name), root / name):
        parts = relative_paths(root, [path])
        assert parts == ((name,),)
        assert rule_body("---\npaths: ['src/**/*.py']\n---\n正文", parts) is None


@pytest.mark.parametrize("name", [r"src\a.py", r"src\one\two\a.py"])
def test_string_windows_separator_and_documented_patterns(root: Path, name: str) -> None:
    parts = relative_paths(root, [name, "../outside.py"])
    assert parts == (tuple(name.split("\\")),)
    for header in (r"""paths: ["src/**/*.py"]""", "paths:\n  - 'src\\**\\*.py'\n  - 'tests/**/*.py'"):
        assert rule_body(f"---\n{header}\n---\n正文", parts) == "正文"


@pytest.mark.parametrize("case", ["missing", "not_directory", "redirected", "unreadable"])
def test_rule_root_diagnostics(
    root: Path, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    directory = root / ".heagent/rules"
    directory.parent.mkdir()
    if case == "not_directory":
        _write(directory, "私密内容")
    elif case == "redirected":
        outside = root.parent / "other"
        _write(outside / "a.md", "私密内容")
        _link_directory(directory, outside)
    elif case == "unreadable":
        directory.mkdir()
        original = Path.iterdir

        def deny(path: Path) -> Iterator[Path]:
            if path == directory:
                raise PermissionError(f"私密内容 {path}")
            return original(path)

        monkeypatch.setattr(Path, "iterdir", deny)
    assert discover_rules(root, Settings.model_construct()) == []
    messages = [r.getMessage() for r in caplog.records if r.name == "heagent.context.rules_discovery"]
    assert messages == ([] if case == "missing" else [f"Skipping project rule root: {case}"])


@pytest.mark.parametrize("body", [None, "", " \n"])
def test_empty_project_candidate_still_shadows(body: str | None) -> None:
    merged = merge_rules([RuleCandidate("system", "a.md", "系统"), RuleCandidate("project", "a.md", body)])
    assert not merged.rules
    assert merged.skipped == (
        RuleCandidate("project", "a.md", reason="empty"),
        RuleCandidate("system", "a.md", reason="shadowed"),
    )


def test_opened_file_identity_checked_before_read(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = root / ".heagent/rules/a.md"
    replacement = root / "replacement.md"
    _write(target, "原规则")
    _write(replacement, "不同文件")
    _write(root.parent / "home/rules/a.md", "系统")
    original = Path.open

    def replace_before_open(path: Path, *, encoding: str) -> TextIO:
        if path == target:
            replacement.replace(path)
            stream = original(path, encoding=encoding)
            stream.read = Mock(side_effect=AssertionError("身份不一致时不得读取正文"))
            return stream
        return original(path, encoding=encoding)

    monkeypatch.setattr(Path, "open", replace_before_open)
    merged = merge_rules(discover_rules(root, Settings.model_construct(context_rules_system_enabled=True)))
    assert not replacement.exists()
    assert not merged.rules
    assert merged.skipped == (
        RuleCandidate("project", "a.md", reason="unreadable"),
        RuleCandidate("system", "a.md", reason="shadowed"),
    )


def test_invalid_home_preserves_project(
    root: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _write(root / ".heagent/rules/a.md", "正常")

    def invalid_home() -> Path:
        raise RuntimeError(f"不可用 {root}")

    monkeypatch.setattr("heagent.context.rules_discovery.heagent_home", invalid_home)
    assert discover_rules(root, Settings.model_construct(context_rules_system_enabled=True)) == [
        RuleCandidate("project", "a.md", "正常")
    ]
    assert "Skipping system rule root: unreadable" in caplog.text
    assert str(root) not in caplog.text
