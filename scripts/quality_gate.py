"""Run deterministic quality gates in fail-fast order.

门序按「环境要求越少越先跑」排列：静态契约预检（零第三方依赖）→ 契约快照（~0.3s）→ goal 冒烟 →
全量回归+覆盖率 → 静态检查。契约快照门守 INV-1/INV-2/INV-3/INV-8：公共导出面、传输路由表、
异常类型集合、传输错误码与框架错误码归属的基线漂移。

可选门 ``--with-audit``（默认不跑）：依赖漏洞扫描 `pip-audit`。它与 CI 的 `lint` job 跑同一
参数面，但需要联网索引（PyPI / OSV），无网的本地环境必红——因此不进门序，只作显式 opt-in。
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence

ROOT = Path(__file__).resolve().parents[1]
GATE_TIMEOUT_SECONDS = 900
#: 仓库项目声明区里的运行态目录：进程内 monkeypatch 管不到子进程，靠门禁跑前/跑后快照零变化兜底。
REPO_RUNTIME_STATE_DIRS: tuple[str, ...] = (
    ".heagent/runs",
    ".heagent/cron",
    ".heagent/memory",
)
_MAX_REPORTED_DRIFT = 20

COMMANDS = (
    # 第 0 门：静态契约预检（~1s，**零第三方依赖**）。守「结构性漂移」——反向依赖 / 单文件规模 /
    # cli 包布局 / 五份基线齐全且可解析、异常类仍在源码里 / 文档链接。
    # 刻意排在最前：它不需要 pydantic，pytest 因缺依赖无法收集时，这里仍能点名「哪条依赖越线」，
    # 而不是只留下一句 ImportError；契约快照要的「五份基线都在且能解析」也由它先兜住。
    # 判据真源仍是 tests/ 的契约用例（本门用 AST 搬内核，不复制规则）。
    ("static contract check", [sys.executable, "scripts/static_contract_check.py"]),
    # 第 0.5 门：契约快照（~0.3s）。守五份基线（public / routes / exceptions / transport_errors /
    # error_codes）的**内容**漂移；
    # 若这里红了，先用 `python scripts/contract_snapshot.py --check` 看 diff，再判断是改代码还是重生基线。
    ("contract snapshot", [sys.executable, "scripts/contract_snapshot.py", "--check"]),
    ("goal workflow smoke", [sys.executable, "-m", "pytest", "tests/test_goal_workflow_smoke.py", "-q"]),
    (
        "default regression and coverage",
        [
            sys.executable,
            "-m",
            "pytest",
            "-m",
            "not integration and not benchmark",
            "--cov=heagent",
            "--cov-fail-under=87",
        ],
    ),
    ("ruff lint", ["ruff", "check", "src", "tests", "scripts", "examples"]),
    ("ruff format", ["ruff", "format", "--check", "src", "tests", "scripts", "examples"]),
    ("mypy", ["mypy", "src"]),
    # CI 的 lint job 是 fail-fast 源头（bandit 失败会连带 test 矩阵全部跳过）；
    # 本地门不含这一条时，「本地全绿 / CI 全红」无从察觉（实测发生过一次）。
    ("bandit", [sys.executable, "-m", "bandit", "-r", "src/", "-ll"]),
)

# 可选门（`--with-audit`）：依赖漏洞扫描。参数面与 CI 的 `lint` job 逐字对齐——本地复现的必须是
# CI 的同一判定，否则「本地绿 / CI 红」仍无从察觉。审计输入是 `requirements.lock`（精确可复现；
# 当前环境的本项目是 editable 安装，`--strict` 会把它当 skip 判 fatal）。报告落 `pip-audit.json`。
AUDIT_GATE = (
    "dependency audit",
    [
        sys.executable,
        "-m",
        "pip_audit",
        "--strict",
        "-r",
        "requirements.lock",
        "--format",
        "json",
        "--output",
        "pip-audit.json",
    ],
)

# 需要联网索引才能成立的门：失败时给出「无网 vs 真有漏洞」的分诊提示。
_NETWORK_GATE_LABELS = frozenset({AUDIT_GATE[0]})


def snapshot_repo_runtime_state(root: Path = ROOT) -> dict[str, tuple[int, int]]:
    """对仓库声明区 ``.heagent/{runs,cron,memory}`` 做只读快照（相对路径 → ``(size, mtime_ns)``）。"""
    snapshot: dict[str, tuple[int, int]] = {}
    for rel_dir in REPO_RUNTIME_STATE_DIRS:
        base = root / rel_dir
        if not base.exists():
            continue
        for dirpath, _dirnames, filenames in os.walk(base):
            for name in filenames:
                file_path = Path(dirpath) / name
                try:
                    stat = file_path.stat()
                except OSError:
                    continue
                snapshot[file_path.relative_to(root).as_posix()] = (stat.st_size, stat.st_mtime_ns)
    return snapshot


def diff_runtime_state(
    before: dict[str, tuple[int, int]],
    after: dict[str, tuple[int, int]],
) -> list[str]:
    """比较跑前/跑后快照，返回新增 / 修改 / 删除路径的可读差异行。"""
    changes: list[str] = []
    for path in sorted(set(before) | set(after)):
        if path not in before:
            changes.append(f"+ {path}")
        elif path not in after:
            changes.append(f"- {path}")
        elif before[path] != after[path]:
            changes.append(f"~ {path}")
    return changes


def check_runtime_state_clean(root: Path = ROOT) -> int:
    """检查仓库 ``.heagent/{runs,cron,memory}`` 应为空（用于 CI 干净检出后的泄漏检测）。"""
    leaked = sorted(snapshot_repo_runtime_state(root))
    if not leaked:
        print("[quality-gate] runtime state clean: .heagent/{runs,cron,memory} has 0 files", flush=True)
        return 0
    shown = leaked[:_MAX_REPORTED_DRIFT]
    extra = f"\n  ... 及另外 {len(leaked) - len(shown)} 项" if len(leaked) > len(shown) else ""
    print(
        "[quality-gate] failed: 测试向仓库声明区 .heagent/{runs,cron,memory} 泄漏了文件：\n  "
        + "\n  ".join(shown)
        + extra,
        file=sys.stderr,
        flush=True,
    )
    return 1


def _parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="quality_gate.py",
        description="跑确定性质量门（fail-fast）。依赖漏洞扫描需显式 --with-audit。",
    )
    parser.add_argument(
        "--with-audit",
        action="store_true",
        help="追加依赖漏洞扫描门（pip-audit --strict，需联网索引；默认不跑，避免无网环境必红）",
    )
    parser.add_argument(
        "--check-runtime-state-clean",
        action="store_true",
        help="仅检查仓库 .heagent/{runs,cron,memory} 是否为空（CI 跑完 pytest 后的子进程泄漏守卫）",
    )
    return parser.parse_args(argv)


def _warn_if_pre_commit_missing() -> None:
    """本机 pre-commit hook 未安装时打 WARNING（不影响退出码）。

    为什么检查它：本地门禁只在有人跑本脚本时生效，挡不住裸 ``git commit``——hook 才是提交
    动作上的前置门。CI 环境没有 hook 概念，跳过。
    """
    if os.environ.get("CI"):
        return
    hook = ROOT / ".git" / "hooks" / "pre-commit"
    if hook.exists():
        return
    print(
        "[quality-gate] WARNING: .git/hooks/pre-commit 未安装，裸 git commit 不会过任何门；启用：pre-commit install",
        file=sys.stderr,
    )


def main(*, with_audit: bool = False) -> int:
    """按门序跑到底；``with_audit`` 追加依赖漏洞扫描门（默认不跑，见模块 docstring）。

    刻意不收 ``argv``：``main()`` 是**无参可调用**的既有契约（测试与脚本内复用都按它调），
    参数解析只在 ``__main__`` 入口做一次。
    """
    _warn_if_pre_commit_missing()
    before_state = snapshot_repo_runtime_state(ROOT)
    gates = (*COMMANDS, AUDIT_GATE) if with_audit else COMMANDS
    for label, command in gates:
        print(f"[quality-gate] {label}: {' '.join(command)}", flush=True)
        try:
            result = subprocess.run(command, check=False, cwd=ROOT, timeout=GATE_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            print(f"[quality-gate] failed: {label} (timed out)", file=sys.stderr, flush=True)
            return 124
        except OSError as exc:
            print(f"[quality-gate] failed: {label} ({exc})", file=sys.stderr, flush=True)
            return 1
        if result.returncode != 0:
            print(f"[quality-gate] failed: {label} (exit {result.returncode})", file=sys.stderr, flush=True)
            if label in _NETWORK_GATE_LABELS:
                # 两种成因的判据：报告文件在 ⇒ 扫描跑通了但发现漏洞；不在 ⇒ 多半是索引不可达。
                report = ROOT / "pip-audit.json"
                if report.is_file():
                    print(
                        f"[quality-gate] hint: 扫描已完成，详情见 {report.name}（有漏洞即红，逐条升级或登记例外）",
                        file=sys.stderr,
                        flush=True,
                    )
                else:
                    print(
                        "[quality-gate] hint: 未生成报告——pip-audit 需访问 PyPI/OSV 索引，"
                        "无网或代理不通时会在此失败（与「代码有漏洞」是两回事）",
                        file=sys.stderr,
                        flush=True,
                    )
            return result.returncode

    drift = diff_runtime_state(before_state, snapshot_repo_runtime_state(ROOT))
    if drift:
        shown = drift[:_MAX_REPORTED_DRIFT]
        extra = f"\n  ... 及另外 {len(drift) - len(shown)} 项" if len(drift) > len(shown) else ""
        print(
            "[quality-gate] failed: 门禁运行期间仓库 .heagent/{runs,cron,memory} 发生变化"
            "（多为测试子进程未隔离写漏；若本机常驻 HeAgent 恰好写入请核对）：\n  " + "\n  ".join(shown) + extra,
            file=sys.stderr,
            flush=True,
        )
        return 1

    print("[quality-gate] all gates passed", flush=True)
    return 0


if __name__ == "__main__":
    _args = _parse_args(sys.argv[1:])
    if _args.check_runtime_state_clean:
        raise SystemExit(check_runtime_state_clean(ROOT))
    raise SystemExit(main(with_audit=_args.with_audit))
