"""Goal 工作流测试用的内联模板夹具。

仓库不再分发 ``he-goal`` 技能包（已归档到本机技能库），测试不能再从
``.heagent/skills/he-goal/templates/`` 读盘；这里保留一份占位符齐备的模板文案，
供 ``goal_workflow_root`` 夹具与 prompt/gate 装配测试共用，避免测试代码里散落多份副本。
"""

from __future__ import annotations

from pathlib import Path

PROMPT_TEMPLATE = (
    "{workflow_instructions}\n\n"
    "# Declarative workflow step\n"
    "Goal: {goal}\n"
    "Goal directory: {goal_dir}\n"
    "Goal document: {goal_document}\n"
    "Project output root: {output_root}\n"
    "Step: {step}\n"
    "{story_context}Role instructions:\n"
    "{role}\n"
    "Open question policy:\n"
    "{open_question_policy}\n"
    "Declared inputs:\n"
    "{inputs}\n"
    "{gate}Execute only this declared step. Write every durable non-code project artifact under the "
    "project output root; source code remains in its established repository location. Return the complete "
    "artifact body as your final response; do not return a summary, link, or claim that you wrote it elsewhere.\n"
)

GATE_TEMPLATE = "Gate requirements (hard, enforced on your final response):\n{sections}{acceptance}{rules}\n"


def write_templates(package_root: Path) -> None:
    """在技能包目录下写出 ``templates/{prompt,gate}.md``。"""
    templates = package_root / "templates"
    templates.mkdir(parents=True, exist_ok=True)
    (templates / "prompt.md").write_text(PROMPT_TEMPLATE, encoding="utf-8")
    (templates / "gate.md").write_text(GATE_TEMPLATE, encoding="utf-8")
