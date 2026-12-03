"""控制台端点装配：项目 / 会话 / 配置 / 原生目录选择。

网络层仅校验会话 id 形态、把不透明 id 转发给注入的 console 并将错误码映射为 HTTP 状态码；
项目路径解析、配置求解与写入流水线均留在入口层与配置层。
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from heagent.network.exposure import is_loopback_host
from heagent.network.http_console_protocol import (
    ConfigWriteRequest,
    ProjectRegisterRequest,
    ProjectRenameRequest,
    ProjectRunRequest,
    SessionCreateRequest,
    SessionRenameRequest,
    is_valid_session_id,
)
from heagent.network.http_protocol import HttpErrorCode

from .pipeline import _console_error_response, _json_error, _read_model

if TYPE_CHECKING:
    from heagent.network.http_console_protocol import ConsoleHandler

    from .config import HttpServerConfig


def _project_source(request: Any) -> str:
    """路径里的项目 id（不透明字符串；缺失/未知由注入的 console 判为 ``unknown_project``）。"""
    return str(request.path_params.get("project_id", ""))


def _loopback_error(responses: Any, request: Any) -> Any | None:
    """写类操作要求本机回环来源（defense-in-depth，非认证）；非回环返回 403 ``loopback_required``。

    适用于项目登记/移除、配置写入与原生目录选择；重命名刻意不设回环门。
    """
    client = getattr(request, "client", None)
    host = getattr(client, "host", "") if client is not None else ""
    if is_loopback_host(str(host)):
        return None
    return _json_error(
        responses,
        HttpErrorCode.LOOPBACK_REQUIRED,
        "this change requires a loopback client",
        status_code=403,
    )


def _confirm_required(responses: Any, request: Any, *, action: str) -> Any | None:
    """危险操作服务端确认闸门（缺 ``?confirm=true`` 返回 400 ``confirm_required``）。"""
    if request.query_params.get("confirm") == "true":
        return None
    return _json_error(
        responses,
        HttpErrorCode.CONFIRM_REQUIRED,
        f"{action} requires confirm=true",
        status_code=400,
    )


def _build_project_endpoints(  # noqa: C901 - 四个端点闭包共享同一套分支
    responses: Any, console: ConsoleHandler, config: HttpServerConfig
) -> tuple[Any, ...]:
    """构造项目注册表的四条路由。"""

    async def list_projects(request: Any) -> Any:  # noqa: ARG001
        try:
            result = await console.list_projects()
        except Exception as exc:
            return _console_error_response(responses, exc, event="project_list_failed")
        return responses.JSONResponse(result.model_dump(mode="json"))

    async def register_project(request: Any) -> Any:
        denied = _loopback_error(responses, request)
        if denied is not None:
            return denied
        parsed, error = await _read_model(request, model=ProjectRegisterRequest, config=config, responses=responses)
        if error is not None:
            return error
        try:
            result = await console.register_project(parsed)
        except Exception as exc:
            return _console_error_response(responses, exc, event="project_register_failed")
        return responses.JSONResponse(result.model_dump(mode="json"), status_code=201)

    async def rename_project(request: Any) -> Any:
        parsed, error = await _read_model(request, model=ProjectRenameRequest, config=config, responses=responses)
        if error is not None:
            return error
        try:
            result = await console.rename_project(_project_source(request), parsed)
        except Exception as exc:
            return _console_error_response(responses, exc, event="project_rename_failed")
        return responses.JSONResponse(result.model_dump(mode="json"))

    async def remove_project(request: Any) -> Any:
        project_id = _project_source(request)
        denied = _confirm_required(responses, request, action="project removal")
        if denied is not None:
            return denied
        if project_id != "default":
            denied = _loopback_error(responses, request)
            if denied is not None:
                return denied
        try:
            await console.remove_project_checked(project_id)
        except Exception as exc:
            return _console_error_response(responses, exc, event="project_remove_failed")
        return responses.Response(status_code=204)

    return list_projects, register_project, rename_project, remove_project


def _build_session_endpoints(  # noqa: C901 - 六个端点闭包共享同一套分支
    responses: Any, console: ConsoleHandler, config: HttpServerConfig
) -> tuple[Any, ...]:
    """构造五条会话路由、项目内运行入口及畸形会话路径兜底路由。"""

    def session_source(request: Any) -> tuple[str, Any | None]:
        """校验路径中的会话 id 形态；非法返回 ``("", error_response)`` 且不触碰文件系统。"""
        session_id = str(request.path_params.get("session_id", ""))
        if not is_valid_session_id(session_id):
            return "", _json_error(
                responses,
                HttpErrorCode.INVALID_SESSION_ID,
                "session id is invalid",
                status_code=400,
            )
        return session_id, None

    async def list_sessions(request: Any) -> Any:
        try:
            result = await console.list_sessions(_project_source(request))
        except Exception as exc:
            return _console_error_response(responses, exc, event="session_list_failed")
        return responses.JSONResponse(result.model_dump(mode="json"))

    async def create_session(request: Any) -> Any:
        parsed, error = await _read_model(request, model=SessionCreateRequest, config=config, responses=responses)
        if error is not None:
            return error
        try:
            result = await console.create_session(_project_source(request), parsed)
        except Exception as exc:
            return _console_error_response(responses, exc, event="session_create_failed")
        return responses.JSONResponse(result.model_dump(mode="json"), status_code=201)

    async def get_session(request: Any) -> Any:
        session_id, error = session_source(request)
        if error is not None:
            return error
        try:
            result = await console.get_session(_project_source(request), session_id)
        except Exception as exc:
            return _console_error_response(responses, exc, event="session_read_failed")
        return responses.JSONResponse(result.model_dump(mode="json"))

    async def rename_session(request: Any) -> Any:
        session_id, error = session_source(request)
        if error is not None:
            return error
        parsed, error = await _read_model(request, model=SessionRenameRequest, config=config, responses=responses)
        if error is not None:
            return error
        try:
            result = await console.rename_session(_project_source(request), session_id, parsed)
        except Exception as exc:
            return _console_error_response(responses, exc, event="session_rename_failed")
        return responses.JSONResponse(result.model_dump(mode="json"))

    async def delete_session(request: Any) -> Any:
        """删除会话：危险操作，确认由**服务端**把关（与会话 / 项目删除同一口径）。"""
        session_id, error = session_source(request)
        if error is not None:
            return error
        denied = _confirm_required(responses, request, action="session removal")
        if denied is not None:
            return denied
        try:
            await console.delete_session(_project_source(request), session_id)
        except Exception as exc:
            return _console_error_response(responses, exc, event="session_delete_failed")
        return responses.Response(status_code=204)

    async def create_project_run(request: Any) -> Any:
        """``POST /api/projects/{id}/runs``：项目内运行，``run_id`` 复用既有 SSE/取消端点。"""
        parsed, error = await _read_model(
            request,
            model=ProjectRunRequest,
            config=config,
            responses=responses,
            blank_code=HttpErrorCode.EMPTY_PROMPT,
        )
        if error is not None:
            return error
        try:
            result = await console.start_project_run(_project_source(request), parsed)
        except Exception as exc:
            return _console_error_response(responses, exc, event="project_run_failed")
        return responses.JSONResponse(result.model_dump(mode="json"), status_code=201)

    async def session_malformed(request: Any) -> Any:  # noqa: ARG001 - 端点的固定签名
        """捕获解码 ``%2F`` 后多段的畸形会话路径，统一返回 400 ``invalid_session_id``。"""
        return _json_error(responses, HttpErrorCode.INVALID_SESSION_ID, "session id is invalid", status_code=400)

    return (
        list_sessions,
        create_session,
        get_session,
        rename_session,
        delete_session,
        create_project_run,
        session_malformed,
    )


def _build_config_endpoint(responses: Any, console: ConsoleHandler, config: HttpServerConfig) -> tuple[Any, Any]:
    """构造项目配置读写路由（``PUT`` 要求回环来源）。"""

    async def get_project_config(request: Any) -> Any:
        try:
            result = await console.get_project_config(_project_source(request))
        except Exception as exc:
            return _console_error_response(responses, exc, event="project_config_failed")
        return responses.JSONResponse(result.model_dump(mode="json"))

    async def update_project_config(request: Any) -> Any:
        """``PUT /api/projects/{id}/config``：白名单内的项目级非凭证配置，fail-closed 写入。"""
        denied = _loopback_error(responses, request)
        if denied is not None:
            return denied
        parsed, error = await _read_model(request, model=ConfigWriteRequest, config=config, responses=responses)
        if error is not None:
            return error
        try:
            result = await console.update_project_config(_project_source(request), parsed)
        except Exception as exc:
            return _console_error_response(responses, exc, event="project_config_write_failed")
        return responses.JSONResponse(result.model_dump(mode="json"))

    return get_project_config, update_project_config


def _build_dialog_endpoint(responses: Any, console: ConsoleHandler) -> Any:
    """``POST /api/dialogs/pick-directory``：回环来源的原生目录选择弹窗（POST 防误触发）。"""

    async def pick_directory(request: Any) -> Any:
        denied = _loopback_error(responses, request)
        if denied is not None:
            return denied
        try:
            result = await console.pick_directory()
        except Exception as exc:
            return _console_error_response(responses, exc, event="dialog_pick_failed")
        return responses.JSONResponse(result.model_dump(mode="json"))

    return pick_directory
