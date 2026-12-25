"""Epic 53 期一 Story 53-1：DockerRunner 判据（替身测试——不调用真实 docker daemon）。"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from heagent.tools.sandbox import DockerRunner, PassthroughRunner
from heagent.tools.sandbox.contracts import SandboxTier, bind_sandbox_workspace
from heagent.tools.sandbox.process import bind_command_runner
from heagent.tools.sandbox.docker import (
    DEFAULT_IMAGE,
    _PROBE_OK,
    _PROBE_TIMEOUT,
    _PROBE_UNAVAILABLE,
    _docker_available,
    _docker_inspect_digest,
    _docker_kill,
    _docker_spawn,
    _git_metadata_mounts,
    _GIT_METADATA_WHITELIST,
    _WORKSPACE_SHELL,
    build_run_argv,
)
from heagent.tools.sandbox.process import _TIMEOUT_RESULT, _format_result

MODULE = "heagent.tools.sandbox.docker"


class _FakeProc:
    """同步 Popen 替身：``communicate``/``wait`` 与真实 ``subprocess.Popen`` 同形。"""

    def __init__(self, *, returncode: int = 0, stdout: bytes = b"", stderr: bytes = b"", delay: float = 0.0):
        self.returncode = returncode
        self._stdout = stdout
        self._stderr = stderr
        self._delay = delay

    def communicate(self) -> tuple[bytes, bytes]:
        if self._delay:
            time.sleep(self._delay)
        return self._stdout, self._stderr

    def wait(self) -> int | None:
        return self.returncode

    def poll(self) -> int | None:
        """真实 ``Popen`` 同形：清理放弃路径用它回收句柄（不阻塞）。"""
        return self.returncode


class _FakeSubprocess:
    """``subprocess`` 模块替身：只覆盖探测路径用到的 ``run`` 与异常类型。"""

    TimeoutExpired = subprocess.TimeoutExpired
    PIPE = subprocess.PIPE
    Popen = subprocess.Popen

    def __init__(self, run_impl):
        self.run = run_impl


def _install(spawn_calls: list, fake: _FakeProc, monkeypatch: pytest.MonkeyPatch) -> None:
    """替身缝安装：``_docker_spawn`` 捕获 argv，``_docker_kill`` 记名（判据共用）。"""
    monkeypatch.setattr(f"{MODULE}._docker_spawn", lambda argv: (spawn_calls.append(argv), fake)[1])
    monkeypatch.setattr(f"{MODULE}._docker_kill", lambda path, name: spawn_calls.append(["KILL", name]))


def test_tier_and_relaxation():  # 判据1：档位与审批降级资格
    runner = DockerRunner()
    assert runner.tier is SandboxTier.CONTAINER
    assert SandboxTier.CONTAINER.can_relax_approval is True
    assert SandboxTier.JOB.can_relax_approval is False


def test_available_false_when_cli_missing(monkeypatch: pytest.MonkeyPatch):  # 判据2：CLI 缺席
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert _docker_available("docker") is False
    assert DockerRunner(docker_path="no-such-bin").available is False


def test_available_false_when_daemon_unreachable(monkeypatch: pytest.MonkeyPatch):  # 判据3：daemon 不可达
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/docker")

    def raise_timeout(argv, **kwargs):
        raise subprocess.TimeoutExpired(cmd=argv, timeout=5)

    monkeypatch.setattr(f"{MODULE}.subprocess", _FakeSubprocess(raise_timeout))
    monkeypatch.setattr(f"{MODULE}._HEALTH_PROBE_RETRY_DELAY_SECONDS", 0.0)
    assert _docker_available("docker") is False


def test_available_true_when_daemon_ok(monkeypatch: pytest.MonkeyPatch):  # 判据3b：探测成功
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/docker")

    class _OK:
        returncode = 0

    monkeypatch.setattr(f"{MODULE}.subprocess", _FakeSubprocess(lambda argv, **kw: _OK()))
    assert _docker_available("docker") is True


async def test_unavailable_falls_back_with_warning(  # 判据4：不可用降级 + 显性留痕
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    captured: dict = {}

    async def fake_passthrough(self, command: str, *, timeout: int) -> str:
        captured["command"] = command
        return "passthrough-result"

    monkeypatch.setattr(PassthroughRunner, "run", fake_passthrough)
    runner = DockerRunner(docker_path="no-such-bin")
    with caplog.at_level(logging.WARNING, logger="heagent.tools.sandbox.docker"):
        result = await runner.run("echo hi", timeout=5)
    assert result == "passthrough-result"
    assert captured["command"] == "echo hi"
    assert any("falling back" in rec.message for rec in caplog.records)


def test_run_argv_mounts_loop_skill_root_read_only():
    argv = build_run_argv(
        docker_path="docker",
        image="img",
        network="none",
        name="n",
        workspace=None,
        skill_root=Path("/home/user/.heagent/skills/loop"),
        command="python -B $HEAGENT_SKILL_ROOT/scripts/goal_state.py resolve",
    )
    image_index = argv.index("img")
    assert argv[image_index - 4 : image_index] == [
        "-v",
        "/home/user/.heagent/skills/loop:/opt/heagent/skills/loop:ro",
        "--env",
        "HEAGENT_SKILL_ROOT=/opt/heagent/skills/loop",
    ]


def test_run_argv_shape_with_and_without_workspace():  # 判据5：argv 形状（判据钉死在组装处）
    argv = build_run_argv(
        docker_path="docker",
        image="python:3.11-slim",
        network="none",
        name="heagent-abc123",
        workspace=Path("E:/demo/ws"),
        command="echo hi",
    )
    assert argv == [
        "docker",
        "run",
        "--rm",
        "--pull=never",
        "--name",
        "heagent-abc123",
        "--network",
        "none",
        "--cap-drop=ALL",
        "--security-opt",
        "no-new-privileges",
        "--user",
        "sandbox",
        "-v",
        "E:/demo/ws:/workspace",
        "-w",
        "/workspace",
        "python:3.11-slim",
        "sh",
        "-c",
        _WORKSPACE_SHELL,
        "sh",
        "echo hi",
    ]
    no_ws = build_run_argv(
        docker_path="docker",
        image="img",
        network="none",
        name="n",
        workspace=None,
        command="true",
    )
    assert "-v" not in no_ws and "-w" not in no_ws
    assert no_ws[-4:] == ["img", "sh", "-c", "true"]
    assert "--env" not in no_ws  # env 隔离落点：不透传任何宿主环境变量


@pytest.mark.skipif(os.name != "posix" or not shutil.which("git"), reason="requires POSIX shell and Git")
@pytest.mark.parametrize("preconfigured", [False, True])
def test_workspace_git_config_in_container_shell(tmp_path, preconfigured):
    argv = build_run_argv(
        docker_path="docker",
        image="img",
        network="none",
        name="n",
        workspace=tmp_path,
        command='git config --get-all safe.directory && printf "%s\\n" "$#"',
    )
    env = {"PATH": os.environ["PATH"], "HOME": str(tmp_path), "GIT_CONFIG_NOSYSTEM": "1"}
    if preconfigured:
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="safe.directory", GIT_CONFIG_VALUE_0="/existing")
    output = subprocess.check_output(  # noqa: S603
        argv[argv.index("img") + 1 :],
        cwd=tmp_path,
        env=env,
        text=True,
        encoding="utf-8",
        timeout=10,
    )
    assert output.splitlines() == (["/existing"] if preconfigured else []) + ["/workspace", "0"]


# ---------------------------------------------------------------------------
# Epic 84 P1：容器内 `.git` 危险元数据只读覆盖挂载（AD-84-1 单处决定点 / AD-84-2 白名单）
# 判据面：清单 ⊆ 白名单、不挂整个 `.git`、`:ro` 单处拼接、宿主段 posix、不存在则跳过。
# ---------------------------------------------------------------------------


def _git_specs(mounts: list[list[str]]) -> list[str]:
    """片段列表 → **只读覆盖** spec 列表（`-v …:ro`）；tmpfs 占位走 `_git_placeholders`。"""
    return [fragment[1] for fragment in mounts if fragment[1].endswith(":ro")]


def _git_placeholders(mounts: list[list[str]]) -> list[str]:
    """片段列表 → tmpfs 占位片段（缺失的目录型受保护项）。"""
    return [fragment[1] for fragment in mounts if "type=tmpfs" in fragment[1]]


def _git_fragments(mounts: list[list[str]]) -> list[list[str]]:
    """片段列表 → **全量** argv 片段（`:ro` 与非 `:ro` 都算，用来抓「新形态悄悄出现」）。"""
    return list(mounts)


def test_git_metadata_whitelist_is_pinned_to_ad84_2():  # 判据26f：清单本体，多列/漏列都红
    """AD-84-2 的安全边界本体：白名单逐项字面钉住（多列 `objects`、漏列 `commondir` 都必须红）。"""
    assert _GIT_METADATA_WHITELIST == (
        "config",
        "config.worktree",
        "hooks",
        "info",
        "commondir",
        "worktrees/*/config.worktree",
        "worktrees/*/gitdir",
        "worktrees/*/commondir",
    )


def test_git_metadata_mounts_whitelist_intersect_exists(tmp_path: Path):  # 判据26：白名单 ∩ 存在
    """有 `.git` 目录：只输出**确实存在**的白名单元数据，缺的（config.worktree / commondir）不造也不挂。"""
    (tmp_path / ".git" / "hooks").mkdir(parents=True)
    (tmp_path / ".git" / "info").mkdir()
    (tmp_path / ".git" / "config").write_text("[core]\n\tbare = false\n", encoding="utf-8")

    mounts = _git_metadata_mounts(tmp_path)
    base = tmp_path.as_posix()

    ro_fragments = [fragment for fragment in mounts if fragment[1].endswith(":ro")]
    assert all(len(fragment) == 2 and fragment[0] == "-v" for fragment in ro_fragments)  # 完整 argv 片段
    assert set(_git_specs(mounts)) == {
        f"{base}/.git/config:/workspace/.git/config:ro",
        f"{base}/.git/hooks:/workspace/.git/hooks:ro",
        f"{base}/.git/info:/workspace/.git/info:ro",
    }
    assert ["-v", f"{base}/.git/config:/workspace/.git/config:ro"] in mounts
    # 不存在则跳过：**不**凭空造宿主文件（mkdir / touch 都会让这里多出条目）
    assert not (tmp_path / ".git" / "config.worktree").exists()
    assert not (tmp_path / ".git" / "commondir").exists()


def test_git_metadata_mounts_empty_without_git(  # 判据26b：非 git 工作区
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    """无 `.git` ⇒ 空列表（不产生空 spec、不打 WARNING）——非 git 工作区是常态。"""
    (tmp_path / "src").mkdir()
    (tmp_path / "README.md").write_text("hi\n", encoding="utf-8")
    caplog.set_level(logging.WARNING, logger="heagent.tools.sandbox.docker")
    assert _git_metadata_mounts(tmp_path) == []
    assert _git_metadata_mounts(None) == []
    assert not caplog.records  # 非 git 工作区是常态：不打 WARNING


def test_git_metadata_mounts_worktree_entries(tmp_path: Path):  # 判据26c：worktrees/<wt> 形态
    """`git worktree` 的逐个元数据（config.worktree / gitdir / commondir）一并只读，容器段可对账。"""
    wt = tmp_path / ".git" / "worktrees" / "wt1"
    wt.mkdir(parents=True)
    for name in ("config.worktree", "gitdir", "commondir"):
        (wt / name).write_text("gitdir: /elsewhere\n", encoding="utf-8")

    specs = _git_specs(_git_metadata_mounts(tmp_path))
    base = tmp_path.as_posix()

    assert specs == [
        f"{base}/.git/worktrees/wt1/config.worktree:/workspace/.git/worktrees/wt1/config.worktree:ro",
        f"{base}/.git/worktrees/wt1/gitdir:/workspace/.git/worktrees/wt1/gitdir:ro",
        f"{base}/.git/worktrees/wt1/commondir:/workspace/.git/worktrees/wt1/commondir:ro",
    ]
    host_seg, container_seg, mode = specs[1].rsplit(":", 2)
    assert container_seg == "/workspace/.git/worktrees/wt1/gitdir"  # 容器段与宿主同构，便于对账
    assert mode == "ro" and host_seg.endswith("/.git/worktrees/wt1/gitdir")


def test_git_metadata_mounts_single_oserror_only_skips_that_entry(  # 判据26g：fail-soft 作用域
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    """坏条目只跳过自己：其后的白名单条目照常产出（`try` 不得包住整个循环），且跳过必须留 WARNING。

    注入方式是**平台无关**的 `Path.exists` 替身——旧做法拿 5000 字符名撞 ENAMETOOLONG，依赖
    「`exists()` 对超长名 re-raise」这一 POSIX 行为（Windows 上可能返回 False ⇒ 本例空转绿）。
    """
    (tmp_path / ".git" / "hooks").mkdir(parents=True)
    (tmp_path / ".git" / "config").write_text("", encoding="utf-8")
    bad = "unreadable-entry"
    monkeypatch.setattr(f"{MODULE}._GIT_METADATA_WHITELIST", ("config", bad, "hooks"))
    real_exists = Path.exists

    def fake_exists(self: Path) -> bool:
        if self.name == bad:
            raise OSError(13, "permission denied", str(self))
        return real_exists(self)

    monkeypatch.setattr(Path, "exists", fake_exists)
    caplog.set_level(logging.WARNING, logger="heagent.tools.sandbox.docker")

    relatives = [spec.rsplit(":", 2)[1].split("/.git/")[1] for spec in _git_specs(_git_metadata_mounts(tmp_path))]
    assert relatives == ["config", "hooks"]  # 坏条之后仍然照常，不是整循环被吞
    warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
    assert any(bad in message for message in warnings), f"跳过的条目必须留 WARNING 痕迹: {warnings}"


def test_git_metadata_mounts_skip_git_file(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):  # 判据26d：`.git` 是文件（worktree / submodule 指针）
    """`.git` 为文件时元数据在 workspace 之外：不追加任何挂载，只留一条 INFO（不当目录继续走）。"""
    (tmp_path / ".git").write_text("gitdir: /elsewhere/.git/worktrees/wt1\n", encoding="utf-8")

    caplog.set_level(logging.INFO, logger="heagent.tools.sandbox.docker")
    assert _git_metadata_mounts(tmp_path) == []

    infos = [record for record in caplog.records if record.levelno == logging.INFO]
    assert len(infos) == 1
    assert ".git is a file" in infos[0].getMessage()


def test_git_metadata_mounts_spec_shape_never_regresses(tmp_path: Path):  # 判据26e：形态不回退
    """posix 宿主段 / 恰好一个 `:ro` 结尾 / 整目录 `.git` 项永不出现（否则挡掉 `git worktree add`）。

    宿主段「一定 posix」由另一条判据（26h 的盘符形态）钉住：本用例的 ``tmp_path`` 在 POSIX 上
    ``as_posix()`` 恒不含反斜杠，对它断言「反斜杠不出现」是恒真式、没有牙。
    """
    (tmp_path / ".git" / "hooks").mkdir(parents=True)
    (tmp_path / ".git" / "config").write_text("", encoding="utf-8")
    base = tmp_path.as_posix()

    specs = _git_specs(_git_metadata_mounts(tmp_path))
    assert specs  # 有元数据就必须有片段（不产生空 spec 的另一面）

    for spec in specs:
        assert spec.count(":ro") == 1 and spec.endswith(":ro")  # `:ro` 单处拼一次
        _, container_seg, _mode = spec.rsplit(":", 2)
        assert container_seg != "/workspace/.git", "整目录 .git 只读会挡掉 git worktree add"
        assert container_seg.startswith("/workspace/.git/")
        assert container_seg.rstrip("/.") != "/workspace/.git"  # `.` 形态的整目录项也挡住
    # INV-5：容器内**目标路径恰为 `/workspace/.git`** 的片段永不出现——**全量片段**口径
    # （`:ro` 与非 `:ro` 都看）：只抽 `:ro` 会漏掉 `--mount type=bind,…,readonly` 这类形态，
    # 等于自废这条封锁（那时整目录只读悄悄回来，所有判据仍绿）。
    for fragment in _git_fragments(_git_metadata_mounts(tmp_path)):
        value = fragment[-1]
        if "destination=" in value:
            target = value.split("destination=", 1)[1].split(",", 1)[0]
        else:
            target = value.rsplit(":", 2)[1]
        assert target != "/workspace/.git", f"整目录 .git 项永不出现: {value}"
    assert f"{base}/.git:/workspace/.git:ro" not in specs


def test_git_metadata_mounts_spec_for_drive_letter_workspace(  # 判据26h：盘符形态宿主段
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Windows 盘符工作区（`E:/repo`）在宿主段仍是 posix 形态、容器段固定 `/workspace/.git`。

    POSIX 上造不出真正的 ``WindowsPath``，但只要**不**把挂载值改写成绝对路径 / `str(path)`，
    盘符字面就会原样留在宿主段；本用例钉住这条（代码里出现 `os.path.abspath` / `str()` 即红）。
    """
    (tmp_path / "E:" / "demo" / "ws" / ".git" / "hooks").mkdir(parents=True)
    (tmp_path / "E:" / "demo" / "ws" / ".git" / "config").write_text("", encoding="utf-8")
    monkeypatch.chdir(tmp_path)  # 相对 cwd 解析 `E:/demo/ws`（POSIX 上它就是普通相对目录）

    specs = _git_specs(_git_metadata_mounts(Path("E:/demo/ws")))

    assert specs == [
        "E:/demo/ws/.git/config:/workspace/.git/config:ro",
        "E:/demo/ws/.git/hooks:/workspace/.git/hooks:ro",
    ]
    assert all("\\" not in spec for spec in specs)  # 反斜杠出现在宿主段 = 有人改用了 str(path)


