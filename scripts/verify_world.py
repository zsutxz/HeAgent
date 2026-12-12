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
- ``ledger`` 有**两个面**：``--world`` / ``--run-id`` 探活 world 清单里声明的路径（世界干净度），
  ``--run <run_id>`` 只读 run 快照并列出 ``commits`` / ``dirty_files`` / ``base_head``（run 事实，
  与 ``engine/vcs_state.py`` 采集的三字段同名同义）；
- 本脚本是 P7 **骨架**：不跑真 provider、不建容器、不判「run 的正确性」；「怎么声明」留给调用方
  （入口层 / 测试夹具）。``data_root`` / ``runs`` 经 ``pub.workspace.WorkspacePaths`` 求（slug 规则单源，
  因此**仍依赖 pydantic**——脚本只是不 import ``heagent.config``，不解析四层优先级与 ``.env``）。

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
#: P2 输出契约在快照里的字段名（``RunSnapshot.structured_output``）。
_STRUCTURED_OUTPUT_KEY = "structured_output"
_DECLARED_PATHS_KEY = "declared_paths"
#: 真 provider 的凭据键（任一存在即视为「这台机器能跑真请求」）。刻意只看环境变量、不 import
#: ``heagent.config``：骨架不该把「四层优先级 + ``.env`` 解析」拖进来，真正的接线留给后续 ticket。
_PROVIDER_KEY_ENVS = ("DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_RESPONSES_API_KEY", "KIMI_API_KEY")


def _data_root(workspace: Path) -> Path:
    """``data_root`` 的真源在 ``pub.workspace``：本脚本只调用，不复制 slug 规则。"""
    from heagent.pub.workspace import WorkspacePaths

    return WorkspacePaths.from_root(workspace).data_root


def _path_present(path: Path) -> bool:
    """路径或其符号链接 / NTFS junction 是否存在（不跟随断开的链接）。"""
    from heagent.pub.persist import is_link_or_junction

    return path.exists() or is_link_or_junction(path)


def _runs_dir(workspace: Path) -> Path:
    """run 快照目录（``WorkspacePaths.runs`` = ``<项目>/.heagent/runs``，2026-12-09 布局）。"""
    from heagent.pub.workspace import WorkspacePaths

    return WorkspacePaths.from_root(workspace).runs


def _world_parent(workspace: Path) -> Path:
    """world 的**合法**父目录：``<data_root>/tmp/verify/``（``cleanup`` 的围栏基线）。"""
    return _data_root(workspace) / "tmp" / "verify"


def _within_world_parent(world: Path, workspace: Path) -> bool:
    """``world`` 是否真在合法父目录之下（父目录自身不算：那是所有 world 的家，不是某一个 world）。"""
    parent = _world_parent(workspace)
    try:
        world.relative_to(parent)
    except ValueError:
        return False
    return world != parent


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
    if getattr(args, "run", ""):
        return _cmd_run_facts(args)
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
    leaked = [path for path in declared if _path_present(path)]
    for path in leaked:
        print(f"ledger: leak={path}", flush=True)
    print(f"ledger: declared={len(declared)} leaked={len(leaked)}", flush=True)
    if leaked:
        _verdict(VERDICT_LEAK, f"{len(leaked)} 条声明路径仍在")
        return EXIT_LEAK
    _verdict(VERDICT_CLEAN, "声明路径全部不存在")
    return EXIT_CLEAN


def _structured_declared_paths(structured: object) -> list[Path] | None:
    """从快照的 ``structured_output`` 里取声明写集（``payload.declared_paths``）。

    返回值：``[]`` = 有结构化输出但没声明路径（视为「没有要判的写集」，仍算 CLEAN）；
    ``None`` = 没有 / 形状不合法 —— 调用方据此判 ``UNVERIFIABLE``（**不判** LEAK）。
    """
    if not isinstance(structured, dict):
        return None
    body = structured.get("payload")
    if not isinstance(body, dict):
        return []
    raw = body.get(_DECLARED_PATHS_KEY)
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        return None
    return [Path(item) for item in raw]


