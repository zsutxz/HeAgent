"""验证基线比较对 pytest 空选集的判定。"""

from unittest.mock import Mock

import pytest

from scripts import verify_baseline

_FILTERED = (5, "1 deselected in 0.01s")
_PASSED = (0, "1 passed, 1 deselected in 0.01s")


@pytest.mark.parametrize(
    ("work", "base", "code", "verdict"),
    [
        (_FILTERED, _FILTERED, 2, "inconclusive"),
        (_FILTERED, _PASSED, 2, "inconclusive"),
        (_PASSED, _FILTERED, 2, "inconclusive"),
        (_PASSED, _PASSED, 0, "clean"),
    ],
)
def test_filtered_selection(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    work: tuple[int, str],
    base: tuple[int, str],
    code: int,
    verdict: str,
) -> None:
    monkeypatch.setattr(verify_baseline, "_head_sha", lambda: "test")
    monkeypatch.setattr(verify_baseline, "_add_worktree", lambda path: None)
    monkeypatch.setattr(verify_baseline, "_remove_worktree", lambda path: None)
    monkeypatch.setattr(verify_baseline, "_run", Mock(side_effect=[work, base]))

    assert verify_baseline.main(["-k", "selected"]) == code
    captured = capsys.readouterr()
    assert f"VERDICT: {verdict}" in captured.out + captured.err
