from __future__ import annotations

from pathlib import Path

from heagent.cli.slash import load_custom_commands


def test_dig_slash_command_loads_skill_guidance_and_forwards_arguments(tmp_path: Path) -> None:
    skill = Path(".heagent/skills/dig/SKILL.md").read_text(encoding="utf-8")
    command = Path(".heagent/commands/dig.md").read_text(encoding="utf-8")
    assert "## Steps" in skill
    assert "$ARGUMENTS" in command

    command_path = tmp_path / "dig.md"
    command_path.write_text(command, encoding="utf-8")
    loaded = load_custom_commands([tmp_path])

    assert len(loaded) == 1
    assert loaded[0].name == "dig"
    assert loaded[0].prompt.endswith("$ARGUMENTS")


def test_dig_argument_template_replacement() -> None:
    from heagent.cli.interactive import _render_command_prompt

    prompt = "主题：$ARGUMENTS"
    assert _render_command_prompt(prompt, "新增项目的验收范围") == "主题：新增项目的验收范围"
