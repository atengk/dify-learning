"""
智能客服网关与人工坐席工作台 Pydantic v2 请求/响应模型定义。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

from typing import Any, Literal
from pydantic import BaseModel, Field


class SupportChatRequest(BaseModel):
    """访客发起对话的请求载荷（严禁由前端传入 app-* 密钥）。"""

    query: str = Field(..., min_length=1, max_length=4000, description="访客提问正文")
    conversation_id: str = Field(default="", description="多轮会话标识；首次对话留空")
    visitor_id: str = Field(default="", description="访客终端标识，用于隔离用户上下文与限流")
    response_mode: Literal["streaming", "blocking"] = Field(
        default="streaming",
        description="响应模式：streaming（SSE 流式）或 blocking（阻塞 JSON）",
    )
    inputs: dict[str, Any] = Field(default_factory=dict, description="可选 Start 节点自定义变量")


class SupportStopTaskRequest(BaseModel):
    """访客主动停止流式生成的请求载荷。"""

    visitor_id: str = Field(default="", description="访客终端标识")


class HandoffCallbackRequest(BaseModel):
    """Dify Chatflow HTTP Request 节点发起人工转接回调的 JSON 载荷。"""

    conversation_id: str = Field(..., min_length=1, max_length=128, description="Dify 会话 ID")
    visitor_id: str = Field(default="visitor-default", description="访客终端标识")
    user_query: str = Field(..., min_length=1, max_length=4000, description="触发转人工时的用户原问")
    reason: str = Field(default="用户请求人工客服", max_length=500, description="触发转人工原因说明")
    ai_summary: str = Field(default="", max_length=2000, description="转接前 AI 生成的上下文摘要")
    priority: Literal["normal", "high", "urgent"] = Field(
        default="normal",
        description="工单紧急程度",
    )


class TicketMessage(BaseModel):
    """工单及人工接管期间的对话消息记录。"""

    message_id: str
    sender: Literal["system", "visitor", "agent"]
    author: str
    content: str
    created_at: str


class HandoffTicket(BaseModel):
    """人工客服转接工单完整实体。"""

    ticket_id: str
    conversation_id: str
    visitor_id: str
    status: Literal["open", "claimed", "resolved"]
    priority: Literal["normal", "high", "urgent"]
    reason: str
    user_query: str
    ai_summary: str
    assigned_agent: str
    created_at: str
    updated_at: str
    messages: list[TicketMessage] = Field(default_factory=list)


class HandoffCreateResponse(BaseModel):
    """人工转接回调创建或幂等复用响应。"""

    created: bool
    deduplicated: bool
    ticket: HandoffTicket


class TicketListResponse(BaseModel):
    """工单队列查询响应，遵循集合空安全契约。"""

    total: int
    items: list[HandoffTicket] = Field(default_factory=list)


class AgentClaimRequest(BaseModel):
    """坐席认领工单请求。"""

    agent_name: str = Field(default="星云坐席-01", min_length=1, max_length=64)


class AgentReplyRequest(BaseModel):
    """坐席回复并可选结单交回 AI 请求。"""

    agent_name: str = Field(default="星云坐席-01", min_length=1, max_length=64)
    content: str = Field(default="", max_length=4000, description="回复访客的消息正文")
    resolve: bool = Field(default=False, description="为 true 时同时结单并恢复由 AI 对话流接管")


class ConversationStatusResponse(BaseModel):
    """当前会话的人工接管状态与接管线程消息快照。"""

    conversation_id: str
    mode: Literal["ai", "human_takeover"]
    active_ticket_id: str | None = None
    ticket_status: Literal["open", "claimed", "resolved"] | None = None
    assigned_agent: str = ""
    messages: list[TicketMessage] = Field(default_factory=list)