def test_docs_list_every_whitelisted_metadata_path():  # 判据26i：文档 ↔ 代码白名单
    """`docs/guides/sandbox.md` 必须逐项列出白名单 8 项——代码加第 9 项时文档静默漂移就没有牙了。

    比对**叶名**（`config.worktree` / `gitdir` / `commondir` …）而非整条 pattern：成文用的是
    `.git/worktrees/*/{config.worktree,gitdir,commondir}` 这类归并写法，逐字比 pattern 会误判。
    """
    docs = (Path(__file__).resolve().parents[1] / "docs" / "guides" / "sandbox.md").read_text(encoding="utf-8")
    leaves = {item.rsplit("/", 1)[-1] for item in _GIT_METADATA_WHITELIST}
    missing = sorted(leaf for leaf in leaves if leaf not in docs)
    assert missing == [], f"docs/guides/sandbox.md 缺这些白名单项的成文：{missing}"
    assert ".git/worktrees/*/" in docs, "worktrees/* 的展开形态必须成文"


def test_git_metadata_placeholders_cover_missing_protected_dirs(  # 判据26j：缺失目录型占位
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    """宿主缺 `hooks` / `info` ⇒ tmpfs 占位（容器写入不落宿主），存在时不占位，日志计数可对账。

    为什么需要它：`hooks` 被删（空模板 `git init`、`copytree` 排掉空目录、人工删除）时旧实现直接跳过
    该条 ⇒ 容器可 `mkdir .git/hooks` 把 hook 写进宿主，宿主下次 `git commit` 执行它（台账 A90）。
    占位让这条通道的写入落 tmpfs（随容器销毁），宿主文件系统零改动。
    """
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("", encoding="utf-8")
    caplog.set_level(logging.INFO, logger="heagent.tools.sandbox.docker")

    mounts = _git_metadata_mounts(tmp_path)

    # 断整条片段（不只挂载值）：`-v type=tmpfs,…` 这类写错选项名的形态会静默失效
    assert [fragment for fragment in mounts if "type=tmpfs" in fragment[-1]] == [
        ["--mount", "type=tmpfs,destination=/workspace/.git/hooks"],
        ["--mount", "type=tmpfs,destination=/workspace/.git/info"],
    ]
    assert _git_specs(mounts) == [f"{tmp_path.as_posix()}/.git/config:/workspace/.git/config:ro"]
    # 占位不产生宿主文件（不凭空造），也不改变宿主目录结构
    assert not (tmp_path / ".git" / "hooks").exists()
    assert not (tmp_path / ".git" / "info").exists()
    # 计数日志：1 条只读 + 2 条占位（安全面挂了几条必须可对账）
    infos = [record.getMessage() for record in caplog.records if record.levelno == logging.INFO]
    assert any("1 read-only + 2 placeholder" in message for message in infos), infos


def test_git_metadata_no_placeholder_when_protected_dirs_exist(tmp_path: Path):
    """`hooks` / `info` 都在场时不产出占位（占位只补缺口，不给正常仓库加噪音）。"""
    (tmp_path / ".git" / "hooks").mkdir(parents=True)
    (tmp_path / ".git" / "info").mkdir()
    (tmp_path / ".git" / "config").write_text("", encoding="utf-8")

    assert _git_placeholders(_git_metadata_mounts(tmp_path)) == []


def test_git_metadata_unreadable_worktrees_warns(  # 判据26k：枚举失败必须留痕
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    """`.git/worktrees` 是文件（损坏仓库）⇒ `iterdir` 抛错，必须打 WARNING 而不是静默少挂三类。

    旧实现用 `is_dir()` 前置：它对权限错误返回 False（吞 `OSError`），等于把「读不了 worktrees」
    降级成「正常仓库没有 worktrees」——与本模块「安全面降级必须可对账」的口径冲突。
    """
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("", encoding="utf-8")
    (tmp_path / ".git" / "worktrees").write_text("junk\n", encoding="utf-8")  # 文件而非目录
    caplog.set_level(logging.WARNING, logger="heagent.tools.sandbox.docker")

    mounts = _git_metadata_mounts(tmp_path)

    assert _git_specs(mounts) == [f"{tmp_path.as_posix()}/.git/config:/workspace/.git/config:ro"]
    warnings = [record.getMessage() for record in caplog.records if record.levelno == logging.WARNING]
    assert any("worktrees" in message for message in warnings), warnings


def test_git_metadata_caps_worktree_expansion(  # 判据26l：worktrees 展开上限
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    """`worktrees/*` 展开有上限（默认 64）：条目数爆掉时只挂前 N 个并打 WARNING。

    为什么需要：每条 worktree 展开 3 条只读 + 逐条 `exists()`，在上百个 worktree / 9p / 网络盘上
    是实打实的 run 启动开销；无上限时「仓库脏」会变成「每个 run 都慢」。
    """
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("", encoding="utf-8")
    for index in range(5):
        worktree = tmp_path / ".git" / "worktrees" / f"wt{index}"
        worktree.mkdir(parents=True)
        (worktree / "gitdir").write_text("gitdir: /elsewhere\n", encoding="utf-8")
    monkeypatch.setattr(f"{MODULE}._MAX_WORKTREES", 2)
    caplog.set_level(logging.WARNING, logger="heagent.tools.sandbox.docker")

    mounts = _git_metadata_mounts(tmp_path)

    expanded = [spec for spec in _git_specs(mounts) if "/worktrees/" in spec]
    assert len(expanded) == 2  # 只展开前 N 个（排序后取前 N，输出稳定）
    assert any("too many worktrees" in record.getMessage() for record in caplog.records)


def test_git_metadata_skips_symlink_escaping_workspace(  # 判据26m：symlink 出界跳过
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    """`.git/hooks` 是指向 workspace **之外**的符号链接 ⇒ 跳过该条并 WARNING（不放宽挂载源围栏）。"""
    outside = tmp_path / "outside-hooks"
    outside.mkdir()
    workspace = tmp_path / "ws"
    (workspace / ".git").mkdir(parents=True)
    (workspace / ".git" / "config").write_text("", encoding="utf-8")
    (workspace / ".git" / "hooks").symlink_to(outside, target_is_directory=True)
    caplog.set_level(logging.WARNING, logger="heagent.tools.sandbox.docker")

    specs = _git_specs(_git_metadata_mounts(workspace))

    assert specs == [f"{workspace.as_posix()}/.git/config:/workspace/.git/config:ro"]
    assert any("outside the workspace" in record.getMessage() for record in caplog.records)


def _git_workspace(root: Path) -> Path:
    """造**深**git 工作区：白名单 8 项全在场（含 ``worktrees/wt1`` 展开），不跑 git 命令。

    只造 ``config`` + ``hooks``（+ ``info``）会让「漏 worktree 展开 / 漏 ``commondir``」的副本
    产出与真函数**完全相同** ⇒ 同源判据无从分辨。加深到 worktree 形态后，这类副本在下游
    断言里立刻可见（判据27 的集合比对与 ``-v`` 计数都跟着变）。
    """
    git = root / ".git"
    (git / "hooks").mkdir(parents=True)
    (git / "info").mkdir()
    (git / "config").write_text("[core]\n\tbare = false\n", encoding="utf-8")
    (git / "config.worktree").write_text("[core]\n\tworktree = true\n", encoding="utf-8")
    (git / "commondir").write_text("../..\n", encoding="utf-8")
    wt = git / "worktrees" / "wt1"
    wt.mkdir(parents=True)
    for name in ("config.worktree", "gitdir", "commondir"):
        (wt / name).write_text("gitdir: /elsewhere/.git/worktrees/wt1\n", encoding="utf-8")
    return root


def _dash_v_indexes(argv: list[str]) -> list[int]:
    """argv 里所有 ``-v`` 选项的索引（挂载值在 ``index + 1``）。"""
    return [index for index, item in enumerate(argv) if item == "-v"]


def test_build_run_argv_appends_git_metadata_mounts_before_image(tmp_path: Path):  # 判据27
    """接线位置：git 片段在 workspace 挂载**之后**、IMAGE **之前**（镜像后的选项成容器内命令参数）。"""
    workspace = _git_workspace(tmp_path)
    argv = build_run_argv(
        docker_path="docker",
        image="img:1",
        network="none",
        name="n",
        workspace=workspace,
        command="true",
    )
    image_at = argv.index("img:1")

    dash_v = _dash_v_indexes(argv)
    ro_at = [index for index in dash_v if argv[index + 1].endswith(":ro")]
    assert ro_at, "有 .git 元数据就必须有只读片段"

    # 所有 `-v` 与硬化旗标都在 IMAGE 之前
    assert max(dash_v) < image_at
    for flag in ("--cap-drop=ALL", "--security-opt", "--user", "-w"):
        assert argv.index(flag) < image_at, flag
    # workspace 挂载在第一条 git 只读挂载之前（覆盖优先级）
    workspace_at = argv.index(f"{workspace.as_posix()}:/workspace")
    assert workspace_at < min(ro_at)
    # 只读 spec 逐条来自单处清单（同源、顺序一致、`:ro` 单处拼一次）
    assert [argv[index + 1] for index in ro_at] == _git_specs(_git_metadata_mounts(workspace))
    assert all(argv[index + 1].count(":ro") == 1 for index in ro_at)
    # 片段自带 `-v`：接线处不补第二个 ⇒ `-v` 总数恰好是 workspace 一条 + git 条目数
    assert len(dash_v) == 1 + len(ro_at)


def test_build_run_argv_places_placeholders_before_image(tmp_path: Path):  # 判据27c：占位位置
    """tmpfs 占位片段同样必须排在 IMAGE 之前。

    为什么单开一条：占位是 `--mount` 形态，而判据 27 只量 `-v` 索引；夹具 `_git_workspace` 又造齐
    `hooks`/`info`（零占位）⇒ 把占位循环搬到 IMAGE 之后（`docker run` 会把 `--mount …` 当容器内命令参数、
    静默失效）此前**一处判据都不红**。
    """
    sparse = tmp_path / "sparse"
    (sparse / ".git").mkdir(parents=True)
    (sparse / ".git" / "config").write_text("", encoding="utf-8")  # 有 .git、缺 hooks/info

    argv = build_run_argv(
        docker_path="docker", image="img:1", network="none", name="n", workspace=sparse, command="true"
    )

    tmpfs_at = [index for index, item in enumerate(argv) if item.startswith("type=tmpfs")]
    assert len(tmpfs_at) == 2  # 恰好 hooks + info 两条
    assert max(tmpfs_at) < argv.index("img:1")  # 排在镜像名之前
    assert argv[tmpfs_at[0] - 1] == "--mount"  # 选项名与值成对


def test_build_run_argv_without_git_metadata_emits_no_ro_mounts(tmp_path: Path):  # 判据27b
    """`workspace=None` / 无 `.git` / **空 `.git` 目录** ⇒ 零只读片段（默认关、kg 不变）。

    第三档专钉「`.git` 是目录但一条元数据都没有」：`is_dir()` 为真、白名单逐条 `exists()` 全假
    ⇒ 只剩**两条 tmpfs 占位**（`hooks` / `info` 缺失，见 `_GIT_PLACEHOLDER_DIRS`）且没有 `-v` / `:ro`。
    若代码把 `.git` 目录本身当成元数据（或对空目录兜底挂载 `-v …:ro`），这里会多出 `-v` 与 `:ro` 片段。
    """
    no_ws = build_run_argv(docker_path="docker", image="img", network="none", name="n", workspace=None, command="true")
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / "README.md").write_text("hi\n", encoding="utf-8")
    no_git = build_run_argv(
        docker_path="docker", image="img", network="none", name="n", workspace=plain, command="true"
    )
    empty_git = tmp_path / "empty-git"
    (empty_git / ".git").mkdir(parents=True)  # 只有空 .git/：目录在、元数据一条都没有
    bare_git = build_run_argv(
        docker_path="docker", image="img", network="none", name="n", workspace=empty_git, command="true"
    )

    for argv in (no_ws, no_git, bare_git):
        assert not [value for index in _dash_v_indexes(argv) if (value := argv[index + 1]).endswith(":ro")]
    assert _dash_v_indexes(no_ws) == []  # 无 workspace ⇒ 连 workspace 挂载都没有
    assert len(_dash_v_indexes(no_git)) == 1  # 有 workspace 无 .git ⇒ 只有 workspace 那一条
    assert len(_dash_v_indexes(bare_git)) == 1  # 空 .git 目录 ⇒ 同样只有 workspace 那一条
    # 空 `.git` 档的正面断言：正好两条 tmpfs 占位（docstring 承诺的那两条，必须有牙）
    assert [item for item in bare_git if item.startswith("type=tmpfs")] == [
        "type=tmpfs,destination=/workspace/.git/hooks",
        "type=tmpfs,destination=/workspace/.git/info",
    ]
    # 无 `.git` 的工作区不得有占位（非 git 工作区 argv 逐字节不变，R2）
    assert not [item for item in no_git if item.startswith("type=tmpfs")]
    assert [bare_git[index + 1] for index in _dash_v_indexes(bare_git)] == [f"{empty_git.as_posix()}:/workspace"]


async def test_run_uses_bound_workspace_and_formats_result(  # 判据6：会话目录挂载 + 结果如实回传
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
):
    spawn_calls: list = []
    fake = _FakeProc(returncode=0, stdout=b"hello", stderr=b"")
    _install(spawn_calls, fake, monkeypatch)
    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_OK)  # 替身链不真实探测 daemon
    runner = DockerRunner()
    session = tmp_path / "session"
    session.mkdir()
    with bind_sandbox_workspace(session):
        result = await runner.run("echo hello", timeout=5)
    assert result == _format_result(0, b"hello", b"")
    assert spawn_calls[0][spawn_calls[0].index("-v") + 1] == f"{session.as_posix()}:/workspace"
    assert "-w" in spawn_calls[0]


async def test_timeout_kills_container_and_reports(monkeypatch: pytest.MonkeyPatch):  # 判据7：超时清理
    spawn_calls: list = []
    fake = _FakeProc(returncode=None, delay=2.0)
    _install(spawn_calls, fake, monkeypatch)
    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_OK)  # 替身链不真实探测 daemon
    runner = DockerRunner()
    result = await runner.run("sleep 30", timeout=1)
    assert result == _TIMEOUT_RESULT.format(timeout=1)
    kills = [c for c in spawn_calls if c[0] == "KILL"]
    assert len(kills) == 1 and kills[0][1].startswith("heagent-")


async def test_cancel_kills_container_and_propagates(monkeypatch: pytest.MonkeyPatch):  # 判据8：取消清理
    spawn_calls: list = []
    fake = _FakeProc(returncode=None, delay=5.0)
    _install(spawn_calls, fake, monkeypatch)
    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_OK)  # 替身链不真实探测 daemon
    runner = DockerRunner()
    task = asyncio.create_task(runner.run("sleep 30", timeout=10))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert any(c[0] == "KILL" for c in spawn_calls)


