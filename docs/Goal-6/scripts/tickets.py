"""Goal-6 票树入口。复用仓库 BMAD 命令。仅在当前进程中适配清单位置。"""

import importlib.util
import json
import sys
import tomllib
from argparse import Namespace
from collections.abc import Callable
from pathlib import Path
from typing import Protocol, cast

GOAL = Path(__file__).resolve().parents[1]
ENGINE = GOAL.parents[1] / "_bmad/method/scripts/tickets.py"


class Manifest:
    """BMAD 用 tickets_dir(folder) / BREAKDOWN 读写清单。包括 move 的依赖重写。"""

    def __rtruediv__(self, home: Path) -> Path:
        folder = home.parent
        return folder / ("epics.toml" if folder == GOAL else "entries.toml")

    def __str__(self) -> str:
        return "清单"


class TicketEngine(Protocol):
    """当前进程需要覆盖的 BMAD 模块接口。"""

    BREAKDOWN: str | Manifest
    tickets_dir: Callable[[Path], Path]
    locate_dir: Callable[[Namespace, str], Path]
    _folder: Callable[[Namespace], Path]
    TicketError: type[Exception]
    main: Callable[[], int]


def validate_layout() -> set[Path]:
    folders = {GOAL, *(p for p in (GOAL / "tickets").glob("epic-*") if p.is_dir())}
    for folder in folders:
        home = folder / "tickets"
        manifest = home / Manifest()
        if folder.is_symlink() or home.is_symlink() or manifest.is_symlink():
            raise ValueError(f"票树目录及清单不能为符号链接 {folder}")
        for base in (folder, home):
            for name in ("tickets.toml", "epics.toml", "entries.toml"):
                path = base / name
                if path != manifest and path.exists():
                    raise ValueError(f"清单位置错误 {path}。应在 {manifest}")
        if not manifest.is_file():
            raise ValueError(f"缺少清单 {manifest}")
        data = tomllib.loads(manifest.read_text(encoding="utf-8-sig"))
        if folder == GOAL:
            rows = data.get("epic", [])
            if not isinstance(rows, list) or not all(
                isinstance(row, dict) and isinstance(row.get("slug"), str) for row in rows
            ):
                raise ValueError(f"{manifest} 的 Epic 表缺少有效 slug")
            slugs = {row["slug"] for row in rows}
            if not slugs or slugs != {f.name for f in folders - {GOAL}}:
                raise ValueError(f"{manifest} 与 Epic 目录不一致")
        elif not isinstance(data.get("entry", []), list) or "epic" in data or "initiative" in data:
            raise ValueError(f"{manifest} 只允许条目清单")
    return folders


def main() -> int:
    spec = importlib.util.spec_from_file_location("bmad_tickets", ENGINE)
    if spec is None or spec.loader is None:
        raise ValueError(f"无法加载票树脚本 {ENGINE}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    engine = cast("TicketEngine", module)
    folders = validate_layout()
    if not sys.argv[1:] or sys.argv[1] not in {"status", "next", "find", "mark", "pull", "move"}:
        raise ValueError("用法 tickets.py {status,next,find,mark,pull,move} <Goal-6 或 Epic 目录> [参数]")

    def locate_dir(args: Namespace, name: str) -> Path:
        folder = Path(name).resolve()
        if folder not in folders:
            raise engine.TicketError(f"仅允许 Goal-6 或其 Epic 目录 {folder}")
        return folder

    # 不允许省略目录而回退到项目的默认 initiative。
    def folder_arg(args: Namespace) -> Path:
        if not args.dir:
            raise engine.TicketError("必须显式指定目录")
        return locate_dir(args, args.dir)

    if not hasattr(engine, "BREAKDOWN") or engine.BREAKDOWN != "tickets.toml":
        raise ValueError("BMAD 清单接口已变化。请复核适配器")
    engine.BREAKDOWN = Manifest()
    engine.tickets_dir = lambda folder: folder / "tickets"
    engine.locate_dir = locate_dir
    engine._folder = folder_arg
    code = engine.main()
    if not isinstance(code, int):
        raise ValueError("票树脚本未返回退出码")
    return code


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    try:
        sys.exit(main())
    except (ValueError, OSError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
