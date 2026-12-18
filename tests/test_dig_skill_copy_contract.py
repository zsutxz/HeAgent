"""dig 技能双副本同步守卫。

`.heagent/skills/dig/SKILL.md` 是 `.claude/skills/dig/SKILL.md` 的 HeAgent 适配派生
（头部引言即真源声明；HeAgent 侧补触发面并改落盘目录）。
两份是**语义同源、文字各自演进**，不做字节级断言；本测试钉住最危险的漂移：
真源声明丢失、落盘目录口径互串、共享语义锚点单边消失。
"""

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLAUDE_COPY = REPO / ".claude" / "skills" / "dig" / "SKILL.md"
HEAGENT_COPY = REPO / ".heagent" / "skills" / "dig" / "SKILL.md"


def test_heagent_copy_declares_derived_from_claude_source() -> None:
    text = HEAGENT_COPY.read_text(encoding="utf-8")
    assert ".claude/skills/dig/SKILL.md" in text, "派生副本头部必须保留真源声明"
    assert "真源" in text


def test_landing_dir_never_crosses() -> None:
    claude = CLAUDE_COPY.read_text(encoding="utf-8")
    heagent = HEAGENT_COPY.read_text(encoding="utf-8")
    assert "todo/dig_claude/" in claude, ".claude 版落盘口径 = todo/dig_claude/"
    assert "默认路径 `todo/dig_claude/`" not in heagent, "落盘口径不得指向 Claude 侧目录"
    assert "默认路径 `todo/dig/<主题>.md`" in heagent, ".heagent 版落盘口径 = todo/dig/"
    assert "默认路径 `todo/dig/<主题>.md`" not in claude, ".claude 版不得写 HeAgent 侧目录"


def test_shared_semantic_anchors_present_in_both() -> None:
    anchors = ("收敛呈报", "本次不做什么", "推荐答案", "回读校验")
    for copy in (CLAUDE_COPY, HEAGENT_COPY):
        text = copy.read_text(encoding="utf-8")
        missing = [a for a in anchors if a not in text]
        assert not missing, f"{copy} 缺共享锚点：{missing}"
