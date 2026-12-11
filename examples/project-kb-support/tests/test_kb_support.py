"""
Stage 5 项目一（05-05）智能客服 BFF 网关、限流与人工接管状态机契约测试。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

from collections.abc import AsyncIterator
import json
from typing import Any

from fastapi.testclient import TestClient
import httpx

from kb_support.app import create_app
from kb_support.config import SupportSettings

TEST_VISITOR_TOKEN = "test-visitor-token"
TEST_HANDOFF_SECRET = "test-handoff-secret"
TEST_AGENT_TOKEN = "test-agent-token"
TEST_DIFY_SUPPORT_KEY = "app-mock-kb-support-key"


class _ChunkedSseStream(httpx.AsyncByteStream):
    """按字节切分模拟上游 Dify SSE 响应流，校验跨边界 UTF-8 透传。"""

    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self._chunks:
            yield chunk


class _RecordingDifyMock:
    """记录到达上游 Dify 的请求载荷与鉴权头并返回可控模拟响应。"""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.transport = httpx.MockTransport(self.handle_async)

    async def handle_async(self, request: httpx.Request) -> httpx.Response:
        raw_body = request.content.decode("utf-8") if request.content else ""
        parsed_body: Any = json.loads(raw_body) if raw_body else None
        self.calls.append(
            {
                "method": request.method,
                "path": request.url.path,
                "auth": request.headers.get("Authorization"),
                "body": parsed_body,
            }
        )

        if request.url.path == "/v1/parameters":
            return httpx.Response(200, json={"opening_statement": "欢迎咨询星云智算客服"})

        if request.url.path == "/v1/chat-messages":
            if isinstance(parsed_body, dict) and parsed_body.get("response_mode") == "blocking":
                return httpx.Response(
                    200,
                    json={
                        "event": "message",
                        "conversation_id": parsed_body.get("conversation_id") or "conv-kb-001",
                        "message_id": "msg-block-1",
                        "answer": "已交回 AI 继续为您处理",
                    },
                )

            payload = (
                "event: ping\n\n"
                + 'data: {"event":"message","task_id":"task-1","conversation_id":"conv-kb-001","message_id":"msg-1","answer":"星云"}\n\n'
                + 'data: {"event":"message","task_id":"task-1","conversation_id":"conv-kb-001","message_id":"msg-1","answer":"客服"}\n\n'
                + 'data: {"event":"message_end","task_id":"task-1","conversation_id":"conv-kb-001","message_id":"msg-1","metadata":{}}\n\n'
            ).encode("utf-8")
            mid = len(payload) // 2
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                stream=_ChunkedSseStream([payload[:mid], payload[mid:]]),
            )

        if request.url.path == "/v1/messages":
            return httpx.Response(200, json={"data": None, "has_more": False})

        return httpx.Response(404, json={"message": "not found"})


class _FakeClock:
    """可控单调时钟替身，用于确定性测试滑动窗口限流。"""

    def __init__(self, now: float = 100.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _build_settings(**overrides: Any) -> SupportSettings:
    defaults: dict[str, Any] = {
        "visitor_token": TEST_VISITOR_TOKEN,
        "handoff_secret": TEST_HANDOFF_SECRET,
        "agent_token": TEST_AGENT_TOKEN,
        "dify_base_url": "https://dify.example.test/v1",
        "dify_support_api_key": TEST_DIFY_SUPPORT_KEY,
        "rate_limit_max_requests": 10,
        "rate_limit_window_seconds": 60,
    }
    defaults.update(overrides)
    return SupportSettings(**defaults)


def test_workbench_and_healthz_expose_no_secrets() -> None:
    dify_mock = _RecordingDifyMock()
    client = TestClient(create_app(settings=_build_settings(), dify_transport=dify_mock.transport))

    root_resp = client.get("/")
    assert root_resp.status_code == 200
    assert "NebulaOps" in root_resp.text
    assert TEST_DIFY_SUPPORT_KEY not in root_resp.text

    health_resp = client.get("/healthz")
    assert health_resp.status_code == 200
    assert health_resp.json()["dify_configured"] is True
    assert TEST_DIFY_SUPPORT_KEY not in health_resp.text


def test_visitor_auth_and_fail_closed_when_unconfigured() -> None:
    dify_mock = _RecordingDifyMock()

    unconfigured = TestClient(
        create_app(settings=_build_settings(visitor_token=""), dify_transport=dify_mock.transport)
    )
    assert unconfigured.get("/bff/support/parameters").status_code == 503

    client = TestClient(create_app(settings=_build_settings(), dify_transport=dify_mock.transport))
    assert client.get("/bff/support/parameters").status_code == 401
    assert (
        client.get("/bff/support/parameters", headers={"X-Visitor-Token": "wrong"}).status_code
        == 403
    )
    assert (
        client.get(
            "/bff/support/parameters",
            headers={"Authorization": "Basic abc"},
        ).status_code
        == 403
    )
    ok_resp = client.get(
        "/bff/support/parameters",
        headers={"X-Visitor-Token": TEST_VISITOR_TOKEN},
    )
    assert ok_resp.status_code == 200
    assert dify_mock.calls[0]["auth"] == f"Bearer {TEST_DIFY_SUPPORT_KEY}"


def test_sliding_window_rate_limit_and_missing_dify_key_503() -> None:
    dify_mock = _RecordingDifyMock()
    clock = _FakeClock(1000.0)

    no_dify_key_client = TestClient(
        create_app(
            settings=_build_settings(dify_support_api_key=""),
            dify_transport=dify_mock.transport,
            clock=clock,
        )
    )
    missing_key_resp = no_dify_key_client.post(
        "/bff/support/chat",
        headers={"X-Visitor-Token": TEST_VISITOR_TOKEN, "X-Visitor-Id": "v-1"},
        json={"query": "hello", "response_mode": "blocking"},
    )
    assert missing_key_resp.status_code == 503
    assert len(dify_mock.calls) == 0

    limited_client = TestClient(
        create_app(
            settings=_build_settings(rate_limit_max_requests=2, rate_limit_window_seconds=60),
            dify_transport=dify_mock.transport,
            clock=clock,
        )
    )
    headers_v1 = {"X-Visitor-Token": TEST_VISITOR_TOKEN, "X-Visitor-Id": "v-limit-1"}
    r1 = limited_client.post("/bff/support/chat", headers=headers_v1, json={"query": "q1"})
    assert r1.status_code == 200
    assert r1.headers["X-RateLimit-Remaining"] == "1"
    assert r1.headers["X-Accel-Buffering"] == "no"
    assert "星云" in r1.text and "客服" in r1.text

    r2 = limited_client.post(
        "/bff/support/chat",
        headers=headers_v1,
        json={"query": "q2", "response_mode": "blocking"},
    )
    assert r2.status_code == 200
    assert r2.headers["X-RateLimit-Remaining"] == "0"

    r3 = limited_client.post("/bff/support/chat", headers=headers_v1, json={"query": "q3"})
    assert r3.status_code == 429
    assert int(r3.headers["Retry-After"]) >= 1

    # 独立访客标识享有独立滑动窗口配额
    r_other = limited_client.post(
        "/bff/support/chat",
        headers={"X-Visitor-Token": TEST_VISITOR_TOKEN, "X-Visitor-Id": "v-limit-2"},
        json={"query": "q-other", "response_mode": "blocking"},
    )
    assert r_other.status_code == 200

    # 推进时间超过窗口长度后恢复可用
    clock.advance(61.0)
    r4 = limited_client.post(
        "/bff/support/chat",
        headers=headers_v1,
        json={"query": "q4", "response_mode": "blocking"},
    )
    assert r4.status_code == 200


def test_handoff_callback_dedup_and_human_takeover_state_machine() -> None:
    dify_mock = _RecordingDifyMock()
    client = TestClient(create_app(settings=_build_settings(), dify_transport=dify_mock.transport))

    # 空工单队列返回 []
    empty_resp = client.get("/api/handoff/tickets", headers={"X-Agent-Token": TEST_AGENT_TOKEN})
    assert empty_resp.status_code == 200
    assert empty_resp.json() == {"total": 0, "items": []}

    # 转接回调鉴权拦截
    callback_body = {
        "conversation_id": "conv-kb-001",
        "visitor_id": "visitor-001",
        "user_query": "帮我转接人工客服",
        "reason": "用户显式请求人工支持",
        "ai_summary": "客户咨询私有化算力节点扩容报价",
        "priority": "high",
    }
    assert client.post("/api/handoff/tickets", json=callback_body).status_code == 401
    assert (
        client.post(
            "/api/handoff/tickets",
            headers={"X-Handoff-Secret": "invalid"},
            json=callback_body,
        ).status_code
        == 403
    )

    # 首次转接创建工单，同会话重复回调幂等复用
    c1 = client.post(
        "/api/handoff/tickets",
        headers={"X-Handoff-Secret": TEST_HANDOFF_SECRET},
        json=callback_body,
    )
    assert c1.status_code == 201
    c1_json = c1.json()
    assert c1_json["created"] is True
    assert c1_json["deduplicated"] is False
    ticket_id = c1_json["ticket"]["ticket_id"]

    c2 = client.post(
        "/api/handoff/tickets",
        headers={"X-Handoff-Secret": TEST_HANDOFF_SECRET},
        json=callback_body,
    )
    assert c2.status_code == 200
    assert c2.json()["created"] is False
    assert c2.json()["deduplicated"] is True
    assert c2.json()["ticket"]["ticket_id"] == ticket_id

    # 人工接管期间（open / claimed），访客消息不再转发上游 Dify
    calls_before_takeover = len(dify_mock.calls)
    takeover_stream = client.post(
        "/bff/support/chat",
        headers={"X-Visitor-Token": TEST_VISITOR_TOKEN, "X-Visitor-Id": "visitor-001"},
        json={"query": "补充说明：我需要紧急开通测试集群", "conversation_id": "conv-kb-001"},
    )
    assert takeover_stream.status_code == 200
    assert "human_takeover" in takeover_stream.text
    assert len(dify_mock.calls) == calls_before_takeover

    # 坐席认领并回复（未结单前仍保持接管）
    claim_resp = client.post(
        f"/api/handoff/tickets/{ticket_id}/claim",
        headers={"X-Agent-Token": TEST_AGENT_TOKEN},
        json={"agent_name": "坐席小李"},
    )
    assert claim_resp.status_code == 200
    assert claim_resp.json()["status"] == "claimed"

    reply_resp = client.post(
        f"/api/handoff/tickets/{ticket_id}/reply",
        headers={"X-Agent-Token": TEST_AGENT_TOKEN},
        json={"agent_name": "坐席小李", "content": "已为您锁定测试配额，请查收", "resolve": False},
    )
    assert reply_resp.status_code == 200
    assert reply_resp.json()["status"] == "claimed"

    status_resp = client.get(
        "/bff/support/conversations/conv-kb-001/status",
        headers={"X-Visitor-Token": TEST_VISITOR_TOKEN},
    )
    assert status_resp.status_code == 200
    assert status_resp.json()["mode"] == "human_takeover"
    assert any(
        msg["sender"] == "agent" and "锁定测试配额" in msg["content"]
        for msg in status_resp.json()["messages"]
    )

    # 结单交回 AI
    resolve_resp = client.post(
        f"/api/handoff/tickets/{ticket_id}/reply",
        headers={"X-Agent-Token": TEST_AGENT_TOKEN},
        json={"agent_name": "坐席小李", "content": "处理完毕，交回 AI", "resolve": True},
    )
    assert resolve_resp.status_code == 200
    assert resolve_resp.json()["status"] == "resolved"

    # 已结单工单再次认领或回复触发 409
    assert (
        client.post(
            f"/api/handoff/tickets/{ticket_id}/claim",
            headers={"X-Agent-Token": TEST_AGENT_TOKEN},
            json={"agent_name": "坐席小李"},
        ).status_code
        == 409
    )

    # 结单后访客新消息恢复由 Dify Chatflow 应答
    status_after = client.get(
        "/bff/support/conversations/conv-kb-001/status",
        headers={"X-Visitor-Token": TEST_VISITOR_TOKEN},
    )
    assert status_after.status_code == 200
    assert status_after.json()["mode"] == "ai"

    resumed_chat = client.post(
        "/bff/support/chat",
        headers={"X-Visitor-Token": TEST_VISITOR_TOKEN, "X-Visitor-Id": "visitor-001"},
        json={
            "query": "谢谢，继续请问售后 SLA 规定",
            "conversation_id": "conv-kb-001",
            "response_mode": "blocking",
        },
    )
    assert resumed_chat.status_code == 200
    assert resumed_chat.json()["answer"] == "已交回 AI 继续为您处理"
    assert len(dify_mock.calls) == calls_before_takeover + 1
