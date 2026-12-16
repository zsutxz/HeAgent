"""Compose 双卷契约。真实挂载和非 root 权限另见 deploy/README.md。"""

from pathlib import Path

import pytest
import yaml

from heagent.pub.workspace import WorkspacePaths

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
SERVICE = COMPOSE["services"]["heagent"]
ENV = dict(item.split("=", 1) for item in SERVICE["environment"])


def test_read_only_service_with_two_writable_volumes() -> None:
    assert SERVICE["read_only"] is True
    assert SERVICE["tmpfs"] == ["/tmp"]
    assert "user" not in SERVICE
    assert ENV["HEAGENT_HOME"] == "/data/heagent"
    assert "HEAGENT_DATA_DIR" not in ENV
    assert sorted(SERVICE["volumes"]) == sorted(
        [
            "heagent_data:/data/heagent",
            "heagent_project:/app/.heagent",
            "./.env.production:/app/.env:ro",
        ]
    )
    for name in ("heagent_data", "heagent_project"):
        assert COMPOSE["volumes"][name] == {"driver": "local"}


def test_image_prepares_mounts_before_switching_user() -> None:
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    runner = dockerfile.rsplit("\nFROM ", 1)[1].replace("\\\n", " ")
    assert "\nWORKDIR /app\n" in runner
    setup, user = runner.rsplit("\nUSER ", 1)
    assert user.splitlines()[0] == "heagent"
    assert setup.index("mkdir -p /app/.heagent /data/heagent") < setup.index(
        "chown heagent:heagent /app /app/.heagent /data/heagent"
    )


def _targets(root: Path) -> tuple[Path, ...]:
    paths = WorkspacePaths.from_root(root)
    return (paths.sessions / "probe", paths.ledger / "probe", paths.runs / "probe", paths.memory_file, paths.cron_file)


@pytest.mark.parametrize("missing", [None, "heagent_data", "heagent_project"])
def test_reopen_storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: str | None) -> None:
    # 用临时目录代表卷，重新构造 WorkspacePaths 时只保留指定的卷。
    root = tmp_path / "app"
    home = tmp_path / ENV["HEAGENT_HOME"].lstrip("/")
    monkeypatch.setenv("HEAGENT_HOME", str(home))
    project = root / ".heagent"
    targets = _targets(root)
    assert all(path.is_relative_to(home / "projects") for path in targets[:2])
    assert all(path.is_relative_to(project) for path in targets[2:])
    assert len(set(targets)) == 5
    for path in targets:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(path.name, encoding="utf-8")

    mounts = {
        name: tmp_path / dest.lstrip("/")
        for name, dest in (v.split(":") for v in SERVICE["volumes"] if v.count(":") == 1)
    }
    assert mounts == {"heagent_data": home, "heagent_project": project}
    volume = mounts[missing] if missing else None
    if volume is not None:
        volume.rename(tmp_path / "detached")
        volume.mkdir()
    for path in _targets(root):
        if volume is not None and path.is_relative_to(volume):
            with pytest.raises(FileNotFoundError):
                path.read_text(encoding="utf-8")
        else:
            assert path.read_text(encoding="utf-8") == path.name
