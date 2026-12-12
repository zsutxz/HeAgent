from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from heagent.config import (
    GLOBAL_SETTING_FILE,
    Settings,
    get_settings,
    global_config_dir,
    global_setting_file,
    legacy_global_env_file,
    reset_settings,
)
from heagent.config.user_settings import AUTO_GLOBAL_SETTING, SettingsError, with_user_setting_layer
from typing import Any


pytestmark = pytest.mark.usefixtures("clean_settings")


class TestEnvLoading:
    def test_loads_deepseek_api_key_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-ds")
        s = Settings()
        assert s.deepseek_api_key == "sk-test-ds"

    def test_loads_anthropic_api_key_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-ant")
        s = Settings()
        assert s.anthropic_api_key == "sk-test-ant"

    def test_loads_kimi_api_key_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("KIMI_API_KEY", "sk-test-kimi")
        s = Settings()
        assert s.kimi_api_key == "sk-test-kimi"

    def test_loads_active_provider(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("ACTIVE_PROVIDER", "kimi")
        s = Settings()
        assert s.active_provider == "kimi"

    def test_default_model(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DEFAULT_MODEL", "gpt-4-turbo")
        s = Settings()
        assert s.default_model == "gpt-4-turbo"

    def test_deepseek_model(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek-v4-pro")
        s = Settings()
        assert s.deepseek_model == "deepseek-v4-pro"

    def test_kimi_model(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("KIMI_MODEL", "moonshot-v1-128k")
        s = Settings()
        assert s.kimi_model == "moonshot-v1-128k"

    def test_max_iterations(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("MAX_ITERATIONS", "100")
        s = Settings()
        assert s.max_iterations == 100

    def test_goal_checkpoint_mode_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("GOAL_CHECKPOINT_MODE", "auto")
        assert Settings(_env_file=None).goal_checkpoint_mode == "auto"

    def test_goal_checkpoint_mode_invalid_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("GOAL_CHECKPOINT_MODE", "sometimes")
        with pytest.raises(ValidationError):
            Settings(_env_file=None)

    def test_compression_threshold(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("COMPRESSION_THRESHOLD", "0.5")
        s = Settings()
        assert s.compression_threshold == 0.5

    def test_context_strategy_default(self) -> None:
        s = Settings()
        assert s.context_strategy == "compressor"

    def test_context_strategy_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("CONTEXT_STRATEGY", "reset")
        s = Settings()
        assert s.context_strategy == "reset"

    def test_window_reset_threshold(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("WINDOW_RESET_THRESHOLD", "0.7")
        s = Settings()
        assert s.window_reset_threshold == 0.7

    def test_log_dir(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LOG_DIR", "/custom/logs")
        s = Settings()
        assert s.log_dir == "/custom/logs"

    def test_log_level(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LOG_LEVEL", "DEBUG")
        s = Settings()
        assert s.log_level == "DEBUG"

    def test_log_file_level_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LOG_FILE_LEVEL", "DEBUG")
        s = Settings()
        assert s.log_file_level == "DEBUG"

    def test_log_file_level_default_none(self, tmp_path: Any) -> None:
        """默认 None（运行时回退到 log_level），用空 .env 避免项目 .env 干扰。"""
        s = Settings(_env_file=tmp_path / ".env")
        assert s.log_file_level is None

    def test_retry_params(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("RETRY_MAX_ATTEMPTS", "5")
        monkeypatch.setenv("RETRY_BASE_DELAY", "2.0")
        monkeypatch.setenv("RETRY_MAX_DELAY", "60.0")
        s = Settings()
        assert s.retry_max_attempts == 5
        assert s.retry_base_delay == 2.0
        assert s.retry_max_delay == 60.0

    def test_mcp_enabled(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("MCP_ENABLED", "false")
        s = Settings()
        assert s.mcp_enabled is False

    def test_mcp_config_path_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("MCP_CONFIG_PATH", "/custom/.mcp.json")
        s = Settings()
        assert s.mcp_config_path == "/custom/.mcp.json"


# --- Precedence: system env overrides .env (standard pydantic-settings order) ---


class TestPrecedence:
    def test_system_env_overrides_dotenv(self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        """同 key 同时存在于 .env 与系统环境变量时，系统环境变量胜出。"""
        env_file = tmp_path / ".env"
        env_file.write_text("KIMI_API_KEY=from-dotenv\n", encoding="utf-8")
        monkeypatch.setenv("KIMI_API_KEY", "from-system")
        s = Settings(_env_file=env_file)
        assert s.kimi_api_key == "from-system"

    def test_system_env_fills_gap_not_in_dotenv(self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        """.env 未声明的 key，由系统环境变量兜底填充。"""
        env_file = tmp_path / ".env"
        env_file.write_text("DEEPSEEK_API_KEY=ds-dotenv\n", encoding="utf-8")
        monkeypatch.setenv("ANTHROPIC_API_KEY", "ant-system")
        # 清除可能存在的环境变量，确保测试孤立
        monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
        s = Settings(_env_file=env_file)
        assert s.deepseek_api_key == "ds-dotenv"
        assert s.anthropic_api_key == "ant-system"


# --- Multi-key parsing ---


class TestMultiKeyParsing:
    def test_comma_separated_anthropic_keys(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("ANTHROPIC_API_KEYS", "ant-1, ant-2 , ant-3")
        s = Settings()
        assert s.anthropic_key_pool == ["ant-1", "ant-2", "ant-3"]

    def test_empty_keys_yield_empty_list(self) -> None:
        s = Settings()
        assert s.anthropic_key_pool == []

    def test_single_key_pool(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("ANTHROPIC_API_KEYS", "ant-solo")
        s = Settings()
        assert s.anthropic_key_pool == ["ant-solo"]


class TestValidation:
    def test_threshold_above_1_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("COMPRESSION_THRESHOLD", "1.5")
        with pytest.raises(ValidationError):
            Settings()

    def test_threshold_zero_ok(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("COMPRESSION_THRESHOLD", "0.0")
        s = Settings()
        assert s.compression_threshold == 0.0

    def test_threshold_one_ok(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("COMPRESSION_THRESHOLD", "1.0")
        s = Settings()
        assert s.compression_threshold == 1.0

    def test_negative_max_iterations_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("MAX_ITERATIONS", "-1")
        with pytest.raises(ValidationError):
            Settings(_env_file=None)

    def test_non_numeric_max_iterations_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("MAX_ITERATIONS", "abc")
        with pytest.raises(ValidationError):
            Settings(_env_file=None)

    def test_max_iterations_zero_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("MAX_ITERATIONS", "0")
        with pytest.raises(ValidationError):
            Settings(_env_file=None)

    def test_retry_max_attempts_zero_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("RETRY_MAX_ATTEMPTS", "0")
        with pytest.raises(ValidationError):
            Settings()

    def test_retry_base_delay_negative_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("RETRY_BASE_DELAY", "-1.0")
        with pytest.raises(ValidationError):
            Settings()

    def test_retry_max_delay_negative_fails(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("RETRY_MAX_DELAY", "-5.0")
        with pytest.raises(ValidationError):
            Settings()


class TestSingleton:
    def test_get_settings_returns_same_instance(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("KIMI_API_KEY", "sk-singleton")
        from heagent.config import get_settings

        s1 = get_settings()
        s2 = get_settings()
        assert s1 is s2
        assert s1.kimi_api_key == "sk-singleton"

    def test_reset_settings_creates_new_instance(self) -> None:
        from heagent.config import get_settings

        s1 = get_settings()
        reset_settings()
        s2 = get_settings()
        assert s1 is not s2


class TestSandboxEnv:
    def test_default_sandbox_backend(self, tmp_path: Any) -> None:
        """默认值 auto（探测 firejail，缺则回退 passthrough；空 .env 隔离项目配置）。"""
        s = Settings(_env_file=tmp_path / ".env")
        assert s.sandbox_backend == "auto"

    def test_sandbox_backend_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SANDBOX_BACKEND", "firejail")
        s = Settings()
        assert s.sandbox_backend == "firejail"

    def test_firejail_path_default(self, tmp_path: Any) -> None:
        """默认值 firejail（使用空 .env 避免项目 .env 干扰）。"""
        s = Settings(_env_file=tmp_path / ".env")
        assert s.sandbox_firejail_path == "firejail"

    def test_firejail_path_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SANDBOX_FIREJAIL_PATH", "/usr/local/bin/firejail")
        s = Settings()
        assert s.sandbox_firejail_path == "/usr/local/bin/firejail"


class TestSandboxSessionWorkspaceEnv:
    """FR-1: ``sandbox_session_workspace`` 开关解析（default=False / "true" / "1" / 非法值）。"""

    def test_default_off(self, tmp_path: Any) -> None:
        """默认 False（空 .env 隔离项目配置干扰）。"""
        s = Settings(_env_file=tmp_path / ".env")
        assert s.sandbox_session_workspace is False

    def test_env_true(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SANDBOX_SESSION_WORKSPACE", "true")
        assert Settings().sandbox_session_workspace is True

    def test_env_one(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SANDBOX_SESSION_WORKSPACE", "1")
        assert Settings().sandbox_session_workspace is True

    def test_env_false_stays_off(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SANDBOX_SESSION_WORKSPACE", "false")
        assert Settings().sandbox_session_workspace is False

    def test_env_invalid_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """非法值（非布尔字面量）→ pydantic 校验错误，显性失败不静默取默认。"""
        monkeypatch.setenv("SANDBOX_SESSION_WORKSPACE", "banana")
        with pytest.raises(ValidationError):
            Settings()


class TestLedgerRetention:
    def test_default_ledger_retention_days(self, tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
        """默认值 7（使用空 .env 避免项目 .env 干扰，并清除系统环境残留）。"""
        monkeypatch.delenv("LEDGER_RETENTION_DAYS", raising=False)
        s = Settings(_env_file=tmp_path / ".env")
        assert s.ledger_retention_days == 7

    def test_ledger_retention_from_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LEDGER_RETENTION_DAYS", "14")
        s = Settings()
        assert s.ledger_retention_days == 14

    def test_ledger_retention_zero_disables(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("LEDGER_RETENTION_DAYS", "0")
        s = Settings()
        assert s.ledger_retention_days == 0


class TestDefaults:
    def test_default_goal_checkpoint_mode(self) -> None:
        assert Settings(_env_file=None).goal_checkpoint_mode == "prompt"

    def test_default_model(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("DEFAULT_MODEL", raising=False)
        s = Settings(_env_file=None)
        assert s.default_model == "gpt-4o"

    def test_default_max_iterations(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("MAX_ITERATIONS", raising=False)
        s = Settings(_env_file=None)
        assert s.max_iterations == 50

    def test_default_compression_threshold(self) -> None:
        s = Settings()
        assert s.compression_threshold == 0.8

    def test_default_retry_params(self) -> None:
        s = Settings()
        assert s.retry_max_attempts == 3
        assert s.retry_base_delay == 1.0
        assert s.retry_max_delay == 30.0

    def test_default_single_api_keys_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        s = Settings(_env_file=None)
        assert s.anthropic_api_key is None

    def test_default_api_keys_empty_str(self) -> None:
        s = Settings()
        assert s.anthropic_api_keys == ""

    def test_default_key_pools_empty(self) -> None:
        s = Settings()
        assert s.anthropic_key_pool == []

    def test_default_mcp_enabled(self) -> None:
        s = Settings()
        assert s.mcp_enabled is True

    def test_default_mcp_config_path(self) -> None:
        s = Settings()
        assert s.mcp_config_path == ".mcp.json"


# --- 用户级配置（~/.heagent/setting.md）---


class TestUserSettingMd:
    """用户层 ``~/.heagent/setting.md`` 的加载语义（经 ``with_user_setting_layer`` 注入 tmp 路径）。"""

    def test_user_setting_used_when_no_project_override(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """用户层是默认值来源：项目 .env 未覆盖时生效。"""
        monkeypatch.delenv("KIMI_API_KEY", raising=False)

        setting_md = tmp_path / "setting.md"
        setting_md.write_text("---\nKIMI_API_KEY: user-key\n---\n\n# 用户级设置\n", encoding="utf-8")

        layer = with_user_setting_layer(setting_md, Settings)
        s = layer(_env_file=[str(tmp_path / "absent.env")])
        assert s.kimi_api_key == "user-key"

    def test_project_env_overrides_user_setting(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """项目 .env 覆盖用户层（源序：dotenv 在 md 源之前）。"""
        monkeypatch.delenv("KIMI_API_KEY", raising=False)

        setting_md = tmp_path / "setting.md"
        setting_md.write_text("---\nKIMI_API_KEY: user-key\n---\n", encoding="utf-8")
        project_env = tmp_path / "project.env"
        project_env.write_text("KIMI_API_KEY=project-key\n", encoding="utf-8")

        layer = with_user_setting_layer(setting_md, Settings)
        s = layer(_env_file=[str(project_env)])
        assert s.kimi_api_key == "project-key"

    def test_system_env_overrides_both(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """显式环境变量优先级最高，覆盖项目 .env 与用户层。"""
        monkeypatch.setenv("KIMI_API_KEY", "system-key")

        setting_md = tmp_path / "setting.md"
        setting_md.write_text("---\nKIMI_API_KEY: user-key\n---\n", encoding="utf-8")
        project_env = tmp_path / "project.env"
        project_env.write_text("KIMI_API_KEY=project-key\n", encoding="utf-8")

        layer = with_user_setting_layer(setting_md, Settings)
        s = layer(_env_file=[str(project_env)])
        assert s.kimi_api_key == "system-key"

    def test_missing_user_setting_falls_back_to_defaults(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """用户层文件不存在时静默跳过，回退到字段默认值。"""
        monkeypatch.delenv("KIMI_API_KEY", raising=False)

        layer = with_user_setting_layer(tmp_path / "absent.md", Settings)
        s = layer(_env_file=[str(tmp_path / "absent.env")])
        assert s.kimi_api_key is None

    def test_unparseable_user_setting_is_loud(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """用户层语法错必须大声失败（显性失败原则），不像缺失那样静默。"""
        monkeypatch.delenv("KIMI_API_KEY", raising=False)

        setting_md = tmp_path / "setting.md"
        setting_md.write_text("KEY: value\n", encoding="utf-8")  # 无 frontmatter

        layer = with_user_setting_layer(setting_md, Settings)
        with pytest.raises(SettingsError):
            layer(_env_file=[str(tmp_path / "absent.env")])

    def test_class_level_config_layout(
        self,
        _isolate_dotenv_files: list[str],  # noqa: PT019 - fixture 有返回值，ruff 0.15 误报
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        """用户层路径动态随 ``HEAGENT_HOME`` 推导，项目层 ``env_file`` 固定为 ``.env``。"""
        assert GLOBAL_SETTING_FILE.parent.name == ".heagent"
        assert GLOBAL_SETTING_FILE.name == "setting.md"
        assert Settings._user_setting_file is AUTO_GLOBAL_SETTING
        assert Settings._legacy_env_file is AUTO_GLOBAL_SETTING

        custom_home = tmp_path / "dynamic-home"
        monkeypatch.setenv("HEAGENT_HOME", str(custom_home))
        assert global_config_dir() == custom_home
        assert global_setting_file() == custom_home / "setting.md"
        assert legacy_global_env_file() == custom_home / ".env"
        assert Settings._resolve_user_setting_file() == custom_home / "setting.md"
        assert Settings._resolve_legacy_env_file() == custom_home / ".env"

        # 项目层：源码声明为相对 ".env"（用户层已迁 md，不占 env_file）
        assert isinstance(_isolate_dotenv_files, list) and len(_isolate_dotenv_files) == 1
        assert ".env" in _isolate_dotenv_files

    def test_default_global_setting_consumers_follow_heagent_home(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
    ) -> None:
        """所有缺省使用用户级 ``setting.md`` 的入口随 ``HEAGENT_HOME`` 动态切换（不再读导入期固化路径）。"""
        from heagent.cli.http_console import HttpProjectConsole
        from heagent.config.catalog import ConfigSource, build_config_report
        from heagent.config.write import ConfigChange, apply_config_write
        from heagent.skills.skill_store import default_skill_roots

        home = tmp_path / "isolated-home"
        home.mkdir()
        (home / "setting.md").write_text("---\nMAX_ITERATIONS: 42\n---\n", encoding="utf-8")
        monkeypatch.setenv("HEAGENT_HOME", str(home))

        project = tmp_path / "proj"
        project.mkdir()
        env_file = project / ".env"

        # 1. Settings() 直接消费 HEAGENT_HOME/setting.md
        assert Settings().max_iterations == 42
        # 2. build_config_report 缺省参数动态解析
        report = build_config_report(env_file)
        max_iter = next(item for item in report.items if item.key == "MAX_ITERATIONS")
        assert max_iter.value == 42
        assert max_iter.source is ConfigSource.GLOBAL_SETTING
        # 3. HttpProjectConsole 缺省参数动态解析，且显式 None 仍表示禁用
        console_default = HttpProjectConsole(project)
        assert console_default.global_setting_file == home / "setting.md"
        console_disabled = HttpProjectConsole(project, global_setting_file=None)
        assert console_disabled.global_setting_file is None
        # 4. apply_config_write 缺省参数动态解析（以 HEAGENT_HOME/setting.md 为候选背景层）
        result = apply_config_write(
            [ConfigChange(key="LOG_LEVEL", value="DEBUG")],
            env_file=env_file,
            backups_dir=tmp_path / "backups",
            audit_dir=tmp_path / "audit",
            write_enabled=True,
            expected_fingerprint=None,
        )
        assert result.keys == ("LOG_LEVEL",)
        # 5. default_skill_roots 随 HEAGENT_HOME 切换
        assert default_skill_roots(project)[0] == str(home / "skills")


class TestSandboxEnvAllowlist:
    """FR-3: ``sandbox_env_allowlist`` 解析（default 空 / 逗号分隔 / property set）。"""

    def test_default_empty(self, tmp_path: Any) -> None:
        s = Settings(_env_file=tmp_path / ".env")
        assert s.sandbox_env_allowlist == ""
        assert s.sandbox_env_allowlist_set == frozenset()

    def test_comma_separated(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SANDBOX_ENV_ALLOWLIST", "GITHUB_TOKEN,CUSTOM_SECRET")
        s = Settings()
        assert s.sandbox_env_allowlist_set == frozenset({"GITHUB_TOKEN", "CUSTOM_SECRET"})

    def test_whitespace_trimmed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("SANDBOX_ENV_ALLOWLIST", " GITHUB_TOKEN , CUSTOM ")
        s = Settings()
        assert s.sandbox_env_allowlist_set == frozenset({"GITHUB_TOKEN", "CUSTOM"})


class TestRoutingPoolMap:
    """ROUTING_POOLS 解析（唯一入口；旧版按 provider 的开关已移除）。"""

    _KIMI_POOL = '{"kimi": {"tiers": {"fast": "kimi-k3-flash", "pro": "kimi-k3"}}}'

    def test_declarative_pool_parsed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("ROUTING_POOLS", self._KIMI_POOL)
        specs = Settings().routing_pool_map
        assert set(specs) == {"kimi"}
        assert specs["kimi"].tiers == {"fast": "kimi-k3-flash", "pro": "kimi-k3"}

    def test_no_pools_by_default(self) -> None:
        assert Settings(routing_pools="").routing_pool_map == {}

    def test_multiple_pools_in_one_json(self) -> None:
        settings = Settings(
            routing_pools=(
                '{"deepseek": {"tiers": {"fast": "ds-fast", "pro": "ds-pro"}},'
                ' "openai": {"tiers": {"terra": "t", "luna": "l", "sol": "s"},'
                ' "roles": {"fast": "terra", "mid": "luna", "pro": "sol"}}}'
            )
        )
        specs = settings.routing_pool_map
        assert set(specs) == {"deepseek", "openai"}
        assert specs["deepseek"].pro_name == "pro"
        assert (specs["openai"].fast_name, specs["openai"].mid_name, specs["openai"].pro_name) == (
            "terra",
            "luna",
            "sol",
        )

    def test_legacy_provider_switches_are_removed(self) -> None:
        """回归护栏：不再存在按 provider 的专用开关字段（唯一入口是 ROUTING_POOLS）。"""
        for field in (
            "routing_enabled",
            "routing_fast_model",
            "routing_pro_model",
            "routing_reasoning_keywords",
            "gpt_routing_enabled",
            "gpt_routing_terra_model",
            "gpt_routing_mid_keywords",
        ):
            assert field not in Settings.model_fields, f"{field} 应已移除"

    def test_invalid_json_ignored(self, caplog: pytest.LogCaptureFixture) -> None:
        settings = Settings(routing_pools="{not json")
        with caplog.at_level("WARNING"):
            assert settings.routing_pool_map == {}
        assert any("not valid JSON" in record.message for record in caplog.records)

    def test_non_object_json_ignored(self) -> None:
        settings = Settings(routing_pools="[1, 2]")
        assert settings.routing_pool_map == {}

    def test_unknown_entry_ignored(self, caplog: pytest.LogCaptureFixture) -> None:
        settings = Settings(routing_pools='{"mistral": {"tiers": {"fast": "a"}}}')
        with caplog.at_level("WARNING"):
            assert settings.routing_pool_map == {}
        assert any("unknown provider entry" in record.message for record in caplog.records)

    def test_invalid_spec_ignored(self, caplog: pytest.LogCaptureFixture) -> None:
        settings = Settings(routing_pools='{"kimi": {"tiers": {}}}')
        with caplog.at_level("WARNING"):
            assert settings.routing_pool_map == {}
        assert any("ROUTING_POOLS[kimi] invalid" in record.message for record in caplog.records)


class TestOpenaiModelSetting:
    """OPENAI_MODEL → Settings.openai_model（gpt / Responses API 条目模型）。"""

    def test_env_wires_to_field(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("OPENAI_MODEL", "gpt-5.6-luna")
        assert Settings().openai_model == "gpt-5.6-luna"

    def test_default_value(self) -> None:
        assert Settings().openai_model == "gpt-5.6-terra"

    def test_legacy_field_removed(self) -> None:
        """旧名 openai_responses_model 已移除（env 亦不再生效）。"""
        assert "openai_responses_model" not in Settings.model_fields

    def test_default_model_is_separate(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """OPENAI_MODEL 与 DEFAULT_MODEL 是两个独立设置（后者是 claude 条目的兜底模型）。"""
        monkeypatch.setenv("OPENAI_MODEL", "gpt-5.6-luna")
        settings = Settings(default_model="gpt-4o")
        assert settings.openai_model == "gpt-5.6-luna"
        assert settings.default_model == "gpt-4o"


def test_env_keys_are_bijective_with_model_fields() -> None:
    """env 键 ↔ 字段名是**双射**（Story 50-4 T3）。

    ``config_catalog`` 的键名映射依赖这条性质：白名单/排除表一律以大写 env 键表达，映射回字段集
    时只做 ``.upper()`` / ``.lower()``。一旦将来给某个字段加了 alias 或出现「大小写不同但语义相同」
    的两个字段，映射会**静默 miss**（面板上表现为「该项永远落 default」）——故钉死在此。
    """
    fields = Settings.model_fields
    assert [name for name, info in fields.items() if info.alias] == []
    assert all(name == name.lower() for name in fields)  # 字段名一律小写
    env_keys = {name.upper() for name in fields}
    assert len(env_keys) == len(fields)  # 无大小写碰撞
    assert "MAX_ITERATIONS" in env_keys and "max_iterations" in fields


def test_every_settings_field_is_documented_in_env_example() -> None:
    """.env.example 必须覆盖每个 Settings 字段——它是用户唯一的配置入口。

    这条约定此前只靠人工同步（历史上多次「新增设置忘了补 .env.example」，每次都要人肉补）。
    断言方向是「字段 ⊆ .env.example 的键」；反向不断言——注释里的说明文字可能含 ``=``，会把散文
    误当键。注释掉的示例行（``# OPENAI_MODEL=...``）同样算已文档化：它就是给人照抄的样例。
    """
    example = Path(__file__).resolve().parents[1] / ".env.example"
    keys: set[str] = set()
    for raw in example.read_text(encoding="utf-8").splitlines():
        line = raw.strip().lstrip("#").strip()
        if "=" in line:
            keys.add(line.split("=", 1)[0].strip().upper())
    missing = sorted({name.upper() for name in Settings.model_fields} - keys)
    assert missing == [], f"未在 .env.example 文档化：{missing}"


def test_skill_auto_invoke_token_budget_env(monkeypatch) -> None:
    monkeypatch.setenv("SKILL_MAX_AUTO_INVOKE_TOKENS", "1024")
    reset_settings()
    assert get_settings().skill_max_auto_invoke_tokens == 1024
    reset_settings()


def test_skill_manual_load_token_budget_default_and_env(monkeypatch) -> None:
    assert Settings().skill_max_manual_load_tokens == 8192
    monkeypatch.setenv("SKILL_MAX_MANUAL_LOAD_TOKENS", "2048")
    assert Settings().skill_max_manual_load_tokens == 2048
