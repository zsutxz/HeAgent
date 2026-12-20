"""将仓库的 BMAD 票据脚本安装到 HeAgent 全局技能目录，兼容 loop 的分层清单。"""

import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "_bmad/method/scripts/tickets.py"
TARGET = Path(os.environ.get("HEAGENT_HOME") or "~/.heagent").expanduser() / "skills/bmad-agent-po/scripts/tickets.py"

HELPERS = '''def loop_manifest(folder: Path) -> Path | None:
    """识别目标与 Epic，包括尚未创建 entries.toml 的 Epic。"""
    nested = folder.parent.name == TICKETS and (folder.parent.parent / 'epics.toml').is_file()
    epics = folder / 'epics.toml'
    entries = folder / 'entries.toml'
    if not (nested or epics.is_file() or entries.is_file()):
        return None
    path = entries if nested or entries.is_file() else epics
    for base in (folder, folder / TICKETS):
        for name in (BREAKDOWN, 'epics.toml', 'entries.toml'):
            candidate = base / name
            if candidate != path and candidate.exists():
                raise TicketError(f'清单位置错误 {candidate}。应在 {path}')
    if path.is_symlink() or folder.is_symlink() or (folder / TICKETS).is_symlink():
        raise TicketError(f'票树目录及清单不能为符号链接 {folder}')
    return path


def manifest_path(folder: Path) -> Path:
    return loop_manifest(folder) or tickets_dir(folder) / BREAKDOWN


'''


def render() -> str:
    """同步调整读取、移动与依赖重写，若上游接口变化则停止安装。"""
    text = SOURCE.read_text(encoding="utf-8")
    changes = {
        '"""tickets —': '"""HeAgent 全局版，兼容目标根 epics.toml、Epic 根 entries.toml 及原生 BMAD 布局。\\n\\ntickets —',
        "def tickets_dir(": HELPERS + "def tickets_dir(",
        '    if not (folder / f"{folder.name}.md").is_file() and not (folder / TICKETS).is_dir():': "    if loop_manifest(folder) is not None:\n        return folder / TICKETS\n"
        '    if not (folder / f"{folder.name}.md").is_file() and not (folder / TICKETS).is_dir():',
        "path = tickets_dir(folder) / BREAKDOWN": "path = manifest_path(folder)",
        "(tickets_dir(d) / BREAKDOWN).is_file()": "manifest_path(d).is_file()",
        "toml_old = tickets_dir(old) / BREAKDOWN": "toml_old = manifest_path(old)",
        "path = home / BREAKDOWN": "path = manifest_path(folder)",
        "toml_dest = dest_home / BREAKDOWN": "toml_dest = manifest_path(dest)",
    }
    for old, new in changes.items():
        if text.count(old) != 1:
            raise ValueError(f"BMAD 接口变化，请复核 {old}")
        text = text.replace(old, new)
    compile(text, str(TARGET), "exec")
    return text


def main() -> None:
    from heagent.pub.persist import is_link_or_junction

    text = render()
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    linked = is_link_or_junction(TARGET)
    if linked or TARGET.exists():
        if linked or TARGET.read_text(encoding="utf-8") != text:
            raise FileExistsError(f"保留现有文件 {TARGET}")
    else:
        with TemporaryDirectory(dir=TARGET.parent) as tmp:
            script = Path(tmp) / TARGET.name
            script.write_text(text, encoding="utf-8")
            script.chmod(0o755)
            TARGET.hardlink_to(script)
    print(TARGET)


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "src"))
    main()