async def test_docker_failure_is_explicit_not_fallback(  # 判据9：运行期 docker 错误显性失败
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    spawn_calls: list = []
    fake = _FakeProc(returncode=125, stdout=b"", stderr=b"docker: image not found")
    _install(spawn_calls, fake, monkeypatch)
    fallbacks: dict = {}

    async def no_fallback(self, command: str, *, timeout: int) -> str:
        fallbacks["called"] = True
        return ""

    monkeypatch.setattr(PassthroughRunner, "run", no_fallback)
    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_OK)  # 替身链不真实探测 daemon
    runner = DockerRunner()
    result = await runner.run("echo hi", timeout=5)
    assert result == _format_result(125, b"", b"docker: image not found")
    assert "called" not in fallbacks  # 不降级：静默回透传会伪造「已在沙箱里跑」


def test_resolver_builds_docker_runner(monkeypatch: pytest.MonkeyPatch):  # 判据10：resolver 分支吃 Settings
    from types import SimpleNamespace

    from heagent.engine.container import _resolve_command_runner
    from heagent.tools.sandbox.docker import DockerRunner as _DR

    # 可用性闸：resolver 现在同步探测，替身链一律桩掉真实 daemon 探测。
    monkeypatch.setattr("heagent.tools.sandbox.docker._probe_daemon_reason", lambda p: _PROBE_OK)
    settings = SimpleNamespace(
        sandbox_docker_image="heagent-sandbox:3.11",
        sandbox_network=False,
        sandbox_memory_limit_mb=0,
        sandbox_nproc_limit=0,
        sandbox_cpu_seconds=0,
        sandbox_docker_digest="",
    )
    runner = _resolve_command_runner(settings, "docker", None)
    assert isinstance(runner, _DR)
    assert runner.tier is SandboxTier.CONTAINER
    assert runner.isolates_network() is True

    bridged = _resolve_command_runner(
        SimpleNamespace(
            sandbox_docker_image="img:x",
            sandbox_network=True,
            sandbox_memory_limit_mb=0,
            sandbox_nproc_limit=0,
            sandbox_cpu_seconds=0,
            sandbox_docker_digest="",
        ),
        "docker",
        "E:/demo/ws",
    )
    assert bridged.isolates_network() is False
    assert bridged.workspace == Path("E:/demo/ws")
    assert "img:x" in repr(bridged)


