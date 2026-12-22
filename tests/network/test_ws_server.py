"""Epic 56 Story 56-1：WS server 宿主（ws_host）纯逻辑面 + 分离判据。

与 e2e（``test_ws_e2e.py`` / ``test_cli_ws_e2e.py``）的分工：这里用替身与真实 listener 钉住
**配置契约、路由注册矩阵、双 server 分离判据与生命周期**；端到端语义（订阅/续传/cancel/ping/
限额/关停）随 56-1 迁入 e2e 文件（原 ``test_http_ws_e2e`` / ``test_http_cli_ws``，HttpServer
驱动 → WsServer 驱动）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import socket
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from heagent.config import Settings
from heagent.config.catalog import RESOURCE_CEILINGS, classify, whitelist
from heagent.network.cli_event_hub import CliEventHub
from heagent.network.http_protocol import (
    MAX_REQUEST_BYTES_FOR_MAX_PROMPT,
    HttpErrorCode,
    HttpRunConflictError,
    RunOutcome,
)
from heagent.network.ws_server import build_runs_collection_endpoint, build_ws_endpoint
from heagent.network.http_server import HttpRunService, HttpServerConfig, _RunRecord
from heagent.network.ws_host import (
    RUNS_WS_PATH,
    WsServer,
    WsServerConfig,
    WsStartupError,
    build_ws_app,
)
from heagent.network.ws_protocol import (
    WS_CLOSE_POLICY,
    WS_CLOSE_TOO_LARGE,
    WS_MAX_FRAME_BYTES,
    WS_PING_INTERVAL_SECONDS,
    WS_PING_TIMEOUT_SECONDS,
)

websockets = pytest.importorskip("websockets")


class _RecordingWebSocket:
    """最小 WebSocketLike 替身：记录 accept 与全部出站帧（56-9 hello 顺序契约用）。"""

    def __init__(self) -> None:
        self.scope: dict[str, Any] = {}
        self.path_params: dict[str, Any] = {}
        self.query_params: dict[str, Any] = {}
        self.accepted = False
        self.closed_code: int | None = None
        self.sent: list[str] = []

    async def accept(self) -> None:
        self.accepted = True

    async def close(self, code: int = 1000) -> None:
        # 真 socket 只关一次，之后的 close 是 no-op；骨架收尾会再 close 一次（1000），
        # 「首个关闭码优先」才反映对端实际收到的码。
        if self.closed_code is None:
            self.closed_code = code

    async def receive_text(self) -> str:
        raise AssertionError("hello ordering test never reads inbound frames")

    async def send_text(self, data: str) -> None:
        self.sent.append(data)


class _BlockingExecutor:
    """先发三帧事件再挂起等待释放的替身运行器（供生命周期用例）。"""

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()
        self.cancelled = 0

    async def __call__(self, prompt: str, publisher: Any) -> RunOutcome:
        publisher.text("hello")
        publisher.tool_call("shell", "echo hello")
        publisher.tool_result("shell", "hello", is_error=False)
        self.started.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.cancelled += 1
            raise
        return RunOutcome(answer=prompt)


# ---- 配置契约 ----


def _origin_ok(_scope: dict[str, Any]) -> None:
    """OriginCheck 替身：永不违规（同步口径——_reject_bad_origin 同步调用它）。"""
    return None


@pytest.mark.asyncio
async def test_submit_endpoint_sends_hello_before_quota_error() -> None:
    """56-9：accept 后先发 hello 再走配额判定——被拒连接也先拿到版本（顺序契约）。"""
    service: Any = object()
    endpoint = build_runs_collection_endpoint(
        service,
        origin_violation=_origin_ok,
        max_connections=0,
        version="v9-test",
    )
    ws = _RecordingWebSocket()
    await endpoint(ws)

    assert ws.accepted is True
    assert [json.loads(frame)["type"] for frame in ws.sent] == ["hello", "error"]
    assert json.loads(ws.sent[0]) == {"type": "hello", "version": "v9-test"}
    assert json.loads(ws.sent[1])["error"]["error"]["code"] == HttpErrorCode.RATE_LIMITED.value


class _EmptyRunService:
    """订阅端点顺序钉替身：非关停、无任何 run → 首个订阅判定是 UNKNOWN_RUN。"""

    _closing = False

    def run(self, run_id: str) -> None:
        return None


@pytest.mark.asyncio
async def test_subscribe_endpoint_sends_hello_before_unknown_run_error() -> None:
    """56-9：订阅端点同样 accept 后先发 hello，再走首个订阅判定（顺序契约覆盖 build_ws_endpoint）。"""
    endpoint = build_ws_endpoint(
        _EmptyRunService(),
        origin_violation=_origin_ok,
        max_connections=4,
        version="v9-test",
    )
    ws = _RecordingWebSocket()
    await endpoint(ws)

    assert ws.accepted is True
    assert [json.loads(frame)["type"] for frame in ws.sent] == ["hello", "error"]
    assert json.loads(ws.sent[0]) == {"type": "hello", "version": "v9-test"}
    assert json.loads(ws.sent[1])["error"]["error"]["code"] == HttpErrorCode.UNKNOWN_RUN.value


@pytest.mark.asyncio
async def test_empty_version_skips_hello_but_stays_visible(caplog: pytest.LogCaptureFixture) -> None:
    """56-9：空版本=测试装配形态 → 不发 hello（既有严格首帧 e2e 赖此零改动），但 debug 有痕不静默。"""
    service: Any = object()
    endpoint = build_runs_collection_endpoint(
        service,
        origin_violation=_origin_ok,
        max_connections=0,
    )
    ws = _RecordingWebSocket()
    with caplog.at_level(logging.DEBUG, logger="heagent.network.ws_server"):
        await endpoint(ws)

    assert ws.accepted is True
    assert [json.loads(frame)["type"] for frame in ws.sent] == ["error"]
    assert any(record.getMessage() == "ws event=hello_skipped reason=version_not_injected" for record in caplog.records)


def test_ws_config_defaults_are_synced_with_settings() -> None:
    """``WS_MAX_CONNECTIONS`` 设置与 ``WsServerConfig`` 默认值同源同校验（迁移自 54-2 契约）。"""
    settings_field = Settings.model_fields["ws_max_connections"]
    config_field = WsServerConfig.model_fields["ws_max_connections"]

    assert settings_field.default == config_field.default == 16
    assert Settings().ws_max_connections == 16
    assert WsServerConfig().ws_max_connections == 16
    for value in (0, -1):
        with pytest.raises(ValidationError):
            Settings(ws_max_connections=value)
        with pytest.raises(ValidationError):
            WsServerConfig(ws_max_connections=value)


def test_ws_server_config_defaults_pin_d1_topology() -> None:
    """默认 127.0.0.1:9201 是 D1 冻结值；port=0（随机端口）仅测试用。"""
    config = WsServerConfig()
    assert (config.host, config.port, config.ws_max_connections, config.shutdown_timeout) == (
        "127.0.0.1",
        9201,
        16,
        5.0,
    )
    with pytest.raises(ValidationError):
        WsServerConfig(port=0 - 1)
    with pytest.raises(ValidationError):
        WsServerConfig(shutdown_timeout=0)


def test_ws_limit_is_classified_as_read_only_listening_surface() -> None:
    result = classify("WS_MAX_CONNECTIONS")
    assert result.reason == "listening_surface"
    assert not result.writable
    assert "WS_MAX_CONNECTIONS" not in whitelist()
    assert "WS_MAX_CONNECTIONS" not in RESOURCE_CEILINGS
    assert classify("WS_HOST").reason == "listening_surface"
    assert classify("WS_PORT").reason == "listening_surface"


def test_ws_config_documented_in_env_example() -> None:
    example = Path(".env.example").read_text(encoding="utf-8")
    assert "WS_MAX_CONNECTIONS=16" in example
    assert "HTTP_WS_MAX_CONNECTIONS" not in example


def test_uvicorn_ws_options_moved_to_ws_host() -> None:
    """uvicorn WS 参数随 D1 迁移：ws_host 有、http_server 无（既有 54-2 契约换宿主）。"""
    ws_source = Path("src/heagent/network/ws_host.py").read_text(encoding="utf-8")
    # http_server 自 62.1 起是子包：断言扫全部子模块（任何一处反弹都算违例）。
    http_sources = "\n".join(
        path.read_text(encoding="utf-8") for path in sorted(Path("src/heagent/network/http_server").glob("*.py"))
    )
    assert "ws_max_size=WS_MAX_FRAME_BYTES" in ws_source
    assert "ws_ping_interval=WS_PING_INTERVAL_SECONDS" in ws_source
    assert "ws_ping_timeout=WS_PING_TIMEOUT_SECONDS" in ws_source
    assert WS_PING_INTERVAL_SECONDS == 15.0
    assert WS_PING_TIMEOUT_SECONDS == 20.0
    # 帧上限抬高到「装得下最大 prompt」（与 HTTP 请求体上限同源），不再是 64 KiB。
    assert WS_MAX_FRAME_BYTES == MAX_REQUEST_BYTES_FOR_MAX_PROMPT
    assert "ws_max_size=" not in http_sources
    assert "ws_ping_interval=" not in http_sources


# ---- CLI 旁路开关 ----


def test_cli_bypass_is_off_by_default_and_documented() -> None:
    """默认关是契约：无认证的本机通道不该因为拆分就自己打开。"""
    assert Settings().ws_cli_bypass_enabled is False
    example = Path(".env.example").read_text(encoding="utf-8")
    assert "WS_CLI_BYPASS_ENABLED=false" in example
    assert "HTTP_CLI_WS_ENABLED" not in example


def test_cli_bypass_switch_is_classified_as_read_only_listening_surface() -> None:
    result = classify("WS_CLI_BYPASS_ENABLED")
    assert result.reason == "listening_surface"
    assert not result.writable
    assert "WS_CLI_BYPASS_ENABLED" not in whitelist()


def test_local_auth_switch_is_off_by_default_and_documented() -> None:
    """默认关是契约：回环免 token 是默认形态；开关在 .env.example 有文档、落 listening_surface 分类。"""
    assert Settings().ws_local_auth_enabled is False
    example = Path(".env.example").read_text(encoding="utf-8")
    assert "WS_LOCAL_AUTH_ENABLED=false" in example


def test_local_auth_switch_is_classified_as_listening_surface() -> None:
    result = classify("WS_LOCAL_AUTH_ENABLED")
    assert result.reason == "listening_surface"
    assert not result.writable
    assert "WS_LOCAL_AUTH_ENABLED" not in whitelist()


@pytest.mark.embedded_http_service
def test_embedded_service_only_attaches_a_hub_when_the_switch_is_on() -> None:
    """embedded_http_service 标记：要断言真实的 build_http_service（conftest 默认打桩）。"""
    from heagent.cli.http import build_http_service

    assert build_http_service(Settings(), executor=None).cli_hub is None
    hub = build_http_service(Settings(ws_cli_bypass_enabled=True), executor=None).cli_hub
    assert hub is not None
    # 额度取自同一个监听面旋钮：旁路只有一条流，故按 hub 计（与每 run 的 WS 额度是不同口径）。
    assert hub.max_connections == Settings().ws_max_connections


# ---- 路由注册矩阵与分离判据 ----


def _ws_config(**kwargs: Any) -> WsServerConfig:
    return WsServerConfig(port=0, shutdown_timeout=1, **kwargs)


def _http_config(**kwargs: Any) -> HttpServerConfig:
    return HttpServerConfig(port=0, request_timeout=0, idle_timeout=0, tool_inflight_timeout=0, **kwargs)


async def _raw_status(port: int, path: str) -> int:
    """异步裸 HTTP GET 的状态行（异步用例禁同步 urllib：会阻塞事件循环自身造成假超时）。"""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    try:
        request = ("GET " + path + " HTTP/1.1\r\n" + "host: 127.0.0.1:%d\r\n" + "connection: close\r\n\r\n") % port
        writer.write(request.encode())
        await writer.drain()
        line = await asyncio.wait_for(reader.readline(), timeout=3)
        return int(line.split()[1])
    finally:
        writer.close()


def _run_app_matrix(app: Any) -> tuple[int, int]:
    """对 app 各打一个 HTTP GET 与一次 WS 升级（ASGI 层），返回 (http_status, ws_close_code)。"""
    from starlette.testclient import TestClient

    client = TestClient(app)
    response = client.get("/api/health")
    try:
        with client.websocket_connect(RUNS_WS_PATH.replace("{run_id}", "nope")) as ws:
            ws.receive_json()
            close_code = -1
    except Exception as exc:  # TestClient 把「未 accept 即关」收敛为异常
        close_code = getattr(exc, "code", -1)
    return response.status_code, close_code


def test_ws_app_has_zero_http_surface() -> None:
    """D1 判据之 9201 侧：REST / 控制台页 / 健康检查全 404（Starlette 默认 404 文本）。"""
    config = _ws_config()
    for app in (
        build_ws_app(config),
        build_ws_app(config, run_service=HttpRunService(_http_config(), None)),
        build_ws_app(config, cli_hub=CliEventHub()),
    ):
        from starlette.testclient import TestClient

        client = TestClient(app)
        for path in ("/", "/api/health", "/api/runs", "/api/projects", "/api/session"):
            response = client.get(path)
            assert response.status_code == 404, path
            assert response.headers["content-type"].startswith("text/plain")


def test_http_app_no_longer_hosts_websocket_routes() -> None:
    from starlette.testclient import WebSocketDisconnect

    """D1 判据之 9101 侧（ASGI 层）：HTTP app 对任意 WS 升级路径不再 accept。"""
    from starlette.testclient import TestClient

    from heagent.network.http_server import HttpServer

    server = HttpServer(_http_config(), version="test")
    client = TestClient(server.app)
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/api/runs/nope/ws"):
        pass


@pytest.mark.asyncio
async def test_http_listener_rejects_ws_upgrade_over_real_tcp() -> None:
    """D1 判据之 9101 侧（真实 TCP）：升级被拒、未 accept。

    裁定①A：钉实测「非 101、未 accept」（Starlette 1.3.1 在真实 Uvicorn 下回 HTTP 403），
    不钉 brief 验收措辞的字面 404——判据本质是「9101 上 WS 不可达」。
    """
    service = HttpRunService(_http_config(), _BlockingExecutor())
    from heagent.network.http_server import HttpServer

    server = HttpServer(_http_config(), version="test", run_service=service)
    await server.start()
    task = asyncio.create_task(server.serve_forever())
    try:
        with pytest.raises(websockets.exceptions.InvalidStatus) as rejected:
            async with websockets.connect(f"ws://127.0.0.1:{server.port}/api/runs/x/ws"):
                pass
        assert rejected.value.response.status_code == 403
        # 同一 listener 的 HTTP 面零改动：健康检查照常 200。
        assert await _raw_status(server.port, "/api/health") == 200
    finally:
        await server.close()
        await asyncio.wait_for(task, timeout=5)


@pytest.mark.asyncio
async def test_ws_listener_serves_no_http_api_over_real_tcp() -> None:
    """D1 判据之 9201 侧（真实 TCP）：REST/静态页/健康检查全 404，WS 端点可达。"""
    service = HttpRunService(_http_config(), _BlockingExecutor())
    hub = CliEventHub()
    server = WsServer(_ws_config(), run_service=service, cli_hub=hub)
    await server.start()
    task = asyncio.create_task(server.serve_forever())
    try:
        for path in ("/", "/api/health", "/api/runs", "/api/projects", "/web/app.js"):
            assert await _raw_status(server.port, path) == 404, path
        # 端点本体可达：无 run 记录时订阅被端点拒绝（unknown_run），而非路由 403。
        async with websockets.connect(f"ws://127.0.0.1:{server.port}/api/runs/x/ws") as ws:
            frame = json.loads(await ws.recv())
        assert frame["type"] == "error"
        assert frame["error"]["error"]["code"] == "unknown_run"
    finally:
        await server.close()
        await asyncio.wait_for(task, timeout=5)


# ---- WsServer 生命周期 ----


@pytest.mark.asyncio
async def test_ws_server_start_serves_and_closes_idempotently() -> None:
    server = WsServer(_ws_config(), run_service=HttpRunService(_http_config(), _BlockingExecutor()))
    await server.start()
    # 让 serve 协程先进入 main_loop 再 close：否则协程体在 _server 已置空后才首次被调度，
    # 会抛 RuntimeError（test_http_cli_ws 时代的同一坑）。
    task = asyncio.create_task(server.serve_forever())
    await asyncio.sleep(0)
    try:
        assert server.port > 0
        assert server.address == f"127.0.0.1:{server.port}"
        await server.close()
        await server.close()  # 幂等
    finally:
        await asyncio.wait_for(task, timeout=5)


@pytest.mark.asyncio
async def test_ws_server_close_alone_never_cancels_runs() -> None:
    """断线语义（D1 拆分后归属 WS 侧）：关 WS listener 只注销连接，绝不取消运行。

    运行的终结归 HTTP 侧的 service.close()（入口层编排 HTTP 先、WS 后）。
    """
    executor = _BlockingExecutor()
    service = HttpRunService(_http_config(), executor)
    server = WsServer(_ws_config(), run_service=service)
    await server.start()
    task = asyncio.create_task(server.serve_forever())
    record = await service.start_run("answer")
    try:
        await executor.started.wait()
        uri = f"ws://127.0.0.1:{server.port}/api/runs/{record.run_id}/ws"
        async with websockets.connect(uri):
            while service.ws_connection_count(record) == 0:
                await asyncio.sleep(0)
        await asyncio.sleep(0.1)
        await server.close()
        await asyncio.wait_for(task, timeout=5)
        assert record.status.value == "running"
        assert service.ws_connection_count(record) == 0
    finally:
        executor.release.set()
        await service.close()
        if not task.done():
            await asyncio.wait_for(task, timeout=5)


@pytest.mark.asyncio
async def test_ws_server_close_survives_connection_already_closing(caplog: pytest.LogCaptureFixture) -> None:
    """关停竞态：已进入 closing 的连接不得中断 uvicorn 的 shutdown()。

    uvicorn 只在 connection_lost 才把连接摘出 server_state.connections，而 shutdown() 对每个已握手
    连接无条件 send_close(1012)；closing 态下 websockets 抛 InvalidState，整个关停（含等待排空与
    lifespan.shutdown）被跳过。这里只改 sans-IO 状态机、不写 transport，造出确定性的「closing 未摘除」。
    """
    executor = _BlockingExecutor()
    service = HttpRunService(_http_config(), executor)
    server = WsServer(_ws_config(), run_service=service)
    await server.start()
    task = asyncio.create_task(server.serve_forever())
    record = await service.start_run("answer")
    try:
        await executor.started.wait()
        uri = f"ws://127.0.0.1:{server.port}/api/runs/{record.run_id}/ws"
        async with websockets.connect(uri):
            while service.ws_connection_count(record) == 0:
                await asyncio.sleep(0)
            state = server._server.server_state
            assert state.connections
            for connection in list(state.connections):
                connection.conn.send_close(1001)
            with caplog.at_level("WARNING"):
                await server.close()
        assert "shutdown_failed" not in caplog.text
        assert not state.connections
        await asyncio.wait_for(task, timeout=5)
    finally:
        executor.release.set()
        await service.close()
        if not task.done():
            await asyncio.wait_for(task, timeout=5)


_TLS_FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures" / "ws_tls"


@pytest.mark.asyncio
async def test_ws_server_with_unreadable_tls_files_fails_loud() -> None:
    """TLS 配齐但文件读不到 ⇒ 启动显性失败（绝不静默降级成明文）。"""
    server = WsServer(
        _ws_config(
            tls_cert_file=str(_TLS_FIXTURES / "does-not-exist.pem"),
            tls_key_file=str(_TLS_FIXTURES / "does-not-exist.key"),
        )
    )
    with pytest.raises(WsStartupError):
        await server.start()


@pytest.mark.asyncio
async def test_ws_server_start_fails_loud_when_port_explicitly_taken() -> None:
    """显式端口被占 ⇒ WsStartupError（fail-loud，不静默换端口）。"""
    with socket.socket() as blocker:
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        taken = blocker.getsockname()[1]
        server = WsServer(WsServerConfig(host="127.0.0.1", port=taken, shutdown_timeout=1))
        with pytest.raises(WsStartupError):
            await server.start()


def test_ws_unavailable_diagnostic_is_logged_once(monkeypatch: pytest.MonkeyPatch, caplog: Any) -> None:
    """缺 websockets（ws_protocol_class=None）⇒ 安装诊断一条、且只记一次（spec I/O 矩阵行）。"""
    import logging

    server = WsServer(_ws_config())
    fake = type("FakeServer", (), {"config": type("FakeConfig", (), {"ws_protocol_class": None})()})()
    with caplog.at_level(logging.WARNING, logger="heagent.network.ws_host"):
        server._log_ws_unavailable_once(fake)
        server._log_ws_unavailable_once(fake)
    hints = [rec for rec in caplog.records if "ws_unavailable" in rec.getMessage()]
    assert len(hints) == 1
    assert "heagent[http]" in hints[0].getMessage()


# ---- 组合根装配（build_ws_server_config / 双 server 编排）----


def test_ws_app_registers_the_submit_route_only_with_a_run_service() -> None:
    """56-3：集合级端点 `/api/runs/ws` 与订阅端点同生同灭（都随 `run_service` 注入）。"""
    from starlette.routing import WebSocketRoute

    from heagent.network.ws_host import RUNS_SUBMIT_PATH, RUNS_WS_PATH

    def _paths(**kwargs: Any) -> list[str]:
        app = build_ws_app(_ws_config(), **kwargs)
        return [item.path for item in app.routes if isinstance(item, WebSocketRoute)]

    assert _paths() == []
    assert _paths(run_service=HttpRunService(_http_config(), None)) == [RUNS_SUBMIT_PATH, RUNS_WS_PATH]
    assert sorted(_paths(cli_hub=CliEventHub())) == ["/api/cli/ws"]
    # 集合级端点路径与订阅端点不冲突：段数不同，按 id 订阅仍走原路由。
    assert RUNS_SUBMIT_PATH == "/api/runs/ws"
    assert RUNS_WS_PATH == "/api/runs/{run_id}/ws"


def test_external_mode_app_never_registers_the_cli_bypass_route() -> None:
    """D9：即便调用方把 hub 传给对外 listener，`/api/cli/ws` 也不会注册（defense-in-depth）。"""
    from starlette.routing import WebSocketRoute

    app = build_ws_app(
        _ws_config(host="0.0.0.0", auth_token="s3cret"),
        run_service=HttpRunService(_http_config(), None),
        cli_hub=CliEventHub(),
    )
    paths = [item.path for item in app.routes if isinstance(item, WebSocketRoute)]
    assert paths == ["/api/runs/ws", "/api/runs/{run_id}/ws"]


def test_readonly_app_registers_only_the_subscription_route() -> None:
    """P2-A3：只读 listener 只有订阅路由——提交端点在路由表里就不存在（不是「注册了但拒绝」）。"""
    from starlette.routing import WebSocketRoute

    app = build_ws_app(
        _ws_config(host="0.0.0.0", auth_token="s3cret", readonly=True),
        run_service=HttpRunService(_http_config(), None),
        cli_hub=CliEventHub(),
    )
    paths = [item.path for item in app.routes if isinstance(item, WebSocketRoute)]
    assert paths == ["/api/runs/{run_id}/ws"]


def test_local_mode_app_exposes_all_three_routes() -> None:
    from starlette.routing import WebSocketRoute

    app = build_ws_app(_ws_config(), run_service=HttpRunService(_http_config(), None), cli_hub=CliEventHub())
    paths = [item.path for item in app.routes if isinstance(item, WebSocketRoute)]
    assert paths == ["/api/runs/ws", "/api/runs/{run_id}/ws", "/api/cli/ws"]


def test_build_ws_server_config_maps_settings_and_overrides(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from heagent.cli.http import build_ws_server_config
    from heagent.network.ws_host import WsConfigError

    assert build_ws_server_config(Settings()).port == 9201
    assert build_ws_server_config(Settings(ws_port=9100)).port == 9100
    assert build_ws_server_config(Settings(), port=9200).port == 9200
    assert build_ws_server_config(Settings(), max_connections=7).ws_max_connections == 7
    assert build_ws_server_config(Settings(), shutdown_timeout=9).shutdown_timeout == 9.0
    # 非回环绑定缺 token ⇒ fail-closed（不再静默产出一个「无认证对外」的配置）。
    with pytest.raises(WsConfigError):
        build_ws_server_config(Settings(), host="0.0.0.0")
    setting = tmp_path / "setting.md"
    setting.write_text("---\nWS_AUTH_TOKEN: s3cret\n---\n", encoding="utf-8")
    monkeypatch.setattr(Settings, "_user_setting_file", setting)
    authenticated = build_ws_server_config(Settings(), host="0.0.0.0")
    assert authenticated.host == "0.0.0.0"
    assert authenticated.requires_auth is True


def test_build_ws_server_config_autofind_starts_from_ws_port(monkeypatch: pytest.MonkeyPatch) -> None:
    """自动顺延的基准 = WS 端口（9201），不是 HTTP 端口——两条 listener 独立漂移。"""
    from heagent.cli.http import build_ws_server_config

    with socket.socket() as blocker:
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        taken = blocker.getsockname()[1]
        monkeypatch.setenv("HTTP_PORT_AUTO_FIND_ATTEMPTS", "5")
        config = build_ws_server_config(Settings(ws_port=taken))
        # 顺延从 taken+1 起试：并行跑时下一格可能被别的 worker 的临时端口占着 ⇒ 只钉「落在尝试窗口内」。
        assert taken < config.port <= taken + 5


def test_build_server_config_no_longer_carries_ws_knob() -> None:
    """D1：HTTP 配置面不再有 ws_max_connections（旋钮迁 WS 配置面）。"""
    from heagent.cli.http import build_server_config

    config = build_server_config(Settings())
    assert not hasattr(config, "ws_max_connections")


@pytest.mark.asyncio
@pytest.mark.parametrize("capacity", [1, 2])
@pytest.mark.parametrize("has_history", [True, False])
async def test_ws_replay_is_fixed_at_registration(capacity: int, has_history: bool) -> None:
    from heagent.network.http_protocol import RunEventKind, RunStatus
    from heagent.network.ws_server import _send_event_stream

    record = _RunRecord("run-1", "prompt", buffer_size=capacity)
    queue = asyncio.Queue(maxsize=record.subscriber_queue_size)

    def finish() -> None:
        if capacity == 2:
            record.append(RunEventKind.TEXT, text="next")
        assert record.claim_terminal(RunStatus.COMPLETED)
        record.append(RunEventKind.DONE)
        record.close_subscribers()

    class Socket(_RecordingWebSocket):
        async def send_text(self, data: str) -> None:
            await super().send_text(data)
            if not has_history and len(self.sent) == 1:
                assert queue.empty()
                finish()

    socket = Socket()
    if has_history:
        record.append(RunEventKind.TEXT, text="first")
    assert record.try_add_ws_subscriber(queue, limit=1)
    if has_history:
        finish()
    else:
        record.append(RunEventKind.TEXT, text="first")
    async with asyncio.timeout(5):
        await _send_event_stream(socket, record, queue, cursor=None)
    events = [json.loads(frame)["event"] for frame in socket.sent]
    assert [event["seq"] for event in events] == list(range(1, capacity + 2))
    assert [event["text"] for event in events[:-1]] == ["first", "next"][:capacity]
    assert events[-1]["kind"] == RunEventKind.DONE
    assert queue.empty()


# ---- WS 慢消费者判据 ----


@pytest.mark.asyncio
async def test_ws_slow_consumer_is_dropped_with_a_sentinel_not_silently_skipped() -> None:
    """订阅者不消费 ⇒ 队列满时**结束该流**（哨兵入队 + 连接注销），绝不静默丢事件。

    端到端语义：客户端把事件读走的速度跟不上生产者的速度时，服务端不能无限堆积也不能静默跳过——
    它会结束那条流（``None`` 哨兵），客户端据 ``close`` 重连并带 ``?last_event_id=N`` 从 ring buffer
    补齐（越过窗口则收 ``resync_required``）。这条判据钉的是**服务端这一半**（WS 队列与 SSE 同语义）。
    """
    from heagent.network.http_protocol import RunEventKind

    record = _RunRecord("slow", "prompt", buffer_size=2)
    queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=record.subscriber_queue_size)
    assert record.try_add_ws_subscriber(queue, limit=4)

    record.append(RunEventKind.TEXT, text="a")
    record.append(RunEventKind.TEXT, text="b")
    assert queue.qsize() == 2
    assert queue.maxsize == 3  # 仅余结束标记的位置
    assert len(record.ws_subscribers) == 1  # 还没满到越界，订阅仍在

    # 第 3 条越过窗口 ⇒ 该订阅者被踢出并以哨兵结束其流。
    record.append(RunEventKind.TEXT, text="c")
    assert record.ws_subscribers == set()
    drained = [queue.get_nowait() for _ in range(queue.qsize())]
    assert drained[-1] is None  # 哨兵：消费端据此结束，而不是干等心跳
    assert all(item is None or item.seq <= 2 for item in drained)  # 不塞半截新事件
    # ring buffer 仍完整保留窗口内的事件：客户端重连可续传（游标 < 最老 → resync_required）。
    assert [event.seq for event in record.events] == [2, 3]
    assert record.oldest_seq == 2


@pytest.mark.asyncio
async def test_ws_and_sse_subscriber_pools_stay_independent_under_backpressure() -> None:
    """WS 被踢不影响同 run 的 SSE 订阅者（两套队列、两套额度、两条背压路径）。"""
    from heagent.network.http_protocol import RunEventKind

    record = _RunRecord("mixed", "prompt", buffer_size=2)
    sse_queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=record.subscriber_queue_size)
    ws_queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=record.subscriber_queue_size)
    assert record.try_add_subscriber(sse_queue, limit=4)
    assert record.try_add_ws_subscriber(ws_queue, limit=4)

    for text in ("a", "b", "c"):
        record.append(RunEventKind.TEXT, text=text)
        if text == "b":
            # SSE 侧持续消费，WS 侧停读：只有 WS 会被踢。
            sse_queue.get_nowait()
    assert record.subscribers == {sse_queue}
    assert record.ws_subscribers == set()
    assert sse_queue.qsize() > 0


# ---- 双 listener 装配 ----


def _user_setting(tmp_path: Path, token: str = "s3cret") -> Path:
    """写一份带 token 的用户级 setting.md（对外 listener 的凭证真源）。"""
    path = tmp_path / "setting.md"
    path.write_text(f"---\nWS_AUTH_TOKEN: {token}\n---\n", encoding="utf-8")
    return path


def _fixed_settings(**overrides: Any) -> Settings:
    """端口固定（关自动顺延）的设置替身：断言端口 9201 时不希望被真实占用影响。"""
    return Settings(http_port_auto_find_attempts=0, **overrides)


def test_build_ws_servers_defaults_to_a_single_local_listener() -> None:
    """D8：不配 WS_EXTERNAL_HOST ⇒ 与期一逐字等价（一个本地 listener、无旁路中枢）。"""
    from heagent.cli.http import build_ws_servers

    servers, hub = build_ws_servers(_fixed_settings(), cli_bypass=False)

    assert len(servers) == 1
    assert servers[0].config.mode == "local"
    assert servers[0].config.port == 9201
    assert hub is None


def test_cli_bypass_is_skipped_on_an_external_primary_listener(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """D9 连带收紧：期一允许「单对外 + 旁路开」把终端事件流推给网络；期二起跳过并告警。"""
    import logging

    from heagent.cli.http import build_ws_servers

    monkeypatch.setattr(Settings, "_user_setting_file", _user_setting(tmp_path))
    caplog.set_level(logging.WARNING)
    servers, hub = build_ws_servers(_fixed_settings(ws_host="0.0.0.0", ws_cli_bypass_enabled=True))

    assert len(servers) == 1
    assert servers[0].config.mode == "external"
    assert hub is None
    assert servers[0].cli_hub is None
    assert "ws event=cli_bypass_skipped" in caplog.text


async def test_embedded_service_rolls_back_every_listener_when_the_external_one_fails() -> None:
    """D12：对外 listener 起不来 ⇒ 已启动的 HTTP 与本地 WS 全部回滚，不留半启动状态。"""
    from heagent.cli.http import EmbeddedHttpService
    from heagent.network.http_server import HttpServer

    with socket.socket() as blocker:
        blocker.bind(("0.0.0.0", 0))
        blocker.listen(1)
        taken = blocker.getsockname()[1]

        local = WsServer(_ws_config(host="127.0.0.1"))
        external = WsServer(WsServerConfig(host="0.0.0.0", port=taken, auth_token="s3cret", shutdown_timeout=1))
        service = EmbeddedHttpService(
            HttpServer(_http_config(host="127.0.0.1"), version="test"),
            (local, external),
        )

        with pytest.raises(WsStartupError):
            await service.start()

        http_port = service._http.port
        local_port = local.port

    # 回滚后两个端口都可被重新绑定（listener 真的关掉了，而不只是标记为 closed）。
    for port in (http_port, local_port):
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(("127.0.0.1", port))
            probe.listen(1)
    await service.close()


# ---- 断线留痕（T-20261130-6 方案 C）：close 行带 close_reason 与 peer ----


@pytest.mark.asyncio
async def test_close_line_carries_close_reason_and_peer(caplog: Any) -> None:
    """被拒连接（席位满）的 close 行带 close_reason=rate_limited 与 peer=来源地址。"""
    endpoint = build_runs_collection_endpoint(object(), origin_violation=_origin_ok, max_connections=0, version="")
    ws = _RecordingWebSocket()
    ws.scope = {"client": ("10.9.8.7", 5555)}
    with caplog.at_level(logging.INFO, logger="heagent.network.ws_server"):
        await endpoint(ws)
    close_lines = [r.getMessage() for r in caplog.records if "event=submit_close" in r.getMessage()]
    assert len(close_lines) == 1
    assert "close_reason=rate_limited" in close_lines[0]
    assert "peer=10.9.8.7" in close_lines[0]


@pytest.mark.asyncio
async def test_close_line_defaults_to_disconnect_on_peer_gone(caplog: Any) -> None:
    """对端断开（命令循环收 None）⇒ close_reason=disconnect；scope 无 client ⇒ peer=unknown。"""

    class WebSocketDisconnect(Exception):
        pass

    class _Service:
        _closing = False

    class _DisconnectingWebSocket(_RecordingWebSocket):
        async def receive_text(self) -> str:
            raise WebSocketDisconnect()

    endpoint = build_runs_collection_endpoint(_Service(), origin_violation=_origin_ok, max_connections=4, version="")
    ws = _DisconnectingWebSocket()
    with caplog.at_level(logging.INFO, logger="heagent.network.ws_server"):
        await endpoint(ws)
    close_lines = [r.getMessage() for r in caplog.records if "event=submit_close" in r.getMessage()]
    assert len(close_lines) == 1
    assert "close_reason=disconnect" in close_lines[0]
    assert "peer=unknown" in close_lines[0]


# ---- 拒绝面留痕（2026-12-11）：帧违例与命令拒绝都必须在服务端留一行 ----


class WebSocketDisconnect(Exception):
    """类名必须与 Starlette 的同名异常一致：``_next_command`` 按类名判「对端断开」。"""


class _FramesThenGoneWebSocket(_RecordingWebSocket):
    """按序列回帧，耗尽后以「对端断开」收场（命令循环的自然退出）。"""

    def __init__(self, frames: list[str]) -> None:
        super().__init__()
        self._frames = list(frames)

    async def receive_text(self) -> str:
        if self._frames:
            return self._frames.pop(0)
        raise WebSocketDisconnect()


class _IdleService:
    """没有在途 run、也不该被调到的提交端口替身。"""

    _closing = False

    async def start_run(self, prompt: str, request_id: str | None = None) -> Any:
        raise AssertionError("rejected frames must never reach start_run")

    def list_runs(self) -> Any:
        raise AssertionError("unexpected runs command")

    async def cancel_run(self, run_id: str) -> Any:
        raise AssertionError("unexpected cancel command")


def _submit_endpoint(service: Any = None) -> Any:
    return build_runs_collection_endpoint(
        _IdleService() if service is None else service,
        origin_violation=_origin_ok,
        max_connections=4,
        version="",
    )


def _rejection_lines(caplog: Any, event: str) -> list[str]:
    return [r.getMessage() for r in caplog.records if f"ws event={event}" in r.getMessage()]


@pytest.mark.asyncio
async def test_frame_rejection_is_logged_and_marks_close_reason(caplog: Any) -> None:
    """非法帧（多一个 ``type`` 键）：留 frame_rejected + command_rejected 两行，close 行不再是 disconnect。"""
    ws = _FramesThenGoneWebSocket(['{"type":"command","command":"run","prompt":"hi"}'])
    ws.scope = {"client": ("10.9.8.7", 5555), "path": "/api/runs/ws"}

    with caplog.at_level(logging.INFO):
        await _submit_endpoint()(ws)

    assert _rejection_lines(caplog, "frame_rejected") == [
        "ws event=frame_rejected reason=malformed path=/api/runs/ws peer=10.9.8.7"
    ]
    assert _rejection_lines(caplog, "command_rejected") == [
        "ws event=command_rejected code=invalid_request path=/api/runs/ws peer=10.9.8.7"
    ]
    close_lines = [r.getMessage() for r in caplog.records if "event=submit_close" in r.getMessage()]
    assert len(close_lines) == 1
    assert "close_reason=frame_rejected" in close_lines[0]
    assert ws.closed_code == WS_CLOSE_POLICY


@pytest.mark.asyncio
async def test_oversized_frame_gets_error_frame_before_the_close(caplog: Any) -> None:
    """超长非 run 帧：先回 ``request_too_large`` 再以 1009 关闭——旧口径只 close，客户端与服务端同时静默。"""
    ws = _FramesThenGoneWebSocket([json.dumps({"command": "ping", "x": "a" * 5000})])
    ws.scope = {"client": ("10.9.8.7", 5555), "path": "/api/runs/ws"}

    with caplog.at_level(logging.INFO):
        await _submit_endpoint()(ws)

    errors = [json.loads(text) for text in ws.sent if json.loads(text).get("type") == "error"]
    assert len(errors) == 1
    assert errors[0]["error"]["error"]["code"] == HttpErrorCode.REQUEST_TOO_LARGE.value
    assert ws.closed_code == WS_CLOSE_TOO_LARGE
    assert _rejection_lines(caplog, "frame_rejected")[0].startswith("ws event=frame_rejected reason=too_large")
    close_lines = [r.getMessage() for r in caplog.records if "event=submit_close" in r.getMessage()]
    assert "close_reason=frame_rejected" in close_lines[0]


@pytest.mark.asyncio
async def test_binary_frame_is_a_rejection_not_a_server_error(caplog: Any) -> None:
    """二进制帧：Starlette 的 ``receive_text`` 抛 ``KeyError``——按帧违规处置（1008 + 错误帧），不冒成 server_error。"""

    class _BinaryWebSocket(_RecordingWebSocket):
        async def receive_text(self) -> str:
            raise KeyError("text")

    ws = _BinaryWebSocket()
    ws.scope = {"client": ("10.9.8.7", 5555), "path": "/api/runs/ws"}

    with caplog.at_level(logging.INFO):
        await _submit_endpoint()(ws)

    errors = [json.loads(text) for text in ws.sent if json.loads(text).get("type") == "error"]
    assert len(errors) == 1
    assert errors[0]["error"]["error"]["code"] == HttpErrorCode.INVALID_REQUEST.value
    assert ws.closed_code == WS_CLOSE_POLICY
    assert _rejection_lines(caplog, "frame_rejected") == [
        "ws event=frame_rejected reason=binary_frame path=/api/runs/ws peer=10.9.8.7"
    ]
    close_lines = [r.getMessage() for r in caplog.records if "event=submit_close" in r.getMessage()]
    assert "close_reason=frame_rejected" in close_lines[0]


@pytest.mark.asyncio
async def test_command_conflict_is_logged_but_keeps_the_connection_open(caplog: Any) -> None:
    """名额类拒绝（``run_conflict``）走错误帧且**不断连**：留 command_rejected，close 原因仍是 disconnect。"""

    class _ConflictService(_IdleService):
        async def start_run(self, prompt: str, request_id: str | None = None) -> Any:
            raise HttpRunConflictError("a run is already in flight", code=HttpErrorCode.RUN_CONFLICT)

    ws = _FramesThenGoneWebSocket(['{"command":"run","prompt":"hi"}'])
    ws.scope = {"client": ("10.9.8.7", 5555), "path": "/api/runs/ws"}

    with caplog.at_level(logging.INFO):
        await _submit_endpoint(_ConflictService())(ws)

    errors = [json.loads(text) for text in ws.sent if json.loads(text).get("type") == "error"]
    assert len(errors) == 1
    assert errors[0]["error"]["error"]["code"] == HttpErrorCode.RUN_CONFLICT.value
    assert _rejection_lines(caplog, "command_rejected") == [
        "ws event=command_rejected code=run_conflict path=/api/runs/ws peer=10.9.8.7"
    ]
    close_lines = [r.getMessage() for r in caplog.records if "event=submit_close" in r.getMessage()]
    assert "close_reason=disconnect" in close_lines[0]
