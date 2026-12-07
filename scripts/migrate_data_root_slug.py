"""一次性迁移：旧 slug 数据根 → 当前 slug 数据根（``project_slug`` 换规则之后用）。

用法::

    python scripts/migrate_data_root_slug.py <workspace-root>          # dry-run（默认，只打印计划）
    python scripts/migrate_data_root_slug.py <workspace-root> --apply  # 实迁

为什么需要它：``data_root`` = ``<数据家根>/projects/<slug>/`` 是运行态数据的**唯一**落点（sessions /
memory / user / cron / ledger / console / backups…），而 slug 是工作区根的纯函数。slug 规则一改，
旧目录立刻变成没人读的死数据——不会报错，表现只是「记忆清空、定时任务消失、幂等账本重置」。

**合并口径（并集，永不覆盖）**——脚本不做「哪一份是当前数据」这种判断，因此可以放心先跑 dry-run 再跑
``--apply``，也不需要人工选边：

- 目标没有的条目 ⇒ 整块搬过去（目录连内容一起 rename，不复制）；
- 两边都有的**同名目录** ⇒ 继续往里比，逐文件决定（``sessions/`` / ``runs/`` 天然并集，文件不会撞名）；
- 两边都有的**同名文件** ⇒ 一律不动，报成 ``[keep]``：``memory/MEMORY.md``、``cron/jobs.json``、
  ``console/audit.jsonl`` 这类是「同一份逻辑数据的两个版本」，合成哪一份都是改历史，留给人决定；
- ``*.lock`` **不是数据**（advisory 锁随进程退出即失效，启动时会重建）⇒ 实迁时清掉，免得旧目录只剩锁
  文件而永远非空；
- 搬完删空目录（只删空），非空的留下——里面就是 ``[keep]`` 的冲突项；
- 源 = ``projects/`` 下**本工作区历史代 slug** 目录，逐代全部参与（``workspace.historical_project_slugs``，
  新→旧逐字复刻当时代码）；不用前缀/模糊匹配——那会把别的项目的目录认成本项目的。

幂等：搬完再跑一遍没有可搬项。退出码：``0`` = 没有冲突；``2`` = 搬完但仍有同名文件并存（需人工选）。
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from heagent.pub.workspace import WorkspacePaths

_LOCK_SUFFIX = ".lock"


def _merge_pairs(
    source: Path, target: Path, moves: list[tuple[Path, Path]], conflicts: list[tuple[Path, Path]]
) -> None:
    """递归决定 ``source`` 下每个条目：整块搬 / 深入比 / 留着报冲突。"""
    for entry in sorted(source.iterdir()):
        if entry.name.endswith(_LOCK_SUFFIX):
            continue  # 锁不是数据，实迁时统一清
        destination = target / entry.name
        if not (destination.exists() or destination.is_symlink()):
            moves.append((entry, destination))
        elif entry.is_dir() and not entry.is_symlink() and destination.is_dir():
            _merge_pairs(entry, destination, moves, conflicts)
        else:
            conflicts.append((entry, destination))


def _move(entry: Path, destination: Path) -> bool:
    """搬一项；目标在计划之后被别处创建了就放弃（不覆盖）。返回是否真的搬了。"""
    if destination.exists() or destination.is_symlink():
        return False
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(entry), str(destination))
    return True


def _drop_locks(roots: list[Path]) -> int:
    """清掉旧数据根里的锁文件（不是数据），返回清掉的个数。"""
    dropped = 0
    for root in roots:
        for lock in sorted(root.rglob(f"*{_LOCK_SUFFIX}")):
            if lock.is_file():
                lock.unlink()
                dropped += 1
    return dropped


def _prune_empty(roots: list[Path]) -> None:
    """把搬空的目录删掉（只删空目录；非空的是 ``[keep]`` 冲突项，留着）。"""
    for root in roots:
        for path in sorted(root.rglob("*"), key=lambda item: len(item.parts), reverse=True):
            if path.is_dir() and not path.is_symlink() and not any(path.iterdir()):
                path.rmdir()
        if root.is_dir() and not any(root.iterdir()):
            root.rmdir()


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("workspace_root", type=Path, help="项目根（数据家根下该项目的旧 slug 目录迁出）")
    parser.add_argument("--apply", action="store_true", help="实迁（缺省 dry-run 只打印计划）")
    args = parser.parse_args()

    root = args.workspace_root.expanduser().resolve()
    paths = WorkspacePaths.from_root(root)
    target = paths.data_root
    sources = [path for path in paths.historical_data_roots if path.is_dir()]
    if not sources:
        print(f"[skip] 没有旧 slug 数据根；当前数据根 = {target}")
        return 0

    for source in sources:
        if target == source or source in target.parents:
            print(f"[refuse] 目标数据根套在旧数据根里面，拒绝迁移：{source}", file=sys.stderr)
            return 2

    moves: list[tuple[Path, Path]] = []
    conflicts: list[tuple[Path, Path]] = []
    for source in sources:
        print(f"[scan] 旧数据根 {source}")
        _merge_pairs(source, target, moves, conflicts)

    for entry, destination in moves:
        print(f"[{'move' if args.apply else 'dry'}] {entry} -> {destination}")
    # 冲突项单独成行：这是唯一需要人看一眼的地方（两份同名文件并存，脚本不替你选）。
    for entry, destination in conflicts:
        print(f"[keep] 两边都有，未覆盖：{entry}")
    if not args.apply:
        print(
            f"[done] dry-run：{len(moves)} 项可搬、{len(conflicts)} 项冲突未处理；"
            f"加 --apply 实迁（目标 = {target}）"
        )
        return 2 if conflicts else 0

    # 先清锁再搬：锁不是数据，且整块搬目录时它们会跟着进去（搬完再清就得动新数据根，会误伤现役锁）。
    # 旧代目录里的锁不可能还有持有者——advisory 锁随进程退出即释放，留下的只是文件。
    dropped = _drop_locks(sources)
    moved = sum(1 for entry, destination in moves if _move(entry, destination))
    _prune_empty(sources)
    skipped = len(moves) - moved
    print(f"[done] 已搬 {moved} 项、清掉 {dropped} 个锁文件" + (f"、{skipped} 项因目标已存在跳过" if skipped else ""))
    if conflicts:
        print(
            f"[warn] {len(conflicts)} 项两边都有同名文件，原样留在旧目录（见上面的 [keep] 行）："
            "确认要哪一份后手工删/并，再删空目录",
            file=sys.stderr,
        )
        return 2
    print("[done] 没有冲突，旧数据根已并空")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
