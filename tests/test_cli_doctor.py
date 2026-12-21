"""`heagent doctor` 的判据：每类检查都有自己的正/负例，外加退出码与 JSON 形态。"""

from __future__ import annotations

import ast
import json
import re
import socket
import time
from pathlib import Path
from typing import TYPE_CHECKING

from click.testing import CliRunner

from heagent.cli import doctor as doc
from heagent.cli.doctor import Finding, Severity, run_checks
from heagent.config import Settings
from heagent.config.catalog import build_config_report

if TYPE_CHECKING:
    import pytest

# 干净的 Settings：`_env_file=None` 只关掉 dotenv 文件，进程环境变量仍会被 pydantic-settings 读到
# ⇒ 必须把「会被环境注入」的字段显式置 None，否则跑测机器的环境会改变结论。
_CLEAN: dict[str, object] = {
    "deepseek_api_key": None,
    "kimi_api_key": None,
    "anthropic_api_key": None,
    "anthropic_api_keys": "",
    "openai_responses_api_key": None,
    "ollama_enabled": False,
    "routing_pools": "",
    "ws_host": "127.0.0.1",
    "ws_lan_no_auth": False,
    "ws_tls_cert_file": None,
    "ws_tls_key_file": None,
    "sandbox_backend": "auto",
    "approval_tools": "",
    "safety_blocked_tools": [],
}
_BASE = {**_CLEAN, "deepseek_api_key": "sk-test"}


def _settings(**overrides: object) -> Settings:
    values: dict[str, object] = dict(_BASE)
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


def _clean_settings(**overrides: object) -> Settings:
    values: dict[str, object] = dict(_CLEAN)
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


def _report(tmp_path: Path, content: str | None = "") -> object:
    """写一个项目 .env 并求解；``content=None`` 表示**不创建**文件。"""
    env = tmp_path / ".env"
    if content is not None:
        env.write_text(content, encoding="utf-8")
    return build_config_report(env, global_setting_file=None)


def _codes(findings: list[Finding]) -> set[str]:
    return {item.code for item in findings}


def _run(settings: Settings, report: object, *, tools: set[str] | None = None) -> list[Finding]:
    return run_checks(settings, report, registered_tools=tools or set())  # type: ignore[arg-type]


class TestCredentials:
    def test_missing_credential_is_error(self, tmp_path: Path) -> None:
        settings = Settings(_env_file=None)  # type: ignore[call-arg]
        findings = _run(settings, _report(tmp_path))
        assert "doctor.no_credentials" in _codes(findings)
        assert next(item for item in findings if item.code == "doctor.no_credentials").severity is Severity.ERROR

    def test_configured_credential_is_clean(self, tmp_path: Path) -> None:
        assert "doctor.no_credentials" not in _codes(_run(_settings(), _report(tmp_path)))

    def test_ollama_without_model_is_error(self, tmp_path: Path) -> None:
        settings = _settings(ollama_enabled=True, ollama_model=None)
        assert "doctor.ollama_model_missing" in _codes(_run(settings, _report(tmp_path)))


