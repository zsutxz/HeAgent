"""``scripts/sync_research_skills.py`` 写进 frontmatter 的 description 引号规则。

description 有两个读者：YAML 标准解析器（互操作面）与 HeAgent 自家的宽档解析器（只剥外层引号、**不认转义**）。
两边都必须读回原文——所以不能靠 ``\\"`` / ``\\`` 转义来兜，读不了的组合要显性报错。

脚本不是包，按路径 importlib 加载（与 ``test_cpolar_publish.py`` 同一做法）。
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

from heagent.skills.skill_models import parse_skill_md

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "sync_research_skills.py"
_SPEC = importlib.util.spec_from_file_location("sync_research_skills_under_test", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
sync_mod = importlib.util.module_from_spec(_SPEC)
# 脚本里有 dataclass + ``from __future__ import annotations``：解析注解要经 ``sys.modules`` 找到本模块。
sys.modules[_SPEC.name] = sync_mod
_SPEC.loader.exec_module(sync_mod)

_SPECIMEN = sync_mod.SPECS[0]


def _read_back(value: str) -> str:
    """按真源格式造一份 SKILL.md，经脚本渲染后用 HeAgent 自家解析器读回 description。"""
    source = f"---\nname: demo\ndescription: {value}\n---\n\n# Demo\n\n正文。\n"
    rendered = sync_mod.render_skill_md(_SPECIMEN, source)
    return parse_skill_md(_SPECIMEN.name, rendered).description


@pytest.mark.parametrize(
    "value",
    [
        "plain description",
        'has "double" quotes',
        "it's single-quoted",
        'matches \\d+ and "quoted" text',
        "regex \\d+ only",
    ],
)
def test_quoted_description_is_valid_yaml_and_reads_back_verbatim(value: str) -> None:
    """引号规则产出的一行必须是合法 YAML 标量，且自家解析器读回原文。"""
    quoted = sync_mod._quote(value)

    if quoted.startswith("'"):
        assert quoted == f"'{value}'", "单引号标量内不能再出现单引号（否则须写成 ''，自家解析器不认）"
    else:
        assert json.loads(quoted) == value, "双引号 YAML 标量必须同时是合法 JSON 字符串（反斜杠都得转义）"
    assert _read_back(value) == value


@pytest.mark.parametrize("value", ['it\'s "both"', "it's \\d+"])
def test_a_description_that_cannot_be_quoted_safely_fails_loud(value: str) -> None:
    """单引号 + （双引号或反斜杠）：单行标量无解——显性报错，不产出坏 frontmatter。"""
    with pytest.raises(ValueError, match="description"):
        sync_mod._quote(value)
