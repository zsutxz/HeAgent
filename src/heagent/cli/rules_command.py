"""交互会话最近一次请求的规则诊断。"""

from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from typing import TYPE_CHECKING

import click

from heagent.agent.system_prompt import capture_rule_report
from heagent.config import Settings
from heagent.context.rules_discovery import discover_rules
from heagent.context.rules_state import set_rule_disabled, valid_rule_key

if TYPE_CHECKING:
    from collections.abc import Iterator

    from heagent.cli.slash import SlashRegistry
    from heagent.context.loader import RuleReport

_FILE_STATUS = {
    "complete": "完整",
    "truncated": "截断",
    "over_budget": "已省略，字节预算不足",
}

_STATUS = {
    "state_error": "设置不可用，已跳过",
    "invalid_paths": "条件无效",
    "loaded": "已生效",
    "shadowed": "被项目规则覆盖",
    "disabled": "已禁用",
    "over_budget": "超出预算",
    "invalid_utf8": "解析失败，非 UTF-8",
    "invalid_path": "文件名编码无效",
    "unreadable": "无法读取",
    "outside_root": "链接越界",
    "cycle": "循环链接",
    "frontmatter": "待匹配，条件文件未注入",
}


def _slash_path(path: str) -> str:
    """与交互命令的空白折叠保持一致，仅用于匹配和判重。"""
    return " ".join(path.split())


class RulesCommand:
    """绑定单个交互会话，查询时不重新扫描规则目录。"""

    report: RuleReport | None = None

    @contextmanager
    def request(self) -> Iterator[None]:
        """完成本次请求后保留其诊断，取消或异常退出时不沿用旧结果。"""
        self.report = None
        with capture_rule_report() as report:
            yield
        if report.state != "discarded":
            self.report = report

    def register(self, registry: SlashRegistry) -> None:
        """注册诊断与启停命令及帮助信息。"""
        registry.register_command(
            "rules",
            "查看最近一次请求的规则来源、状态和上下文预算",
            self._show,
            usage="/rules [disable|enable <system|project> <相对路径>]",
            arguments="无参数显示上次请求。按来源和完整相对路径启停，下次请求生效。",
            examples=["/rules", "/rules disable project team/git.md", "/rules enable project team/git.md"],
        )

    async def _show(self, args: str) -> None:
        if args.strip():
            click.echo(self._control(args), err=True)
            return
        report = self.report
        if report is None or report.state is None:
            click.echo("尚无请求记录。发送消息后再用 /rules 查看。", err=True)
            return
        if report.state == "no_workspace":
            click.echo("上次请求未指定工作区，未加载规则。", err=True)
            return
        click.echo(f"上次请求的项目上下文：{report.bytes_used}/{report.limit} 字节（含分层上下文）", err=True)
        if report.state == "disabled":
            click.echo("上下文已禁用（CONTEXT_FILES_ENABLED）。", err=True)
            return
        for label, status in report.project_files:
            click.echo(f"项目文件 {label!r}  {_FILE_STATUS[status]} [{status}]", err=True)
        if not report.system_enabled:
            click.echo("系统规则已禁用（CONTEXT_RULES_SYSTEM_ENABLED）。", err=True)
        if not report.rows and not report.project_files:
            click.echo("未发现规则。", err=True)
        for source, path, reason in report.rows:
            # 文件名可能含换行或终端控制字符，展示时转义，避免伪造下一条诊断。
            status = _STATUS.get(reason, "已跳过")
            click.echo(f"{source} {path!r}  {status} [{reason}]", err=True)
        for (source, path), count in Counter((src, _slash_path(name)) for src, name, _ in report.rows).items():
            if count > 1:
                click.echo(f"重复标识：{source} {path!r}（{count} 条，存在歧义）", err=True)
        for _, path, reason in report.rows:
            if reason == "shadowed":
                click.echo(f"同名遮蔽：project {path!r} 覆盖 system {path!r}", err=True)
        click.echo("仅检查规则标识与遮蔽，不推断自然语言语义矛盾。", err=True)

    def _control(self, args: str) -> str:
        usage = "用法：/rules disable|enable <system|project> <完整相对路径>"
        try:
            action, source, path = args.split(maxsplit=2)
        except ValueError:
            return usage
        if action not in ("disable", "enable") or not valid_rule_key(source, path):
            return usage
        report = self.report
        if report is None or report.state != "enabled" or report._workspace is None:
            return "尚无可用工作区记录，请先发送消息。"
        lookup = _slash_path(path)
        # 折叠空白只用于查找，写入前须核对快照与当前目录中的唯一原名。
        previous = [name for src, name, _ in report.rows if src == source and _slash_path(name) == lookup]
        try:
            settings = Settings.model_construct(
                context_files_enabled=True, context_rules_system_enabled=report.system_enabled
            )
            matches = [
                item
                for item in discover_rules(report._workspace, settings)
                if item.source == source and _slash_path(item.relative_path) == lookup
            ]
            if len(previous) > 1 or len(matches) > 1:
                return "重复标识，目标存在歧义，未修改设置。"
            if (
                not previous
                or not matches
                or previous[0] != matches[0].relative_path
                or not valid_rule_key(source, matches[0].relative_path)
                or matches[0].reason in ("outside_root", "cycle", "unreadable")
            ):
                return "未找到可操作的规则，未修改设置。"
            path = matches[0].relative_path
            set_rule_disabled(report._workspace, (source, path), disabled=action == "disable")
        except (OSError, ValueError, RuntimeError):
            return "规则设置不可用，未能保存。"
        status = "已禁用" if action == "disable" else "已启用"
        return f"{status} {source} {path!r}，下次请求生效。"
