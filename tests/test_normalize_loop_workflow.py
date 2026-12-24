from pathlib import Path

from scripts.normalize_loop_workflow import normalize_workflow


def test_normalize_workflow_replaces_machine_specific_script_paths(tmp_path: Path) -> None:
    workflow = tmp_path / "workflow.md"
    workflow.write_text(
        "python C:/Users/skype/.heagent/skills/loop/scripts/goal_state.py resolve\n"
        "python .heagent/skills/loop/scripts/tickets.py status\n",
        encoding="utf-8",
    )

    normalized, changed = normalize_workflow(workflow)

    assert changed
    assert normalized == (
        "python $HEAGENT_SKILL_ROOT/scripts/goal_state.py resolve\n"
        "python $HEAGENT_SKILL_ROOT/scripts/tickets.py status\n"
    )


def test_normalize_workflow_is_idempotent(tmp_path: Path) -> None:
    workflow = tmp_path / "workflow.md"
    workflow.write_text(
        "python $HEAGENT_SKILL_ROOT/scripts/goal_state.py resolve\n",
        encoding="utf-8",
    )

    normalized, changed = normalize_workflow(workflow)

    assert not changed
    assert normalized == workflow.read_text(encoding="utf-8")
