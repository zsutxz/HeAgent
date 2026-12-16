"""静态检查最终镜像的 OCI 版本标签及构建参数作用域。"""

from pathlib import Path

import pytest

DOCKERFILE = Path(__file__).resolve().parents[1] / "Dockerfile"
VERSION_LABEL = 'LABEL org.opencontainers.image.version="${VERSION}"'


def _check_version_scope(text: str) -> None:
    lines = [line.strip() for line in text.replace("\\\n", " ").splitlines()]
    stages = [i for i, line in enumerate(lines) if line.upper().startswith("FROM ")]
    assert "ARG VERSION=unknown" in lines[: stages[0]]
    assert lines[stages[-1]].lower().endswith(" as runner")
    runner = lines[stages[-1] + 1 :]
    labels = [line for line in runner if line.startswith("LABEL org.opencontainers.image.version=")]
    assert labels == [VERSION_LABEL]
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
