"""
人工转接回调与坐席工作台管理路由。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status

from kb_support.auth import verify_agent_auth, verify_handoff_auth
from kb_support.models import (
    AgentClaimRequest,
    AgentReplyRequest,
    HandoffCallbackRequest,
    HandoffCreateResponse,
    HandoffTicket,
    TicketListResponse,
)
from kb_support.rate_limit import SlidingWindowRateLimiter
from kb_support.store import HandoffStore, TicketConflictError

router = APIRouter(prefix="/api/handoff", tags=["HandoffDesk"])


def _get_store(request: Request) -> HandoffStore:
    return request.app.state.store


def _get_limiter(request: Request) -> SlidingWindowRateLimiter:
    return request.app.state.rate_limiter


@router.post(
    "/tickets",
    response_model=HandoffCreateResponse,
    dependencies=[Depends(verify_handoff_auth)],
)
def create_handoff_ticket(
    request: Request,
    response: Response,
    payload: HandoffCallbackRequest,
) -> HandoffCreateResponse:
    """
    接收 Dify Chatflow HTTP Request 节点的人工转接回调：
    - 若同一 conversation_id 存在未结单工单，则幂等复用并返回 HTTP 200；
    - 否则新建 open 状态工单并返回 HTTP 201。
    """
    store = _get_store(request)
    ticket, created, deduplicated = store.create_or_get_active_ticket(payload)
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    return HandoffCreateResponse(created=created, deduplicated=deduplicated, ticket=ticket)


@router.get(
    "/tickets",
    response_model=TicketListResponse,
    dependencies=[Depends(verify_agent_auth)],
)
def list_handoff_tickets(
    request: Request,
    status_filter: str = Query(default="", alias="status", description="按工单状态筛选：open/claimed/resolved"),
) -> TicketListResponse:
    """查询人工坐席待处理与历史工单队列（空队列返回 []）。"""
    store = _get_store(request)
    items = store.list_tickets(status_filter=status_filter)
    return TicketListResponse(total=len(items), items=items)


@router.get(
    "/tickets/{ticket_id}",
    response_model=HandoffTicket,
    dependencies=[Depends(verify_agent_auth)],
)
def get_handoff_ticket(request: Request, ticket_id: str) -> HandoffTicket:
    """查询单个工单详情与会话消息线程。"""
    store = _get_store(request)
    ticket = store.get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"工单 {ticket_id} 不存在")
    return ticket


@router.post(
    "/tickets/{ticket_id}/claim",
    response_model=HandoffTicket,
    dependencies=[Depends(verify_agent_auth)],
)
def claim_handoff_ticket(
    request: Request,
    ticket_id: str,
    payload: AgentClaimRequest,
) -> HandoffTicket:
    """人工坐席认领接管工单。"""
    store = _get_store(request)
    try:
        ticket = store.claim_ticket(ticket_id, payload.agent_name)
    except TicketConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"工单 {ticket_id} 不存在")
    return ticket


@router.post(
    "/tickets/{ticket_id}/reply",
    response_model=HandoffTicket,
    dependencies=[Depends(verify_agent_auth)],
)
def reply_handoff_ticket(
    request: Request,
    ticket_id: str,
    payload: AgentReplyRequest,
) -> HandoffTicket:
    """人工坐席回复访客消息，并可在 resolve=true 时结单交回 AI 对话流。"""
    store = _get_store(request)
    try:
        ticket = store.reply_ticket(
            ticket_id,
            agent_name=payload.agent_name,
            content=payload.content,
            resolve=payload.resolve,
        )
    except TicketConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if ticket is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"工单 {ticket_id} 不存在")
    return ticket


@router.post(
    "/reset",
    dependencies=[Depends(verify_agent_auth)],
)
def reset_handoff_state(request: Request) -> dict[str, str]:
    """重置内存工单队列与滑动窗口限流桶（用于可重复演示）。"""
    _get_store(request).reset()
    _get_limiter(request).reset()
    return {"status": "reset_ok"}
