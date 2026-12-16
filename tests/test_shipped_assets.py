"""从 Git 索引确定交付范围，避免未入库的页面或技能资源掩盖缺失。"""

from __future__ import annotations

import re
import shutil
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml

from heagent.goal.application import validate_goal_workflow
from heagent.goal.doctor import diagnose_workflow
from heagent.goal.workflow_loader import read_workflow, workflow_revision
from heagent.skills.skill_packages import SkillCatalog, SkillResolver
from tests.helpers_goal_audit import git

ROOT = Path(__file__).resolve().parents[1]
SKILLS = Path(".heagent/skills")


@pytest.fixture(scope="module")
def tracked_files() -> set[str]:
    """保留 Git 的路径大小写和斜杠，Windows 也能发现 Linux 上的路径错误。"""
    data = git("-c", f"safe.directory={ROOT.as_posix()}", "ls-files", "-z", cwd=ROOT)
    return set(data.decode("utf-8").split("\0")) - {""}


def _nav_pages(node: object) -> Iterator[str]:
    if isinstance(node, dict):
        yield from _nav_pages(list(node.values()))
    elif isinstance(node, list):
        for child in node:
            yield from _nav_pages(child)
    elif isinstance(node, str):
        link = urlsplit(node)
        if not link.scheme and not link.netloc and link.path and not link.path.startswith("/"):
            yield link.path
    else:
        pytest.fail(f"mkdocs.yml 导航项无法解析：{node!r}")


def test_mkdocs_navigation_uses_tracked_pages(tracked_files: set[str]) -> None:
    """仅解析导航和文档根，版本号等字段的 !ENV 由 MkDocs 在构建时处理。"""

    class Loader(yaml.SafeLoader):
        pass

    Loader.add_constructor("!ENV", lambda loader, node: loader.construct_sequence(node)[-1])
    loader = Loader((ROOT / "mkdocs.yml").read_text(encoding="utf-8"))
    try:
        config = loader.get_single_data()
    finally:
        loader.dispose()
    pages = {(Path(config.get("docs_dir", "docs")) / page).as_posix() for page in _nav_pages(config["nav"])}
    assert pages, "mkdocs.yml 没有本地导航页"
    missing = sorted(page for page in pages if page not in tracked_files or not (ROOT / page).is_file())
    assert not missing, f"mkdocs.yml 导航页缺失或未入库，请提交页面或移除引用：{missing}"


@pytest.fixture()
def shipped_skills(tracked_files: set[str], tmp_path: Path) -> SkillResolver:
    """只复制已入库资源，保留随包发布的元数据，排除本机生成的文件。"""
    for name in tracked_files:
        path = Path(name)
        if path.is_relative_to(SKILLS):
            target = tmp_path / path.relative_to(SKILLS)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / path, target)
    return SkillResolver(SkillCatalog([str(tmp_path)]).scan())


def test_shipped_workflow_packages_pass_catalog_loader_and_doctor(shipped_skills: SkillResolver) -> None:
    """自足包 he-loop 可按规范名和短名加载。he-goal 的角色依赖由用户另装。"""
    package = shipped_skills.resolve("he-loop")
    assert shipped_skills.resolve("loop") is package
    workflow = read_workflow(package, "workflow.md")
    validate_goal_workflow(workflow)
    assert len(workflow.steps) >= 3
    assert all(not step.role for step in workflow.steps)
    report = diagnose_workflow(workflow, package, shipped_skills.resolve)
    assert report.ok and not report.problems


def test_shipped_packages_cover_both_revision_paths(shipped_skills: SkillResolver) -> None:
    """he-loop 使用派生摘要，he-goal 使用声明版本。"""
    package = shipped_skills.resolve("he-loop")
    workflow = read_workflow(package, "workflow.md")
    revision = workflow_revision(package, workflow)
    assert workflow.revision == ""
    assert re.fullmatch(r"[0-9a-f]{16}", revision), revision

    package = shipped_skills.resolve("he-goal")
    workflow = read_workflow(package, "workflow.md")
    revision = workflow_revision(package, workflow)
    assert workflow.revision != "" and revision == workflow.revision
