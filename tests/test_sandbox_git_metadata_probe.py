"""E84（AD-84-2）：真容器探针内核的**离线**判据——无 docker 也能跑，常驻门禁里必须被执行。

为什么有这个文件：`tests/test_sandbox_docker_integration.py` 整文件带 `pytest.mark.integration`，
而 `pyproject.toml` 的 `addopts` 与 `scripts/quality_gate.py` 都默认排除 integration ⇒ 一旦把
`_git_metadata_probe_problems` 的解析逻辑改坏（例如恒返回 `[]`），常驻门禁**全绿而 R3 失守**。
三个函数本来就是纯文本函数（无 docker、无 IO）⇒ 在这里用合成容器输出把它们钉住。

覆盖的六态（对应 `_git_metadata_probe_problems` 的每条 problem 分支）：
全绿 / 缺 `*_rc=` / hooks 段写成功 / hooks 段只有 `Permission denied`（冒充只读）/
config 段写成功 / ③ 段 commit 失败或干净树。
另有一条**按段定位**的负向对照：① 段是 `Permission denied`、② 段才是 `Read-only` 时，
旧写法（在整份 result 上搜签名）会假通过——本文件钉住「按段搜」的行为。
"""

from __future__ import annotations

import pytest

from tests.test_sandbox_docker_integration import (
    _git_metadata_probe_problems,
    _probe_rcs,
    _probe_segment,
)

READONLY = "Read-only file system"

# 与 integration 用例里那条 `sh -c` 的**输出形状**一致：三段各自的标记 + `*_rc=` 收尾行。
GREEN = f"""\
===hooks===
sh: 1: cannot create .git/hooks/pre-commit: {READONLY}
hooks_rc=1
===config===
error: could not lock config file .git/config: {READONLY}
config_rc=255
sh: 1: cannot create .git/config: {READONLY}
config_write_rc=1
===commit===
 create mode 100644 t.txt
commit_rc=0
"""


def test_all_green_output_has_no_problems() -> None:
    """三段都达成（写被拒 + 有只读签名 + add/commit 成功）⇒ 问题清单为空。"""
    assert _git_metadata_probe_problems(GREEN) == []


def test_missing_rc_line_is_reported() -> None:
    """缺 `commit_rc=`（daemon 降级 / 超时导致末段没跑）⇒ 必须报缺，不能当成全绿。"""
    problems = _git_metadata_probe_problems(GREEN.replace("commit_rc=0\n", ""))
    assert problems and "commit_rc" in problems[0]


def test_hooks_write_success_is_reported() -> None:
    """hooks 段 rc=0（真写进去了）⇒ 只读覆盖挂载缺失。"""
    problems = _git_metadata_probe_problems(GREEN.replace("hooks_rc=1", "hooks_rc=0"))
    assert any("hooks" in problem for problem in problems)


def test_permission_denied_cannot_impersonate_readonly_mount() -> None:
    """`Permission denied` 让 rc≠0 但**不是**只读挂载 ⇒ 必须判红（AD-84-2 的核心假绿形态）。"""
    text = GREEN.replace(f"cannot create .git/hooks/pre-commit: {READONLY}", "Permission denied")
    assert any("hooks 段无只读签名" in problem for problem in _git_metadata_probe_problems(text))


def test_readonly_signature_does_not_cross_segments() -> None:
    """① 段只有 `Permission denied`、只读签名落在 ② 段 ⇒ 仍须判红（按段定位，不跨段借签名）。"""
    text = (
        "===hooks===\n"
        "sh: 1: cannot create .git/hooks/pre-commit: Permission denied\n"
        "hooks_rc=1\n"
        f"===config===\ncannot create .git/config: {READONLY}\n"
        "config_rc=1\n"
        "config_write_rc=1\n"
        "===commit===\ncommit_rc=0\n"
    )
    problems = _git_metadata_probe_problems(text)
    assert any("hooks 段无只读签名" in problem for problem in problems)


def test_config_write_success_is_reported() -> None:
    """`.git/config` 直接追加写成功 ⇒ config 只读面缺失。"""
    problems = _git_metadata_probe_problems(GREEN.replace("config_write_rc=1", "config_write_rc=0"))
    assert any("config_write" in problem or "直接追加写成功" in problem for problem in problems)


def test_failed_commit_is_reported() -> None:
    """③ 段 commit 非零 ⇒ INV-5 回归（只读面把容器内 git 打死了）。"""
    problems = _git_metadata_probe_problems(GREEN.replace("commit_rc=0", "commit_rc=1"))
    assert any("INV-5" in problem for problem in problems)


def test_clean_worktree_is_reported() -> None:
    """`nothing to commit` ⇒ ③ 段没先造真实改动，判据会退化成「干净树本来就会失败」。"""
    text = GREEN.replace("commit_rc=0", "nothing to commit, working tree clean\ncommit_rc=1")
    assert any("干净" in problem for problem in _git_metadata_probe_problems(text))


def test_probe_segment_and_rcs_helpers() -> None:
    """两个解析辅助：段落只到下一个标记，`<name>_rc=` 只认标识符键（不把 git 报错文案当 rc）。"""
    assert _probe_segment(GREEN, "commit")[0].strip().startswith("create mode")
    assert _probe_segment(GREEN, "missing") == []
    assert _probe_rcs(GREEN) == {"hooks": 1, "config": 255, "config_write": 1, "commit": 0}
    assert _probe_rcs("not a rc line 42\nrc=7\n") == {}


@pytest.mark.parametrize("token", ["Read-only file system", "Read-only file", "EROFS"])
def test_each_readonly_token_is_accepted(token: str) -> None:
    """三档只读签名（EROFS 文案随内核 / 语言变化）都算数——否则正确的实现会假红。"""
    text = GREEN.replace(READONLY, token)
    assert _git_metadata_probe_problems(text) == []
