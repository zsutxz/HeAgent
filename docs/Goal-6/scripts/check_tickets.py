"""在临时副本验证 Goal-6 读写。不修改实际票树。"""

# ruff: noqa: S101, S603  # 自检仅调用临时副本中的仓库脚本
import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any


def main() -> None:
    goal = Path(__file__).resolve().parents[1]
    with TemporaryDirectory(dir=goal / "scripts") as tmp:
        repo = Path(tmp)
        root = repo / "docs/Goal-6"
        engine = Path("_bmad/method/scripts/tickets.py")
        (repo / engine).parent.mkdir(parents=True)
        shutil.copyfile(goal.parents[1] / engine, repo / engine)
        shutil.copytree(goal / "tickets", root / "tickets")
        shutil.copyfile(goal / "epics.toml", root / "epics.toml")
        cli = root / "scripts/tickets.py"
        cli.parent.mkdir()
        shutil.copyfile(goal / "scripts/tickets.py", cli)

        def run(*args: str | Path, error: str | None = None) -> dict[str, Any]:
            result = subprocess.run([sys.executable, cli, *args], capture_output=True, encoding="utf-8")
            if error:
                assert result.returncode, result
                assert error in result.stderr, result
                return {}
            assert result.returncode == 0, result.stderr
            payload = json.loads(result.stdout)
            assert isinstance(payload, dict), result
            return payload

        epic = root / "tickets/epic-89-context-rules"
        dest = root / "tickets/epic-88-audit-remediation"
        before = run("status", root)
        assert before["counts"]["total"] == len(before["tickets"])
        assert not any(before.get(k) for k in ("problems", "order_conflict", "unpinned_after", "undeclared_after"))
        assert not any(t.get("drift") or t.get("unknown") for t in before["tickets"])
        ref = "89.1"
        plan = Path(run("find", root, ref)["plan"])
        assert plan.parent == epic / "tickets"
        ready = run("next", root)["ready_to_start"]
        if not plan.exists():
            assert [row["ref"] for row in ready] == [ref]
        run("status", goal, error="仅允许")
        for old in (root / "tickets/tickets.toml", epic / "tickets/tickets.toml", epic / "tickets/entries.toml"):
            old.touch()
            run("status", root, error="清单位置错误")
            old.unlink()
        if not plan.exists():
            run("mark", root, ref, "draft")
            assert plan.is_file()
            run("mark", root, ref, "ready-for-dev")
            assert run("find", root, ref)["status"] == "ready-for-dev"
        if not run("find", root, ref)["story_file"]:
            run("pull", epic, "1")
            assert Path(run("find", root, ref)["story_file"]).is_file()
        run("move", root, ref, dest)
        after = run("status", root)
        assert after["counts"]["total"] == before["counts"]["total"]
        assert not after.get("problems")
        assert not list(root.rglob("tickets.toml"))
        assert (dest / "tickets" / plan.name).exists()
        assert not plan.exists()
        print("Goal-6 临时副本检查通过")


if __name__ == "__main__":
    main()
