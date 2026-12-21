"""生成 / 校验 `requirements.lock`（从当前环境导出的精确版本集合）。

**定位**：`pyproject.toml` 只写区间约束（例如 `pydantic>=2.13,<2.14`），同一个约束在不同日期
安装会得到不同版本，出问题时「用的到底是哪个版本」无从复现。本脚本把当前环境的传递依赖全量
导出成 `name==version`，作为**参考锁定**：排查故障、比对两台机器、做依赖漏洞扫描的输入。

它**不接管安装**：CI 与本地仍按 `pyproject.toml` 的 extras 装（`pip install -e ".[dev,gui,http]"`），
lock 只描述「生成本文件的那套环境」。因此它在版本漂移时不会自己更新，需要显式重生成。

**延伸用途（2026-12-09）**：沙箱门禁派生镜像 `docker/sandbox/Dockerfile.gates` 在**构建期**用它装依赖
（运行期仍 `--network=none`，见 `docs/guides/sandbox.md` §3.2）。所以本文件现在有两个消费者：人（排查 / 两台机器比对）
与门禁镜像（安装源）。lock 过期不再只是「排查不便」，而是「镜像里的工具版本不是 pyproject 约束下的那套」——
改依赖时别只重生成文件，还要重跑 `scripts/build_sandbox_gates.ps1`（它按镜像 label 里的 lock 摘要自动重建）。

**更新流程**（改 `pyproject.toml` 的依赖 / 升级任何包之后）：

1. 在干净环境装齐 extras：``pip install -e ".[dev,gui,http]"``；
2. 用**该环境**的解释器重生成：``python scripts/lock_requirements.py``；
3. 校验幂等与一致性：``python scripts/lock_requirements.py --check``（应绿）；
4. 把 `requirements.lock` 与 `pyproject.toml` 的改动**放进同一个提交**——只提交其中之一会让
   「锁定的版本」与「约束的版本」互相矛盾。

**产物纪律**：文件里只有 `name==version` 行，唯一例外是 **Windows-only 传递依赖的 marker 回植行**
（`name==version; <上游环境标记>`，2026-12-09 门禁镜像炸雷后加入）：锁由 Windows 宿主生成，mcp 等
上游把 pywin32 这类 Windows-only 包以 `sys_platform=='win32'` 标记声明，全量 freeze 会把标记丢掉、
裸行进锁，Linux 门禁镜像 `pip install -r` 无 wheel 可装、断构建。生成时扫环境元数据引用面，
「全部引用都带 win-gating 标记」的包回植排序首条 marker；存在裸引用或判不出的一律保持裸行（不猜）。
editable 安装（本项目自身）、`-e` / `-r` 行、直接 URL（`pkg @ https://…`、`pkg @ file://…`）与
其它 pip 选项一律不写入——它们要么依赖本机路径、要么不可从索引复现。被丢弃的行会打印条数，
便于发现「某依赖没进锁」。
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT = ROOT / "requirements.lock"

#: 严格形态：`name==version`（name 允许 `.`/`-`/`_`；version 允许 PEP 440 extras/局部版本标签）。
ENTRY = re.compile(
    r"^(?P<name>[A-Za-z0-9][A-Za-z0-9._-]*)==(?P<version>[A-Za-z0-9][A-Za-z0-9.+!_-]*)$",
)

#: 带环境标记的形态（Windows-only 传递依赖回植上游 marker）：`name==version; <marker>`。
#: marker 文本里不许再出现 `;`（pip 语法本就如此）。
ENTRY_ANNOTATED = re.compile(ENTRY.pattern[:-1] + r"(?:; (?P<marker>\S.*))?$")

#: 环境标记（`; python_version < "3.12"`）是合法 pip 语法，但**外来**标记行（pip freeze 输出）不收：
#: 锁内标记只许本脚本回植——不猜——freeze 输出里带 `;` 的行按不可复现丢弃。
_ENV_MARKER = ";"

#: win-gating 判据（marker 文本归一：去空格 + 引号统一为 `"` 后做包含匹配）：三类 Windows 系取值。
_WIN_GATING_NEEDLES = ('sys_platform=="win32"', 'platform_system=="Windows"', 'os_name=="nt"')

#: 生成侧引用面收集的**目标解释器内联脚本**（``--python`` 指向哪个环境就收集哪套）：
#: 遍历 ``importlib.metadata``，对每条 Requires-Dist 按 ``;`` 切头，按 PEP 503 归一依赖名，
#: 汇成 ``{canon_name: {"markers": [marker 文本...], "bare": 裸引用数}}``。
_COLLECT_SNIPPET = "\n".join(
    [
        "import json,re",
        "from importlib import metadata",
        "def _c(n):",
        "    return re.sub(r'[-_.]+', '-', n).lower()",
        "out={}",
        "for d in metadata.distributions():",
        "    for req in (d.requires or []):",
        "        head,sep,marker=req.partition(';')",
        "        name=_c(re.split(r'[<>=!~;\\[ ]', head.strip(), maxsplit=1)[0])",
        "        if not name:",
        "            continue",
        "        e=out.setdefault(name,{'markers':[],'bare':0})",
        "        if sep:",
        "            e['markers'].append(marker.strip())",
        "        else:",
        "            e['bare']+=1",
        "print(json.dumps(out))",
    ]
)


def _canonical(name: str) -> str:
    """PEP 503 归一：小写、`._-` 统一成 `-`（依赖名比对与 marker 表键统一用这个形）。"""
    return re.sub(r"[-_.]+", "-", name).lower()


def _is_win_gating(marker: str) -> bool:
    """marker 文本是否为 Windows-gating（归一后按 :data:`_WIN_GATING_NEEDLES` 包含匹配）。

    纯文本判据：`platform_machine == "ARM64"` 这类跨 OS 值、`sys_platform != "emscripten"`
    这类非 Windows 取值都不算——判不出就不回植，宁可裸行。
    """
    norm = marker.replace("'", '"').replace(" ", "")
    return any(needle in norm for needle in _WIN_GATING_NEEDLES)


def win_gate_markers(refs: dict[str, dict]) -> dict[str, str]:
    """依赖引用面 → 回植 marker 表：只认「全部引用都带 win-gating 标记」的包，不猜。

    ``refs`` 形如 ``{canon_name: {"markers": [...], "bare": n}}``（:func:`_collect_win_refs`
    的产物）。存在任一裸引用（跨平台证据）或任一非 win 标记引用 ⇒ 不回植；全部 win-gating
    才回植，marker 取排序首条保证确定性。
    """
    result: dict[str, str] = {}
    for name, info in refs.items():
        markers = info.get("markers") or []
        bare = info.get("bare", 0)
        win = [m for m in markers if _is_win_gating(m)]
        if markers and not bare and win and len(win) == len(markers):
            result[name] = sorted(win)[0]
    return result


def _collect_win_refs(python: str) -> dict[str, dict]:
    """在 ``python`` 指向的环境里收集依赖引用面（:data:`_COLLECT_SNIPPET` 的 JSON 产物）。"""
    try:
        result = subprocess.run(
            [python, "-c", _COLLECT_SNIPPET],
            capture_output=True,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"[lock] 无法执行引用面收集：{exc}") from exc
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", "replace").strip()
        raise SystemExit(f"[lock] 引用面收集失败（exit {result.returncode}）：{stderr}")
    try:
        payload = json.loads(result.stdout.decode("utf-8"))
    except ValueError as exc:
        raise SystemExit(f"[lock] 引用面收集输出不是合法 JSON：{exc}") from exc
    if not isinstance(payload, dict):
        raise SystemExit("[lock] 引用面收集输出形态异常（非对象）")
    return payload


def _freeze(python: str) -> list[str]:
    """`pip freeze --exclude-editable` 的输出行（不含本项目的 editable 安装）。"""
    command = [python, "-m", "pip", "freeze", "--exclude-editable"]
    try:
        result = subprocess.run(command, capture_output=True, timeout=180, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"[lock] 无法执行 pip freeze：{exc}") from exc
    if result.returncode != 0:
        stderr = result.stderr.decode("utf-8", "replace").strip()
        raise SystemExit(f"[lock] pip freeze 失败（exit {result.returncode}）：{stderr}")
    return result.stdout.decode("utf-8", "replace").splitlines()


def build_entries(frozen_lines: list[str], win_markers: dict[str, str] | None = None) -> tuple[list[str], int]:
    """把 pip freeze 输出规整成排序去重的条目列表，返回 (条目, 丢弃行数)。

    丢弃（不入锁）：空行、注释、pip 选项行（``-e`` / ``-r`` / ``--index-url``）、直接 URL 引用
    （含 ``@``，会带本机路径或 git 地址）、无法解析的形态。同名条目按 name 小写去重（保留首个）。
    ``win_markers``（canon 名 → marker 文本）非空时，命中条目在**排序后**回植
    ``; <marker>`` 后缀（Windows-only 传递依赖，Linux 消费者据此跳过）。
    """
    entries: dict[str, str] = {}
    dropped = 0
    for raw in frozen_lines:
        line = raw.strip()
        if not line or line.startswith(("#", "-")) or "@" in line or _ENV_MARKER in line:
            dropped += 1 if line else 0
            continue
        match = ENTRY.match(line)
        if match is None:
            dropped += 1
            continue
        entries.setdefault(match["name"].lower(), f"{match['name']}=={match['version']}")
    ordered = [entries[key] for key in sorted(entries)]
    if win_markers:
        annotated: list[str] = []
        for line in ordered:
            marker = win_markers.get(_canonical(line.split("==", 1)[0]))
            annotated.append(f"{line}; {marker}" if marker else line)
        ordered = annotated
    return ordered, dropped


def render(entries: list[str]) -> str:
    """锁文件正文：纯 `name==version` 行，行尾 LF，末尾单个换行（幂等的关键）。"""
    return "".join(f"{entry}\n" for entry in entries)


def _assert_lock_shape(text: str) -> None:
    """写盘前自检：正文只许 `name==version`（或回植了环境标记的）行——违反即 fail loud，不写出可疑文件。"""
    bad = [line for line in text.splitlines() if not (ENTRY.match(line) or ENTRY_ANNOTATED.match(line))]
    if bad:
        raise SystemExit(f"[lock] 内部错误：非法锁行未过滤：{bad[:3]}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="lock_requirements.py",
        description="从当前环境导出 requirements.lock（name==version），或校验其是否最新。",
    )
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT), help="输出路径（默认 requirements.lock）")
    parser.add_argument("--python", default=sys.executable, help="用于 pip freeze 的解释器（默认当前解释器）")
    parser.add_argument("--check", action="store_true", help="只校验：锁文件与当前环境一致则退出 0，否则 1")
    args = parser.parse_args(argv)

    refs = _collect_win_refs(args.python)
    win_markers = win_gate_markers(refs)
    entries, dropped = build_entries(_freeze(args.python), win_markers)
    text = render(entries)
    _assert_lock_shape(text)
    output = Path(args.output)

    if args.check:
        current = output.read_text(encoding="utf-8") if output.is_file() else ""
        if current == text:
            print(f"[lock] up to date: {output.name} ({len(entries)} entries)")
            return 0
        expected = set(entries)
        actual = {line for line in current.splitlines() if line.strip()}
        print(f"[lock] stale: {output.name} differs from the installed environment", file=sys.stderr)
        for line in sorted(expected - actual)[:10]:
            print(f"[lock]   + {line}", file=sys.stderr)
        for line in sorted(actual - expected)[:10]:
            print(f"[lock]   - {line}", file=sys.stderr)
        print("[lock] 重新生成：python scripts/lock_requirements.py", file=sys.stderr)
        return 1

    previous = output.read_text(encoding="utf-8") if output.is_file() else None
    if previous == text:
        print(f"[lock] unchanged: {output.name} ({len(entries)} entries)")
        return 0
    output.write_text(text, encoding="utf-8", newline="\n")
    suffix = f"; Windows-only 标记回植: {', '.join(sorted(win_markers))}" if win_markers else ""
    print(f"[lock] wrote {output.name}: {len(entries)} entries ({dropped} non-pinnable lines dropped){suffix}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
