"""仓库维护 Claude 版 dig。HeAgent 版随系统技能库安装，项目只保留命令。"""

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
CLAUDE_COPY = REPO / ".claude" / "skills" / "dig" / "SKILL.md"


def test_dig_is_not_duplicated_in_project_skills() -> None:
    assert not (REPO / ".heagent" / "skills" / "dig" / "SKILL.md").exists()


def test_claude_dig_uses_its_own_landing_dir() -> None:
    claude = CLAUDE_COPY.read_text(encoding="utf-8")
    assert "todo/dig_claude/" in claude, ".claude 版落盘口径 = todo/dig_claude/"
    assert "默认路径 `todo/dig/<主题>.md`" not in claude, ".claude 版不得写 HeAgent 侧目录"


def test_claude_dig_preserves_clarification_steps() -> None:
    anchors = ("收敛呈报", "本次不做什么", "推荐答案", "回读校验")
    text = CLAUDE_COPY.read_text(encoding="utf-8")
    assert [a for a in anchors if a not in text] == []
