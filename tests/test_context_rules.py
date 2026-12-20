"""E89 规则发现、合并、常驻注入及原上下文兼容性。"""

from __future__ import annotations

import errno
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from heagent.agent.system_prompt import build_system_prompt
from heagent.config import Settings
from heagent.context.loader import collect_context_files, load_context_files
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


@pytest.fixture
def prompt_root(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    with _rule_project(monkeypatch, "89.3") as project:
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


def _prompt(project: Path, settings: Settings) -> str | None:
    return build_system_prompt(
        None, "请求", soul=None, context_dir=str(project), skills=None, facts=None, profile=None, settings=settings
    )


def test_prompt_refreshes_rules_and_keeps_workspace_boundary(prompt_root: Path) -> None:
    work = prompt_root / "sub"
    work.mkdir()
    _write(prompt_root / "AGENTS.md", "上层")
    _write(prompt_root / ".heagent/rules/outside.md", "其他工作区")
    _write(work / "CLAUDE.md", "近端")
    settings = Settings.model_construct(context_rules_system_enabled=True)
    original = "## AGENTS.md\n\n上层\n\n---\n\n## sub/CLAUDE.md\n\n近端"
    before = f"<project-context>\n{original}\n</project-context>"
    assert _prompt(work, settings) == before
    (work / ".heagent/rules").mkdir(parents=True)
    assert _prompt(work, settings) == before

    system = prompt_root.parent / "home/rules/z.md"
    project = work / ".heagent/rules/a.md"
    _write(system, "通用")
    _write(project, "第一版")
    _write(project.parent / "conditional.md", "---\npaths: [a]\n---\n条件")
    expected = (
        "<project-context>\n## system rules/z.md\n\n通用\n\n---\n\n"
        f"## project rules/a.md\n\n第一版\n\n---\n\n{original}\n</project-context>"
    )
    assert _prompt(work, settings) == expected
    _write(project, "第二版")
    assert _prompt(work, settings) == expected.replace("第一版", "第二版")
    disabled = Settings.model_construct(context_files_enabled=False, context_rules_system_enabled=True)
    assert _prompt(work, disabled) is None
    project.unlink()
    assert _prompt(work, Settings.model_construct()) == before
    system.unlink()
    assert _prompt(work, settings) == before


def test_prompt_budget_includes_separator_and_gives_project_first_choice(prompt_root: Path) -> None:
    _write(prompt_root / "AGENTS.md", "原文")
    _write(prompt_root / ".heagent/rules/a.md", "中文")
    _write(prompt_root.parent / "home/rules/a.md", "已遮蔽")
    _write(prompt_root.parent / "home/rules/b.md", "同行")
    original = "## AGENTS.md\n\n原文"
    project = "## project rules/a.md\n\n中文"
    expected = f"{project}\n\n---\n\n{original}"
    limit = len(expected.encode())
    settings = Settings.model_construct(context_rules_system_enabled=True, context_files_max_bytes=limit)
    assert _prompt(prompt_root, settings) == f"<project-context>\n{expected}\n</project-context>"
    bundle = collect_context_files(str(prompt_root), settings=settings)
    assert bundle.render() == expected
    assert bundle.bytes_used == limit
    assert bundle.rule_budget.loaded == (RuleCandidate("project", "a.md"),)
    assert bundle.rule_budget.skipped == (
        RuleCandidate("system", "a.md", reason="shadowed"),
        RuleCandidate("system", "b.md", reason="over_budget"),
    )
    # 系统标题恰好少一字节，项目版放不下时余量仍可装入系统版。
    smaller = collect_context_files(str(prompt_root), settings=settings, max_bytes=limit - 1)
    assert smaller.render() == f"## system rules/b.md\n\n同行\n\n---\n\n{original}"
    assert smaller.bytes_used == limit - 1
    assert RuleCandidate("project", "a.md", reason="over_budget") in smaller.rule_budget.skipped
    no_separator = collect_context_files(
        str(prompt_root), settings=settings, max_bytes=len((project + original).encode())
    )
    assert no_separator.render() == original


def test_prompt_rule_only_skips_oversized_rule_whole(prompt_root: Path, caplog: pytest.LogCaptureFixture) -> None:
    _write(prompt_root / ".heagent/rules/a.md", "大" * 2000)
    _write(prompt_root / ".heagent/rules/b.md", "小")
    expected = "## project rules/b.md\n\n小"
    bundle = collect_context_files(str(prompt_root), max_bytes=1500)
    assert not bundle.empty
    assert bundle.render() == expected
    assert bundle.bytes_used == len(expected.encode())
    assert bundle.truncated
    assert bundle.rule_budget.skipped == (RuleCandidate("project", "a.md", reason="over_budget"),)
    assert "omitted=[] truncated=[]" not in caplog.text
    assert load_context_files(str(prompt_root), max_bytes=len(expected.encode()) - 1) is None


def test_prompt_existing_sections_and_omission_note_respect_budget(prompt_root: Path) -> None:
    _write(prompt_root / "AGENTS.md", "甲")
    _write(prompt_root / "CLAUDE.md", "乙")
    _write(prompt_root / ".heagent/rules/a.md", "规则")
    near = "## CLAUDE.md\n\n乙"
    limit = len(("## AGENTS.md\n\n甲" + near).encode())
    bundle = collect_context_files(str(prompt_root), max_bytes=limit)
    assert bundle.render() == near
    assert bundle.omitted == ["AGENTS.md"]
    assert bundle.bytes_used <= limit

    # 省略说明能放下但会挤掉规则，不能在选完规则后再附加说明。
    _write(prompt_root / "AGENTS.md", "甲" * 1000)
    _write(prompt_root / ".heagent/rules/a.md", "R" * 100)
    bundle = collect_context_files(str(prompt_root), max_bytes=200)
    assert bundle.omitted_note
    assert bundle.render() == f"{near}\n\n---\n\n{bundle.omitted_note}"
    assert bundle.rule_budget.skipped == (RuleCandidate("project", "a.md", reason="over_budget"),)
    assert bundle.bytes_used <= 200


def test_prompt_skips_context_when_even_the_header_would_be_truncated(
    prompt_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # 模拟多级中文目录，不依赖 Windows 的长路径开关。
    label = "/".join(["目" * 65] * 6 + ["AGENTS.md"])
    monkeypatch.setattr("heagent.context.loader._label", lambda *_args: label)
    _write(prompt_root / "AGENTS.md", "正文" * 1000)
    _write(prompt_root / ".heagent/rules/r.md", "R")
    bundle = collect_context_files(str(prompt_root), max_bytes=1024)
    assert bundle.bytes_used <= 1024
    assert bundle.files == []
    assert bundle.omitted == [label]
    assert bundle.render() == "## project rules/r.md\n\nR"


def test_prompt_isolates_non_utf8_rule_names(prompt_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # POSIX 的非法文件名字节会被 surrogateescape 保留为代理字符。
    candidates = [
        RuleCandidate("project", "sub/\udcff.md", "不能注入"),
        RuleCandidate("project", "sub/\udcfe.md", reason="unreadable"),
        RuleCandidate("project", "正常.md", "保留"),
    ]
    monkeypatch.setattr("heagent.context.loader.discover_rules", lambda *_args: candidates)
    expected = "## project rules/正常.md\n\n保留"
    assert _prompt(prompt_root, Settings.model_construct()) == f"<project-context>\n{expected}\n</project-context>"
    bundle = collect_context_files(str(prompt_root))
    assert bundle.bytes_used == len(expected.encode())
    assert bundle.rule_budget.loaded == (RuleCandidate("project", "正常.md"),)
    assert bundle.rule_budget.skipped == (
        RuleCandidate("project", r"sub/\udcfe.md", reason="unreadable"),
        RuleCandidate("project", r"sub/\udcff.md", reason="invalid_path"),
    )
    for item in (*bundle.rule_budget.loaded, *bundle.rule_budget.skipped):
        assert item.relative_path.encode("utf-8")
        assert item.content is None
