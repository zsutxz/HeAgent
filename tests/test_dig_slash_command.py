from __future__ import annotations

from pathlib import Path

from heagent.cli.interactive import _render_command_prompt
from heagent.cli.slash import load_custom_commands
from heagent.pub.workspace import heagent_home
from heagent.skills import SkillStore
from heagent.skills.skill_store import default_skill_roots


def test_dig_slash_command_loads_skill_guidance_and_forwards_arguments(tmp_path: Path) -> None:
    # conftest 将 HEAGENT_HOME 指向临时目录，干净检出也能验证系统技能加载。
    skill = heagent_home() / "skills/dig/SKILL.md"
    skill.parent.mkdir(parents=True)
    guidance = "---\nname: dig\ndescription: 需求澄清\ntriggers: [dig]\n---\n## Steps\n先澄清目标。"
    skill.write_text(guidance, encoding="utf-8")
    store = SkillStore(default_skill_roots(tmp_path))
    commands = load_custom_commands([Path(__file__).resolve().parents[1] / ".heagent/commands"])
    [command] = [item for item in commands if item.name == "dig"]
    assert command.prompt.endswith("$ARGUMENTS")
    prompt = _render_command_prompt(command.prompt, "新增项目的验收范围")
    assert prompt.endswith("新增项目的验收范围")
    assert [match.name for match in store.match_skill_details(prompt, threshold=0.3)] == ["dig"]
    assert store.load("dig") == guidance


def test_dig_argument_template_replacement() -> None:
    prompt = "主题：$ARGUMENTS"
    assert _render_command_prompt(prompt, "新增项目的验收范围") == "主题：新增项目的验收范围"