class TestLimitsAndRouting:
    def test_output_not_smaller_than_context(self, tmp_path: Path) -> None:
        settings = _settings(max_context_tokens=1000, max_output_tokens=1000)
        assert "doctor.token_limits_inverted" in _codes(_run(settings, _report(tmp_path)))

    def test_unknown_active_provider(self, tmp_path: Path) -> None:
        settings = _settings(active_provider="gpt-5")
        assert "doctor.active_provider_unknown" in _codes(_run(settings, _report(tmp_path)))

    def test_active_provider_without_credentials_is_error(self, tmp_path: Path) -> None:
        settings = _settings(active_provider="kimi")
        findings = _run(settings, _report(tmp_path))
        item = next((f for f in findings if f.code == "doctor.active_provider_without_credentials"), None)
        assert item is not None and item.severity is Severity.ERROR
        assert "KIMI_API_KEY" in item.fix

    def test_known_active_provider_is_clean(self, tmp_path: Path) -> None:
        settings = _settings(active_provider="deepseek")
        assert "doctor.active_provider_unknown" not in _codes(_run(settings, _report(tmp_path)))

    def test_routing_pools_invalid_json(self, tmp_path: Path) -> None:
        settings = _settings(routing_pools="{not json")
        assert "doctor.routing_pools_invalid" in _codes(_run(settings, _report(tmp_path)))

    def test_routing_pool_without_credentials(self, tmp_path: Path) -> None:
        settings = _settings(
            routing_pools='{"openai": {"tiers": {"fast": "gpt-5.6-terra"}}}',
            openai_responses_api_key=None,
        )
        assert "doctor.routing_pool_without_credentials" in _codes(_run(settings, _report(tmp_path)))

    def test_removed_glm_entry_is_reported_as_unknown(self, tmp_path: Path) -> None:
        """GLM 条目已取消：残留 `ROUTING_POOLS={"glm": …}` 按未知条目报出（doctor.routing_pools_invalid）。"""
        settings = _settings(routing_pools='{"glm": {"tiers": {"fast": "glm-5-flash"}}}')
        findings = _run(settings, _report(tmp_path))
        messages = [f.message for f in findings if f.code == "doctor.routing_pools_invalid"]
        assert messages and "unknown provider entry 'glm'" in messages[0]

    def test_routing_pool_with_credentials_is_clean(self, tmp_path: Path) -> None:
        settings = _settings(
            routing_pools='{"deepseek": {"tiers": {"fast": "deepseek-flash"}}}',
        )
        findings = _run(settings, _report(tmp_path))
        assert "doctor.routing_pool_without_credentials" not in _codes(findings)


class TestEnvFile:
    def test_duplicate_blank_and_unknown_keys(self, tmp_path: Path) -> None:
        report = _report(
            tmp_path,
            "DEEPSEEK_API_KEY=sk-a\nDEEPSEEK_API_KEY=sk-b\nOPENAI_API_KEY=\nNOT_A_REAL_KEY=1\n",
        )
        codes = _codes(_run(_settings(), report))
        assert "doctor.env_duplicate_keys" in codes
        assert "doctor.env_blank_value" in codes
        assert "doctor.env_unknown_keys" in codes

    def test_bom_detected(self, tmp_path: Path) -> None:
        env = tmp_path / ".env"
        env.write_bytes("\ufeffDEEPSEEK_API_KEY=sk-a\n".encode())
        report = build_config_report(env, global_setting_file=None)
        assert "doctor.env_bom" in _codes(_run(_settings(), report))

    def test_missing_env_is_info(self, tmp_path: Path) -> None:
        report = build_config_report(tmp_path / "absent.env", global_setting_file=None)
        findings = _run(_settings(), report)
        item = next((f for f in findings if f.code == "doctor.env_missing"), None)
        assert item is not None and item.severity is Severity.INFO

    def test_retired_glm_keys_are_named_not_called_typos(self, tmp_path: Path) -> None:
        """GLM 条目取消后残留的 GLM_* 行 → INFO 具名提示，不再混进「拼错的未知键」告警。"""
        report = _report(tmp_path, "DEEPSEEK_API_KEY=sk-a\nGLM_API_KEY=sk-glm\nGLM_MODEL=glm-5.3\n")
        findings = _run(_settings(), report)
        item = next((f for f in findings if f.code == "doctor.retired_provider_key"), None)
        assert item is not None and item.severity is Severity.INFO
        assert "GLM_API_KEY" in item.message and "GLM_MODEL" in item.message
        assert "doctor.env_unknown_keys" not in _codes(findings)


