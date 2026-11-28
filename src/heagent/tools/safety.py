"""安全防护 — 工具调用执行前的安全检查。

检查分两类：
  - 工具名 blacklist（对所有工具生效，含 MCP/内置/shell）：按 ``call.name`` 正则命中即拦截
  - shell 命令检查（仅 "shell" 工具）：两层——内置危险模式 + 用户自定义规则
    （BLACKLIST 拦截匹配项 / WHITELIST 仅允许匹配项）。python -c / perl -e 等
    内联解释器不整条禁：良性载荷放行，含危险关键词的载荷仍被整条命令扫描命中
  - 非 shell 工具的 command 参数检查（P1-14）：对参数中含 "command" 键的任意工具
    也执行命令级检查（defense-in-depth）

违反安全规则时抛出 SafetyViolation，AgentLoop 将其包装为 is_error 的 ToolResult。
非真正安全边界，须 OS 级沙箱兜底（见 CLAUDE.md 安全声明）。
"""

from __future__ import annotations

import logging
import re
from collections import deque
from enum import StrEnum
from typing import TYPE_CHECKING, NoReturn

from heagent.pub.exceptions import SafetyViolation

if TYPE_CHECKING:
    from heagent.pub.types import ToolCall

logger = logging.getLogger(__name__)


class SafetyMode(StrEnum):
    """安全检查模式。"""

    BLACKLIST = "blacklist"  # 黑名单模式：拦截匹配的命令（默认）
    WHITELIST = "whitelist"  # 白名单模式：仅允许匹配的命令


# 内置的危险命令正则模式（不区分大小写）。
# 不整条禁 python -c / perl -e 等内联解释器：Agent 日常良性使用频繁自伤。危险载荷无需
# 专门拦截机制——payload 是整条命令的子串，含危险关键词的内联代码仍被本表命中；仅
# base64 / exec 等混淆形式不在覆盖内（本护栏非真正安全边界）。
_DANGEROUS_PATTERNS: list[re.Pattern[str]] = [
    re.compile(p, re.IGNORECASE)
    for p in [
        r"\brm\s+(-[a-zA-Z]*f[a-zA-Z]*\s+|.*-rf\b|.*\s-f\b)",  # rm -rf / rm -f / rm ... -f
        r"\bformat\s+[a-zA-Z]:",  # format C:
        # dd 锚定命令位置（行首 / 空白 / ;&| / 引号括号 / $( / sudo|doas 之后）——裸
        # \bdd\b 会把 'yyyy/MM/dd' 等日期 token 误判为磁盘操作（实测误伤）。
        # 空白必须留在锚点集里：去掉它会让 `  dd ...` / `xargs dd` / `sh -c 'dd ...'`
        # 这类换行、包装器与内联形式全部漏过（日期 token 前的分隔符只可能是 / - .，
        # 故加入空白不会重新引入误伤）。已知残留缺口：路径限定的 `/bin/dd` 不再命中。
        r"(?:^|[\s;&|`'\"(){}\[\]]|\$\()dd\b",
        r"\bmkfs\b",  # 格式化文件系统
        r"\bshutdown\b",  # 关机
        r"\breboot\b",  # 重启
        r"\bpoweroff\b",  # 关机变体
        r"\bhalt\b",  # 关机变体
        r"\bdel\s+/[sS]",  # del /s 递归删除 (Windows)
        r"\brmdir\s+/[sS]",  # rmdir /s 递归删除 (Windows)
        r":\(\)\s*\{[^}]*[;&|][^}]*\}",  # fork bomb — 花括号内含 ; & | 任一 shell 分隔符
        r"\.[^/\s]+\s*\{[^}]*[;&|][^}]*\}",  # fork bomb 通用形式 .name(){ ...|...& };.name
        r">\s*/dev/sd",  # 直接写入磁盘设备
        r"\bchmod\s+(-R\s+)?000\b",  # chmod 000 移除所有权限
        r"\bchmod\s+.*777\b",  # chmod 777 全局可写
        r"\bchmod\s+.*\+s\b",  # chmod +s setuid
        r"\bchown\s+(-R\s+)?root\b",  # chown root 提权
        r"\bcurl\b.*\|\s*(?:sh|bash)",  # curl ... | sh
        r"\bwget\b.*\|\s*(?:sh|bash)",  # wget ... | sh
        r"/dev/tcp/",  # /dev/tcp reverse shell
        r"\beval\b",  # eval 动态代码执行
        r"\bsource\b\s+(?:/|~|\.\.)",  # source 执行外部脚本
        r"\b(?:nc|ncat|netcat)\b.*-e\b",  # netcat -e reverse shell
        r"\biptables\b\s+-F\b",  # iptables 清空所有规则
        r"\bsystemctl\b\s+disable\b",  # systemctl 禁用服务
        r"\bcrontab\b",  # crontab 修改持久化
    ]
]


# 凭证文件/目录的破坏性命令拦截（rm/mv/rmdir/unlink/重定向覆盖 作用于凭证路径）——Epic 36 延伸。
# 重定向匹配不跨命令分隔符（; | && 换行）：否则 `… 2>/dev/null; ls -la ~/.git-credentials` 会把丢弃
# stderr 的 `>` 当成写凭据的假阳性；`>|`（noclobber 覆盖）单独放行一个 `|`，真覆盖仍拦。
# 非真正安全边界：shell 可用 base64 / python -c 等绕过，仅拦「合作模式下尊重工具拒绝」的模型。
_CREDENTIAL_PATH_ALT = (
    r"authorized_keys|id_rsa|id_ed25519|id_dsa|\.ssh|\.aws|\.gnupg|\.kube"
    r"|\.env|\.netrc|\.npmrc|\.pypirc|\.git-credentials|sudoers|passwd|shadow"
)

