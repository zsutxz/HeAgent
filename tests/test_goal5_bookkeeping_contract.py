"""E83 记账面守卫：四份已放行规划产物 ⇄ `progress.md` 的 83.1 记录必须双向可达，收尾序只有一处真源。

判据出处：E83 三审镜头二 H1 / 镜头三 M2。在补这条守卫之前，「记账存在」这件事**没有任何自动化判据** ——
把 `docs/Goal-5/progress.md` 的 83.1 记录整条删掉，全仓测试仍绿，四份指针静默变成悬空引用
（注入实测：`pytest tests/test_auto_resume_single_entry.py tests/test_docs_links.py -q` ⇒ 14 passed / 5 passed）。

判据形态刻意做成「锚点 + 记录头」两条独立断言：
- 四份指针各含锚点字面 `2026-12-01 记录 · 83.1`（指针不指向别的同日记录）；
- `progress.md` 里真有一条以 `- 2026-12-01 **Step 07 收口（83.1` 开头的记录，且该段带四个短 sha 与收尾序真源
  （锚点不悬空）。
"""

from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
PROGRESS = REPO_ROOT / "docs/Goal-5/progress.md"

#: 指针锚点：四份产物统一写作 `2026-12-01 记录 · 83.1`，同日的其它 8 条 2026-12-01 记录不会被误指。
ANCHOR = "2026-12-01 记录 · 83.1"

#: 记账记录的头（`progress.md` 决策日志里那一条）。
RECORD_HEAD = "- 2026-12-01 **Step 07 收口（83.1"

#: 三审落改时点名的四个 `fix(e81)` 提交（记录里必须逐个出现）。
COMMITS = ("b5f0066a", "b214d2ab", "fc6ac862", "0b084d63")

#: 四份已放行的规划产物：它们各自只能「追加指针」，指针必须指向下面那条记录。
POINTERS = (
    REPO_ROOT / "docs/Goal-5/tickets/epic-81-auto-resume-hardening/tickets/E81-S05-drain-a822-plan.md",
    REPO_ROOT / "docs/Goal-5/tickets/epic-81-auto-resume-hardening/tickets/E81-S10-plan.md",
    REPO_ROOT / "docs/Goal-5/tickets/epic-81-auto-resume-hardening/epic-81-auto-resume-hardening-review.md",
    REPO_ROOT / "docs/Goal-5/step-08-system-integration-test/report.md",
)


def _progress_text() -> str:
    return PROGRESS.read_text(encoding="utf-8")


def _record_segment() -> str:
    """83.1 记录那一段（从记录头到下一个 `- 2026-` 时间戳或 `## ` 小节）。"""
    lines = _progress_text().splitlines(keepends=True)
    start = next((i for i, line in enumerate(lines) if line.startswith(RECORD_HEAD)), None)
    assert start is not None, f"progress.md 里没有 83.1 记录（期望以 {RECORD_HEAD!r} 开头）"
    end = start + 1
    while end < len(lines) and not (lines[end].startswith("- 2026-") or lines[end].startswith("## ")):
        end += 1
    return "".join(lines[start:end])


@pytest.mark.parametrize("pointer", POINTERS, ids=lambda path: path.name)
def test_every_pointer_carries_the_same_anchor(pointer: Path) -> None:
    """四份指针必须带同一个锚点（否则「按日期认记录」在同日 9 条里不可定位）。"""
    assert pointer.is_file(), f"指针文件不存在：{pointer}"
    text = pointer.read_text(encoding="utf-8")
    assert ANCHOR in text, f"{pointer.name} 缺锚点 {ANCHOR!r}（指针会指向同日任意一条记录）"


def test_the_anchor_is_not_dangling() -> None:
    """锚点必须真的解析到记录：记录头在、锚点也在（双向可达）。"""
    segment = _record_segment()
    assert ANCHOR in segment, "记录段里没有写出锚点字面 ⇒ 四份指针反向不可达（孤儿）"
    head = _progress_text().splitlines()
    assert any(line.startswith(RECORD_HEAD) for line in head), "记录头缺失 ⇒ 指针悬空"


def test_the_record_carries_the_four_commits_and_the_teardown_source() -> None:
    """记录正文必须带四个短 sha 与收尾序唯一真源（否则「记账补齐」只是标题）。"""
    segment = _record_segment()
    missing = [sha for sha in COMMITS if sha not in segment]
    assert not missing, f"记录段缺提交：{missing}"
    assert "settle_after_close" in segment, "记录段没写收尾序唯一真源 settle_after_close"


def test_settle_after_close_is_the_single_teardown_source() -> None:
    """`run_lifecycle.settle_after_close` 可导入，且入口层对它的调用点恰一处。"""
    from heagent.agent import run_lifecycle

    assert callable(run_lifecycle.settle_after_close), "settle_after_close 不是可调用对象"

    interactive = (REPO_ROOT / "src/heagent/cli/interactive.py").read_text(encoding="utf-8")
    assert interactive.count("settle_after_close(") == 1, (
        "入口层对 settle_after_close 的调用点不止一处 ⇒ 「收尾序只有一处真源」被破坏"
    )
