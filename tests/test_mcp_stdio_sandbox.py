"""MCP stdio 进容器（Epic 53 期二 D53-1 / Story 53-5）的判据。

覆盖：``docker run`` argv 形状（旗标顺序/硬化/env 透传/挂载）、容器名指纹、
显性降级（后端不可用 ⇒ 宿主执行 + 每次 WARNING）、探测抛错、TTL 复用、
零回归（无 spec 时参数逐字节不变）、manager 与 CLI 装配接线。
"""

from __future__ import annotations

import logging
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from heagent.cli.console import _stdio_sandbox_spec
from heagent.config import Settings
from heagent.tools.mcp import MCPClientManager, MCPConfig, StdioServerConfig, StdioSandboxSpec
from heagent.tools.mcp.sdk import import_mcp
from heagent.tools.mcp.stdio_sandbox import build_run_argv, container_name, stdio_params
import heagent.tools.mcp.stdio_sandbox as stdio_module
from heagent.tools.sandbox import docker as docker_module

if TYPE_CHECKING:
    import pytest


def _spec(**overrides: object) -> StdioSandboxSpec:
    init: dict[str, object] = {"image": "heagent-sandbox:3.11", "workspace": None}
    init.update(overrides)
    return StdioSandboxSpec(**init)  # type: ignore[arg-type]


def _cfg(**overrides: object) -> StdioServerConfig:
    init: dict[str, object] = {"command": "python", "args": ["-m", "demo_server"]}
    init.update(overrides)
    return StdioServerConfig(**init)  # type: ignore[arg-type]