class TestDataRoot:
    """旧 slug 数据根残留：换 slug 等于换数据根，静默失联只能靠这条诊断打破。"""

    def test_legacy_slug_data_root_is_reported(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from heagent.pub.workspace import WorkspacePaths

        monkeypatch.setenv("HEAGENT_HOME", str(tmp_path / "home"))
        workspace = tmp_path / "proj"
        workspace.mkdir()
        monkeypatch.chdir(workspace)
        legacy = WorkspacePaths.from_root(workspace).historical_data_roots[0]
        (legacy / "memory").mkdir(parents=True)
        (legacy / "memory" / "MEMORY.md").write_text("x", encoding="utf-8")

        findings = doc._check_data_root()  # noqa: SLF001 - 被断言的正是这条检查

        item = next(f for f in findings if f.code == "doctor.legacy_data_root")
        assert item.severity is Severity.WARNING
        assert str(legacy) in item.message
        assert "migrate_data_root_slug.py" in item.fix

    def test_clean_data_root_reports_nothing(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HEAGENT_HOME", str(tmp_path / "home"))
        workspace = tmp_path / "proj"
        workspace.mkdir()
        monkeypatch.chdir(workspace)

        assert doc._check_data_root() == []  # noqa: SLF001

    def test_an_unreadable_legacy_root_is_still_a_finding(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """旧数据根读不进去（ACL）⇒ 结论照出、文案直说「判不出内容」（2026-12-08 审查 L3）。

        不守 ``iterdir()`` 的 ``OSError`` 时，``PermissionError`` 会穿到 ``run_checks`` 被兜成一条
        通用「检查失败」WARNING——真正该出的 ``doctor.legacy_data_root`` 结论就丢了。
        """
        from heagent.pub.workspace import WorkspacePaths

        monkeypatch.setenv("HEAGENT_HOME", str(tmp_path / "home"))
        workspace = tmp_path / "proj"
        workspace.mkdir()
        monkeypatch.chdir(workspace)
        legacy = WorkspacePaths.from_root(workspace).historical_data_roots[0]
        (legacy / "memory").mkdir(parents=True)

        real_iterdir = Path.iterdir

        def _deny(self: Path) -> object:
            if self == legacy:
                raise PermissionError(13, "Permission denied", str(self))
            return real_iterdir(self)

        monkeypatch.setattr(Path, "iterdir", _deny)

        findings = doc._check_data_root()  # noqa: SLF001 - 被断言的正是这条检查

        item = next(f for f in findings if f.code == "doctor.legacy_data_root")
        assert item.severity is Severity.WARNING
        assert str(legacy) in item.message
        assert "cannot be read" in item.message
        assert "migrate_data_root_slug.py" in item.fix

    def test_leftover_runs_cron_memory_in_the_data_root_are_reported(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """布局变更（2026-12-09：runs / cron / memory 改落项目声明区）没配迁移脚本——没搬的环境里定时
        任务 / 记忆 / run 历史表现为「全空」且不报错，doctor 是唯一出声点。空目录不算残留。"""
        from heagent.pub.workspace import WorkspacePaths

        monkeypatch.setenv("HEAGENT_HOME", str(tmp_path / "home"))
        workspace = tmp_path / "proj"
        workspace.mkdir()
        monkeypatch.chdir(workspace)
        paths = WorkspacePaths.from_root(workspace)
        for name in ("runs", "cron", "memory"):
            (paths.data_root / name).mkdir(parents=True)
        (paths.data_root / "cron" / "jobs.json").write_text("[]", encoding="utf-8")
        (paths.data_root / "runs" / "abc.json").write_text("{}", encoding="utf-8")

        findings = doc._check_legacy_runtime_state()  # noqa: SLF001 - 被断言的正是这条检查

        item = next(f for f in findings if f.code == "doctor.legacy_runtime_state")
        assert item.severity is Severity.WARNING
        assert "old-layout runtime state: runs, cron" in item.message
        assert str(paths.state_dir) in item.fix
        # 升级后只要跑过一次，目标目录里就有新快照：「替换同名目录」会把它们盖掉 ⇒ 指引必须是并集口径
        assert "replacing" not in item.fix
        assert "merging" in item.fix

    def test_lock_files_alone_are_not_leftover_state(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """只剩锁文件的目录不算残留：互斥锁不是数据，``persist`` 刻意保留不删。"""
        from heagent.pub.workspace import WorkspacePaths

        monkeypatch.setenv("HEAGENT_HOME", str(tmp_path / "home"))
        workspace = tmp_path / "proj"
        workspace.mkdir()
        monkeypatch.chdir(workspace)
        paths = WorkspacePaths.from_root(workspace)
        (paths.data_root / "cron").mkdir(parents=True)
        (paths.data_root / "cron" / "jobs.json.lock").write_text("", encoding="utf-8")

        assert doc._check_legacy_runtime_state() == []  # noqa: SLF001

    def test_no_leftover_state_reports_nothing(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HEAGENT_HOME", str(tmp_path / "home"))
        workspace = tmp_path / "proj"
        workspace.mkdir()
        monkeypatch.chdir(workspace)

        assert doc._check_legacy_runtime_state() == []  # noqa: SLF001


class TestSlugCollision:
    """slug 去掉摘要后缀后折名不是单射：撞名的两个**已登记**项目会共用一个数据根。"""

    def _register_both(self, tmp_path: Path) -> tuple[Path, Path]:
        from heagent.pub.projects import default_project_registry

        first = tmp_path / "my project"
        second = tmp_path / "my" / "project"
        first.mkdir(parents=True)
        second.mkdir(parents=True)
        registry = default_project_registry(tmp_path / "proj")
        registry.register(first)
        registry.register(second)
        return first.resolve(), second.resolve()

    def test_colliding_registered_projects_are_reported(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("HEAGENT_HOME", str(tmp_path / "home"))
        workspace = tmp_path / "proj"
        workspace.mkdir()
        monkeypatch.chdir(workspace)
        first, second = self._register_both(tmp_path)

        findings = doc._check_slug_collision()  # noqa: SLF001 - 被断言的正是这条检查

        item = next(f for f in findings if f.code == "doctor.slug_collision")
        assert item.severity is Severity.WARNING
        assert str(first) in item.message and str(second) in item.message
        assert "HEAGENT_HOME" in item.fix

    def test_distinct_projects_report_nothing(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        from heagent.pub.projects import default_project_registry

        monkeypatch.setenv("HEAGENT_HOME", str(tmp_path / "home"))
        workspace = tmp_path / "proj"
        workspace.mkdir()
        monkeypatch.chdir(workspace)
        for name in ("alpha", "beta"):
            (tmp_path / name).mkdir()
            default_project_registry(workspace).register(tmp_path / name)

        assert doc._check_slug_collision() == []  # noqa: SLF001

    def test_a_collision_without_any_registry_is_found_from_legacy_run_provenance(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """两个项目**各自独立用 CLI**（谁都没登记）也要能判出来（2026-12-08 审查 M2）。

        注册表属于**本数据根**，纯 CLI 场景根本不存在；但每份 run 快照都固化了产物落盘根
        （``context.state_root``，缺省 ``workspace_root``），而数据根的名字就是 slug ⇒ 同一份数据根里
        出现第二个折名相同的不同项目，就是撞名的直接证据。

        run 快照自 2026-12-09 起落项目声明区：数据根里只剩布局变更前留下的旧快照，本检查读的正是它们
        （新布局的快照不进数据根，见 ``test_in_tree_run_snapshots_are_not_run_provenance``）。

        证伪方向：只比对注册表 ⇒ 这里 ``findings == []``、断言转红。
        """
        from heagent.pub.workspace import WorkspacePaths, project_slug

        monkeypatch.setenv("HEAGENT_HOME", str(tmp_path / "home"))
        first = tmp_path / "my project"
        second = tmp_path / "my" / "project"
        first.mkdir()
        second.mkdir(parents=True)
        monkeypatch.chdir(first)
        paths = WorkspacePaths.from_root(first)
        assert project_slug(first) == project_slug(second)

        legacy_runs = paths.data_root / "runs"
        legacy_runs.mkdir(parents=True)
        # 快照只留 provenance 需要的字段：本检查只读 context.state_root / workspace_root。
        (legacy_runs / "abc123.json").write_text(
            json.dumps({"context": {"workspace_root": str(first.resolve()), "state_root": str(second.resolve())}}),
            encoding="utf-8",
        )

        findings = doc._check_slug_collision()  # noqa: SLF001 - 被断言的正是这条检查

        item = next(f for f in findings if f.code == "doctor.slug_collision")
        assert str(first.resolve()) in item.message
        assert str(second.resolve()) in item.message

    def test_a_worktree_run_is_not_reported_as_a_collision(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Story 在独立 worktree 里跑时 ``workspace_root`` 是围栏根、``state_root`` 才是主工作区。

        只有 ``state_root`` 缺失时才退回 ``workspace_root``——用后者会把合法的 worktree 误报成撞名。
        """
        from heagent.pub.workspace import WorkspacePaths

        monkeypatch.setenv("HEAGENT_HOME", str(tmp_path / "home"))
        workspace = tmp_path / "proj"
        worktree = tmp_path / "proj-wt" / "story-1"
        workspace.mkdir()
        worktree.mkdir(parents=True)
        monkeypatch.chdir(workspace)
        # 快照种在数据根（布局变更前的旧位置）：本检查只读那里的 run 快照。
        legacy_runs = WorkspacePaths.from_root(workspace).data_root / "runs"
        legacy_runs.mkdir(parents=True)
        (legacy_runs / "wt1.json").write_text(
            json.dumps(
                {"context": {"workspace_root": str(worktree.resolve()), "state_root": str(workspace.resolve())}}
            ),
            encoding="utf-8",
        )

        # 反空转：快照确实被读到，且归属取 state_root（主工作区）而不是 workspace_root（围栏根）。
        assert doc._data_root_owners(legacy_runs.parent) == {str(workspace.resolve())}  # noqa: SLF001
        assert doc._check_slug_collision() == []  # noqa: SLF001

    def test_the_collision_is_named_from_either_project_directory(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A87 的承兑判据：**从两个不同 cwd 各跑一次**，撞名都要被点名。

        两个项目谁都没登记、各自在自己的目录里跑过 run ⇒ 数据根里躺着两份 ``state_root`` 不同的快照
        （布局变更前的旧位置）。
        doctor 从任一侧跑都读同一份数据根（同名 slug ⇒ 同一 ``data_root``），因此都能点名两边；
        只读本 cwd 那份注册表时，任一侧都只有自己 ⇒ 恒绿，正是 A87 记的漏报形态。
        """
        from heagent.pub.workspace import WorkspacePaths, project_slug

        monkeypatch.setenv("HEAGENT_HOME", str(tmp_path / "home"))
        first = tmp_path / "my project"
        second = tmp_path / "my" / "project"
        first.mkdir()
        second.mkdir(parents=True)
        # 前提：两侧折名落到同一个数据根（否则这条检查根本不该报，用例也就失去意义）。
        assert project_slug(first) == project_slug(second)
        runs = WorkspacePaths.from_root(first).data_root / "runs"
        runs.mkdir(parents=True)
        for name, owner in (("from-first", first), ("from-second", second)):
            (runs / f"{name}.json").write_text(
                json.dumps({"context": {"workspace_root": str(owner.resolve()), "state_root": str(owner.resolve())}}),
                encoding="utf-8",
            )

        for cwd in (first, second):
            monkeypatch.chdir(cwd)
            findings = doc._check_slug_collision()  # noqa: SLF001 - 被断言的正是这条检查
            item = next(f for f in findings if f.code == "doctor.slug_collision")
            assert str(first.resolve()) in item.message
            assert str(second.resolve()) in item.message
            # 可见范围的边界要随结论一起给（A87：不能让人以为「没报 = 没有撞名」）。
            assert "cannot be named from any other directory" in item.fix

    def test_in_tree_run_snapshots_are_not_run_provenance(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """已知退化（2026-12-09 用户裁定 runs 落项目声明区，知情接受）：新布局的 run 快照不进数据根。

        第二信息源因此只覆盖布局变更前留在数据根的旧快照——两个没登记的项目各自在新布局下跑过 run，
        这里判不出来，只剩注册表一个信息源。钉住这条是为了让想恢复「双信息源」的人先看到它。
        """
        from heagent.pub.workspace import WorkspacePaths, project_slug

        monkeypatch.setenv("HEAGENT_HOME", str(tmp_path / "home"))
        first = tmp_path / "my project"
        second = tmp_path / "my" / "project"
        first.mkdir()
        second.mkdir(parents=True)
        monkeypatch.chdir(first)
        assert project_slug(first) == project_slug(second)
        paths = WorkspacePaths.from_root(first)
        runs = paths.runs
        runs.mkdir(parents=True)
        (runs / "new-layout.json").write_text(
            json.dumps({"context": {"workspace_root": str(second.resolve()), "state_root": str(second.resolve())}}),
            encoding="utf-8",
        )
        assert not runs.is_relative_to(paths.data_root)  # 前提：新布局的快照确实不在数据根里

        assert doc._data_root_owners(paths.data_root) == set()  # noqa: SLF001
        assert doc._check_slug_collision() == []  # noqa: SLF001


def _retired_unknown_keys() -> tuple[object, ...]:
    """构造两条退役键的 ``unknown_keys`` 条目（doctor 只读 key+source，其余字段不参与）。"""
    from heagent.config.catalog import ConfigSource, UnknownKeyReport

    return tuple(
        UnknownKeyReport(key=key, source=ConfigSource.PROJECT_ENV)
        for key in ("WS_EXTERNAL_HOST", "WS_EXTERNAL_TLS_CERT_FILE")
    )


class TestWsAndPorts:
    def test_main_external_without_token_is_error(self, tmp_path: Path) -> None:
        settings = _settings(ws_host="0.0.0.0")
        findings = _run(settings, _report(tmp_path))
        assert "doctor.ws_main_external_without_token" in _codes(findings)

    def test_ws_disabled_skips_ws_checks(self, tmp_path: Path) -> None:
        settings = _settings(ws_enabled=False, ws_host="0.0.0.0")
        codes = _codes(_run(settings, _report(tmp_path)))
        assert not {code for code in codes if code.startswith("doctor.ws_")}

    def test_lan_mode_without_token_is_not_an_error(self, tmp_path: Path) -> None:
        """`lan` 是显式免认证：`WS_LAN_NO_AUTH=true` + 私有地址不该报「缺 token」。"""
        settings = _settings(ws_host="192.168.2.226", ws_lan_no_auth=True)
        assert "doctor.ws_main_external_without_token" not in _codes(_run(settings, _report(tmp_path)))

    def test_lan_loopback_bind_is_error(self, tmp_path: Path) -> None:
        """`WS_LAN_NO_AUTH=true` 绑回环没有意义（回环本就免认证）⇒ ERROR + 改法。"""
        settings = _settings(ws_host="127.0.0.1", ws_lan_no_auth=True)
        findings = _run(settings, _report(tmp_path))
        assert "doctor.ws_lan_loopback" in _codes(findings)
        assert "drop WS_LAN_NO_AUTH" in next(f.fix for f in findings if f.code == "doctor.ws_lan_loopback")

    def test_lan_wildcard_bind_is_error(self, tmp_path: Path) -> None:
        """通配绑定不是私有地址字面量：内网免认证必须绑具体网卡地址。"""
        settings = _settings(ws_host="0.0.0.0", ws_lan_no_auth=True)
        assert "doctor.ws_lan_host_not_private" in _codes(_run(settings, _report(tmp_path)))

    def test_lan_auth_conflict_is_error(self, tmp_path: Path) -> None:
        settings = _settings(ws_host="192.168.2.226", ws_lan_no_auth=True, ws_local_auth_enabled=True)
        assert "doctor.ws_lan_auth_conflict" in _codes(_run(settings, _report(tmp_path)))

    def test_valid_lan_config_produces_no_ws_errors(self, tmp_path: Path) -> None:
        """合法 `lan` 组合零 ERROR：既不该报缺 token，也不该报三条准入。"""
        settings = _settings(ws_host="192.168.2.226", ws_lan_no_auth=True)
        findings = _run(settings, _report(tmp_path))
        assert not [f for f in findings if f.severity.value == "error" and f.code.startswith("doctor.ws_")]

    def test_local_auth_without_token_is_error(self, tmp_path: Path) -> None:
        settings = _settings(ws_local_auth_enabled=True)
        assert "doctor.ws_local_auth_without_token" in _codes(_run(settings, _report(tmp_path)))

    def test_retired_external_keys_are_reported_as_info(self, tmp_path: Path) -> None:
        """`WS_EXTERNAL_*` 退役后残留只提示（不阻断启动），且不混进通用未知键告警。"""
        report = _report(tmp_path)
        report = report.model_copy(update={"unknown_keys": (*report.unknown_keys, *_retired_unknown_keys())})
        codes = _codes(_run(_settings(), report))
        assert "doctor.retired_key" in codes
        assert "doctor.env_unknown_keys" not in codes

    def test_tls_half_configured(self, tmp_path: Path) -> None:
        settings = _settings(ws_tls_cert_file="cert.pem")
        assert "doctor.ws_tls_half_configured" in _codes(_run(settings, _report(tmp_path)))

    def test_port_in_use_detected(self, tmp_path: Path) -> None:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            sock.listen()
            port = sock.getsockname()[1]
            settings = _settings(http_enabled=True, http_port=port)
            findings = _run(settings, _report(tmp_path))
            assert "doctor.port_in_use" in _codes(findings)


class TestToolsAndSandbox:
    def test_unknown_approval_tool(self, tmp_path: Path) -> None:
        settings = _settings(approval_tools="shell,no_such_tool")
        findings = _run(settings, _report(tmp_path), tools={"shell"})
        assert "doctor.approval_tools_unknown" in _codes(findings)

    def test_known_approval_tool_is_clean(self, tmp_path: Path) -> None:
        settings = _settings(approval_tools="shell")
        assert "doctor.approval_tools_unknown" not in _codes(_run(settings, _report(tmp_path), tools={"shell"}))

    def test_blocking_shell_is_flagged(self, tmp_path: Path) -> None:
        settings = _settings(safety_blocked_tools=["shell"])
        assert "doctor.safety_blocks_shell" in _codes(_run(settings, _report(tmp_path)))

    def test_docker_backend_without_daemon(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(doc, "_docker_daemon_endpoint", lambda: None)
        settings = _settings(sandbox_backend="docker")
        findings = _run(settings, _report(tmp_path))
        assert "doctor.docker_backend_unavailable" in _codes(findings)


class TestSkillConflicts:
    def test_conflict_reported(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        class _FakeStore:
            def __init__(self, *_a: object, **_k: object) -> None:
                pass

            def conflicts(self) -> list[object]:
                return [
                    type(
                        "Conflict",
                        (),
                        {"name": "demo", "effective_root": "~/.heagent/skills", "shadowed_root": ".heagent/skills"},
                    )()
                ]

        import heagent.skills.skill_store as skill_store

        monkeypatch.setattr(skill_store, "SkillStore", _FakeStore)
        findings = _run(_settings(), _report(tmp_path))
        assert "doctor.skill_name_conflict" in _codes(findings)


class TestCommand:
    def test_json_output_is_json_array(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(doc, "get_settings", lambda: Settings(_env_file=None))  # type: ignore[call-arg]
        result = CliRunner().invoke(doc.doctor_cmd, ["--json"])
        payload = json.loads(result.output)
        assert isinstance(payload, list) and payload
        for item in payload:
            assert {"code", "severity", "message", "fix"} <= set(item)
        assert result.exit_code == 1  # 无凭据 ⇒ 有 error
        assert any(item["severity"] == "error" for item in payload)

    def test_exit_code_reflects_errors(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(doc, "get_settings", lambda: Settings(_env_file=None))  # type: ignore[call-arg]
        result = CliRunner().invoke(doc.doctor_cmd, [])
        assert result.exit_code == 1

    def test_clean_config_exits_zero(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(doc, "get_settings", lambda: _settings())
        monkeypatch.setattr(doc, "_port_in_use", lambda *_a, **_k: False)
        monkeypatch.setattr(doc, "_docker_daemon_endpoint", lambda: "unix:///tmp/fake.sock")
        (tmp_path / ".env").write_text("DEEPSEEK_API_KEY=sk-a\n", encoding="utf-8")
        result = CliRunner().invoke(doc.doctor_cmd, ["--json"])
        findings = json.loads(result.output)
        assert [f for f in findings if f["severity"] == "error"] == []
        assert result.exit_code == 0

    def test_runtime_under_five_seconds(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(doc, "get_settings", lambda: _settings())
        monkeypatch.setattr(doc, "_port_in_use", lambda *_a, **_k: False)
        started = time.perf_counter()
        CliRunner().invoke(doc.doctor_cmd, [])
        assert time.perf_counter() - started < 5.0


# ── 文档手抄计数与源码单源一致守卫（防止 6b09553d 同类 11 组 / 30 码漂移） ──

_REPO_ROOT = Path(__file__).resolve().parents[1]
_DOCTOR_SRC = _REPO_ROOT / "src" / "heagent" / "cli" / "doctor.py"
_DOCTOR_COUNT_DOCS: tuple[tuple[str, bool, bool], ...] = (
    # (相对路径, 是否声明检查组数, 是否声明诊断码数)
    ("README.md", False, True),
    ("docs/guides/faq.md", True, True),
    ("docs/architecture/cli.md", True, True),
    ("docs/architecture/layout.md", True, True),
)
_GROUP_COUNT_RE = re.compile(r"(\d+)\s*组检查")
_CODE_COUNT_RE = re.compile(r"(\d+)\s*个诊断码")


def _extract_doctor_source_counts(source: str) -> tuple[int, int]:
    """从 ``cli/doctor.py`` 源码 AST 抽取真值：``(run_checks 组数, 唯一 doctor.* 诊断码数)``。"""
    tree = ast.parse(source)
    group_count: int | None = None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "run_checks":
            for stmt in node.body:
                target = stmt.target if isinstance(stmt, ast.AnnAssign) else None
                if isinstance(target, ast.Name) and target.id == "checks" and isinstance(stmt.value, ast.Tuple):
                    group_count = len(stmt.value.elts)
                    break
    assert group_count is not None and group_count > 0, "未能从 run_checks 解析 checks 元组"

    codes: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Finding":
            for kw in node.keywords:
                if (
                    kw.arg == "code"
                    and isinstance(kw.value, ast.Constant)
                    and isinstance(kw.value.value, str)
                    and kw.value.value.startswith("doctor.")
                ):
                    codes.add(kw.value.value)
    assert codes, "未能从 Finding(code='doctor.*') 解析出任何诊断码"
    return group_count, len(codes)


def _doctor_doc_count_problems(docs: dict[str, str], *, expected_groups: int, expected_codes: int) -> list[str]:
    """核对文档中手写的 doctor 组数/诊断码数与源码真值一致（缺声明或数字漂移都报错）。"""
    problems: list[str] = []
    for rel, expect_groups, expect_codes in _DOCTOR_COUNT_DOCS:
        text = docs[rel]
        group_hits = [int(m.group(1)) for m in _GROUP_COUNT_RE.finditer(text)]
        code_hits = [int(m.group(1)) for m in _CODE_COUNT_RE.finditer(text)]
        if expect_groups:
            if not group_hits:
                problems.append(f"{rel}: 未找到「N 组检查」声明")
            elif any(val != expected_groups for val in group_hits):
                problems.append(f"{rel}: 写的是 {group_hits} 组检查，源码真值为 {expected_groups} 组")
        if expect_codes:
            if not code_hits:
                problems.append(f"{rel}: 未找到「N 个诊断码」声明")
            elif any(val != expected_codes for val in code_hits):
                problems.append(f"{rel}: 写的是 {code_hits} 个诊断码，源码真值为 {expected_codes} 个")
    return problems


class TestDoctorDocsCountParity:
    """守卫：四处文档写的 doctor 检查组数与诊断码数必须与 ``cli/doctor.py`` 源码一致。"""

    def test_docs_match_doctor_source_counts(self) -> None:
        expected_groups, expected_codes = _extract_doctor_source_counts(_DOCTOR_SRC.read_text(encoding="utf-8"))
        docs = {rel: (_REPO_ROOT / rel).read_text(encoding="utf-8") for rel, _, _ in _DOCTOR_COUNT_DOCS}
        problems = _doctor_doc_count_problems(docs, expected_groups=expected_groups, expected_codes=expected_codes)
        assert problems == [], (
            "以下文档的 doctor 检查组数 / 诊断码数与 src/heagent/cli/doctor.py 不一致：\n  "
            + "\n  ".join(problems)
            + "\n增删 doctor 检查或 Finding 诊断码后，请同步更新上述文档。"
        )

    def test_count_guard_catches_stale_docs(self) -> None:
        """注入反证：复现 6b09553d 前的历史旧数（11 组 / 30 码），守卫必须逐文档转红。"""
        expected_groups, expected_codes = _extract_doctor_source_counts(_DOCTOR_SRC.read_text(encoding="utf-8"))
        stale_docs = {
            "README.md": "| `heagent doctor` | 只读配置诊断（30 个诊断码） |",
            "docs/guides/faq.md": "共 **30 个诊断码**（11 组检查）",
            "docs/architecture/cli.md": "| `doctor.py` | 11 组检查产出 30 个诊断码 |",
            "docs/architecture/layout.md": "doctor.py # 11 组检查 / 30 个诊断码",
        }
        problems = _doctor_doc_count_problems(
            stale_docs, expected_groups=expected_groups, expected_codes=expected_codes
        )
        assert len(problems) == 7, f"期望 7 条漂移告警（1+2+2+2），实际 {problems}"
