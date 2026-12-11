"""
人工转接工单与“人工接管暂停 AI / 结单交回 AI”互斥状态机内存仓库。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

from datetime import datetime, timezone
import threading

from kb_support.models import (
    ConversationStatusResponse,
    HandoffCallbackRequest,
    HandoffTicket,
    TicketMessage,
)


def _utc_now() -> str:
    """生成统一 ISO-8601 UTC 时间戳。"""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class TicketConflictError(ValueError):
    """工单状态流转非法（如对已结单工单再次认领或回复）时抛出。"""


class HandoffStore:
    """线程安全的人工客服工单与会话接管互斥状态存储。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._tickets: dict[str, HandoffTicket] = {}
        self._ticket_order: list[str] = []
        self._active_by_conversation: dict[str, str] = {}
        self._latest_by_conversation: dict[str, str] = {}
        self._ticket_seq = 1
        self._msg_seq = 1

    def reset(self) -> None:
        """清空全部转接工单与会话接管映射。"""
        with self._lock:
            self._tickets.clear()
            self._ticket_order.clear()
            self._active_by_conversation.clear()
            self._latest_by_conversation.clear()
            self._ticket_seq = 1
            self._msg_seq = 1

    def _next_message_id(self) -> str:
        msg_id = f"MSG-{self._msg_seq:05d}"
        self._msg_seq += 1
        return msg_id

    def create_or_get_active_ticket(
        self, payload: HandoffCallbackRequest
    ) -> tuple[HandoffTicket, bool, bool]:
        """
        创建人工转接工单；若同一会话已存在未结单工单（open/claimed），直接幂等复用避免重复刷单。

        Returns:
            `(ticket, created, deduplicated)` 三元组。
        """
        conv_id = payload.conversation_id.strip()
        now = _utc_now()

        with self._lock:
            existing_id = self._active_by_conversation.get(conv_id)
            if existing_id is not None and existing_id in self._tickets:
                existing = self._tickets[existing_id]
                return existing.model_copy(deep=True), False, True

            ticket_id = f"HTK-2026-{self._ticket_seq:04d}"
            self._ticket_seq += 1

            summary_text = payload.ai_summary.strip()
            init_content = (
                f"触发转接：{payload.reason.strip()}\n访客原问：{payload.user_query.strip()}"
            )
            if summary_text:
                init_content += f"\nAI 上下文摘要：{summary_text}"

            messages = [
                TicketMessage(
                    message_id=self._next_message_id(),
                    sender="system",
                    author="Dify 转接路由",
                    content=init_content,
                    created_at=now,
                )
            ]
            ticket = HandoffTicket(
                ticket_id=ticket_id,
                conversation_id=conv_id,
                visitor_id=payload.visitor_id.strip() or "visitor-default",
                status="open",
                priority=payload.priority,
                reason=payload.reason.strip(),
                user_query=payload.user_query.strip(),
                ai_summary=summary_text,
                assigned_agent="",
                created_at=now,
                updated_at=now,
                messages=messages,
            )
            self._tickets[ticket_id] = ticket
            self._ticket_order.append(ticket_id)
            self._active_by_conversation[conv_id] = ticket_id
            self._latest_by_conversation[conv_id] = ticket_id
            return ticket.model_copy(deep=True), True, False

    def list_tickets(self, status_filter: str = "") -> list[HandoffTicket]:
        """按可选状态过滤返回工单列表（倒序），无匹配返回空列表 []。"""
        target_status = status_filter.strip().lower()
        with self._lock:
            result: list[HandoffTicket] = []
            for ticket_id in reversed(self._ticket_order):
                ticket = self._tickets[ticket_id]
                if target_status and ticket.status != target_status:
                    continue
                result.append(ticket.model_copy(deep=True))
            return result

    def get_ticket(self, ticket_id: str) -> HandoffTicket | None:
        """按工单编号检索详情；未找到返回 None。"""
        with self._lock:
            ticket = self._tickets.get(ticket_id.strip())
            return ticket.model_copy(deep=True) if ticket is not None else None

    def get_active_ticket_by_conversation(self, conversation_id: str) -> HandoffTicket | None:
        """查询当前会话是否存在处于 open/claimed 的活跃工单；无则允许 AI 正常应答。"""
        conv_id = conversation_id.strip()
        if not conv_id:
            return None
        with self._lock:
            ticket_id = self._active_by_conversation.get(conv_id)
            if ticket_id is None:
                return None
            ticket = self._tickets.get(ticket_id)
            if ticket is None or ticket.status == "resolved":
                self._active_by_conversation.pop(conv_id, None)
                return None
            return ticket.model_copy(deep=True)

    def record_visitor_message_in_takeover(
        self, conversation_id: str, content: str
    ) -> HandoffTicket | None:
        """在人工接管期间将访客补充消息追加进活跃工单线程，跳过上游 AI。"""
        conv_id = conversation_id.strip()
        if not conv_id:
            return None
        now = _utc_now()
        with self._lock:
            ticket_id = self._active_by_conversation.get(conv_id)
            if ticket_id is None or ticket_id not in self._tickets:
                return None
            ticket = self._tickets[ticket_id]
            if ticket.status == "resolved":
                return None
            ticket.messages.append(
                TicketMessage(
                    message_id=self._next_message_id(),
                    sender="visitor",
                    author=ticket.visitor_id,
                    content=content.strip(),
                    created_at=now,
                )
            )
            ticket.updated_at = now
            return ticket.model_copy(deep=True)

    def claim_ticket(self, ticket_id: str, agent_name: str) -> HandoffTicket | None:
        """人工坐席认领待处理工单，状态流转为 claimed。"""
        now = _utc_now()
        clean_agent = agent_name.strip() or "星云坐席-01"
        with self._lock:
            ticket = self._tickets.get(ticket_id.strip())
            if ticket is None:
                return None
            if ticket.status == "resolved":
                raise TicketConflictError("已结单工单不可重新认领")
            ticket.status = "claimed"
            ticket.assigned_agent = clean_agent
            ticket.updated_at = now
            ticket.messages.append(
                TicketMessage(
                    message_id=self._next_message_id(),
                    sender="system",
                    author="坐席调度台",
                    content=f"人工坐席「{clean_agent}」已接管当前会话，AI 自动暂停回复。",
                    created_at=now,
                )
            )
            return ticket.model_copy(deep=True)

    def reply_ticket(
        self, ticket_id: str, agent_name: str, content: str, resolve: bool
    ) -> HandoffTicket | None:
        """人工坐席发送回复并可选置为 resolved 结单，交回控制权给 AI 对话流。"""
        now = _utc_now()
        clean_agent = agent_name.strip() or "星云坐席-01"
        clean_content = content.strip()
        if not clean_content and not resolve:
            raise TicketConflictError("未结单时回复内容不能为空")

        with self._lock:
            ticket = self._tickets.get(ticket_id.strip())
            if ticket is None:
                return None
            if ticket.status == "resolved":
                raise TicketConflictError("该工单已结单，不可重复回复")

            ticket.assigned_agent = clean_agent
            if clean_content:
                ticket.messages.append(
                    TicketMessage(
                        message_id=self._next_message_id(),
                        sender="agent",
                        author=clean_agent,
                        content=clean_content,
                        created_at=now,
                    )
                )

            if resolve:
                ticket.status = "resolved"
                self._active_by_conversation.pop(ticket.conversation_id, None)
                ticket.messages.append(
                    TicketMessage(
                        message_id=self._next_message_id(),
                        sender="system",
                        author="坐席调度台",
                        content=f"工单已由「{clean_agent}」确认结单，后续访客提问将交回 AI 智能客服响应。",
                        created_at=now,
                    )
                )
            else:
                ticket.status = "claimed"

            ticket.updated_at = now
            return ticket.model_copy(deep=True)

    def get_conversation_status(self, conversation_id: str) -> ConversationStatusResponse:
        """查询指定会话的接管状态及最近关联工单消息列表。"""
        conv_id = conversation_id.strip()
        with self._lock:
            active_id = self._active_by_conversation.get(conv_id)
            if active_id is not None and active_id in self._tickets:
                ticket = self._tickets[active_id]
                return ConversationStatusResponse(
                    conversation_id=conv_id,
                    mode="human_takeover",
                    active_ticket_id=ticket.ticket_id,
                    ticket_status=ticket.status,
                    assigned_agent=ticket.assigned_agent,
                    messages=[msg.model_copy(deep=True) for msg in ticket.messages],
                )

            latest_id = self._latest_by_conversation.get(conv_id)
            if latest_id is not None and latest_id in self._tickets:
                latest = self._tickets[latest_id]
                return ConversationStatusResponse(
                    conversation_id=conv_id,
                    mode="ai",
                    active_ticket_id=None,
                    ticket_status=latest.status,
                    assigned_agent=latest.assigned_agent,
                    messages=[msg.model_copy(deep=True) for msg in latest.messages],
                )

            return ConversationStatusResponse(
                conversation_id=conv_id,
                mode="ai",
                active_ticket_id=None,
                ticket_status=None,
                assigned_agent="",
                messages=[],
            )