def _cmd_run_facts(args: argparse.Namespace) -> int:
    """``ledger --run <run_id>``：只读 run 快照，列出 run 事实并用 P2 的声明写集判干不干净。

    三档：有 ``structured_output`` ⇒ 按其中的 ``payload.declared_paths`` 比对（CLEAN / LEAK）；
    **没有** ``structured_output``（P2 关闭 / 校验耗尽）⇒ ``2 UNVERIFIABLE``（「没声明」不等于「干净」，
    这正是 P2 作为 **ledger 消费方**的意义）；快照缺失 / 不可解析 ⇒ 同样 ``2``。
    刻意**不**用 Pydantic 反序列化：一段命令只看几个字段，校验交给真正读快照的调用方（``engine.store``）。
    """
    if _sealed_home() is None:
        return _unverifiable("HEAGENT_HOME 未密封：不读真实家根")
    root = Path(args.root or ".").expanduser().resolve()
    runs_dir = Path(args.runs_dir).expanduser().resolve() if args.runs_dir else _runs_dir(root)
    snapshot = runs_dir / f"{args.run}.json"
    try:
        payload = json.loads(snapshot.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return _unverifiable(f"run 快照缺失或不可解析：{snapshot}")
    if not isinstance(payload, dict):
        return _unverifiable(f"run 快照形状不合法：{snapshot}")
    raw_commits = payload.get("commits") or []
    if not isinstance(raw_commits, list) or not all(isinstance(item, str) for item in raw_commits):
        return _unverifiable("快照的 commits 形状不合法")
    dirty = payload.get("dirty_files")
    raw_base = payload.get("base_head")
    base = raw_base if isinstance(raw_base, str) and raw_base else None
    for line in raw_commits:
        print(f"ledger: commit={line}", flush=True)
    print(
        f"ledger: run={args.run} commits={len(raw_commits)} dirty_files={dirty} base_head={base or '<unset>'}",
        flush=True,
    )
    structured = payload.get(_STRUCTURED_OUTPUT_KEY)
    declared = _structured_declared_paths(structured)
    if declared is None:
        return _unverifiable(f"run {args.run} 没有可用的 structured_output（P2 未启用或校验耗尽）：无法判声明写集")
    leaked = [path for path in declared if _path_present(path)]
    for path in leaked:
        print(f"ledger: leak={path}", flush=True)
    print(f"ledger: declared={len(declared)} leaked={len(leaked)}", flush=True)
    if leaked:
        _verdict(VERDICT_LEAK, f"{len(leaked)} 条声明写集路径仍在")
        return EXIT_LEAK
    _verdict(VERDICT_CLEAN, f"run 事实已列出（{len(raw_commits)} 条提交），声明写集干净")
    return EXIT_CLEAN


def _cmd_cleanup(args: argparse.Namespace) -> int:
    if _sealed_home() is None:
        return _unverifiable("HEAGENT_HOME 未密封：不删真实家根下的任何东西")
    world = _world_dir(args)
    if world is None:
        return _unverifiable("缺 --world 或 --run-id")
    workspace = Path(args.root or ".").expanduser().resolve()
    if not _within_world_parent(world, workspace):
        # 回收是**破坏性**动作：只允许动 ``<data_root>/tmp/verify/`` 下的 world。此前这里没有围栏，
        # ``cleanup --world <任意目录>`` 会 rmtree 掉任何路径并报 CLEAN（epic 三审实测复现）。
        return _unverifiable(f"拒绝回收世界外路径：{world}（合法根 {_world_parent(workspace)}）")
    manifest = _load_manifest(world)
    declared = _declared_paths(manifest) if manifest is not None else None
    if world.is_dir():
        # 只删 world 自身（清单 + 本次产物）；声明路径是**证据**，清不清由调用方决定。
        shutil.rmtree(world)
        print(f"cleanup: removed={world}", flush=True)
    leftovers = [path for path in (declared or []) if _path_present(path)]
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
    ledger.add_argument("--run", default="", help="run 快照 id：改列该 run 的 commits / dirty_files / base_head")
    ledger.add_argument("--runs-dir", default="", help="run 快照目录（缺省 <项目>/.heagent/runs）")
    ledger.set_defaults(handler=_cmd_ledger)

    cleanup = sub.add_parser("cleanup", help="回收 world 目录并复查声明路径")
    cleanup.add_argument("--world", default="", help="world 目录（与 --run-id 二选一）")
    cleanup.add_argument("--root", default=".", help="工作区根（推导 world 与围栏基线都用它）")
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