def test_sandbox_decision_full_chain_docker(
    monkeypatch: pytest.MonkeyPatch,
):  # 判据11：Settings→resolver→runner→decision→executor→元数据全链
    from heagent.config import Settings
    from heagent.engine.container import EngineContainer

    # 可用链：docker 档 runner 注入 executor，decision 三事实 + run 上下文元数据同源
    monkeypatch.setattr("heagent.tools.sandbox.DockerRunner.available", True)
    engine = EngineContainer.default(settings=Settings(_env_file=None, sandbox_backend="docker"))
    runner = engine.executor.sandbox_runner
    assert isinstance(runner, DockerRunner) and runner.tier is SandboxTier.CONTAINER
    decision = engine.sandbox_decision
    assert decision.requested_backend == "docker"
    assert decision.effective_backend == "docker"
    assert decision.filesystem_isolation is True
    assert decision.network_isolation is True  # --network=none 默认
    ctx = engine.create_run_context()
    assert ctx.metadata["sandbox_decision"].effective_backend == "docker"  # 存模型本身，非 model_dump

    # bridge 档：SANDBOX_NETWORK=True 显式开启后网络隔离事实翻转
    bridged = EngineContainer.default(settings=Settings(_env_file=None, sandbox_backend="docker", sandbox_network=True))
    assert bridged.sandbox_decision.network_isolation is False

    # 不可用链：decision 诚实降级——effective passthrough、隔离双 False
    monkeypatch.setattr("heagent.tools.sandbox.DockerRunner.available", False)
    degraded = EngineContainer.default(settings=Settings(_env_file=None, sandbox_backend="docker"))
    assert degraded.sandbox_decision.effective_backend == "passthrough"
    assert degraded.sandbox_decision.filesystem_isolation is False
    assert degraded.sandbox_decision.network_isolation is False


