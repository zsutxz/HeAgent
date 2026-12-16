"""用 Dockerfile 最终阶段的环境运行真实 CLI，无需 Docker 或模型服务。"""

import json
import shlex
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
from click.testing import CliRunner

from heagent.cli.console import main
from heagent.config import reset_settings
from heagent.providers.base import ProviderMetadata
from heagent.pub.types import ProviderResponse, TokenUsage

pytestmark = pytest.mark.embedded_http_service


@pytest.fixture
def image_cli(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Mock:
    dockerfile = (Path(__file__).resolve().parents[1] / "Dockerfile").read_text(encoding="utf-8")
    runner = dockerfile.replace("\\\n", " ").rsplit("\nFROM ", 1)[-1]
    env: dict[str, str] = {}
    commands = {}
    for line in runner.splitlines():
        instruction, _, value = line.strip().partition(" ")
        if instruction == "ENV":
            for pair in shlex.split(value):
                key, setting = pair.split("=", 1)
                env[key] = setting
        elif instruction in {"ENTRYPOINT", "CMD"}:
            commands[instruction] = json.loads(value)
    assert commands["ENTRYPOINT"] == ["heagent"]
    assert commands["CMD"] == []
    for key in ("HTTP_ENABLED", "WS_ENABLED"):
        assert env[key] == "false"
        monkeypatch.setenv(key, env[key])

    monkeypatch.chdir(tmp_path)
    for module in ("uvicorn", "starlette", "websockets"):
        monkeypatch.setitem(sys.modules, module, None)
    monkeypatch.setattr("heagent.cli.interactive._setup_readline", lambda: None)
    provider = MagicMock()
    provider.get_metadata.return_value = ProviderMetadata(name="stub", model="stub")
    provider.send = AsyncMock(
        return_value=ProviderResponse(
            content="smoke-ok",
            model="stub",
            finish_reason="stop",
            usage=TokenUsage(prompt_tokens=1, completion_tokens=1, total_tokens=2),
        )
    )
    provider.stream.return_value.__aiter__.return_value = [provider.send.return_value]
    monkeypatch.setattr("heagent.cli.console._build_provider", lambda settings, model: provider)
    reset_settings()
    return provider


@pytest.fixture(params=[["hi"], []], ids=["single", "interactive"])
def args(request: pytest.FixtureRequest) -> list[str]:
    return list(request.param)


def test_image_cli_without_http_extra(image_cli: Mock, args: list[str]) -> None:
    result = CliRunner().invoke(main, args, input="hi\n" if not args else None)
    assert result.exit_code == 0, result.output
    if args:
        image_cli.send.assert_awaited_once()
    else:
        assert "HeAgent interactive mode" in result.output
        image_cli.stream.assert_called_once()
    assert "smoke-ok" in result.output
    assert "heagent[http]" not in result.output


@pytest.mark.parametrize("key", ["HTTP_ENABLED", "WS_ENABLED"])
def test_listener_override_requires_extra(
    image_cli: Mock, monkeypatch: pytest.MonkeyPatch, key: str, args: list[str]
) -> None:
    monkeypatch.setenv(key, "true")
    reset_settings()
    result = CliRunner().invoke(main, args, input="hi\n" if not args else None)
    assert result.exit_code != 0
    assert "heagent[http]" in result.output
    image_cli.send.assert_not_awaited()
    image_cli.stream.assert_not_called()
