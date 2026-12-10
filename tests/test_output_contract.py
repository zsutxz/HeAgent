"""输出契约纯函数（E86-S02 / R2 · R4）。

只测 ``agent/output_contract.py`` 的三个纯函数：不跑 run、不碰 provider、不写盘。判据要钉住四件事：

1. **正常提取**：``<tag>`` 之间的 JSON 能取到，取**最后一段**（一次回答里模型可能先举例再交付）；
2. **缺失 / 坏**：没有标签、JSON 坏、顶层不是对象 ⇒ 一律 ``None``（不抛——格式不合规是常态）；
3. **schema 判定**：缺键 / `tag` 空 / `payload` 为 null / `declared_paths` 形状错都进问题清单；
4. **完成标记只看尾巴**：中段的同名提及不触发，结尾 200 字符内命中才返回 marker，空 marker 零扫描。
"""

from __future__ import annotations

from typing import Any

import pytest

from heagent.agent.output_contract import detect_marker, extract_tagged_json, validate_payload


def test_extract_takes_the_last_tagged_block() -> None:
    """正常：标签块里的 JSON 能取到；同名块取**最后一段**（先举例后交付的模型不吃亏）。"""
    example = '<result>{"tag": "demo", "payload": {}}</result>'
    delivered = '<result>{"tag": "done", "payload": {"x": 1}}</result>'
    text = f"先给个例子：{example}\n交付：{delivered}"

    payload = extract_tagged_json(text, "result")

    assert payload == {"tag": "done", "payload": {"x": 1}}


def test_extract_strips_a_code_fence() -> None:
    """模型最常见的「多此一举」：块里套 ```json 围栏——去掉围栏后照样解析。"""
    text = '<result>\n```json\n{"tag": "done", "payload": {}}\n```\n</result>'

    assert extract_tagged_json(text, "result") == {"tag": "done", "payload": {}}


@pytest.mark.parametrize(
    ("text", "tag"),
    [
        ("这条回答没有标签", "result"),  # 缺标签
        ("<result>不是 JSON</result>", "result"),  # JSON 坏
        ('<result>["列表不是对象"]</result>', "result"),  # 顶层非对象
        ('<result>{"tag": "done"}</result>', ""),  # 关闭档：tag 空 ⇒ 零扫描
    ],
)
def test_extract_returns_none_on_bad_input(text: str, tag: str) -> None:
    """缺失 / 坏 JSON / 顶层非对象 / 空 tag ⇒ ``None``，且**不抛**。"""
    assert extract_tagged_json(text, tag) is None


def test_validate_payload_accepts_a_well_formed_payload() -> None:
    """合规：``tag`` 非空 + ``payload`` 存在 + ``declared_paths`` 是字符串列表。"""
    assert validate_payload({"tag": "done", "payload": {"declared_paths": [".heagent/tmp/a"]}}) == []


@pytest.mark.parametrize(
    ("payload", "fragment"),
    [
        ({"payload": {}}, "missing keys: tag"),  # 缺 tag
        ({"tag": "done"}, "missing keys: payload"),  # 缺 payload
        ({"tag": "  ", "payload": {}}, "tag must be a non-empty string"),  # tag 空串
        ({"tag": "done", "payload": None}, "payload must not be null"),  # payload 为 null
        ({"tag": "done", "payload": {"declared_paths": "a,b"}}, "declared_paths must be a list of strings"),
    ],
)
def test_validate_payload_reports_each_violation(payload: dict[str, Any], fragment: str) -> None:
    """逐条违规都进问题清单（重问时把清单喂给模型，所以要具体）。"""
    problems = validate_payload(payload)

    assert problems, f"违规没被发现：{payload!r}"
    assert any(fragment in problem for problem in problems), problems


def test_detect_marker_only_looks_at_the_tail() -> None:
    """完成标记只看结尾 200 字符：中段提及不触发，结尾命中才返回 marker。"""
    buried = "等拿到 DONE 之后再继续。" + "…" * 200 + "还有别的事要问。"
    assert detect_marker(buried, "DONE") is None

    assert detect_marker("剩下的你自己决定。\nDONE", "DONE") == "DONE"


@pytest.mark.parametrize(("text", "marker"), [("DONE", ""), ("", "DONE")])
def test_detect_marker_is_a_no_op_when_either_side_is_empty(text: str, marker: str) -> None:
    """空 marker（关闭档）或空文本 ⇒ ``None``（零扫描）。"""
    assert detect_marker(text, marker) is None
