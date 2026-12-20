"""交互会话最近一次请求的规则诊断。"""

from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING

import click

from heagent.agent.system_prompt import capture_rule_report

if TYPE_CHECKING:
    from collections.abc import Iterator

    from heagent.cli.slash import SlashRegistry
    from heagent.context.loader import RuleReport

_STATUS = {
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
        """注册只读命令及帮助信息。"""
        registry.register_command(
            "rules",
            "查看最近一次请求的规则来源、状态和上下文预算",
            self._show,
            usage="/rules",
            arguments="无参数。显示上次请求的实际结果，文件改动在下次请求时生效。",
            examples=["/rules"],
        )

    async def _show(self, args: str) -> None:
        if args.strip():
            click.echo("用法：/rules（不接受参数）", err=True)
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
        if not report.system_enabled:
            click.echo("系统规则已禁用（CONTEXT_RULES_SYSTEM_ENABLED）。", err=True)
        if not report.rows:
            click.echo("未发现规则。", err=True)
        for source, path, reason in report.rows:
            # 文件名可能含换行或终端控制字符，展示时转义，避免伪造下一条诊断。
            status = _STATUS.get(reason, "已跳过")
            click.echo(f"{source} {path!r}  {status} [{reason}]", err=True)