def test_resolver_gate_unavailable_docker(monkeypatch: pytest.MonkeyPatch):  # 判据12：resolver 可用性闸
    """daemon 不可达 ⇒ resolver 回 None（对齐 winjob）：装配期诚实，事件/决策不再报 container 档。"""
    from types import SimpleNamespace

    from heagent.engine.container import _resolve_command_runner

    monkeypatch.setattr("heagent.tools.sandbox.docker._probe_daemon_reason", lambda p: _PROBE_UNAVAILABLE)
    settings = SimpleNamespace(
        sandbox_docker_image="img:x",
        sandbox_network=False,
        sandbox_memory_limit_mb=0,
        sandbox_nproc_limit=0,
        sandbox_cpu_seconds=0,
        sandbox_docker_digest="",
    )
    assert _resolve_command_runner(settings, "docker", None) is None


async def test_workspace_fallback_mount(  # 判据13：workspace_root 兜底挂载
    monkeypatch: pytest.MonkeyPatch,
):
    """FR-1 未 bind 时回落 runner 持有的 workspace（firejail --private 同型语义）——不给静默无挂载。"""
    spawn_calls: list = []
    fake = _FakeProc(returncode=0, stdout=b"ok", stderr=b"")
    _install(spawn_calls, fake, monkeypatch)
    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_OK)
    runner = DockerRunner(workspace=Path("E:/demo/ws"))
    result = await runner.run("echo ok", timeout=5)
    assert result == _format_result(0, b"ok", b"")
    assert spawn_calls[0][spawn_calls[0].index("-v") + 1] == "E:/demo/ws:/workspace"


async def test_workspace_bind_wins_over_fallback(  # 判据13b：FR-1 优先
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    spawn_calls: list = []
    fake = _FakeProc(returncode=0, stdout=b"ok", stderr=b"")
    _install(spawn_calls, fake, monkeypatch)
    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_OK)
    runner = DockerRunner(workspace=Path("E:/demo/ws"))
    session = tmp_path / "session"
    session.mkdir()
    with bind_sandbox_workspace(session):
        await runner.run("echo ok", timeout=5)
    assert spawn_calls[0][spawn_calls[0].index("-v") + 1] == f"{session.as_posix()}:/workspace"


def test_resource_limits_argv_mapping(monkeypatch: pytest.MonkeyPatch):  # 判据14：限额 argv 映射
    from types import SimpleNamespace

    from heagent.engine.container import _resolve_command_runner

    monkeypatch.setattr("heagent.tools.sandbox.docker._probe_daemon_reason", lambda p: _PROBE_OK)
    settings = SimpleNamespace(
        sandbox_docker_image="img:x",
        sandbox_network=False,
        sandbox_memory_limit_mb=512,
        sandbox_nproc_limit=100,
        sandbox_cpu_seconds=30,
        sandbox_docker_digest="",
    )
    runner = _resolve_command_runner(settings, "docker", None)
    argv = build_run_argv(
        docker_path="docker",
        image="img:x",
        network="none",
        name="n",
        workspace=Path("E:/demo/ws"),
        command="true",
        memory_limit_mb=runner._memory_limit_mb,
        nproc_limit=runner._nproc_limit,
    )
    assert argv[argv.index("--memory") + 1] == "512m"
    assert argv[argv.index("--pids-limit") + 1] == "100"
    # 位置判据（回归：旗标排在 IMAGE 之后 ⇒ docker 将其视作容器内命令参数，限额静默失效）。
    # 只断言「旗标存在」会漏掉这一点——真实 daemon integration 用例是第二道闸。
    image_at = argv.index("img:x")
    assert argv.index("--memory") < image_at, "--memory must precede the image, else docker ignores it"
    assert argv.index("--pids-limit") < image_at, "--pids-limit must precede the image, else docker ignores it"


def test_cpu_seconds_honesty_warning_resolver(  # 判据14b：cpu_seconds 无诚实映射 → 显性提示
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    from types import SimpleNamespace

    from heagent.engine.container import _resolve_command_runner

    monkeypatch.setattr("heagent.tools.sandbox.docker._probe_daemon_reason", lambda p: _PROBE_OK)
    settings = SimpleNamespace(
        sandbox_docker_image="img:x",
        sandbox_network=False,
        sandbox_memory_limit_mb=0,
        sandbox_nproc_limit=0,
        sandbox_cpu_seconds=30,
        sandbox_docker_digest="",
    )
    with caplog.at_level(logging.WARNING, logger="heagent.engine.container"):
        _resolve_command_runner(settings, "docker", None)
    assert any("NOT enforced" in r.message for r in caplog.records)


def test_kill_fallback_when_kill_fails(monkeypatch: pytest.MonkeyPatch):  # 判据15：kill 失败 → rm -f 兜底
    calls: list[list[str]] = []

    class _KillFails(_FakeSubprocess):
        def __init__(self) -> None:  # 不设实例 run——方法即实现；仅继承异常类型等类属性
            pass

        def run(self, argv, capture_output=False, text=False, timeout=None, **kwargs):
            calls.append(list(argv))
            if argv[1] == "kill":
                raise subprocess.TimeoutExpired(cmd=argv, timeout=5)
            # inspect：容器仍在运行（kill 超时后 inspect 确认容器存活 → 走 rm -f 兜底）
            if argv[1] == "inspect":
                return subprocess.CompletedProcess(argv, 0, stdout="true\n", stderr="")
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(f"{MODULE}.subprocess", _KillFails())
    _docker_kill("docker", "heagent-orphan")
    assert calls[-1][:3] == ["docker", "rm", "-f"]


def test_kill_rm_fallback_failure_only_warns(  # 判据15c：兜底也失败 → 只留痕，不上抛
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
):
    """清理是兜底动作：``rm -f`` 也失败时不得抛异常拖垮超时/取消路径，须 warning 留痕。"""

    class _AllFail(_FakeSubprocess):
        def __init__(self) -> None:
            pass

        def run(self, argv, capture_output=False, text=False, timeout=None, **kwargs):
            raise OSError("docker daemon gone")

    monkeypatch.setattr(f"{MODULE}.subprocess", _AllFail())
    with caplog.at_level(logging.WARNING, logger=MODULE):
        _docker_kill("docker", "heagent-stuck")  # 不抛
    assert any("may be orphaned" in r.message for r in caplog.records)


def test_kill_inspect_failure_triggers_fallback(  # 判据15d：状态不确定 ⇒ 当活着处理
    monkeypatch: pytest.MonkeyPatch,
):
    """kill 成功但 inspect 失败（无法确认已停）→ 按「不确定」走 rm -f 兜底，而不是假定已停。"""
    calls: list[list[str]] = []

    class _InspectFails(_FakeSubprocess):
        def __init__(self) -> None:
            pass

        def run(self, argv, capture_output=False, text=False, timeout=None, **kwargs):
            calls.append(list(argv))
            if argv[1] == "inspect":
                raise subprocess.TimeoutExpired(cmd=argv, timeout=5)
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(f"{MODULE}.subprocess", _InspectFails())
    _docker_kill("docker", "heagent-uncertain")
    assert calls[-1][:3] == ["docker", "rm", "-f"]


def test_digest_parse_reads_repo_digest(monkeypatch: pytest.MonkeyPatch):  # 判据16c：digest 解析
    """``docker image inspect`` 输出形如 ``["repo@sha256:…"]`` → 取首个 ``sha256:…`` 片段。"""
    payload = json.dumps(["heagent-sandbox@sha256:" + "c" * 64])

    monkeypatch.setattr(
        f"{MODULE}.subprocess",
        _FakeSubprocess(lambda argv, **kw: subprocess.CompletedProcess(argv, 0, stdout=payload, stderr="")),
    )
    assert _docker_inspect_digest("docker", "img:x") == "sha256:" + "c" * 64


def test_digest_parse_returns_none_when_unavailable(monkeypatch: pytest.MonkeyPatch):  # 判据16d
    """镜像缺席 / 输出非法 / 无 digest 条目 → None（由调用方判为不符并拒绝，不得伪造匹配）。"""
    cases = [
        subprocess.CompletedProcess([], 1, stdout="", stderr="no such image"),
        subprocess.CompletedProcess([], 0, stdout="not json", stderr=""),
        subprocess.CompletedProcess([], 0, stdout=json.dumps(["local/img:tag"]), stderr=""),
        subprocess.CompletedProcess([], 0, stdout="[]", stderr=""),
    ]
    for case in cases:
        monkeypatch.setattr(f"{MODULE}.subprocess", _FakeSubprocess(lambda argv, _c=case, **kw: _c))
        assert _docker_inspect_digest("docker", "img:x") is None

    def _boom(argv, **kw):
        raise OSError("docker gone")

    monkeypatch.setattr(f"{MODULE}.subprocess", _FakeSubprocess(_boom))
    assert _docker_inspect_digest("docker", "img:x") is None


def test_kill_no_fallback_when_container_stopped(monkeypatch: pytest.MonkeyPatch):  # 判据15b：正常停无兜底
    calls: list[list[str]] = []

    class _KillOK(_FakeSubprocess):
        def __init__(self) -> None:  # 同上：实例不遮蔽方法
            pass

        def run(self, argv, capture_output=False, text=False, timeout=None, **kwargs):
            calls.append(list(argv))
            return subprocess.CompletedProcess(argv, 0, stdout="false\n" if argv[1] == "inspect" else "", stderr="")

    monkeypatch.setattr(f"{MODULE}.subprocess", _KillOK())
    _docker_kill("docker", "heagent-ok")
    assert not any(c[1] == "rm" for c in calls)


def test_kill_no_fallback_when_rm_removed(monkeypatch: pytest.MonkeyPatch):  # 判据15e：--rm 已删 ⇒ 清理达成
    """``--rm`` 容器被杀后自行删除，inspect 报 ``No such object``——这是清理达成，**不是**故障。

    回归锁定（2026-10-21）：此前 rc≠0 一律判「状态不确定」，导致每条超时/取消的命令都白等
    一次 ``rm -f``（撞 daemon 删除锁）并打出假 traceback。
    """
    calls: list[list[str]] = []

    class _RmRemoved(_FakeSubprocess):
        def __init__(self) -> None:
            pass

        def run(self, argv, capture_output=False, text=False, timeout=None, **kwargs):
            calls.append(list(argv))
            if argv[1] == "inspect":
                return subprocess.CompletedProcess(argv, 1, stdout="", stderr="Error: No such object: heagent-gone")
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(f"{MODULE}.subprocess", _RmRemoved())
    _docker_kill("docker", "heagent-gone")
    assert not any(c[1] == "rm" for c in calls)


def test_kill_fallback_when_daemon_unreachable(monkeypatch: pytest.MonkeyPatch):  # 判据15f：真不确定仍兜底
    """inspect rc≠0 但错误**不是**「无此对象」（daemon 失联等）⇒ 仍按不确定兜底。

    与 15e 成对：两个分支必须由 stderr 语义区分，不能靠 returncode 一刀切。
    """
    calls: list[list[str]] = []

    class _DaemonDown(_FakeSubprocess):
        def __init__(self) -> None:
            pass

        def run(self, argv, capture_output=False, text=False, timeout=None, **kwargs):
            calls.append(list(argv))
            if argv[1] == "inspect":
                return subprocess.CompletedProcess(argv, 1, stdout="", stderr="Cannot connect to the Docker daemon")
            return subprocess.CompletedProcess(argv, 0, stdout="", stderr="")

    monkeypatch.setattr(f"{MODULE}.subprocess", _DaemonDown())
    _docker_kill("docker", "heagent-uncertain")
    assert calls[-1][:3] == ["docker", "rm", "-f"]


async def test_digest_pin_mismatch_rejects(monkeypatch: pytest.MonkeyPatch):  # 判据16：digest 不符显性拒绝
    spawn_calls: list = []
    fake = _FakeProc(returncode=0, stdout=b"out", stderr=b"")
    _install(spawn_calls, fake, monkeypatch)
    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_OK)
    monkeypatch.setattr(f"{MODULE}._docker_inspect_digest", lambda p, i: "sha256:" + "a" * 64)
    runner = DockerRunner(digest="sha256:" + "b" * 64)
    with pytest.raises(RuntimeError, match="digest mismatch"):
        await runner.run("echo hi", timeout=5)


