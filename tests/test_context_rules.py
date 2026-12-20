"""E89 规则发现、合并及原上下文兼容性。"""

from __future__ import annotations

import errno
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from heagent.config import Settings
from heagent.context.loader import load_context_files
from heagent.context.rules_discovery import RuleCandidate, discover_rules
from heagent.context.rules_merge import merge_rules


@contextmanager
def _rule_project(monkeypatch: pytest.MonkeyPatch, ticket: str) -> Iterator[Path]:
    parent = Path(__file__).resolve().parents[1] / ".heagent/tmp/Goal-6" / ticket
    parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=parent) as temp:
        project = Path(temp) / "project"
        (project / ".git").mkdir(parents=True)
        monkeypatch.setenv("HEAGENT_HOME", str(Path(temp) / "home"))
        yield project


@pytest.fixture
def discovery_root(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    with _rule_project(monkeypatch, "89.1") as project:
        yield project


@pytest.fixture
def merge_root(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    with _rule_project(monkeypatch, "89.2") as project:
        yield project


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _link_directory(link: Path, target: Path) -> None:
    if sys.platform == "win32":
        # 真实 NTFS 目录联接不依赖创建符号链接的权限。
        import _winapi

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def test_discovery_sources_and_home_override(discovery_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = discovery_root
    _write(project / ".heagent/rules/lang/py/style.md", "中文规则\n")
    _write(project / ".heagent/rules/ignore.txt", "忽略")
    _write(project / "rules/ignore.md", "忽略")
    _write(project.parent / "home/rules/team/git.md", "系统")
    local = RuleCandidate("project", "lang/py/style.md", "中文规则\n")
    defaults = Settings.model_construct(context_files_user_level=True)
    assert defaults.context_rules_system_enabled is False
    assert discover_rules(project, defaults) == [local]

    enabled = Settings.model_construct(context_rules_system_enabled=True)
    assert discover_rules(project, enabled) == [RuleCandidate("system", "team/git.md", "系统"), local]
    monkeypatch.setenv("HEAGENT_HOME", str(project.parent / "other"))
    _write(project.parent / "other/rules/new.md", "新目录")
    assert discover_rules(project, enabled) == [RuleCandidate("system", "new.md", "新目录"), local]


def test_discovery_disabled_skips_both_sources(discovery_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write(discovery_root / ".heagent/rules/a.md", "项目")
    _write(discovery_root.parent / "home/rules/b.md", "系统")
    settings = Settings.model_construct(context_files_enabled=False, context_rules_system_enabled=True)

    def unexpected_scan(path: Path) -> Iterator[Path]:
        pytest.fail(f"总开关关闭时不应扫描 {path}")

    monkeypatch.setattr(Path, "iterdir", unexpected_scan)
    assert discover_rules(discovery_root, settings) == []


@pytest.mark.parametrize("empty_dirs", [False, True])
def test_discovery_no_rules_preserves_context(discovery_root: Path, empty_dirs: bool) -> None:
    project = discovery_root
    if empty_dirs:
        (project / ".heagent/rules").mkdir(parents=True)
        (project.parent / "home/rules").mkdir(parents=True)
    settings = Settings.model_construct(context_rules_system_enabled=True)
    assert discover_rules(project, settings) == []
    assert load_context_files(str(project), user_level=False) is None
    _write(project / "AGENTS.md", "原文")
    assert load_context_files(str(project), user_level=False, max_bytes=1024) == "## AGENTS.md\n\n原文"


def test_discovery_frontmatter_and_invalid_utf8(discovery_root: Path) -> None:
    rules = discovery_root / ".heagent/rules"
    text = '\ufeff---\npaths: ["src/**/*.py"]\nextra: !unknown value\n---\n条件正文'
    _write(rules / "conditional.md", text)
    (rules / "bad.md").write_bytes(b"\xff")
    _write(rules / "ok.md", "常驻")
    assert discover_rules(discovery_root, Settings.model_construct()) == [
        RuleCandidate("project", "bad.md", reason="invalid_utf8"),
        RuleCandidate("project", "conditional.md", reason="frontmatter"),
        RuleCandidate("project", "ok.md", "常驻"),
    ]
    assert (rules / "conditional.md").read_text(encoding="utf-8") == text


@pytest.mark.parametrize("file_link", [False, True], ids=["directories", "with-file-symlink"])
def test_discovery_and_merge_links_stay_inside_rules(
    discovery_root: Path, monkeypatch: pytest.MonkeyPatch, file_link: bool
) -> None:
    rules = discovery_root / ".heagent/rules"
    outside = discovery_root / "outside"
    _write(outside / "secret.md", "根外")
    _write(rules / "ok.md", "正常")
    if file_link:
        try:
            (rules / "escaped.md").symlink_to(outside / "secret.md")
        except OSError as exc:
            if sys.platform == "win32" and exc.winerror == 1314:
                pytest.skip("当前 Windows 用户没有创建文件符号链接的权限")
            raise
    _link_directory(rules / "escaped-dir", outside)
    _link_directory(rules / "loop", rules)
    read_text = Path.read_text

    def guard(path: Path, *, encoding: str) -> str:
        assert path.resolve().is_relative_to(rules.resolve())
        return read_text(path, encoding=encoding)

    monkeypatch.setattr(Path, "read_text", guard)
    expected = [
        RuleCandidate("project", "escaped-dir", reason="outside_root"),
        RuleCandidate("project", "loop", reason="cycle"),
        RuleCandidate("project", "ok.md", "正常"),
    ]
    if file_link:
        expected.insert(1, RuleCandidate("project", "escaped.md", reason="outside_root"))
    candidates = discover_rules(discovery_root, Settings.model_construct())
    assert candidates == expected
    merged = merge_rules(candidates)
    assert merged.rules == (RuleCandidate("project", "ok.md", "正常"),)
    assert merged.skipped == tuple(expected[:-1])


@pytest.mark.parametrize("component", [".heagent", ".heagent/rules", "system"])
def test_discovery_rejects_redirected_root(discovery_root: Path, component: str) -> None:
    outside = discovery_root.parent / "outside"
    _write(outside / "rules/secret.md", "根外")
    link = discovery_root.parent / "home/rules" if component == "system" else discovery_root / component
    link.parent.mkdir(parents=True, exist_ok=True)
    _link_directory(link, outside if component == ".heagent" else outside / "rules")
    assert discover_rules(discovery_root, Settings.model_construct(context_rules_system_enabled=True)) == []


def test_merge_uses_full_relative_paths_independent_of_scan_order(merge_root: Path) -> None:
    project = merge_root / ".heagent/rules"
    system = merge_root.parent / "home/rules"
    _write(system / "git.md", "系统")
    _write(system / "sub/git.md", "子目录")
    _write(project / "git.md", "项目")
    _write(project / "a/git.md", "另一目录")
    candidates = discover_rules(merge_root, Settings.model_construct(context_rules_system_enabled=True))
    merged = merge_rules(candidates)
    assert merged == merge_rules(reversed(candidates))
    assert merged.rules == (
        RuleCandidate("project", "a/git.md", "另一目录"),
        RuleCandidate("project", "git.md", "项目"),
        RuleCandidate("system", "sub/git.md", "子目录"),
    )
    assert merged.skipped == (RuleCandidate("system", "git.md", reason="shadowed"),)


def test_merge_invalid_project_still_shadows_system(merge_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    project = merge_root / ".heagent/rules"
    system = merge_root.parent / "home/rules"
    _write(project / "ok.md", "正常")
    _write(system / "system.md", "保留")
    for name in ("bad.md", "locked.md", "conditional.md"):
        _write(system / name, "禁止回退")
    (project / "bad.md").write_bytes(b"\xff")
    _write(project / "conditional.md", "---\npaths: ['**']\n---\n条件正文")
    _write(project / "locked.md", "不可读")
    read_text = Path.read_text

    def read(path: Path, *, encoding: str) -> str:
        if path == project / "locked.md":
            raise PermissionError(str(path))
        return read_text(path, encoding=encoding)

    monkeypatch.setattr(Path, "read_text", read)
    candidates = discover_rules(merge_root, Settings.model_construct(context_rules_system_enabled=True))
    merged = merge_rules(candidates)
    assert merged.rules == (RuleCandidate("project", "ok.md", "正常"), RuleCandidate("system", "system.md", "保留"))
    assert merged.skipped == (
        RuleCandidate("project", "bad.md", reason="invalid_utf8"),
        RuleCandidate("system", "bad.md", reason="shadowed"),
        RuleCandidate("project", "conditional.md", reason="frontmatter"),
        RuleCandidate("system", "conditional.md", reason="shadowed"),
        RuleCandidate("project", "locked.md", reason="unreadable"),
        RuleCandidate("system", "locked.md", reason="shadowed"),
    )


def test_merge_isolates_unreadable_directory_and_link_loop(merge_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    rules = merge_root / ".heagent/rules"
    _write(rules / "private/secret.md", "不可见")
    _write(rules / "loop.md", "循环")
    _write(rules / "sub/ok.md", "正常")
    iterdir, resolve = Path.iterdir, Path.resolve

    def list_directory(path: Path) -> Iterator[Path]:
        if path == rules / "private":
            raise PermissionError(str(path))
        return iterdir(path)

    def resolve_path(path: Path, strict: bool = False) -> Path:
        if path == rules / "loop.md":
            raise OSError(errno.ELOOP, str(path))
        return resolve(path, strict=strict)

    monkeypatch.setattr(Path, "iterdir", list_directory)
    monkeypatch.setattr(Path, "resolve", resolve_path)
    merged = merge_rules(discover_rules(merge_root, Settings.model_construct()))
    assert merged.rules == (RuleCandidate("project", "sub/ok.md", "正常"),)
    assert merged.skipped == (
        RuleCandidate("project", "loop.md", reason="cycle"),
        RuleCandidate("project", "private", reason="unreadable"),
    )
