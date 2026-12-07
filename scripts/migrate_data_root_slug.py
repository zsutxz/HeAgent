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
- 两边都有的**同名符号链接目录** ⇒ 不穿透（与 ``_prune_empty`` 同一立场），落 ``[keep]``；
- ``*.lock`` **不是数据**（advisory 锁随进程退出即失效，启动时会重建）⇒ 实迁时清掉，免得旧目录只剩锁
  文件而永远非空。清锁走 ``persist.retire_lock``（**先非阻塞拿锁**），拿不到即「还有进程在用」⇒
  整批拒绝搬迁、退出码 2；
- 搬完删空目录（只删空），非空的留下——里面就是 ``[keep]`` 的冲突项；
- 源 = ``projects/`` 下**本工作区历史代 slug** 目录，逐代全部参与（``workspace.historical_project_slugs``，
  新→旧逐字复刻当时代码）；不用前缀/模糊匹配——那会把别的项目的目录认成本项目的。

幂等：搬完再跑一遍没有可搬项。退出码：``0`` = 没有冲突；``2`` = 需要人工介入（搬完但仍有同名文件
并存 / 旧数据根里还有被持有的锁因而整批未搬）。

**跑之前请停掉所有 heagent 进程**：锁探测只覆盖「此刻正在跑 run」的进程——``<run_id>.run.lock``
只在整个 run 期间被持有，一个活着但空闲的旧版进程不持任何锁，挡不住。搬走它正在写的目录会数据分裂。
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from heagent.pub.persist import retire_lock
from heagent.pub.workspace import WorkspacePaths

_LOCK_SUFFIX = ".lock"


def _merge_pairs(
    source: Path, target: Path, moves: list[tuple[Path, Path]], conflicts: list[tuple[Path, Path]]
) -> None:
    """递归决定 ``source`` 下每个条目：整块搬 / 深入比 / 留着报冲突。

    两侧都不穿透符号链接（与 ``_prune_empty`` 同一立场）：``source`` 侧是链接就整块搬（搬链接本身，
    不跟随）；``target`` 侧是链接目录时不往里递归——那会把旧数据搬进**链接目标**，而目标不在本项目
    的数据面里。撞上就落 ``conflicts``，交给人看。
    """
    for entry in sorted(source.iterdir()):
        if entry.name.endswith(_LOCK_SUFFIX):
            continue  # 锁不是数据，实迁时统一清
        destination = target / entry.name
        if not (destination.exists() or destination.is_symlink()):
            moves.append((entry, destination))
        elif (
            entry.is_dir()
            and not entry.is_symlink()
            and destination.is_dir()
            and not destination.is_symlink()
        ):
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


def _keep_nothing() -> bool:
    """``retire_lock`` 的判定回调：锁文件本身没有「该不该留」的语义，能持锁就证明可以删。"""
    return True


def _drop_locks(roots: list[Path]) -> tuple[int, list[Path]]:
    """清掉旧数据根里的锁文件，返回（清掉的个数, 仍被持有的那些）。

    逐把经 ``persist.retire_lock`` 回收：**先非阻塞拿锁**、拿到才 ``unlink``。这是项目里回收锁文件
    的唯一合法形态（``atomic_write_text`` 的注释 / ``reap_dangling_locks`` / ``RunStore.prune`` 同
    口径）——直接 ``unlink`` 会让「持有者仍锁着旧 inode」与「下一个执行者 open 出同路径新文件」同时
    成立，互斥当场失效，而且失效在最糟的时刻（有 run 正在跑）。

    **局限（如实记录，不是已解决）**：advisory 锁只覆盖**持有期**——``<run_id>.run.lock`` 只在整次
    run 期间被持有，一个活着但空闲的旧版进程不持任何锁。所以本函数只能挡住「此刻正在写数据」，
    挡不住「进程还在但没在跑」；后者靠调用方在 ``--apply`` 前停进程。
    """
    dropped = 0
    busy: list[Path] = []
    for root in roots:
        for lock in sorted(root.rglob(f"*{_LOCK_SUFFIX}")):
            if not lock.is_file():
                continue
            if lock.is_symlink():
                # 与项目其它 GC 同一立场（沙箱会话目录 / 编辑快照 / 孤儿锁回收）：符号链接一律不动、
                # 绝不穿透——删链接会误伤「别人的」锁，跟随链接还会锁到、删到目标。
                print(f"[skip] 符号链接不处理：{lock}")
                continue
            try:
                # 拿不到锁（``timeout=0``）⇒ retire_lock 抛 OSError，按「这把锁有主」收口。
                retired = retire_lock(lock, _keep_nothing)
            except OSError:
                busy.append(lock)
                continue
            if retired:
                dropped += 1
            else:
                busy.append(lock)
    return dropped, busy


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
    # 任何一把锁仍被持有 ⇒ **整批不搬**：那说明还有进程在用旧数据根，搬走它正在写的东西会数据分裂。
    dropped, busy = _drop_locks(sources)
    if busy:
        listed = "\n  ".join(str(lock) for lock in busy)
        print(
            f"[refuse] {len(busy)} 个锁文件仍被持有，旧数据根可能还有进程在用：\n  {listed}\n"
            "先把所有 heagent 进程停掉再重跑"
            "（宿主 PowerShell：Get-CimInstance Win32_Process |"
            " Where-Object CommandLine -match heagent）。",
            file=sys.stderr,
        )
        return 2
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