async def test_digest_pin_match_runs(  # 判据16b：相符则放行
    monkeypatch: pytest.MonkeyPatch,
):
    spawn_calls: list = []
    fake = _FakeProc(returncode=0, stdout=b"out", stderr=b"")
    _install(spawn_calls, fake, monkeypatch)
    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_OK)
    monkeypatch.setattr(f"{MODULE}._docker_inspect_digest", lambda p, i: "sha256:" + "a" * 64)
    runner = DockerRunner(digest="sha256:" + "a" * 64)
    result = await runner.run("echo hi", timeout=5)
    assert result.startswith("exit_code=0")


def test_default_image_matches_settings():  # 判据17：双真源交叉校验
    from heagent.config import Settings

    assert DockerRunner().image is not None
    assert Settings(_env_file=None).sandbox_docker_image == DEFAULT_IMAGE


def test_isolates_network_protocol_surface():  # 判据18：四后端 isolates_network 全实现
    from heagent.tools.sandbox import FirejailBackend, PassthroughRunner, WinJobBackend

    assert PassthroughRunner().isolates_network() is False
    assert WinJobBackend().isolates_network() is False
    assert FirejailBackend(network=False).isolates_network() is True
    assert FirejailBackend(network=True).isolates_network() is False
    assert DockerRunner(network="none").isolates_network() is True
    assert DockerRunner(network="bridge").isolates_network() is False


async def test_session_docker_wrap_keeps_container_cwd(  # 判据19：session×docker 容器侧 cwd
    monkeypatch: pytest.MonkeyPatch,
):
    """FR-1 开 + docker 后端：wrap 用容器侧 cwd（/workspace 起）+ POSIX marker + 退出码复原。"""
    from heagent.tools.sandbox.session import SandboxSession, _MARKER, bind_sandbox_session

    spawn_calls: list = []
    stdout = f"exit_code=0\nhello\n{_MARKER}\n/workspace/sub\n".encode()
    fake = _FakeProc(returncode=0, stdout=stdout, stderr=b"")
    _install(spawn_calls, fake, monkeypatch)
    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_OK)
    runner = DockerRunner(workspace=Path("E:/demo/ws"))
    session = SandboxSession("E:/demo/ws", runner=runner)
    with bind_sandbox_session(session):
        result = await session.run("echo hello", timeout=5)
    wrapped = spawn_calls[0][-1]  # sh -c 的命令串
    assert wrapped.startswith('cd "/workspace" && { echo hello; }')
    assert _MARKER in wrapped and "exit" in wrapped
    assert session._docker_cwd == "/workspace/sub"  # 容器侧 cwd 已前移
    assert "hello" in result and _MARKER not in result  # marker 行已清理


# ---------------------------------------------------------------------------
# daemon 无响应：熔断 + 诊断（事故判据）
# 事故形态：宿主 Docker Desktop daemon 整段挂起 ⇒ 每条 shell 实测 timeout + 40s 清理链，
# 模型连续重试 3 次共白等约 305s。以下判据把「白等」钉成「首跳失败 + 后续秒回」。
# ---------------------------------------------------------------------------


def test_kill_double_timeout_reports_unresponsive_without_rm(  # 判据15g：双超时短路
    monkeypatch: pytest.MonkeyPatch,
):
    """kill 与 inspect 双超时 = CLI 整体挂起：判「daemon 无响应」，不再白等必然超时的 rm -f。"""
    calls: list[list[str]] = []

    class _AllTimeout(_FakeSubprocess):
        def __init__(self) -> None:
            pass

        def run(self, argv, capture_output=False, text=False, timeout=None, **kwargs):
            calls.append(list(argv))
            raise subprocess.TimeoutExpired(cmd=argv, timeout=timeout)

    monkeypatch.setattr(f"{MODULE}.subprocess", _AllTimeout())
    assert _docker_kill("docker", "heagent-hang") is True
    assert not any(c[1] == "rm" for c in calls)  # 少白等一个 _REAP_WAIT_TIMEOUT


def test_kill_reports_healthy_when_container_stopped(monkeypatch: pytest.MonkeyPatch):  # 判据15h
    """健康 daemon 上正常停容器 ⇒ 返回 False（不得误触发熔断）。"""

    class _KillOK(_FakeSubprocess):
        def __init__(self) -> None:
            pass

        def run(self, argv, capture_output=False, text=False, timeout=None, **kwargs):
            return subprocess.CompletedProcess(argv, 0, stdout="false\n" if argv[1] == "inspect" else "", stderr="")

    monkeypatch.setattr(f"{MODULE}.subprocess", _KillOK())
    assert _docker_kill("docker", "heagent-ok") is False


