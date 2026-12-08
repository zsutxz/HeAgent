"""``RunStore.delete`` 的 run_id 形状守卫（A88，2026-12-08 代码审查）。

背景：``delete`` / ``_retire_run`` 用 ``<base>/<run_id>.json`` 朴素拼路径、不校验
``RUN_ID_PATTERN``，而当时 ``grep 'run_store\\.delete' src`` 零命中（无生产调用方）。
一旦有人把它接到 HTTP / WS 删除面，``../x`` 这类 run_id 会越过数据根去 unlink 别人的文件。

判据分两半：

* 显式删除面（:meth:`RunStore.delete`）：名字不合形状即 ``ValueError``，盘面一个字节不动；
* 后台清理面（:meth:`RunStore.prune`）：盘上的脏文件名既不崩、也不被拼成路径「猜着删」，
  与此同时同批的合法过期记录照常回收。
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from heagent.engine.context import RunContext
from heagent.engine.store import RunStore


def _file_state(root: Path) -> dict[str, bytes]:
    """目录里每个文件的「名字 → 内容」快照（盘面不变 = 这份快照逐字相等）。"""
    return {path.name: path.read_bytes() for path in sorted(root.iterdir()) if path.is_file()}


@pytest.mark.parametrize(
    "bad_run_id",
    [
        "../escape",  # 越界
        "a/b",  # 分隔符
        "..",  # 目录自身
        ".",  # 目录自身
        "",  # 空名
        "-leading-dash",  # 首字符不合法
        "x" * 129,  # 超长（上界 128）
        "name.with.dot",  # 会被当成另一个后缀
        "中文名",  # 非 ASCII
    ],
)
async def test_delete_rejects_run_ids_that_are_not_file_name_safe(tmp_path: Path, bad_run_id: str) -> None:
    store = RunStore(base_dir=str(tmp_path / "runs"))
    with pytest.raises(ValueError, match="does not match"):
        await store.delete(bad_run_id)


async def test_a_traversal_id_leaves_the_disk_untouched(tmp_path: Path) -> None:
    """``../escape`` 指向的 base 外文件必须原样保留，且 runs/ 目录内容零变化。"""
    runs = tmp_path / "runs"
    runs.mkdir()
    outside = tmp_path / "escape.json"
    outside.write_text("keep me", encoding="utf-8")
    before = _file_state(runs)

    store = RunStore(base_dir=str(runs))
    with pytest.raises(ValueError):
        await store.delete("../escape")

    assert outside.read_text(encoding="utf-8") == "keep me"
    assert _file_state(runs) == before


async def test_prune_skips_records_whose_names_are_not_run_ids(tmp_path: Path) -> None:
    """盘上脏名记录不参与回收（不猜路径），同批的合法过期记录照常删除。"""
    runs = tmp_path / "runs"
    runs.mkdir()
    store = RunStore(base_dir=str(runs))
    ctx = RunContext()
    await store.start(ctx, prompt="p")

    dirty = runs / "weird.name.json"
    dirty.write_text("{}", encoding="utf-8")
    old = time.time() - 3 * 86_400
    os.utime(dirty, (old, old))
    os.utime(runs / f"{ctx.run_id}.json", (old, old))

    deleted = await store.prune(retention_days=1)

    assert deleted >= 1
    assert not (runs / f"{ctx.run_id}.json").exists()
    assert dirty.read_text(encoding="utf-8") == "{}"
