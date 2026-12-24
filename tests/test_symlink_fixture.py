"""共享夹具应保留 os.symlink 的目录描述符语义。"""

import os
from pathlib import Path

import pytest


@pytest.mark.skipif(os.symlink not in os.supports_dir_fd, reason="当前平台不支持 symlink(dir_fd=...)")
def test_symlink_relative_to_dir_fd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    folder = tmp_path / "links"
    folder.mkdir()
    target = folder / "target"
    target.touch()
    fd = os.open(folder, os.O_RDONLY)
    try:
        os.symlink("target", "link", dir_fd=fd)
    finally:
        os.close(fd)

    link = folder / "link"
    assert link.is_symlink()
    assert link.samefile(target)
