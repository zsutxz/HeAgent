"""用 ci.yml 的实际 job 条件验证发布矩阵，不执行发布步骤。"""

import ast

import pytest

from tests.test_release_workflow_contract import _release_condition


def _should_release(event: str, ref: str, release: bool | None) -> bool:
    # 只解释本工作流使用的谓词和布尔运算，保留原条件的括号与优先级。
    expression = _release_condition().replace("&&", " and ").replace("||", " or ")
    predicates = {
        "github.event_name == 'push'": event == "push",
        "github.event_name == 'workflow_dispatch'": event == "workflow_dispatch",
        "startsWith(github.ref, 'refs/tags/v')": ref.casefold().startswith("refs/tags/v"),
        "inputs.release": bool(release),
    }

    def evaluate(node: ast.expr) -> bool:
        if isinstance(node, ast.BoolOp):
            values = [evaluate(child) for child in node.values]
            return all(values) if isinstance(node.op, ast.And) else any(values)
        predicate = ast.unparse(node)
        assert predicate in predicates, f"unsupported release predicate: {predicate}"
        return predicates[predicate]

    return evaluate(ast.parse(expression, mode="eval").body)


@pytest.mark.parametrize("ref", ["refs/heads/master", "refs/tags/v1.2.3"])
@pytest.mark.parametrize("release,expected", [(None, False), (False, False), (True, True)])
def test_manual_release_requires_opt_in(ref: str, release: bool | None, expected: bool) -> None:
    assert _should_release("workflow_dispatch", ref, release) is expected


@pytest.mark.parametrize(
    "event,ref,expected",
    [
        ("push", "refs/tags/v1.2.3", True),
        ("push", "refs/tags/other", False),
        ("push", "refs/heads/master", False),
        ("push", "refs/heads/v1.2.3", False),
        ("pull_request", "refs/pull/1/merge", False),
        ("pull_request", "refs/tags/v1.2.3", False),
    ],
)
def test_only_version_tag_push_releases_automatically(event: str, ref: str, expected: bool) -> None:
    assert _should_release(event, ref, None) is expected
