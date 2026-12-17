"""从 Git 索引确定交付范围，避免未入库的页面掩盖缺失。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml

from tests.helpers_goal_audit import git

ROOT = Path(__file__).resolve().parents[1]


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