async def test_timeout_with_unresponsive_cleanup_pauses_sandbox(  # 判据17：超时后熔断
    monkeypatch: pytest.MonkeyPatch,
):
    """命令超时 **且** 清理链不应答 ⇒ 结果带可操作诊断，且下一次调用不再 spawn（秒回）。"""
    spawn_calls: list = []
    fake = _FakeProc(returncode=None, delay=2.0)
    _install(spawn_calls, fake, monkeypatch)
    monkeypatch.setattr(f"{MODULE}._docker_kill", lambda path, name: spawn_calls.append(["KILL", name]) or True)
    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_OK)

    runner = DockerRunner()
    first = await runner.run("sleep 30", timeout=1)
    assert first.startswith(_TIMEOUT_RESULT.format(timeout=1))  # goal/evidence 的超时归类不漂移
    assert "[daemon-unresponsive]" in first
    assert "--sandbox passthrough" in first

    spawned_before = len([c for c in spawn_calls if c[0] != "KILL"])
    second = await runner.run("echo hi", timeout=1)
    assert "NOT executed" in second and "paused" in second
    assert len([c for c in spawn_calls if c[0] != "KILL"]) == spawned_before  # 未 spawn 新容器
    assert "paused" not in second or "retrying in" in second


async def test_paused_window_expires_and_resumes(monkeypatch: pytest.MonkeyPatch):  # 判据17b
    """熔断窗口到期后自动恢复：心跳探针成功即照常执行。"""
    spawn_calls: list = []
    fake = _FakeProc(returncode=0, stdout=b"ok", stderr=b"")
    _install(spawn_calls, fake, monkeypatch)
    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_OK)

    runner = DockerRunner()
    runner._degraded_until = time.monotonic() - 1.0  # 窗口已过
    result = await runner.run("echo hi", timeout=5)
    assert result.startswith("exit_code=0")
    assert len([c for c in spawn_calls if c[0] != "KILL"]) == 1


async def test_health_probe_failure_pauses_without_spawn(  # 判据18：心跳探针失败即熔断
    monkeypatch: pytest.MonkeyPatch,
):
    """装配期可用性闸（``available``）曾为 True，运行期 daemon 转挂 ⇒ 不 spawn、不退 passthrough。"""
    spawn_calls: list = []
    fake = _FakeProc(returncode=0, stdout=b"ok", stderr=b"")
    _install(spawn_calls, fake, monkeypatch)
    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_OK)
    runner = DockerRunner()
    assert runner.available is True  # 装配期闸通过；_probe_cache 暖、_last_health_probe 记时

    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_UNAVAILABLE)  # daemon 转挂
    runner._last_health_probe = 0.0  # 心跳过期 → 强制重探
    result = await runner.run("echo hi", timeout=5)
    assert "NOT executed" in result
    assert not [c for c in spawn_calls if c[0] != "KILL"]  # 未 spawn 容器


async def test_health_probe_reused_within_ttl(monkeypatch: pytest.MonkeyPatch):  # 判据18b
    """TTL 内的连续调用只付一次 ``docker version`` 探针（健康路径不显著增加命令延迟）。"""
    spawn_calls: list = []
    fake = _FakeProc(returncode=0, stdout=b"ok", stderr=b"")
    _install(spawn_calls, fake, monkeypatch)
    probes = {"n": 0}

    def _probe(path: str) -> str:
        probes["n"] += 1
        return _PROBE_OK

    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", _probe)
    runner = DockerRunner()
    await runner.run("echo 1", timeout=5)
    await runner.run("echo 2", timeout=5)
    assert probes["n"] == 1


def test_probe_retries_before_declaring_daemon_dead(monkeypatch: pytest.MonkeyPatch):  # 判据20
    """一次 ``docker version`` 超时不足以判死：Docker Desktop 数秒级卡顿 ≠ daemon 挂。"""
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(f"{MODULE}._HEALTH_PROBE_RETRY_DELAY_SECONDS", 0.0)
    calls = {"n": 0}

    class _OK:
        returncode = 0

    def _run(argv, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            raise subprocess.TimeoutExpired(cmd=argv, timeout=kwargs.get("timeout"))
        return _OK()

    monkeypatch.setattr(f"{MODULE}.subprocess", _FakeSubprocess(_run))
    assert _docker_available("docker") is True
    assert calls["n"] == 2


def test_probe_all_attempts_failing_reports_dead(monkeypatch: pytest.MonkeyPatch):  # 判据20b
    """全部尝试都失败才判死，且重试次数有界（不无限重试）。"""
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(f"{MODULE}._HEALTH_PROBE_RETRY_DELAY_SECONDS", 0.0)
    calls = {"n": 0}

    def _run(argv, **kwargs):
        calls["n"] += 1
        raise subprocess.TimeoutExpired(cmd=argv, timeout=kwargs.get("timeout"))

    monkeypatch.setattr(f"{MODULE}.subprocess", _FakeSubprocess(_run))
    assert _docker_available("docker") is False
    assert calls["n"] == 2


async def test_half_open_probe_resumes_within_cooldown(monkeypatch: pytest.MonkeyPatch):  # 判据21
    """熔断窗口内 daemon 恢复 ⇒ 复探成功后立刻执行，不等满窗口（实测误判形态的修复判据）。"""
    spawn_calls: list = []
    fake = _FakeProc(returncode=0, stdout=b"ok", stderr=b"")
    _install(spawn_calls, fake, monkeypatch)
    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_OK)

    runner = DockerRunner()
    assert runner.available is True
    runner._degraded_until = time.monotonic() + 120.0
    runner._last_health_probe = 0.0  # 心跳过期 ⇒ 允许半开复探
    result = await runner.run("echo hi", timeout=5)
    assert result.startswith("exit_code=0")
    assert len([c for c in spawn_calls if c[0] != "KILL"]) == 1
    assert runner._degraded_until == 0.0  # 熔断已解除


async def test_half_open_probe_failure_extends_cooldown(monkeypatch: pytest.MonkeyPatch):  # 判据21b
    """窗口内复探仍失败 ⇒ 不 spawn，并顺延熔断窗口（daemon 真挂时行为不退化）。"""
    spawn_calls: list = []
    fake = _FakeProc(returncode=0, stdout=b"ok", stderr=b"")
    _install(spawn_calls, fake, monkeypatch)
    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_OK)

    runner = DockerRunner()
    assert runner.available is True
    runner._degraded_until = time.monotonic() + 60.0
    runner._last_health_probe = 0.0
    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_UNAVAILABLE)
    result = await runner.run("echo hi", timeout=5)
    assert "NOT executed" in result and "paused" in result
    assert not [c for c in spawn_calls if c[0] != "KILL"]
    assert runner._degraded_until > time.monotonic() + 100.0  # 顺延到 now+120


async def test_half_open_timeout_resumes_sandbox(monkeypatch: pytest.MonkeyPatch):  # 判据21d
    """窗口内复探**只是超时** ⇒ 放行并解除熔断（硬失败才能续窗；慢不否决也适用于半开复探）。

    否则「daemon 从硬失败恢复但 CLI 仍在冷启动」会被续窗，等于把恢复期无限延长。
    """
    spawn_calls: list = []
    fake = _FakeProc(returncode=0, stdout=b"ok", stderr=b"")
    _install(spawn_calls, fake, monkeypatch)
    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_OK)

    runner = DockerRunner()
    assert runner.available is True
    runner._degraded_until = time.monotonic() + 60.0
    runner._last_health_probe = 0.0
    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_TIMEOUT)
    result = await runner.run("echo hi", timeout=5)

    assert result.startswith("exit_code=0")
    assert runner._degraded_until == 0.0  # 窗口被解除，不续窗
    assert len([c for c in spawn_calls if c[0] != "KILL"]) == 1


async def test_half_open_skipped_within_probe_ttl(monkeypatch: pytest.MonkeyPatch):  # 判据21c
    """心跳仍新鲜时熔断期内不重复付探针（窗口内开销保持 0）。"""
    spawn_calls: list = []
    fake = _FakeProc(returncode=0, stdout=b"ok", stderr=b"")
    _install(spawn_calls, fake, monkeypatch)
    probes = {"n": 0}

    def _probe(path: str) -> str:
        probes["n"] += 1
        return _PROBE_OK

    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", _probe)
    runner = DockerRunner()
    assert runner.available is True  # 装配期闸：暖 _probe_cache，run() 不再首触探测
    probes_before = probes["n"]
    runner._degraded_until = time.monotonic() + 120.0
    runner._last_health_probe = time.monotonic()  # 刚探测过
    result = await runner.run("echo hi", timeout=5)
    assert "NOT executed" in result
    assert probes["n"] == probes_before  # 窗口内心跳新鲜 ⇒ 不再付探针
    assert not [c for c in spawn_calls if c[0] != "KILL"]


