"""一次性迁移：旧 slug 数据根 → 当前 slug 数据根（``project_slug`` 换规则之后用）。

用法::

    python scripts/migrate_data_root_slug.py <workspace-root>          # dry-run（默认，只打印计划）
    python scripts/migrate_data_root_slug.py <workspace-root> --apply  # 实迁

为什么需要它：``data_root`` = ``<数据家根>/projects/<slug>/`` 是运行态数据的**唯一**落点（sessions /
memory / user / cron / ledger / console / backups…），而 slug 是工作区根的纯函数。slug 规则一改，
旧目录立刻变成没人读的死数据——不会报错，表现只是「记忆清空、定时任务消失、幂等账本重置」。

行为与边界：

- 源 = 数据家根 ``projects/`` 下**本工作区历史代 slug** 目录，逐代识别（``workspace.historical_project_slugs``，
  新→旧，逐字复刻当时代码）；不用前缀/模糊匹配——那会把别的项目的目录当成本项目的。
- 目标 = 当前 ``project_slug`` 的数据根。
- 同时存在**多个**非空旧目录 ⇒ 拒绝（不猜哪一份是当前数据；先手工留一份再重跑）。
- 目标已存在**且非空** ⇒ 拒绝并整批退出（不做合并——合并语义留给人工，与 ``migrate_state_to_userhome`` 同口径）；
  目标存在但为空 ⇒ 直接搬进去。
- ``*.lock`` 一律跳过（互斥锁不是数据）：整目录搬完后清掉目标内的锁文件。
- 没有旧目录 ⇒ 打印 skip 并返回 0（幂等：重复跑不报错）。
- dry-run 与 ``--apply`` 的计划打印逐行一致。
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

from heagent.pub.workspace import WorkspacePaths


def _populated_legacy_roots(paths: WorkspacePaths) -> list[Path]:
    """本工作区**历史代** slug 目录里还有内容的那些（新→旧）。"""
    return [path for path in paths.historical_data_roots if path.is_dir() and any(path.iterdir())]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("workspace_root", type=Path, help="项目根（数据家根下该项目的旧 slug 目录迁出）")
    parser.add_argument("--apply", action="store_true", help="实迁（缺省 dry-run 只打印计划）")
    args = parser.parse_args()

    root = args.workspace_root.expanduser().resolve()
    paths = WorkspacePaths.from_root(root)
    target = paths.data_root
    sources = _populated_legacy_roots(paths)

    if not sources:
        print(f"[skip] 没有旧 slug 数据根；当前数据根 = {target}")
        return 0

    # 多个旧目录都非空 ⇒ 不猜：搬错等于把两份数据强行并成一份，代价不可逆。
    if len(sources) > 1:
        for src in sources:
            print(f"[refuse] 同时存在多个非空旧数据根：{src}", file=sys.stderr)
        print("[refuse] 不猜哪一份是当前数据：先手工留一份（删或改名其余），再重跑", file=sys.stderr)
        return 2

    source = sources[0]
    if target.exists() and not target.is_dir():
        print(f"[refuse] 目标已存在且不是目录：{target}", file=sys.stderr)
        return 2
    if target.is_dir() and any(target.iterdir()):
        print(f"[refuse] 目标已存在且非空，拒绝合并：{target}", file=sys.stderr)
        print("[refuse] 预检未过，一个目录都没搬", file=sys.stderr)
        return 2

    print(f"[{'apply' if args.apply else 'dry'}] {source} -> {target}")
    if not args.apply:
        print("[done] dry-run 完成，加 --apply 实迁")
        return 0

    if target.exists():
        target.rmdir()  # 预检已保证：存在即空目录
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(target))
    cleared = 0
    for lock in sorted(target.rglob("*.lock")):  # 整目录搬移会带上锁文件——锁不是数据
        lock.unlink()
        cleared += 1
    print(f"[done] 已迁移 1 个数据根（清掉 {cleared} 个锁文件）：{target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
