"""一次性迁移：项目运行态 ``sessions`` + ``user`` 迁往用户目录数据根（2026-12-05 双根布局裁定）。

用法::

    python scripts/migrate_state_to_userhome.py <workspace-root>          # dry-run（默认，只打印计划）
    python scripts/migrate_state_to_userhome.py <workspace-root> --apply  # 实迁

行为与边界：

- 源 = ``<root>/.heagent`` 下的 ``sessions`` / ``user``；目标 = ``<数据家根>/projects/<slug>/{sessions,user}``
  （数据家根 = ``~/.heagent``，可用环境变量 ``HEAGENT_HOME`` 重定向；slug 推导与 WorkspacePaths 同一函数）。
- ``memory`` 自 2026-12-09 起常驻项目声明区（随项目走，与 runs / cron 同列），**不在本脚本范围**：搬走它
  等于把活数据搬进没人读的位置。
- ``user`` = 项目级用户画像（``USER.md``）：运行期只从数据根读，不迁则画像不再注入。
- 目标已存在**且非空** ⇒ 拒绝并整批退出：先对全部目标预检，任一冲突则一件都不搬（显性失败，
  不做合并——合并语义留给人工），拒绝信息逐项列出被拒与未迁。
- ``*.lock`` 文件不是数据：实迁**前**经 ``persist.retire_lock`` 清掉（先非阻塞拿锁）；任何一把仍被
  持有 ⇒ 整批拒绝、退出码 2（旧布局可能还有进程在用）。其余整目录搬移（``shutil.move`` 保留时间戳）。
- 其余运行态目录（runs/backups/audit/console 等）**不在本脚本范围**：按裁定就地废弃，旧目录由人工清理。
- 脚本只做搬运，不建目录、不写 WorkspacePaths 之外的东西；dry-run 与 --apply 的计划打印逐行一致。
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from heagent.pub.persist import is_link_or_junction, retire_lock
from heagent.pub.workspace import WorkspacePaths

_MOVED = ("sessions", "user")


def _nothing_to_keep() -> bool:
    """``retire_lock`` 的判定回调：锁文件没有「该不该留」的语义，能持锁就证明可以删。"""
    return True


def _drop_locks(plan: list[tuple[Path, Path]]) -> tuple[int, list[Path]]:
    """实迁前清掉源目录里的锁文件（互斥锁不是数据），返回（清掉的个数, 仍被持有的）。

    这是项目里回收锁文件的唯一合法形态（``migrate_data_root_slug`` / ``RunStore.prune`` 同口径）：
    逐把 ``retire_lock``，**先非阻塞拿锁**、拿到才 ``unlink``——搬完再裸 unlink 会带着「持有者锁在
    旧 inode」的现场把目录搬到新根（Windows 上同卷 rename 照样成功，锁被连根端走），裸 unlink 更是
    让互斥当场失效。任何一把仍被持有 ⇒ 调用方整批拒绝（0 个目录已迁）。
    """
    dropped = 0
    held: list[Path] = []
    for src, _dst in plan:
        for lock in sorted(src.rglob("*.lock")):
            if not lock.is_file() or is_link_or_junction(lock):
                continue
            try:
                if retire_lock(lock, _nothing_to_keep):
                    dropped += 1
            except OSError:
                held.append(lock)
    return dropped, held


def _plan(root: Path, paths: WorkspacePaths) -> list[tuple[Path, Path]]:
    """返回 (源, 目标) 搬迁计划；源不存在或纯锁文件时跳过。"""
    items: list[tuple[Path, Path]] = []
    for name in _MOVED:
        src = root / ".heagent" / name
        if not src.is_dir():
            continue
        entries = [p for p in sorted(src.rglob("*")) if not p.name.endswith(".lock")]
        if not entries:
            continue
        items.append((src, paths.data_root / name))
    return items


def _blocked(plan: list[tuple[Path, Path]]) -> dict[Path, str]:
    """预检：返回 ``{目标: 拒绝原因}``。合并语义留给人工 ⇒ 目标已存在且非空（或不是目录）即拒绝。"""
    blocked: dict[Path, str] = {}
    for _, dst in plan:
        if not dst.exists():
            continue
        if not dst.is_dir():
            blocked[dst] = "目标已存在且不是目录"
        elif any(dst.iterdir()):
            blocked[dst] = "目标非空，拒绝合并"
    return blocked


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("workspace_root", type=Path, help="项目根（其 .heagent 下的 sessions/user 迁出）")
    parser.add_argument("--apply", action="store_true", help="实迁（缺省 dry-run 只打印计划）")
    args = parser.parse_args()

    root = args.workspace_root.expanduser().resolve()
    paths = WorkspacePaths.from_root(root)
    plan = _plan(root, paths)
    if not plan:
        print(f"[skip] {root}/.heagent 下没有可迁的 {'/'.join(_MOVED)} 数据")
        return 0

    # 预检在搬移之前、对整份计划做：有冲突就整批退出，不留「搬了一半」的现场。
    blocked = _blocked(plan)
    for src, dst in plan:
        if dst in blocked:
            print(f"[refuse] {blocked[dst]}：{dst}", file=sys.stderr)
        elif blocked:
            print(f"[untouched] 整批拒绝，未迁：{src} -> {dst}", file=sys.stderr)
        else:
            print(f"[{'apply' if args.apply else 'dry'}] {src} -> {dst}")
    if blocked:
        print(f"[refuse] 预检未过，整批退出（0/{len(plan)} 个目录已迁）", file=sys.stderr)
        return 2

    if args.apply:
        # 先清锁再搬（互斥锁不是数据）：任何一把仍被持有 ⇒ 整批拒绝——那说明还有进程在用旧布局，
        # 搬走它正在写的东西会数据分裂（与 migrate_data_root_slug 的「遇占用整批拒绝」同口径）。
        dropped, held = _drop_locks(plan)
        if held:
            listed = "\n  ".join(str(lock) for lock in held)
            print(
                f"[refuse] {len(held)} 个锁文件仍被持有，旧布局可能还有进程在用：\n  {listed}\n"
                "先把所有 heagent 进程停掉再重跑。",
                file=sys.stderr,
            )
            return 2
        print(f"[lock] 已清掉 {dropped} 个锁文件")

    for src, dst in plan:
        if not args.apply:
            continue
        if dst.exists():
            dst.rmdir()  # 预检已保证：存在即空目录
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
    print(f"[done] {'已迁移' if args.apply else 'dry-run 完成，加 --apply 实迁'}：{len(plan)} 个目录")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