async def test_probe_timeout_does_not_block_command(monkeypatch: pytest.MonkeyPatch):  # 判据22
    """仅探针**超时**（CLI 慢）⇒ 不进熔断，本次命令照常执行（慢不否决）。

    2026-11-02 四次实测形态：探针耗尽 3s+8s 预算（duration 11515ms / 11510ms），把 15:00:42
    cron 作业的 ``date /t`` 与 15:18 的 ``ls -la`` 直接判成「NOT executed」（0ms 跳过），而同一
    daemon 在 30s 后只需 519ms。慢 ≠ 不可用：探针吃的卡顿与 ``docker run`` 是同一份，跳过命令
    等于替它放弃；真挂时由命令 timeout + 清理链（``hung``）兜底。
    """
    spawn_calls: list = []
    fake = _FakeProc(returncode=0, stdout=b"ok", stderr=b"")
    _install(spawn_calls, fake, monkeypatch)
    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_OK)
    runner = DockerRunner()
    assert runner.available is True  # 装配期闸通过

    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_TIMEOUT)
    runner._last_health_probe = 0.0  # 心跳过期 → 强制重探
    result = await runner.run("echo hi", timeout=5)

    assert result.startswith("exit_code=0")  # 命令真的执行了
    assert "NOT executed" not in result
    assert runner._degraded_until == 0.0  # 未进熔断
    assert len([c for c in spawn_calls if c[0] != "KILL"]) == 1  # 容器被 spawn 了一次


async def test_probe_hard_failure_uses_full_cooldown(monkeypatch: pytest.MonkeyPatch):  # 判据22b
    """CLI **明确报错**（连不上 / daemon 未启动）⇒ 整窗 120s，文案保留重启建议。

    真不可用重试不会自愈，频繁复探只是噪声；与「探针超时」区分正是为了让熔断只落在**硬失败**上
    （慢则放行，见判据22）。
    """
    spawn_calls: list = []
    fake = _FakeProc(returncode=0, stdout=b"ok", stderr=b"")
    _install(spawn_calls, fake, monkeypatch)
    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_OK)
    runner = DockerRunner()
    assert runner.available is True

    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", lambda p: _PROBE_UNAVAILABLE)
    runner._last_health_probe = 0.0
    result = await runner.run("echo hi", timeout=5)

    assert "NOT executed" in result
    assert "Restart Docker Desktop" in result and "--sandbox passthrough" in result
    remaining = runner._degraded_until - time.monotonic()
    assert remaining > 100  # 整窗 120s
    assert not [c for c in spawn_calls if c[0] != "KILL"]


async def test_concurrent_runs_share_one_probe(monkeypatch: pytest.MonkeyPatch):  # 判据23
    """同一批并行调用只付一次探针（single-flight）：并行自查会互相拖慢 Docker CLI。"""
    spawn_calls: list = []
    fake = _FakeProc(returncode=0, stdout=b"ok", stderr=b"")
    _install(spawn_calls, fake, monkeypatch)
    probes = {"n": 0}

    def _probe(path: str) -> str:
        probes["n"] += 1
        time.sleep(0.05)  # 放大竞争窗口：无折叠时三路会各自探
        return _PROBE_OK

    monkeypatch.setattr(f"{MODULE}._probe_daemon_reason", _probe)
    runner = DockerRunner()
    assert runner.available is True
    probes["n"] = 0
    runner._last_health_probe = 0.0  # 心跳过期 ⇒ 三条并发都会尝试心跳

    results = await asyncio.gather(*(runner.run("echo hi", timeout=5) for _ in range(3)))

    assert all(r.startswith("exit_code=0") for r in results)
    assert probes["n"] == 1  # 锁内二次检查 TTL：只探一次
    assert len([c for c in spawn_calls if c[0] != "KILL"]) == 3  # 命令本身不被折叠


def test_probe_hard_failure_skips_remaining_budget(monkeypatch: pytest.MonkeyPatch):  # 判据24
    """CLI 明确报错立即判死，不再付后续超时预算（真挂时 1s 内判死，不白等 11.5s）。"""
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/docker")
    calls = {"n": 0}

    class _Fail:
        returncode = 1

    def _run(argv, **kwargs):
        calls["n"] += 1
        return _Fail()

    monkeypatch.setattr(f"{MODULE}.subprocess", _FakeSubprocess(_run))
    assert _docker_available("docker") is False
    assert calls["n"] == 1


def test_probe_os_error_is_unavailable(monkeypatch: pytest.MonkeyPatch):  # 判据24b
    """CLI 存在但执行失败（``OSError``）同样按「明确不可用」立即判死，不重试。"""
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/docker")
    calls = {"n": 0}

    def _run(argv, **kwargs):
        calls["n"] += 1
        raise OSError("cannot execute")

    monkeypatch.setattr(f"{MODULE}.subprocess", _FakeSubprocess(_run))
    assert _docker_available("docker") is False
    assert calls["n"] == 1


# ---- docker CLI 不继承终端句柄（用户终端启动的实例里 docker.exe 在 daemon 之前挂死）----


def _assert_cli_isolated(kwargs: dict) -> None:
    import sys

    assert kwargs.get("stdin") == subprocess.DEVNULL
    if sys.platform == "win32":
        assert kwargs.get("creationflags", 0) & subprocess.CREATE_NO_WINDOW


def test_docker_spawn_detaches_stdin_and_console(monkeypatch: pytest.MonkeyPatch):  # 判据25：spawn 不继承终端
    seen: dict = {}

    class _Sub:
        PIPE = subprocess.PIPE

        @staticmethod
        def Popen(argv, **kw):
            seen.update(kw)
            return object()

    monkeypatch.setattr(f"{MODULE}.subprocess", _Sub)
    _docker_spawn(["docker", "run"])
    _assert_cli_isolated(seen)


@pytest.mark.parametrize("caller", ["probe", "kill", "digest"])
def test_docker_cli_runs_detach_stdin_and_console(monkeypatch: pytest.MonkeyPatch, caller: str):  # 判据25b
    from heagent.tools.sandbox import docker as mod

    seen: list[dict] = []

    class _R:
        returncode = 1
        stdout = ""
        stderr = "Error: No such object: x"

    def _run(argv, **kw):
        seen.append(kw)
        return _R()

    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/docker")
    monkeypatch.setattr(f"{MODULE}.subprocess", _FakeSubprocess(_run))
    {
        "probe": lambda: mod._probe_daemon_reason("docker"),
        "kill": lambda: mod._docker_kill("docker", "heagent-x"),
        "digest": lambda: mod._docker_inspect_digest("docker", "img"),
    }[caller]()
    assert seen
    for kw in seen:
        _assert_cli_isolated(kw)


# ── 判据28：P5 取舍的反向断言（不做 per_run 共享容器，E87 R3）────────────────────────


def test_run_argv_is_byte_exact_and_reuses_no_container(tmp_path: Path) -> None:
    """固定输入下 argv 与基线**逐字节**相等，且不含任何「复用一台容器」的形态。

    为什么钉逐字节而不是「包含关键片段」：P5 若被重新提起，最可能的落法就是给 `docker run` 加
    `--reuse` / 换成 `docker exec` / 提前 `docker create` 再复用——三种都会改变 argv 的**顺序或长度**，
    只判「含 `--rm`」是拦不住的。这里 workspace **不带 `.git`**（零只读片段、零 tmpfs 占位），使整条
    argv 与宿主 git 状态无关，可以整表对位。
    """
    workspace = tmp_path / "ws"
    workspace.mkdir()

    argv = build_run_argv(
        docker_path="docker",
        image="heagent-sandbox:3.11-gates",
        network="none",
        name="heagent-probe",
        workspace=workspace,
        command="python -c 'print(1)'",
    )

    expected = [
        "docker",
        "run",
        "--rm",
        "--pull=never",
        "--name",
        "heagent-probe",
        "--network",
        "none",
        "--cap-drop=ALL",
        "--security-opt",
        "no-new-privileges",
        "--user",
        "sandbox",
        "-v",
        f"{workspace.as_posix()}:/workspace",
        "-w",
        "/workspace",
        "heagent-sandbox:3.11-gates",
        "sh",
        "-c",
        _WORKSPACE_SHELL,
        "sh",
        "python -c 'print(1)'",
    ]
    assert argv == expected

    # 复用形态的三种典型痕迹逐个排除（`--rm` 是「一次性」的正面证据）。
    forbidden = ("--reuse", "--container-id", "--volumes-from", "exec", "create", "start")
    # 只检查 Docker 子命令与选项，容器内的 exec sh 用于替换启动进程。
    options = argv[: argv.index("heagent-sandbox:3.11-gates")]
    assert not [item for item in options if any(token in item for token in forbidden)]
    assert "--rm" in argv


def test_sandbox_tiers_are_still_the_four_declared_ones() -> None:
    """`SandboxTier` 仍是四档字面（R3 第三项）：共享容器若被落地，最省事的写法就是加第五档。"""
    from heagent.tools.sandbox.contracts import SandboxTier

    assert [tier.value for tier in SandboxTier] == ["passthrough", "job", "firejail", "container"]


def test_no_per_run_container_mode_in_source() -> None:
    """`src/heagent` 里不得出现 `per_run` / `shared_container` 这类共享容器档位字面（零代码改动的守卫）。"""
    root = Path(__file__).resolve().parents[1] / "src" / "heagent"
    offenders = [
        f"{path.relative_to(root).as_posix()}:{lineno}"
        for path in sorted(root.rglob("*.py"))
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        if "per_run" in line or "shared_container" in line
    ]
    assert offenders == [], "出现了共享容器档位字面：" + ", ".join(offenders)