def _git_workspace_deep(root: Path) -> Path:
    """造**深**git 工作区：白名单 8 项全在场（含 ``worktrees/wt1`` 展开），不跑 git 命令。

    只造 ``config`` + ``hooks`` 的工作区让「漏 worktree 展开 / 漏 ``commondir``」的副本产出与
    真函数**完全相同** ⇒ 同源判据无从分辨；加深到 worktree 形态后，这类副本立刻可见。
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


class TestArgvShape:
    def test_hardening_flags_and_image_last(self) -> None:
        argv = build_run_argv(_spec(), _cfg())

        assert argv[0] == "docker"
        assert argv[1:3] == ["run", "-i"]
        assert "--rm" in argv
        assert "--pull=never" in argv
        assert argv[argv.index("--network") + 1] == "none"
        assert "--cap-drop=ALL" in argv
        assert argv[argv.index("--security-opt") + 1] == "no-new-privileges"
        assert argv[argv.index("--user") + 1] == "sandbox"
        assert argv[argv.index("--label") + 1] == "heagent.mcp=stdio"
        # 镜像与容器内命令的顺序：image 之后是 server command + args，绝不塞 sh -c
        image_at = argv.index("heagent-sandbox:3.11")
        assert argv[image_at + 1 :] == ["python", "-m", "demo_server"]
        assert "sh" not in argv

    def test_env_flags_only_for_declared_keys(self) -> None:
        cfg = _cfg(env={"ZED_TOKEN": "z", "ALPHA_KEY": "a"})
        argv = build_run_argv(_spec(), cfg)

        env_pairs = [(argv[i], argv[i + 1]) for i, item in enumerate(argv) if item == "-e"]
        assert env_pairs == [("-e", "ALPHA_KEY"), ("-e", "ZED_TOKEN")]  # 排序 + 不带值
        assert all("=" not in value for _, value in env_pairs)  # 值不进 argv（ps 不可见）
        assert "z" not in argv and "a" not in argv

    def test_limits_precede_image(self) -> None:
        argv = build_run_argv(_spec(memory_limit_mb=256, pids_limit=64), _cfg())

        assert argv[argv.index("--memory") + 1] == "256m"
        assert argv[argv.index("--pids-limit") + 1] == "64"
        assert argv.index("--memory") < argv.index("heagent-sandbox:3.11")
        assert argv.index("--pids-limit") < argv.index("heagent-sandbox:3.11")

    def test_zero_limits_emit_no_flag(self) -> None:
        argv = build_run_argv(_spec(), _cfg())

        assert "--memory" not in argv
        assert "--pids-limit" not in argv

    def test_workspace_mount_and_bridge_network(self) -> None:
        argv = build_run_argv(_spec(network="bridge", workspace="/srv/project"), _cfg())

        assert argv[argv.index("-v") + 1] == "/srv/project:/workspace"
        assert argv[argv.index("-w") + 1] == "/workspace"
        assert argv[argv.index("--network") + 1] == "bridge"

    def test_git_metadata_mounts_share_the_docker_single_source(self, tmp_path: Path) -> None:
        """git 只读片段与 DockerRunner 同源：集合恰等于 ``docker._git_metadata_mounts`` 的产出。

        复制清单（各自维护一份白名单）时本断言必红；片段排到 IMAGE 之后或早于 workspace 挂载也红。
        """
        _git_workspace_deep(tmp_path)

        argv = build_run_argv(_spec(workspace=str(tmp_path)), _cfg())

        dash_v = [index for index, item in enumerate(argv) if item == "-v"]
        ro_at = [index for index in dash_v if argv[index + 1].endswith(":ro")]
        expected = {fragment[1] for fragment in docker_module._git_metadata_mounts(Path(tmp_path))}
        assert ro_at, "有 .git 元数据就必须有只读片段"
        # 夹具自证：期望集合里确实含 worktree 分支（否则「漏 worktree 展开」的副本不会被判红）
        assert len(expected) == 8, sorted(expected)
        assert any("/.git/worktrees/wt1/gitdir:" in spec for spec in expected)
        assert set(argv[index + 1] for index in ro_at) == expected  # 同源：无第二份清单
        # 同一函数产出：stdio 侧另写一份清单函数（复制粘贴白名单）时本行红。
        # 本行只钉 from-import 这一种绑定形态：保留同对象绑定却实调本地副本的构造由下方哨兵判据兜底；
        # 等价但形态不同的合法实现（模块式委托）会误红，改判据前先读那条哨兵。
        assert stdio_module._git_metadata_mounts is docker_module._git_metadata_mounts
        assert all(argv[index + 1].count(":ro") == 1 for index in ro_at)  # `:ro` 单处拼一次

        image_at = argv.index(_spec().image)  # 单一真源：默认镜像名只在 `_spec()` 写一处
        assert max(dash_v) < image_at  # 所有 `-v` 都在 IMAGE 之前
        workspace_at = argv.index(f"{tmp_path.as_posix()}:/workspace")
        assert workspace_at < min(ro_at)  # workspace 挂载先于 git 覆盖挂载
        assert len(dash_v) == 1 + len(ro_at)  # 片段自带 `-v`，不补第二个

    def test_stdio_actually_calls_the_shared_function(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """哨兵：patch `stdio_sandbox` 命名空间里的函数名，若 argv 出现哨兵值即证明代码路径真调它。

        「保留同对象绑定、实际调本地副本」这类构造会让对象身份判据保持绿，本判据是它的补牙。
        必须 patch ``stdio_module``（``from ... import`` 在 import 期绑定，patch docker 侧无效）。
        """
        monkeypatch.setattr(
            stdio_module, "_git_metadata_mounts", lambda _ws: [["-v", "/SENTINEL:/workspace/.git/SENTINEL:ro"]]
        )

        argv = build_run_argv(_spec(workspace=str(tmp_path)), _cfg())

        assert "/SENTINEL:/workspace/.git/SENTINEL:ro" in argv

    def test_no_workspace_emits_no_git_metadata_mounts(self) -> None:
        """``spec.workspace is None`` ⇒ 不调用清单函数（``Path(None)`` 会炸）且零只读片段。"""
        argv = build_run_argv(_spec(), _cfg())

        assert "-v" not in argv
        assert not [item for item in argv if item.endswith(":ro")]

    def test_empty_workspace_string_is_treated_as_unmounted(self) -> None:
        """``spec.workspace == ""`` 不崩，且与 ``_mount_arg("")`` 同语义（空串 = 未挂载）。

        生产路径不可达（``cli/console.py`` 恒传绝对路径），此处只钉住既有语义不被无意改变：
        空串既不得炸（``Path("")`` 是 ``.``，会把 cwd 静默挂进容器），也不得产出零宽挂载。
        """
        argv = build_run_argv(_spec(workspace=""), _cfg())

        assert stdio_module._mount_arg("") == []  # 语义基准
        assert "-v" not in argv
        assert "-w" not in argv  # 没有挂载就不得留容器侧 cwd 旗标
        assert not [item for item in argv if item.endswith(":ro")]

    def test_container_name_is_stable_per_command_and_unique_per_launch(self) -> None:
        cfg = _cfg()
        first, second = container_name(cfg), container_name(cfg)

        assert first.startswith("heagent-mcp-")
        assert first != second  # 随机后缀防同名冲突
        assert first.split("-")[2] == second.split("-")[2]  # 命令指纹一致

    def test_container_name_differs_for_different_args(self) -> None:
        left = container_name(_cfg(args=["-m", "a"]))
        right = container_name(_cfg(args=["-m", "b"]))

        assert left.split("-")[2] != right.split("-")[2]


class TestStdioParams:
    def test_container_wrapping_when_available(self) -> None:
        spec = _spec(docker_path="/usr/bin/docker")
        spec._probe_fn = lambda _path: True  # type: ignore[assignment]

        params = stdio_params(_cfg(env={"TOKEN": "t"}), spec)

        assert params.command == "/usr/bin/docker"
        assert params.args[:2] == ["run", "-i"]
        image_at = params.args.index("heagent-sandbox:3.11")
        assert params.args[image_at + 1 :] == ["python", "-m", "demo_server"]
        # D3：cfg.env 并入 SDK 默认环境（直接传 dict 会被 SDK 当完整替换、丢 PATH/SystemRoot）
        # ⇒ 声明的键在场，SDK 默认键不丢；`docker run -e TOKEN` 照旧能从 CLI 进程 env 取值。
        assert params.env["TOKEN"] == "t"
        assert set(import_mcp("mcp.client.stdio").get_default_environment()) <= set(params.env)

    def test_no_spec_keeps_host_params(self) -> None:
        cfg = _cfg(env={"A": "1"})

        params = stdio_params(cfg, None)

        assert (params.command, params.args) == ("python", ["-m", "demo_server"])
        assert params.env["A"] == "1"
        assert set(import_mcp("mcp.client.stdio").get_default_environment()) <= set(params.env)

    def test_degradation_runs_on_host_with_warning_every_time(self, caplog: pytest.LogCaptureFixture) -> None:
        spec = _spec()
        calls: list[str] = []

        def _down(path: str) -> bool:
            calls.append(path)
            return False

        spec._probe_fn = _down  # type: ignore[assignment]
        with caplog.at_level(logging.WARNING, logger="heagent.tools.mcp.stdio_sandbox"):
            first = stdio_params(_cfg(), spec)
            second = stdio_params(_cfg(), spec)

        assert first.command == "python" and second.command == "python"
        warnings = [rec for rec in caplog.records if "explicit degradation" in rec.getMessage()]
        assert len(warnings) == 2  # 每次连接都留痕，即使探测结果被 TTL 缓存
        assert len(calls) == 1  # 探测本身按 TTL 复用

    def test_probe_failure_degrades_to_host(self, caplog: pytest.LogCaptureFixture) -> None:
        spec = _spec()

        def _boom(_path: str) -> bool:
            raise RuntimeError("docker state unreadable")

        spec._probe_fn = _boom  # type: ignore[assignment]
        with caplog.at_level(logging.WARNING, logger="heagent.tools.mcp.stdio_sandbox"):
            params = stdio_params(_cfg(), spec)

        assert params.command == "python"
        assert any("probe failed" in rec.getMessage() for rec in caplog.records)


class TestManagerWiring:
    def test_default_opener_binds_spec(self) -> None:
        spec = _spec()
        manager = MCPClientManager(
            MCPConfig(servers={"demo": _cfg()}),
            stdio_sandbox=spec,
        )

        opener = manager._resolve_transport_opener()

        assert isinstance(opener, partial)
        assert opener.keywords == {"stdio_sandbox": spec}

    def test_injected_opener_wins_over_spec(self) -> None:
        spec = _spec()

        def _fake(_cfg: object) -> object:  # pragma: no cover - 只校验选择逻辑
            return None

        manager = MCPClientManager(MCPConfig(servers={"demo": _cfg()}), transport_opener=_fake, stdio_sandbox=spec)

        assert (manager._transport_opener or manager._resolve_transport_opener()) is _fake

    def test_no_spec_keeps_sdk_opener(self) -> None:
        from heagent.tools.mcp.client import default_transport_opener

        manager = MCPClientManager(MCPConfig(servers={"demo": _cfg()}))

        assert manager._resolve_transport_opener() is default_transport_opener


class TestCliSpec:
    def test_docker_backend_builds_spec(self) -> None:
        settings = Settings(_env_file=None, sandbox_backend="docker", sandbox_network=True, sandbox_memory_limit_mb=512)

        spec = _stdio_sandbox_spec(settings)

        assert isinstance(spec, StdioSandboxSpec)
        assert spec.image == settings.sandbox_docker_image
        assert spec.network == "bridge"
        assert spec.memory_limit_mb == 512
        assert spec.workspace == str(Path.cwd())

    def test_other_backends_disable_container_wrapping(self) -> None:
        for backend in ("passthrough", "firejail", "auto", "winjob"):
            assert _stdio_sandbox_spec(Settings(_env_file=None, sandbox_backend=backend)) is None
