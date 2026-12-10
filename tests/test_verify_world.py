"""`scripts/verify_world.py` 的三档退出码承兑（E85-S04 / R3 · R4）。

判据只认**子进程退出码 + 稳定输出行**——`ledger` 的语义就是「一条命令说清这次 run 有没有留痕」，
所以测试也走同一条命令行面（不 import 脚本内部函数，避免「函数对、CLI 错」的假绿）。

三档互斥（`docs/testing.md` §二 与 `scripts/verify_baseline.py` 的 VERDICT 词汇同形，新增 `LEAK`）：

- ``0 CLEAN``：声明的路径全都不存在；
- ``1 LEAK``：至少一条还在，且**逐条点名**；
- ``2 UNVERIFIABLE``：不具备取证条件（HEAGENT_HOME 未密封 / 无 docker / 清单损坏 /
  声明需要真 provider 却没 key）。这一档**绝不退化成 0**——「没验」不等于「干净」。

夹具一律给 `HEAGENT_HOME` 一个 `tmp_path`：world 落 `<家根>/projects/<slug>/tmp/verify/<run_id>/`，
测试不会碰真实家根；`PATH` 在 `doctor` 用例里被换成空目录，「无 docker」是**造**出来的而不是假设宿主没有。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "verify_world.py"


def _run(args: list[str], *, home: Path | None, path_override: str | None = None) -> subprocess.CompletedProcess[str]:
    """跑一次 CLI：``home=None`` 表示**不**设 ``HEAGENT_HOME``（未密封档）。"""
    env = {key: value for key, value in os.environ.items() if key not in {"DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY"}}
    env["PYTHONPATH"] = str(REPO_ROOT / "src")
    if home is not None:
        env["HEAGENT_HOME"] = str(home)
    else:
        env.pop("HEAGENT_HOME", None)
    if path_override is not None:
        env["PATH"] = path_override
    return subprocess.run(  # noqa: S603  # nosec B603 - 被测对象就是这个脚本的 CLI 面
        [sys.executable, str(SCRIPT), *args],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )


def _world_dir(stdout: str) -> Path:
    for line in stdout.splitlines():
        if line.startswith("create: world="):
            return Path(line.split("world=", 1)[1].strip())
    raise AssertionError(f"create 没打印 world 路径：{stdout!r}")


def test_clean_world_exits_zero(tmp_path: Path) -> None:
    """声明路径全都不存在 ⇒ ``0`` + ``VERDICT: CLEAN``（且 world 落在密封家根下）。"""
    home = tmp_path / "home"
    leak = tmp_path / "never-created.txt"
    created = _run(["create", "--root", str(tmp_path), "--declare", str(leak)], home=home)
    assert created.returncode == 0, created.stdout + created.stderr
    world = _world_dir(created.stdout)
    assert home in world.parents, "world 必须落在 HEAGENT_HOME 下（不在真实家根）"

    ledger = _run(["ledger", "--world", str(world)], home=home)

    assert ledger.returncode == 0, ledger.stdout
    assert "[verify-world] VERDICT: CLEAN" in ledger.stdout
    assert "ledger: declared=1 leaked=0" in ledger.stdout


def test_leak_names_the_surviving_path_and_exits_one(tmp_path: Path) -> None:
    """声明路径仍在 ⇒ ``1`` + ``VERDICT: LEAK``，且输出**点名**那条路径（可运维）。"""
    home = tmp_path / "home"
    leak = tmp_path / "leftover.txt"
    created = _run(["create", "--root", str(tmp_path), "--declare", str(leak)], home=home)
    world = _world_dir(created.stdout)
    leak.write_text("trace\n", encoding="utf-8")

    ledger = _run(["ledger", "--world", str(world)], home=home)

    assert ledger.returncode == 1, ledger.stdout
    assert "[verify-world] VERDICT: LEAK" in ledger.stdout
    assert f"ledger: leak={leak}" in ledger.stdout


def test_unverifiable_never_degrades_to_zero(tmp_path: Path) -> None:
    """不具备取证条件的四档全部 ``2``：未密封 / 无 docker / 无 key / 清单缺失。"""
    home = tmp_path / "home"
    leak = tmp_path / "never.txt"

    # ① 未密封 HEAGENT_HOME：连创建都拒绝（不写真实家根）
    unsealed = _run(["create", "--root", str(tmp_path), "--declare", str(leak)], home=None)
    assert unsealed.returncode == 2, unsealed.stdout
    assert "[verify-world] VERDICT: UNVERIFIABLE" in unsealed.stdout

    # ② doctor 找不到 docker（PATH 换成空目录 = 造出来的缺失，不依赖宿主实况）
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    doctor = _run(["doctor"], home=home, path_override=str(empty_bin))
    assert doctor.returncode == 2, doctor.stdout
    assert "check=docker_cli ok=no" in doctor.stdout
    assert "[verify-world] VERDICT: UNVERIFIABLE" in doctor.stdout

    # ③ 声明需要真 provider 但没有任何 key
    provider_world = _world_dir(
        _run(["create", "--root", str(tmp_path), "--declare", str(leak), "--requires-provider"], home=home).stdout
    )
    no_key = _run(["ledger", "--world", str(provider_world)], home=home)
    assert no_key.returncode == 2, no_key.stdout
    assert "provider" in no_key.stdout

    # ④ world 目录 / 清单缺失
    missing = _run(["ledger", "--world", str(tmp_path / "no-such-world")], home=home)
    assert missing.returncode == 2, missing.stdout
    assert "[verify-world] VERDICT: UNVERIFIABLE" in missing.stdout


def test_cleanup_refuses_paths_outside_the_world_root(tmp_path: Path) -> None:
    """三审落改：`cleanup` 是破坏性动作，只许动 `<data_root>/tmp/verify/` 下的 world。

    此前没有围栏：`cleanup --world <任意目录>` 会 rmtree 掉任何路径并报 CLEAN（epic 三审实测复现）。
    """
    home = tmp_path / "home"
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "keep.txt").write_text("precious\n", encoding="utf-8")

    cleanup = _run(["cleanup", "--world", str(victim), "--root", str(tmp_path)], home=home)

    assert cleanup.returncode == 2, cleanup.stdout
    assert "[verify-world] VERDICT: UNVERIFIABLE" in cleanup.stdout
    assert victim.is_dir(), "越界的 cleanup 不许动盘面"
    assert (victim / "keep.txt").read_text(encoding="utf-8") == "precious\n"


def test_cleanup_removes_a_real_world(tmp_path: Path) -> None:
    """合法 world：回收目录 ⇒ `0 CLEAN`；随后 `ledger` 找不到它 ⇒ `2 UNVERIFIABLE`。"""
    home = tmp_path / "home"
    created = _run(["create", "--root", str(tmp_path)], home=home)
    world = _world_dir(created.stdout)

    cleanup = _run(["cleanup", "--world", str(world), "--root", str(tmp_path)], home=home)

    assert cleanup.returncode == 0, cleanup.stdout
    assert f"cleanup: removed={world}" in cleanup.stdout
    assert not world.exists()
    assert _run(["ledger", "--world", str(world)], home=home).returncode == 2


def test_ledger_run_lists_snapshot_facts(tmp_path: Path) -> None:
    """`ledger --run <id>`：只读快照，逐条列 `commits` 并给出 `dirty_files` / `base_head`。"""
    home = tmp_path / "home"
    runs = tmp_path / "runs"
    runs.mkdir()
    (runs / "run-abc.json").write_text(
        json.dumps(
            {
                "prompt": "跑一遍门禁",
                "commits": ["abc1234\tfeat: 加一个文件", "def5678\ttest: 补一例"],
                "dirty_files": 2,
                "base_head": "deadbeef",
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    ledger = _run(["ledger", "--run", "run-abc", "--runs-dir", str(runs), "--root", str(tmp_path)], home=home)

    assert ledger.returncode == 0, ledger.stdout
    assert "ledger: commit=abc1234\tfeat: 加一个文件" in ledger.stdout
    assert "ledger: commit=def5678\ttest: 补一例" in ledger.stdout
    assert "ledger: run=run-abc commits=2 dirty_files=2 base_head=deadbeef" in ledger.stdout
    assert "[verify-world] VERDICT: CLEAN" in ledger.stdout


def test_ledger_run_without_snapshot_is_unverifiable(tmp_path: Path) -> None:
    """快照不存在 ⇒ `2`（「没读到事实」不是「干净」）。"""
    home = tmp_path / "home"
    runs = tmp_path / "runs"
    runs.mkdir()

    ledger = _run(["ledger", "--run", "nope", "--runs-dir", str(runs), "--root", str(tmp_path)], home=home)

    assert ledger.returncode == 2, ledger.stdout
    assert "[verify-world] VERDICT: UNVERIFIABLE" in ledger.stdout
