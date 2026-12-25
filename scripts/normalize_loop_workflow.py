"""Normalize an installed loop workflow to use its runtime skill root.

The loop package is user-managed and is not distributed from this repository.
Run this after installing or upgrading that package:

    python scripts/normalize_loop_workflow.py ~/.heagent/skills/loop

The operation is idempotent and refuses to write outside the supplied package.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

_MACHINE_PATH = re.compile(r"(?:[A-Za-z]:[\\/]|/home/[^/]+/|/Users/[^/]+/).*?\.heagent[\\/]skills[\\/]loop[\\/]")
_SCRIPT = re.compile(r"(?:[A-Za-z]:[\\/][^\s`'\"]*|/[^\s`'\"]*|\.heagent[\\/]skills[\\/]loop)[\\/]scripts[\\/]")


def normalize_workflow(path: Path) -> tuple[str, bool]:
    text = path.read_text(encoding="utf-8")
    normalized = _MACHINE_PATH.sub("$HEAGENT_SKILL_ROOT/", text)
    normalized = _SCRIPT.sub("$HEAGENT_SKILL_ROOT/scripts/", normalized)
    return normalized, normalized != text


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("skill_root", type=Path)
    args = parser.parse_args()
    root = args.skill_root.expanduser().resolve()
    workflow = root / "workflow.md"
    if not root.is_dir() or not workflow.is_file():
        parser.error(f"loop skill package or workflow.md not found: {root}")
    normalized, changed = normalize_workflow(workflow)
    if changed:
        workflow.write_text(normalized, encoding="utf-8", newline="\n")
    if "C:/Users/skype/.heagent" in normalized or "C:\\Users\\skype\\.heagent" in normalized:
        raise SystemExit("workflow.md still contains a machine-specific loop skill path")
    print(f"{'updated' if changed else 'already normalized'}: {workflow}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
