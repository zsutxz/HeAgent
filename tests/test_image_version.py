"""静态检查最终镜像的 OCI 版本标签及构建参数作用域。"""

import shlex
from pathlib import Path

import pytest

DOCKERFILE = Path(__file__).resolve().parents[1] / "Dockerfile"
VERSION_KEY = "org.opencontainers.image.version"
VERSION_LABEL = f'LABEL {VERSION_KEY}="${{VERSION}}"'


def _check_version_scope(text: str) -> None:
    # Docker 在拼接续行前移除整行注释。
    active = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    lines = [line.strip() for line in active.replace("\\\n", "").splitlines() if line.strip()]
    stages = [i for i, line in enumerate(lines) if line.upper().startswith("FROM ")]
    assert "ARG VERSION=unknown" in lines[: stages[0]]
    assert lines[stages[-1]].lower().endswith(" as runner")
    runner = lines[stages[-1] + 1 :]
    labels = []
    for line in runner:
        if line.split(maxsplit=1)[0].upper() == "LABEL":
            for field in shlex.split(line)[1:]:
                if field.partition("=")[0] == VERSION_KEY:
                    labels.append(line)
    assert labels == [VERSION_LABEL], "runner 必须且只能声明一次规范版本标签"
    before_label = runner[: runner.index(VERSION_LABEL)]
    assert "ARG VERSION" in before_label, "runner 必须在版本标签前引入 ARG VERSION"
    for line in before_label:
        if line.startswith("ENV "):
            assert all(item.split("=", 1)[0] != "VERSION" for item in line.split()[1:])


def test_runner_version_label_uses_build_arg() -> None:
    _check_version_scope(DOCKERFILE.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    ("before_runner", "after_label"),
    [("", ""), ("FROM base AS builder\nARG VERSION\n", ""), ("", "ARG VERSION")],
    ids=["global-only", "builder-only", "too-late"],
)
def test_version_out_of_scope(before_runner: str, after_label: str) -> None:
    text = f"ARG VERSION=unknown\n{before_runner}FROM base AS runner\n{VERSION_LABEL}\n{after_label}"
    with pytest.raises(AssertionError, match="runner 必须"):
        _check_version_scope(text)


@pytest.mark.parametrize(
    "label",
    [
        f"# {VERSION_LABEL}",
        f'{VERSION_LABEL}\nLABEL owner=ci {VERSION_KEY}="stale"',
        f'{VERSION_LABEL}\nlabel owner="build team" \\\n    # metadata\n    "{VERSION_KEY}"=stale',
        f"{VERSION_LABEL} {VERSION_KEY}=stale",
    ],
    ids=["comment", "second-key", "continued-quoted-key", "duplicate-key"],
)
def test_runner_rejects_missing_or_overridden_version(label: str) -> None:
    text = f"ARG VERSION=unknown\nFROM base AS runner\nARG VERSION\n{label}"
    with pytest.raises(AssertionError, match="规范版本标签"):
        _check_version_scope(text)


def test_runner_ignores_version_in_comments_and_label_values() -> None:
    text = f"ARG VERSION=unknown\nFROM base AS runner\nARG VERSION\n{VERSION_LABEL}\n"
    _check_version_scope(text + f'# LABEL {VERSION_KEY}=old\nLABEL description="example {VERSION_KEY}=old"')
