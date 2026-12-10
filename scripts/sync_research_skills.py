"""把 `.claude/skills/research*` 的调研技能同步成 HeAgent 技能包（落 `.heagent/skills/`）。

为什么需要：HeAgent 的技能根只有 `~/.heagent/skills` 与 `<repo>/.heagent/skills`，`.claude/skills/`
对它不可见；而 `researchdeep` / `researchclaude` / `researchskill` / `researchanthropic` 的真源在
`.claude/skills/`（Claude Code 项目级技能）。不同步就 `skill_load` 解析不到、cron 与手工点名单也点不到。

做法（幂等，可反复跑）：
1. 读 `.claude/skills/<name>/SKILL.md`，取 frontmatter 的 `description` 与正文；
2. 正文的一级标题丢弃、二至五级标题各降一级，整段挪进 `## Steps`；另补一行 `## Pattern`
   （技能匹配器只读这两节，见 `src/heagent/skills/skill_models.py::parse_skill_md`）；
3. frontmatter 重写成 HeAgent 触发面四键（`name` / `description` / `triggers` / `negative_triggers`，
   触发词表就是本文件里的 `SPECS`——这是手写内容，不从真源推导）；
4. 写 `meta.yaml`（`tags` / `created` / `priority` / `usage_count`），已存在的
   `created` / `usage_count` / `last_used` 原样保留，避免重跑把统计清零。

用法::

    python scripts/sync_research_skills.py            # 同步写盘
    python scripts/sync_research_skills.py --check    # 只比对不写盘（有漂移则退出码 1）

退出码：``0`` = 已同步/无漂移；``1`` = 真源缺失 / 漂移存在。
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC_ROOT = ROOT / ".claude" / "skills"
DST_ROOT = ROOT / ".heagent" / "skills"

_FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.S)
_DESCRIPTION_RE = re.compile(r"^description:\s*(.*)$", re.M)
_HEADING_RE = re.compile(r"^(#{2,5}) ")
_TITLE_RE = re.compile(r"^# ")

#: 手写的 `meta.yaml` 行，重跑时按行名保留（统计面不清零）。
_KEEP_META_KEYS = ("created", "usage_count", "last_used")


@dataclass(frozen=True)
class SkillSpec:
    """一个调研技能的 heagent 侧适配参数（正文来自真源，触发面是手写内容）。"""

    name: str
    pattern: str
    triggers: tuple[str, ...]
    negative_triggers: tuple[str, ...]
    tags: tuple[str, ...]
    priority: int


SPECS: tuple[SkillSpec, ...] = (
    SkillSpec(
        name="researchdeep",
        pattern="深度调研|深调研|学术调研|文献综述|主题调研|资料调研|深度研究|deep research",
        triggers=(
            "深度调研",
            "深调研",
            "学术调研",
            "文献综述",
            "主题调研",
            "深度研究",
            "deep research",
            "researchdeep",
        ),
        negative_triggers=(
            "新闻",
            "新闻日报",
            "运行数据统计",
            "模型用量统计",
            "skill 写作",
            "代码评审",
            "提交代码",
            "端口排查",
            "matt-research",
            "researchclaude",
            "researchskill",
        ),
        tags=("research", "调研", "文献", "深度调研"),
        priority=2,
    ),
    SkillSpec(
        name="researchclaude",
        pattern="claude code 最新功能|claude 学习资料|claude 新功能|claude 新特性|claude 版本|跟进 claude|claude 教程|claude 更新",
        triggers=(
            "claude code 最新功能",
            "claude 学习资料",
            "claude 新功能",
            "claude 新特性",
            "claude 版本",
            "跟进 claude",
            "claude 教程",
            "researchclaude",
        ),
        negative_triggers=(
            "新闻",
            "新闻日报",
            "运行数据统计",
            "模型用量统计",
            "代码评审",
            "提交代码",
            "端口排查",
            "深度调研",
            "researchdeep",
        ),
        tags=("research", "claude", "claude code", "学习资料"),
        priority=2,
    ),
    SkillSpec(
        name="researchskill",
        pattern="skill 编写方法|skill 写作|skill 设计|调研 skill|skill 研究报告|skill 技巧|skill research",
        triggers=(
            "skill 编写方法",
            "skill 写作",
            "skill 设计",
            "调研 skill",
            "skill 研究报告",
            "skill 技巧",
            "researchskill",
        ),
        negative_triggers=(
            "新闻",
            "新闻日报",
            "运行数据统计",
            "模型用量统计",
            "代码评审",
            "提交代码",
            "端口排查",
            "agent 前沿技术",
            "researchagent",
        ),
        tags=("research", "skill", "写作方法", "gitHub 案例"),
        priority=2,
    ),
    SkillSpec(
        name="researchanthropic",
        pattern="anthropic 官方|anthropic 博客|anthropic 教程|anthropic 指南|anthropic 最佳实践|anthropic engineering|anthropic 译文",
        triggers=(
            "anthropic 官方",
            "anthropic 博客",
            "anthropic 教程",
            "anthropic 指南",
            "anthropic 最佳实践",
            "anthropic engineering",
            "researchanthropic",
        ),
        negative_triggers=(
            "新闻",
            "新闻日报",
            "claude code 版本",
            "claude 新功能",
            "运行数据统计",
            "模型用量统计",
            "代码评审",
            "提交代码",
            "端口排查",
            "深度调研",
            "skill 写作",
            "researchclaude",
            "researchdeep",
            "researchskill",
        ),
        tags=("research", "anthropic", "官方文档", "教程", "译文"),
        priority=2,
    ),
)


def _quote(value: str) -> str:
    """给 description 套 YAML 引号，且不靠转义：HeAgent 自家的 frontmatter 解析器只剥外层引号，不认 `\\"` `\\`。

    含 `"` 或反斜杠 ⇒ 单引号（两者在单引号标量里都是字面量；反斜杠放进双引号会被 YAML 当转义）；
    否则双引号。含 `'` 又含 `"` / 反斜杠时单行标量无解 ⇒ 显性报错，不产出读不回原文的 frontmatter。
    """
    if "'" in value and ('"' in value or "\\" in value):
        raise ValueError("description 同时含单引号与双引号/反斜杠，写不成两家解析器都能读回原文的 YAML 标量")
    if '"' in value or "\\" in value:
        return f"'{value}'"
    return f'"{value}"'


def _split_frontmatter(text: str) -> tuple[str, str]:
    """拆出（frontmatter 文本, 正文）；没有 frontmatter 时前者为空串。"""
    match = _FRONTMATTER_RE.match(text)
    if match is None:
        return "", text.lstrip("\r\n")
    return match.group(1), text[match.end() :].lstrip("\r\n")


def _demote_headings(body: str) -> list[str]:
    """丢掉正文首个人工一级标题，其余 2–5 级标题各降一级（整体进 `## Steps` 后仍合规）。"""
    lines: list[str] = []
    for line in body.splitlines():
        if not lines and _TITLE_RE.match(line):
            continue
        match = _HEADING_RE.match(line)
        lines.append(f"#{line}" if match else line)
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def render_skill_md(spec: SkillSpec, source_text: str) -> str:
    """按真源正文 + 本文件的手写触发面，渲染 heagent 侧 `SKILL.md` 全文。"""
    front, body = _split_frontmatter(source_text)
    desc_match = _DESCRIPTION_RE.search(front)
    if desc_match is None:
        raise ValueError(f"{spec.name}: 真源 frontmatter 缺 description")
    description = desc_match.group(1).strip().strip('"').strip("'")
    try:
        quoted = _quote(description)
    except ValueError as exc:
        raise ValueError(f"{spec.name}: {exc}") from exc
    head = [
        "---",
        f"name: {spec.name}",
        f"description: {quoted}",
        "triggers: [" + ", ".join(spec.triggers) + "]",
        "negative_triggers: [" + ", ".join(spec.negative_triggers) + "]",
        "---",
        "",
        f"# {spec.name}",
        "",
        f"> HeAgent 侧适配副本：真源 = `.claude/skills/{spec.name}/SKILL.md`（Claude Code 项目级技能）。",
        "> 本包只把它搬进 HeAgent 技能根并补触发面，不新增方法论；真源更新后重跑",
        "> `python scripts/sync_research_skills.py`，不要直接改本文件。",
        "",
        "## Pattern",
        spec.pattern,
        "",
        "## Steps",
        "",
    ]
    return "\n".join(head + _demote_headings(body)) + "\n"


def render_meta_yaml(spec: SkillSpec, existing: str) -> str:
    """渲染 `meta.yaml`：统计面键从既有文件原样继承，其余按 `SPECS` 写。"""
    kept: dict[str, str] = {}
    for line in existing.splitlines():
        for key in _KEEP_META_KEYS:
            if line.startswith(f"{key}:"):
                kept[key] = line.split(":", 1)[1].strip()
    created = kept.get("created") or date.today().isoformat()
    usage = kept.get("usage_count", "0")
    lines = [
        f"canonical_id: {spec.name}",
        "tags: [" + ", ".join(spec.tags) + "]",
        f"created: {created}",
        f"priority: {spec.priority}",
        f"usage_count: {usage}",
    ]
    if "last_used" in kept:
        lines.append(f"last_used: {kept['last_used']}")
    return "\n".join(lines) + "\n"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8") if path.exists() else ""


def sync(check_only: bool) -> int:
    """同步（或只比对）全部 `SPECS`；返回进程退出码。"""
    problems: list[str] = []
    for spec in SPECS:
        source = SRC_ROOT / spec.name / "SKILL.md"
        if not source.exists():
            problems.append(f"真源缺失: {source.relative_to(ROOT)}")
            continue
        skill_md = render_skill_md(spec, source.read_text(encoding="utf-8"))
        dst_dir = DST_ROOT / spec.name
        meta_yaml = render_meta_yaml(spec, _read(dst_dir / "meta.yaml"))
        for filename, expected in (("SKILL.md", skill_md), ("meta.yaml", meta_yaml)):
            target = dst_dir / filename
            current = _read(target)
            if current == expected:
                continue
            rel = target.relative_to(ROOT)
            if check_only:
                problems.append(f"漂移: {rel}")
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(expected, encoding="utf-8", newline="\n")
            print(f"[write] {rel}")
    if problems:
        for item in problems:
            print(f"[fail] {item}", file=sys.stderr)
        return 1
    verb = "check" if check_only else "sync"
    print(f"[ok] {verb}: " + ", ".join(spec.name for spec in SPECS))
    return 0


def main(argv: list[str] | None = None) -> int:
    """命令行入口。"""
    parser = argparse.ArgumentParser(description="把 .claude/skills/research* 同步成 HeAgent 技能包")
    parser.add_argument("--check", action="store_true", help="只比对不写盘（有漂移则退出码 1）")
    args = parser.parse_args(argv)
    return sync(check_only=args.check)


if __name__ == "__main__":
    raise SystemExit(main())
