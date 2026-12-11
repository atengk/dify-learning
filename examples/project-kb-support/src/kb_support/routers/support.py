"""
访客门户 BFF 代理路由：鉴权、滑动窗口限流、人工接管互斥拦截与 SSE 流式透传。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

from collections.abc import AsyncIterator
import json
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse, StreamingResponse

from kb_support.auth import resolve_visitor_id, verify_visitor_auth
from kb_support.config import SupportSettings
from kb_support.models import (
    ConversationStatusResponse,
    SupportChatRequest,
    SupportStopTaskRequest,
)
from kb_support.proxy_client import DifySupportClient, SSE_RESPONSE_HEADERS
from kb_support.rate_limit import SlidingWindowRateLimiter
from kb_support.store import HandoffStore

router = APIRouter(
    prefix="/bff/support",
    tags=["SupportBFF"],
    dependencies=[Depends(verify_visitor_auth)],
)


def _get_settings(request: Request) -> SupportSettings:
    return request.app.state.settings


def _get_store(request: Request) -> HandoffStore:
    return request.app.state.store


def _get_limiter(request: Request) -> SlidingWindowRateLimiter:
    return request.app.state.rate_limiter


def _build_client(request: Request) -> DifySupportClient:
    settings = _get_settings(request)
    transport = getattr(request.app.state, "dify_transport", None)
    return DifySupportClient(settings=settings, transport=transport)


def _takeover_sse_stream(
    *,
    conversation_id: str,
    ticket_id: str,
    ticket_status: str,
    assigned_agent: str,
    answer: str,
) -> StreamingResponse:
    """人工接管期间构造轻量 SSE 事件响应，确保前端单一流式消费路径兼容。"""
    first_event = {
        "event": "human_takeover",
        "mode": "human_takeover",
        "conversation_id": conversation_id,
        "ticket_id": ticket_id,
        "ticket_status": ticket_status,
        "assigned_agent": assigned_agent,
        "answer": answer,
    }
    end_event = {
        "event": "message_end",
        "conversation_id": conversation_id,
        "metadata": {
            "takeover": True,
            "ticket_id": ticket_id,
            "ticket_status": ticket_status,
        },
    }
    frames = [
        f"data: {json.dumps(first_event, ensure_ascii=False)}\n\n".encode("utf-8"),
        f"data: {json.dumps(end_event, ensure_ascii=False)}\n\n".encode("utf-8"),
    ]

    async def _gen() -> AsyncIterator[bytes]:
        for frame in frames:
            yield frame

    return StreamingResponse(
        _gen(),
        status_code=status.HTTP_200_OK,
        media_type="text/event-stream",
        headers=SSE_RESPONSE_HEADERS,
    )


@router.get("/parameters")
async def get_support_parameters(request: Request) -> Any:
    """拉取 Dify 客服应用开场白与推荐问元信息。"""
    client = _build_client(request)
    return await client.request_json("GET", "/parameters")


@router.post("/chat")
async def support_chat(
    request: Request,
    payload: SupportChatRequest,
) -> Response:
    """
    访客发送客服消息入口：
    1. 执行按访客维度的滑动窗口限流；
    2. 检查会话是否处于人工接管期（open/claimed），接管期直接写入工单线程并阻断转发至 AI；
    3. 非接管期向 Dify Chatflow Service API 转发（streaming / blocking）。
    """
    visitor_id = resolve_visitor_id(request, payload.visitor_id)
    limiter = _get_limiter(request)
    decision = limiter.check_and_consume(visitor_id)
    if not decision.allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"访客请求过于频繁，请在 {decision.retry_after_seconds} 秒后重试",
            headers={
                "Retry-After": str(decision.retry_after_seconds),
                "X-RateLimit-Limit": str(decision.limit),
                "X-RateLimit-Remaining": "0",
            },
        )

    store = _get_store(request)
    conv_id = payload.conversation_id.strip()
    rate_headers = {
        "X-RateLimit-Limit": str(decision.limit),
        "X-RateLimit-Remaining": str(decision.remaining),
    }

    if conv_id:
        active_ticket = store.get_active_ticket_by_conversation(conv_id)
        if active_ticket is not None:
            updated_ticket = store.record_visitor_message_in_takeover(conv_id, payload.query)
            ticket_ref = updated_ticket or active_ticket
            agent_label = ticket_ref.assigned_agent or "待认领坐席"
            notice = (
                f"当前会话正由人工坐席接管处理（工单 {ticket_ref.ticket_id} · 状态 {ticket_ref.status} · 坐席 {agent_label}），"
                "您的补充消息已同步至工作台，AI 已暂停应答以免信息冲突。"
            )
            if payload.response_mode == "blocking":
                return JSONResponse(
                    status_code=status.HTTP_200_OK,
                    content={
                        "mode": "human_takeover",
                        "conversation_id": conv_id,
                        "ticket_id": ticket_ref.ticket_id,
                        "ticket_status": ticket_ref.status,
                        "assigned_agent": ticket_ref.assigned_agent,
                        "answer": notice,
                    },
                    headers=rate_headers,
                )
            stream_resp = _takeover_sse_stream(
                conversation_id=conv_id,
                ticket_id=ticket_ref.ticket_id,
                ticket_status=ticket_ref.status,
                assigned_agent=ticket_ref.assigned_agent,
                answer=notice,
            )
            for hdr_key, hdr_val in rate_headers.items():
                stream_resp.headers[hdr_key] = hdr_val
            return stream_resp

    client = _build_client(request)
    upstream_body: dict[str, Any] = {
        "inputs": payload.inputs,
        "query": payload.query,
        "response_mode": payload.response_mode,
        "user": visitor_id,
        "auto_generate_name": True,
    }
    if conv_id:
        upstream_body["conversation_id"] = conv_id

    if payload.response_mode == "streaming":
        stream_resp = await client.open_chat_stream(upstream_body)
        for hdr_key, hdr_val in rate_headers.items():
            stream_resp.headers[hdr_key] = hdr_val
        return stream_resp

    data = await client.request_json("POST", "/chat-messages", json_body=upstream_body)
    return JSONResponse(status_code=status.HTTP_200_OK, content=data, headers=rate_headers)


@router.get("/conversations/{conversation_id}/status", response_model=ConversationStatusResponse)
async def get_conversation_status(
    request: Request,
    conversation_id: str,
) -> ConversationStatusResponse:
    """查询指定会话当前处于 AI 自动模式还是人工坐席接管模式。"""
    store = _get_store(request)
    return store.get_conversation_status(conversation_id)


@router.get("/conversations/{conversation_id}/messages")
async def get_conversation_messages(
    request: Request,
    conversation_id: str,
    limit: int = Query(default=20, ge=1, le=100),
) -> Any:
    """代理拉取 Dify 会话历史消息（保证 data 字段空安全）。"""
    visitor_id = resolve_visitor_id(request)
    client = _build_client(request)
    payload = await client.request_json(
        "GET",
        "/messages",
        params={"conversation_id": conversation_id, "user": visitor_id, "limit": limit},
    )
    if isinstance(payload, dict) and payload.get("data") is None:
        normalized = dict(payload)
        normalized["data"] = []
        return normalized
    return payload


@router.post("/tasks/{task_id}/stop")
async def stop_support_task(
    request: Request,
    task_id: str,
    payload: SupportStopTaskRequest,
) -> Any:
    """主动中止正在流式生成的 Dify 客服任务。"""
    visitor_id = resolve_visitor_id(request, payload.visitor_id)
    client = _build_client(request)
    return await client.request_json(
        "POST",
        f"/chat-messages/{task_id}/stop",
        json_body={"user": visitor_id},
    )
