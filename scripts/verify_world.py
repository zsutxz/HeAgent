"""run 级「世界是否干净」审计骨架：``create`` / ``doctor`` / ``ledger`` / ``cleanup``。

用法::

    python scripts/verify_world.py create --root . --declare .heagent/tmp/run-scratch
    python scripts/verify_world.py doctor
    python scripts/verify_world.py ledger --world <world 目录>
    python scripts/verify_world.py cleanup --world <world 目录>

职责分工（与 ``scripts/verify_baseline.py`` 互不替代）：``verify_baseline`` 判「**这次门的红是不是我弄的**」
（工作区 vs 干净 HEAD 副本的两侧 verdict），本脚本判「**一次 run 有没有在世界里留痕**」——同一套 ``VERDICT``
词汇，两套判据面。

- **world 根** = ``<data_root>/tmp/verify/<run_id>/``（``data_root`` = ``WorkspacePaths.data_root``，即
  ``<家根>/projects/<slug>/``）。它**不在**容器沙箱的挂载面内，故「容器里跑完一次」不会污染它；
- **``declared_paths``** = 这次 run 允许触碰的路径清单：`create` 时声明、`ledger` 时逐个探活，
  全都不存在 ⇒ ``CLEAN``（退出码 0）；有任何一个还在 ⇒ ``LEAK``（1，逐条点名）；
- **``UNVERIFIABLE``（2）绝不退化成 0**：``HEAGENT_HOME`` 未密封（会写到真实家根）、world 清单缺失或损坏、
  声明需要真 provider 而这台机器没有任何 key —— 这些都不是「干净」，是不具备取证条件；
- 本脚本是 P7 **骨架**：不跑真 provider、不建容器、不判「run 的正确性」；``ledger`` 只回答
  「声明的路径还在不在」，把「怎么声明」留给调用方（入口层 / 测试夹具）。

退出码：``0`` = CLEAN；``1`` = LEAK；``2`` = UNVERIFIABLE（含脚本自身用错参数）。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

VERDICT_CLEAN = "CLEAN"
VERDICT_LEAK = "LEAK"
VERDICT_UNVERIFIABLE = "UNVERIFIABLE"

EXIT_CLEAN = 0
EXIT_LEAK = 1
EXIT_UNVERIFIABLE = 2

MANIFEST_NAME = "world.json"
#: 真 provider 的凭据键（任一存在即视为「这台机器能跑真请求」）。刻意不引入 ``heagent.config``：
#: 骨架阶段零第三方依赖也能跑，配置解析留给真正接线的那一步。
_PROVIDER_KEY_ENVS = ("DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_RESPONSES_API_KEY", "KIMI_API_KEY")


def _data_root(workspace: Path) -> Path:
    """``data_root`` 的真源在 ``pub.workspace``：本脚本只调用，不复制 slug 规则。"""
    from heagent.pub.workspace import WorkspacePaths

    return WorkspacePaths.from_root(workspace).data_root


def _sealed_home() -> str | None:
    """``HEAGENT_HOME`` 是否显式密封（未密封 ⇒ 一切写盘都会落到真实家根，必须拒绝）。"""
    home = os.environ.get("HEAGENT_HOME", "").strip()
    return home or None


def _verdict(name: str, detail: str = "") -> None:
    """打印稳定 verdict 行（与 ``verify_baseline`` 的 ``[baseline] VERDICT: …`` 同形，便于 grep）。"""
    suffix = f"（{detail}）" if detail else ""
    print(f"[verify-world] VERDICT: {name}{suffix}", flush=True)


def _unverifiable(detail: str) -> int:
    _verdict(VERDICT_UNVERIFIABLE, detail)
    return EXIT_UNVERIFIABLE


def _world_dir(args: argparse.Namespace) -> Path | None:
    """``--world`` 直给，或按 ``--root`` + ``--run-id`` 推导；两者都没有 ⇒ ``None``。"""
    if args.world:
        return Path(args.world).expanduser().resolve()
    if args.run_id:
        return _data_root(Path(args.root or ".").expanduser().resolve()) / "tmp" / "verify" / args.run_id
    return None


def _load_manifest(world: Path) -> dict[str, object] | None:
    try:
        payload = json.loads((world / MANIFEST_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _declared_paths(manifest: dict[str, object]) -> list[Path] | None:
    raw = manifest.get("declared_paths")
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        return None
    return [Path(item) for item in raw]


def _cmd_create(args: argparse.Namespace) -> int:
    if _sealed_home() is None:
        return _unverifiable("HEAGENT_HOME 未密封：world 会落到真实家根，拒绝创建")
    workspace = Path(args.root or ".").expanduser().resolve()
    run_id = args.run_id or uuid.uuid4().hex[:12]
    world = _data_root(workspace) / "tmp" / "verify" / run_id
    declared = [str(Path(item).expanduser().resolve()) for item in (args.declare or [])]
    manifest = {
        "run_id": run_id,
        "workspace_root": str(workspace),
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "declared_paths": declared,
        "requires_provider": bool(args.requires_provider),
    }
    world.mkdir(parents=True, exist_ok=True)
    (world / MANIFEST_NAME).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"create: world={world}", flush=True)
    print(f"create: declared={len(declared)}", flush=True)
    return EXIT_CLEAN


def _cmd_doctor(args: argparse.Namespace) -> int:
    del args
    problems: list[str] = []
    home = _sealed_home()
    print(f"doctor: check=heagent_home ok={'yes' if home else 'no'} detail={home or '<unset>'}", flush=True)
    if home is None:
        problems.append("HEAGENT_HOME 未密封")
    docker = shutil.which("docker")
    print(f"doctor: check=docker_cli ok={'yes' if docker else 'no'} detail={docker or '<not found>'}", flush=True)
    if docker is None:
        problems.append("无 docker CLI：真容器取证不可用")
    keys = [name for name in _PROVIDER_KEY_ENVS if os.environ.get(name)]
    print(f"doctor: check=provider_key ok={'yes' if keys else 'no'} detail={','.join(keys) or '<none>'}", flush=True)
    if not keys:
        # 无 key 只挡「真 provider 取证」，不挡骨架自身：记提示而不进 problems。
        print("doctor: note=no provider key：只能验骨架（requires_provider 的 world 会判 UNVERIFIABLE）", flush=True)
    if problems:
        return _unverifiable("; ".join(problems))
    _verdict(VERDICT_CLEAN, "取证条件齐备")
    return EXIT_CLEAN


def _cmd_ledger(args: argparse.Namespace) -> int:
    if _sealed_home() is None:
        return _unverifiable("HEAGENT_HOME 未密封：不读不写真实家根")
    world = _world_dir(args)
    if world is None:
        return _unverifiable("缺 --world 或 --run-id")
    if not world.is_dir():
        return _unverifiable(f"world 不存在：{world}")
    manifest = _load_manifest(world)
    if manifest is None:
        return _unverifiable(f"world 清单缺失或损坏：{world / MANIFEST_NAME}")
    declared = _declared_paths(manifest)
    if declared is None:
        return _unverifiable("清单的 declared_paths 形状不合法")
    if manifest.get("requires_provider") and not any(os.environ.get(name) for name in _PROVIDER_KEY_ENVS):
        return _unverifiable("该 world 声明需要真 provider，但这台机器没有任何 provider key")
    leaked = [path for path in declared if path.exists() or path.is_symlink()]
    for path in leaked:
        print(f"ledger: leak={path}", flush=True)
    print(f"ledger: declared={len(declared)} leaked={len(leaked)}", flush=True)
    if leaked:
        _verdict(VERDICT_LEAK, f"{len(leaked)} 条声明路径仍在")
        return EXIT_LEAK
    _verdict(VERDICT_CLEAN, "声明路径全部不存在")
    return EXIT_CLEAN


def _cmd_cleanup(args: argparse.Namespace) -> int:
    if _sealed_home() is None:
        return _unverifiable("HEAGENT_HOME 未密封：不删真实家根下的任何东西")
    world = _world_dir(args)
    if world is None:
        return _unverifiable("缺 --world 或 --run-id")
    manifest = _load_manifest(world)
    declared = _declared_paths(manifest) if manifest is not None else None
    if world.is_dir():
        # 只删 world 自身（清单 + 本次产物）；声明路径是**证据**，清不清由调用方决定。
        shutil.rmtree(world)
        print(f"cleanup: removed={world}", flush=True)
    leftovers = [path for path in (declared or []) if path.exists() or path.is_symlink()]
    for path in leftovers:
        print(f"cleanup: leftover={path}", flush=True)
    if leftovers:
        _verdict(VERDICT_LEAK, f"world 已删，但 {len(leftovers)} 条声明路径仍在")
        return EXIT_LEAK
    _verdict(VERDICT_CLEAN, "world 已回收")
    return EXIT_CLEAN


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="run 级「世界是否干净」审计（子命令在前）")
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create", help="建 world 并写声明清单")
    create.add_argument("--root", default=".", help="工作区根（决定 data_root 与 slug）")
    create.add_argument("--run-id", default="", help="world id（缺省随机 12 位十六进制）")
    create.add_argument("--declare", action="append", default=[], help="声明本 run 允许触碰的路径（可重复）")
    create.add_argument("--requires-provider", action="store_true", help="标记该 world 需要真 provider")
    create.set_defaults(handler=_cmd_create)

    doctor = sub.add_parser("doctor", help="检查取证条件：HEAGENT_HOME 密封 / docker CLI / provider key")
    doctor.set_defaults(handler=_cmd_doctor)

    ledger = sub.add_parser("ledger", help="探活声明路径：CLEAN / LEAK / UNVERIFIABLE")
    ledger.add_argument("--world", default="", help="world 目录（与 --run-id 二选一）")
    ledger.add_argument("--root", default=".", help="工作区根（按 --run-id 推导 world 时用）")
    ledger.add_argument("--run-id", default="", help="world id（按 data_root 推导 world 目录）")
    ledger.set_defaults(handler=_cmd_ledger)

    cleanup = sub.add_parser("cleanup", help="回收 world 目录并复查声明路径")
    cleanup.add_argument("--world", default="", help="world 目录（与 --run-id 二选一）")
    cleanup.add_argument("--root", default=".", help="工作区根（按 --run-id 推导 world 时用）")
    cleanup.add_argument("--run-id", default="", help="world id")
    cleanup.set_defaults(handler=_cmd_cleanup)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        return int(args.handler(args))
    except OSError as exc:  # 盘面错误也属「不具备取证条件」，不许退化成 0
        return _unverifiable(f"IO 失败：{exc}")


if __name__ == "__main__":
    raise SystemExit(main())