_CREDENTIAL_DESTRUCTIVE_PATTERNS: list[re.Pattern[str]] = [
    re.compile(rf"\b(?:rm|mv|rmdir|unlink)\b[^\n]*?(?:{_CREDENTIAL_PATH_ALT})", re.IGNORECASE),
    re.compile(rf">(?:\|)?[^>;|&\n]*?(?:{_CREDENTIAL_PATH_ALT})", re.IGNORECASE),
]


class SafetyGuard:
    """工具调用安全检查器，在执行前拦截危险操作。"""

    def __init__(
        self,
        mode: SafetyMode = SafetyMode.BLACKLIST,
        blocked_commands: list[str] | None = None,
        allowed_commands: list[str] | None = None,
        blocked_tools: list[str] | None = None,
    ) -> None:
        self.mode = mode  # 安全模式
        self._blocked: list[str] = blocked_commands or []  # 用户自定义黑名单规则
        self._allowed: list[str] = allowed_commands or []  # 用户自定义白名单规则
        self._blocked_compiled = [re.compile(p, re.IGNORECASE) for p in self._blocked]
        self._allowed_compiled = [re.compile(p, re.IGNORECASE) for p in self._allowed]
        # 工具名 blacklist（对所有工具生效，含 MCP/内置/shell），按 call.name 正则命中拦截
        self._blocked_tools_compiled = [re.compile(p, re.IGNORECASE) for p in (blocked_tools or [])]
        # 用 deque 限长，防止长运行会话无限增长导致内存泄漏
        self._violation_log: deque[str] = deque(maxlen=1000)
        if mode == SafetyMode.WHITELIST and not self._allowed_compiled:
            # WHITELIST + 空白名单 = 整层白名单静默失效（fail-open，接线漏传可自查日志发现）。
            # 行为刻意不变（空白名单仍不拦命令，见 check 的空白名单分支）——这里只补可观测性。
            logger.warning(
                "SafetyGuard constructed in WHITELIST mode with EMPTY allowed_commands; "
                "every command will pass unchecked"
            )

    def _block(self, msg: str) -> NoReturn:
        """记录违规并抛出 SafetyViolation。

        全部拦截分支经此单点收口，此处同步落一条 warning 日志（拦截轨迹可观测，利于事后审计；
        事件侧 ``tool_call_blocked`` 由 executor 层发射，两者互补）。
        """
        self._violation_log.append(msg)
        logger.warning("SafetyGuard blocked: %s", msg)
        raise SafetyViolation(msg)

    def check(self, call: ToolCall) -> None:
        """检查工具调用是否安全，不安全则抛出 SafetyViolation。

        检查流程：
          0. 工具名 blacklist（对所有工具生效，含 MCP/内置/shell）→ 命中拦截
          1. 内置危险模式匹配（仅 shell，对整条命令生效——含 python -c 等内联载荷）→ 拦截
          2. 黑名单模式：匹配用户自定义黑名单（仅 shell）→ 拦截
          3. 白名单模式：不在白名单中（仅 shell）→ 拦截
          4. P1-14：非 shell 但参数中含 "command" 键的工具，同样执行命令级检查
             （defense-in-depth，防止恶意 MCP tool 把危险命令藏在参数中绕过）
        """
        # 第零层：工具名 blacklist，对所有工具生效（MCP/内置/shell），命中即拦截
        for pat in self._blocked_tools_compiled:
            if pat.search(call.name):
                self._block(f"Blocked tool by name: {call.name}")

        # 提取 command 参数（shell 工具或其他携带 command 的工具，defense-in-depth）
        raw_command = call.arguments.get("command", "")
        if not isinstance(raw_command, str) or not raw_command:
            return
        command = raw_command

        # 第一层：内置危险模式检查
        for pat in _DANGEROUS_PATTERNS:
            if pat.search(command):
                self._block(f"Blocked dangerous command: {command}")

        # 第一层半：凭证文件破坏性操作（rm/mv/rmdir/unlink/重定向覆盖 作用于凭证路径）
        for pat in _CREDENTIAL_DESTRUCTIVE_PATTERNS:
            if pat.search(command):
                self._block(f"Blocked credential-path destructive command: {command}")

        # 第二层：用户自定义规则
        if self.mode == SafetyMode.BLACKLIST:
            # 黑名单模式：匹配任一规则即拦截
            for pat in self._blocked_compiled:
                if pat.search(command):
                    self._block(f"Blocked by blacklist: {command}")
        elif (
            self.mode == SafetyMode.WHITELIST
            and self._allowed_compiled
            and not any(pat.search(command) for pat in self._allowed_compiled)
        ):
            # 白名单模式：不在白名单中即拦截（空白名单不拦截任何命令）
            self._block(f"Blocked (not in whitelist): {command}")

    @property
    def violations(self) -> list[str]:
        """返回违规记录的副本（审计用）。"""
        return list(self._violation_log)
