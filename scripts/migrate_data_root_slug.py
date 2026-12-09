"""一次性迁移：旧 slug 数据根 → 当前 slug 数据根（``project_slug`` 换规则之后用）。

用法::

    python scripts/migrate_data_root_slug.py <workspace-root>          # dry-run（默认，只打印计划）
    python scripts/migrate_data_root_slug.py <workspace-root> --apply  # 实迁

为什么需要它：``data_root`` = ``<数据家根>/projects/<slug>/`` 是数据根类运行态的**唯一**落点（sessions /
user / ledger / checkpoints / console / backups…；runs / cron / memory 自 2026-12-09 起落项目声明区），而 slug 是
工作区根的纯函数。slug 规则一改，
旧目录立刻变成没人读的死数据——不会报错，表现只是「记忆清空、定时任务消失、幂等账本重置」。

**合并口径（并集，永不覆盖）**——脚本不做「哪一份是当前数据」这种判断，因此可以放心先跑 dry-run 再跑
``--apply``，也不需要人工选边：

- 目标没有的条目 ⇒ 整块搬过去（目录连内容一起 rename，不复制）；
- 两边都有的**同名目录** ⇒ 继续往里比，逐文件决定（``sessions/`` / ``runs/`` 天然并集，文件不会撞名）；
- 两边都有的**同名文件** ⇒ 一律不动，报成 ``[keep]``：``memory/MEMORY.md``、``cron/jobs.json``、
  ``console/audit.jsonl`` 这类是「同一份逻辑数据的两个版本」，合成哪一份都是改历史，留给人决定；
- 两边都有的**同名符号链接 / NTFS junction 目录** ⇒ 不穿透（与 ``_prune_empty`` 同一立场），落 ``[keep]``；
  旧数据根本身是链接 / junction 的整目录跳过（搬它会动链接目标里的数据，数据面外）；
- ``*.lock`` **不是数据**（advisory 锁随进程退出即失效，启动时会重建）⇒ 实迁时清掉，免得旧目录只剩锁
  文件而永远非空。清锁走 ``persist.retire_lock``（**先非阻塞拿锁**）：拿不到（有主）即「还有进程在用」
  ⇒ 整批拒绝搬迁、退出码 2；锁在 open→lock 窗口内消失或被换掉（``retire_lock`` 返回 False）同样整批
  拒绝，但文案按成因分开（不是「仍被持有」，重跑即可）；
- 搬完删空目录（只删空），非空的留下——里面就是 ``[keep]`` 的冲突项；
- 旧数据根里的 ``runs`` / ``cron`` / ``memory`` **不进数据根**：这三项自 2026-12-09 起随项目走、落项目
  声明区 ``<root>/.heagent/``，所以脚本把它们直接搬到那里（同一套并集 / ``[keep]`` / 锁口径）。搬进数据根
  等于搬进没人读的位置，``heagent doctor`` 还会把它报成残留（``doctor.legacy_runtime_state``）；
- 源 = ``projects/`` 下**本工作区历史代 slug** 目录，逐代全部参与（``workspace.historical_project_slugs``，
  新→旧逐字复刻当时代码）；不用前缀/模糊匹配——那会把别的项目的目录认成本项目的。

幂等：搬完再跑一遍没有可搬项。退出码：``0`` = 没有冲突；``2`` = 需要人工介入（搬完但仍有同名文件
并存 / 旧数据根里还有被持有的锁因而整批未搬）。

**跑之前请停掉所有 heagent 进程**：锁探测只覆盖「此刻正在跑 run」的进程——``<run_id>.run.lock``
只在整个 run 期间被持有，一个活着但空闲的旧版进程不持任何锁，挡不住。搬走它正在写的目录会数据分裂。
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

from heagent.pub.persist import retire_lock
from heagent.pub.workspace import WorkspacePaths

_LOCK_SUFFIX = ".lock"

#: 随项目走的三项运行态（2026-12-09 起落项目声明区 ``<root>/.heagent/``）：旧数据根里的同名目录要搬到
#: 那里，**不能**并进当前数据根——数据根已不再读它们。
_DECLARATION_BOUND = ("runs", "cron", "memory")

#: NTFS junction 探测（``Path.is_symlink()`` 不认 junction；``os.path.isjunction`` 3.12 起才有，
#: 3.11 上一律视作非 junction，行为同旧版）。
_HAS_ISJUNCTION = hasattr(os.path, "isjunction")


def _is_junction(path: Path) -> bool:
    return _HAS_ISJUNCTION and path.is_dir() and os.path.isjunction(path)


def _merge_pairs(
    source: Path,
    target: Path,
    moves: list[tuple[Path, Path]],
    conflicts: list[tuple[Path, Path]],
    planned: dict[Path, Path],
    *,
    names: frozenset[str] | None = None,
    exclude: frozenset[str] = frozenset(),
) -> None:
    """递归决定 ``source`` 下每个条目：整块搬 / 深入比 / 留着报冲突。

    ``names`` / ``exclude`` 只筛**顶层**条目（``names=None`` = 不限定、``exclude`` 缺省不放逐）：调用方据此
    把 ``runs`` / ``cron`` / ``memory`` 单独路由到项目声明区，其余照旧进数据根。用 ``exclude`` 而不是
    「先枚举出其余名字」是为了只 iterdir 一次、不给枚举与搬迁之间的窗口留漏搬面。递归内部不筛——子条目
    一律跟着父条目的目的地走。

    ``planned`` 是「计划终态里目的地 → 来源」的登记表（整块搬的目录连整棵子树一起登记）：多代旧
    数据根并存时，后一代撞上**前一代已计划整块搬**的同名目录 ⇒ 不再整块搬，往「计划终态」里逐文件
    并（同名文件落 ``[keep]``、子目录继续往里比）。不登记就会复现 H1：后一代同名目录的整块搬在
    apply 时被整体跳过、独有文件静默滞留旧根、退出 0 假成功。

    两侧都不穿透符号链接与 NTFS junction（与 ``_prune_empty`` 同一立场）：``source`` 侧是链接就整块
    搬（搬链接本身，不跟随）；``target`` 侧是链接 / junction 目录时不往里递归——那会把旧数据搬进
    **链接目标**，而目标不在本项目的数据面里。撞上就落 ``conflicts``，交给人看。
    """
    for entry in sorted(source.iterdir()):
        if (names is not None and entry.name not in names) or entry.name in exclude:
            continue
        if entry.name.endswith(_LOCK_SUFFIX):
            continue  # 锁不是数据，实迁时统一清
        destination = target / entry.name
        owner = planned.get(destination)
        if owner is not None:
            # 目的地已被前一代的计划占用：目录对目录继续往里比；其余形态（文件对文件、类型不对）留给人。
            if owner.is_dir() and entry.is_dir():
                _merge_pairs(entry, destination, moves, conflicts, planned)
            else:
                conflicts.append((entry, destination))
            continue
        if not (destination.exists() or destination.is_symlink() or _is_junction(destination)):
            moves.append((entry, destination))
            planned[destination] = entry
            if entry.is_dir() and not entry.is_symlink() and not _is_junction(entry):
                for child in entry.rglob("*"):
                    planned[destination / child.relative_to(entry)] = child
        elif (
            entry.is_dir()
            and not entry.is_symlink()
            and not _is_junction(entry)
            and destination.is_dir()
            and not destination.is_symlink()
            and not _is_junction(destination)
        ):
            _merge_pairs(entry, destination, moves, conflicts, planned)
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


def _drop_locks(roots: list[Path]) -> tuple[int, list[Path], list[Path]]:
    """清掉旧数据根里的锁文件，返回（清掉的个数, 仍被持有的, 状态不明的）。

    逐把经 ``persist.retire_lock`` 回收：**先非阻塞拿锁**、拿到才 ``unlink``。这是项目里回收锁文件
    的唯一合法形态（``atomic_write_text`` 的注释 / ``reap_dangling_locks`` / ``RunStore.prune`` 同
    口径）——直接 ``unlink`` 会让「持有者仍锁着旧 inode」与「下一个执行者 open 出同路径新文件」同时
    成立，互斥当场失效，而且失效在最糟的时刻（有 run 正在跑）。

    两类回收失败如实分开：``OSError`` = **仍被持有**（还有进程在用，必须停进程）；``False`` = **状态
    不明**（open→lock 窗口内消失或被换掉——不是有主，成因无法确认，重跑即可）。都整批拒绝，但文案
    按成因分开写，不再一律报「仍被持有」（2026-12-08 审查 L2）。

    **局限（如实记录，不是已解决）**：advisory 锁只覆盖**持有期**——``<run_id>.run.lock`` 只在整次
    run 期间被持有，一个活着但空闲的旧版进程不持任何锁。所以本函数只能挡住「此刻正在写数据」，
    挡不住「进程还在但没在跑」；后者靠调用方在 ``--apply`` 前停进程。
    """
    dropped = 0
    held: list[Path] = []
    unclear: list[Path] = []
    for root in roots:
        for lock in sorted(root.rglob(f"*{_LOCK_SUFFIX}")):
            if not lock.is_file():
                continue
            if lock.is_symlink() or _is_junction(lock):
                # 与项目其它 GC 同一立场（沙箱会话目录 / 编辑快照 / 孤儿锁回收）：符号链接 / junction
                # 一律不动、绝不穿透——删链接会误伤「别人的」锁，跟随链接还会锁到、删到目标。
                print(f"[skip] 符号链接 / junction 不处理：{lock}")
                continue
            try:
                # 拿不到锁（``timeout=0``）⇒ retire_lock 抛 OSError，按「这把锁有主」收口。
                retired = retire_lock(lock, _keep_nothing)
            except OSError:
                held.append(lock)
                continue
            if retired:
                dropped += 1
            else:
                unclear.append(lock)
    return dropped, held, unclear


def _prune_empty(roots: list[Path]) -> None:
    """把搬空的目录删掉（只删空目录；非空的是 ``[keep]`` 冲突项，留着）。"""
    for root in roots:
        for path in sorted(root.rglob("*"), key=lambda item: len(item.parts), reverse=True):
            if path.is_dir() and not path.is_symlink() and not _is_junction(path) and not any(path.iterdir()):
                path.rmdir()
        if root.is_dir() and not _is_junction(root) and not any(root.iterdir()):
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
    sources = []
    for path in paths.historical_data_roots:
        if not path.is_dir():
            continue
        if _is_junction(path):
            # 旧数据根本身是 junction：搬它会动链接目标里的数据（数据面外），整目录跳过。
            print(f"[skip] junction 不处理：{path}")
            continue
        sources.append(path)
    if not sources:
        print(f"[skip] 没有旧 slug 数据根；当前数据根 = {target}")
        return 0

    for source in sources:
        if target == source or source in target.parents:
            print(f"[refuse] 目标数据根套在旧数据根里面，拒绝迁移：{source}", file=sys.stderr)
            return 2

    moves: list[tuple[Path, Path]] = []
    conflicts: list[tuple[Path, Path]] = []
    planned: dict[Path, Path] = {}
    declaration = paths.state_dir
    declaration_names = frozenset(_DECLARATION_BOUND)
    for source in sources:
        print(f"[scan] 旧数据根 {source}")
        _merge_pairs(source, declaration, moves, conflicts, planned, names=declaration_names)
        _merge_pairs(source, target, moves, conflicts, planned, exclude=declaration_names)

    for entry, destination in moves:
        print(f"[{'move' if args.apply else 'dry'}] {entry} -> {destination}")
    # 冲突项单独成行：这是唯一需要人看一眼的地方（两份同名文件并存，脚本不替你选）。
    for entry, _destination in conflicts:
        print(f"[keep] 两边都有，未覆盖：{entry}")
    if not args.apply:
        print(f"[done] dry-run：{len(moves)} 项可搬、{len(conflicts)} 项冲突未处理；加 --apply 实迁（目标 = {target}）")
        return 2 if conflicts else 0

    # 先清锁再搬：锁不是数据，且整块搬目录时它们会跟着进去（搬完再清就得动新数据根，会误伤现役锁）。
    # 任何一把锁仍被持有 ⇒ **整批不搬**：那说明还有进程在用旧数据根，搬走它正在写的东西会数据分裂。
    dropped, held, unclear = _drop_locks(sources)
    if held or unclear:
        reasons: list[str] = []
        if held:
            listed = "\n  ".join(str(lock) for lock in held)
            reasons.append(f"{len(held)} 个锁文件仍被持有，旧数据根可能还有进程在用：\n  {listed}")
        if unclear:
            listed = "\n  ".join(str(lock) for lock in unclear)
            reasons.append(f"{len(unclear)} 个锁文件状态不明（open→lock 窗口内消失或被换掉，重跑即可）：\n  {listed}")
        print(
            "[refuse] 旧数据根里的锁回收未过，整批不搬（0 项已搬）：\n  " + "\n  ".join(reasons) + "\n"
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
