"""
Stage 5 Phase C4：Dify Service API 协议层 BFF 代理路由组（从 OpenAPI 工具 Schema 隐藏）。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from nebulaops_api.auth import verify_bff_client_auth
from nebulaops_api.config import ApiSettings
from nebulaops_api.models import (
    BffChatMessageRequest,
    BffConversationRenameRequest,
    BffUserScopedRequest,
    BffWorkflowRunRequest,
)
from nebulaops_api.proxy_client import DifyProxyClient

# include_in_schema=False 保证 Stage 4 导出的 OpenAPI 工具 Schema 始终保持纯洁的 7 个业务接口
router = APIRouter(
    prefix="/bff/v1",
    tags=["ServiceProxy"],
    dependencies=[Depends(verify_bff_client_auth)],
    include_in_schema=False,
)


def _get_settings(request: Request) -> ApiSettings:
    """从 FastAPI 应用状态读取运行时配置。"""
    settings = getattr(request.app.state, "settings", None)
    if not isinstance(settings, ApiSettings):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="服务运行配置未正确初始化",
        )
    return settings


def _require_dify_key(request: Request, target: Literal["chatflow", "workflow"]) -> tuple[str, DifyProxyClient]:
    """校验对应 Dify Service API 密钥是否已配置；未配置时按快速失败返回 503。"""
    settings = _get_settings(request)
    api_key = (
        settings.dify_chatflow_api_key.strip()
        if target == "chatflow"
        else settings.dify_workflow_api_key.strip()
    )
    env_name = "DIFY_CHATFLOW_API_KEY" if target == "chatflow" else "DIFY_WORKFLOW_API_KEY"
    if not api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"BFF 代理尚未配置 {env_name}，请在服务端环境变量填入 Dify app-* 密钥后重试",
        )

    transport = getattr(request.app.state, "dify_transport", None)
    return api_key, DifyProxyClient(settings=settings, transport=transport)


def _normalize_list_payload(payload: Any) -> Any:
    """确保分页返回中的 data 字段始终为列表，遵循集合空安全契约。"""
    if isinstance(payload, dict) and payload.get("data") is None:
        normalized = dict(payload)
        normalized["data"] = []
        return normalized
    return payload


@router.get("/chatflow/parameters")
async def get_chatflow_parameters(request: Request) -> Any:
    """代理拉取 Chatflow 开场白、推荐问题与输入参数元信息。"""
    api_key, client = _require_dify_key(request, "chatflow")
    _, payload = await client.request_json("GET", "/parameters", api_key)
    return payload


@router.post("/chatflow/messages")
async def proxy_chatflow_message(
    request: Request,
    payload: BffChatMessageRequest,
) -> Any:
    """代理发起 Chatflow 对话请求（支持 SSE 流式透传与阻塞 JSON）。"""
    api_key, client = _require_dify_key(request, "chatflow")
    upstream_body: dict[str, Any] = {
        "inputs": payload.inputs,
        "query": payload.query,
        "response_mode": payload.response_mode,
        "user": payload.user,
        "auto_generate_name": payload.auto_generate_name,
    }
    if payload.conversation_id.strip():
        upstream_body["conversation_id"] = payload.conversation_id.strip()

    if payload.response_mode == "streaming":
        return await client.open_sse_stream(
            "POST",
            "/chat-messages",
            api_key,
            json_body=upstream_body,
        )

    _, data = await client.request_json("POST", "/chat-messages", api_key, json_body=upstream_body)
    return data


@router.post("/chatflow/tasks/{task_id}/stop")
async def stop_chatflow_task(
    request: Request,
    task_id: str,
    payload: BffUserScopedRequest,
) -> Any:
    """代理中止正在流式生成的 Chatflow 任务。"""
    api_key, client = _require_dify_key(request, "chatflow")
    _, data = await client.request_json(
        "POST",
        f"/chat-messages/{task_id}/stop",
        api_key,
        json_body={"user": payload.user},
    )
    return data


@router.get("/chatflow/conversations")
async def list_chatflow_conversations(
    request: Request,
    user: str = Query(default="nebulaops-web-demo", min_length=1, max_length=128),
    last_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    sort_by: Literal["created_at", "-created_at", "updated_at", "-updated_at"] = Query(
        default="-updated_at"
    ),
) -> Any:
    """代理获取指定用户的历史会话分页列表。"""
    api_key, client = _require_dify_key(request, "chatflow")
    params: dict[str, Any] = {"user": user, "limit": limit, "sort_by": sort_by}
    if last_id:
        params["last_id"] = last_id
    _, data = await client.request_json("GET", "/conversations", api_key, params=params)
    return _normalize_list_payload(data)


@router.delete("/chatflow/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_chatflow_conversation(
    request: Request,
    conversation_id: str,
    user: str = Query(default="nebulaops-web-demo", min_length=1, max_length=128),
) -> Response:
    """代理删除指定会话（上游 Dify 要求 JSON 载荷携带 user）。"""
    api_key, client = _require_dify_key(request, "chatflow")
    await client.request_json(
        "DELETE",
        f"/conversations/{conversation_id}",
        api_key,
        json_body={"user": user},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/chatflow/conversations/{conversation_id}/name")
async def rename_chatflow_conversation(
    request: Request,
    conversation_id: str,
    payload: BffConversationRenameRequest,
) -> Any:
    """代理重命名会话标题或触发自动生成标题。"""
    api_key, client = _require_dify_key(request, "chatflow")
    body: dict[str, Any] = {"user": payload.user, "auto_generate": payload.auto_generate}
    if payload.name.strip():
        body["name"] = payload.name.strip()
    _, data = await client.request_json(
        "POST",
        f"/conversations/{conversation_id}/name",
        api_key,
        json_body=body,
    )
    return data


@router.get("/chatflow/history")
async def get_chatflow_history(
    request: Request,
    conversation_id: str = Query(..., min_length=1),
    user: str = Query(default="nebulaops-web-demo", min_length=1, max_length=128),
    first_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
) -> Any:
    """代理拉取特定会话的历史消息上下文。"""
    api_key, client = _require_dify_key(request, "chatflow")
    params: dict[str, Any] = {
        "conversation_id": conversation_id,
        "user": user,
        "limit": limit,
    }
    if first_id:
        params["first_id"] = first_id
    _, data = await client.request_json("GET", "/messages", api_key, params=params)
    return _normalize_list_payload(data)


@router.post("/workflow/run")
async def proxy_workflow_run(
    request: Request,
    payload: BffWorkflowRunRequest,
) -> Any:
    """代理触发 Workflow 运行（支持 streaming 节点事件流与 blocking 同步结果对照）。"""
    api_key, client = _require_dify_key(request, "workflow")
    upstream_body: dict[str, Any] = {
        "inputs": payload.inputs,
        "response_mode": payload.response_mode,
        "user": payload.user,
    }
    if payload.response_mode == "streaming":
        return await client.open_sse_stream(
            "POST",
            "/workflows/run",
            api_key,
            json_body=upstream_body,
        )

    _, data = await client.request_json("POST", "/workflows/run", api_key, json_body=upstream_body)
    return data


@router.post("/workflow/tasks/{task_id}/stop")
async def stop_workflow_task(
    request: Request,
    task_id: str,
    payload: BffUserScopedRequest,
) -> Any:
    """代理中止正在运行的 Workflow 流式任务。"""
    api_key, client = _require_dify_key(request, "workflow")
    _, data = await client.request_json(
        "POST",
        f"/workflows/tasks/{task_id}/stop",
        api_key,
        json_body={"user": payload.user},
    )
    return data
