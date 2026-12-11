"""
Stage 5 Phase C4 Service API BFF 代理契约测试（基于 FastAPI TestClient 与 httpx.MockTransport）。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

from collections.abc import AsyncIterator
import json
from typing import Any

from fastapi.testclient import TestClient
import httpx
import pytest

from nebulaops_api.app import create_app
from nebulaops_api.config import ApiSettings

TEST_NEBULA_KEY = "test-nebulaops-token"
TEST_CHATFLOW_KEY = "app-mock-chatflow-key"
TEST_WORKFLOW_KEY = "app-mock-workflow-key"
TEST_BFF_CLIENT_TOKEN = "test-bff-client-token"


class ChunkedByteStream(httpx.AsyncByteStream):
    """模拟上游 Dify 分片推送 SSE 字节流的异步字节流实现。"""

    def __init__(self, chunks: list[bytes]) -> None:
        self._chunks = chunks

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self._chunks:
            yield chunk


class RecordingDifyMock:
    """记录经由 BFF 转发至上游 Dify 的请求并按路径返回可控契约响应。"""

    def __init__(self, *, timeout_on_path: str | None = None, error_status: int | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self._timeout_on_path = timeout_on_path
        self._error_status = error_status
        self.transport = httpx.MockTransport(self.handle_async)

    async def handle_async(self, request: httpx.Request) -> httpx.Response:
        raw_body = request.content.decode("utf-8") if request.content else ""
        parsed_body: Any = json.loads(raw_body) if raw_body else None
        self.calls.append(
            {
                "method": request.method,
                "path": request.url.path,
                "query": dict(request.url.params),
                "auth": request.headers.get("Authorization"),
                "body": parsed_body,
            }
        )

        if self._timeout_on_path and request.url.path.endswith(self._timeout_on_path):
            raise httpx.ReadTimeout("simulated upstream read timeout", request=request)

        if self._error_status is not None:
            return httpx.Response(
                status_code=self._error_status,
                json={"code": "upstream_error", "message": "Dify 服务异常"},
            )

        path = request.url.path
        if path == "/v1/parameters":
            return httpx.Response(
                200,
                json={
                    "opening_statement": "欢迎使用星云智算智能问答",
                    "suggested_questions": ["70B 显卡怎么配置？"],
                    "user_input_form": [],
                },
            )

        if path == "/v1/chat-messages":
            if isinstance(parsed_body, dict) and parsed_body.get("response_mode") == "blocking":
                return httpx.Response(
                    200,
                    json={
                        "event": "message",
                        "task_id": "task-chat-blocking-1",
                        "message_id": "msg-1",
                        "conversation_id": "conv-1",
                        "answer": "阻塞模式答复成功",
                    },
                )

            sse_payload = (
                "event: ping\n\n"
                + 'data: {"event":"message","task_id":"task-chat-1","conversation_id":"conv-1","message_id":"msg-1","answer":"星云"}\n\n'
                + 'data: {"event":"message","task_id":"task-chat-1","conversation_id":"conv-1","message_id":"msg-1","answer":"智算"}\n\n'
                + 'data: {"event":"message_end","task_id":"task-chat-1","conversation_id":"conv-1","message_id":"msg-1","metadata":{"usage":{"total_tokens":42}}}\n\n'
            ).encode("utf-8")
            # 故意在多字节中文 UTF-8 边界处切分字节流，验证零缓冲原始透传
            split_idx = len(sse_payload) // 2
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                stream=ChunkedByteStream([sse_payload[:split_idx], sse_payload[split_idx:]]),
            )

        if path.endswith("/stop") and path.startswith("/v1/chat-messages/"):
            return httpx.Response(200, json={"result": "success"})

        if path == "/v1/conversations" and request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "limit": 20,
                    "has_more": False,
                    "data": [
                        {
                            "id": "conv-1",
                            "name": "GPU 选型咨询",
                            "status": "normal",
                            "created_at": 1765400000,
                        }
                    ],
                },
            )

        if path.startswith("/v1/conversations/") and path.endswith("/name"):
            return httpx.Response(200, json={"id": "conv-1", "name": "已重命名会话"})

        if path.startswith("/v1/conversations/") and request.method == "DELETE":
            return httpx.Response(204)

        if path == "/v1/messages" and request.method == "GET":
            return httpx.Response(200, json={"limit": 20, "has_more": False, "data": None})

        if path == "/v1/workflows/run":
            if isinstance(parsed_body, dict) and parsed_body.get("response_mode") == "blocking":
                return httpx.Response(
                    200,
                    json={
                        "workflow_run_id": "wfr-blocking-1",
                        "task_id": "task-wf-blocking-1",
                        "data": {"status": "succeeded", "outputs": {"summary": "P1 告警完成分级"}},
                    },
                )

            wf_sse = (
                b'data: {"event":"workflow_started","task_id":"task-wf-1","workflow_run_id":"wfr-1"}\n\n'
                b'data: {"event":"node_started","task_id":"task-wf-1","data":{"node_id":"n1","title":"Code"}}\n\n'
                b'data: {"event":"workflow_finished","task_id":"task-wf-1","data":{"status":"succeeded","outputs":{"report":"ok"}}}\n\n'
            )
            return httpx.Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                stream=ChunkedByteStream([wf_sse]),
            )

        if path.startswith("/v1/workflows/tasks/") and path.endswith("/stop"):
            return httpx.Response(200, json={"result": "success"})

        return httpx.Response(404, json={"message": f"Unhandled mock path: {path}"})


def _make_settings(**overrides: Any) -> ApiSettings:
    base = ApiSettings(
        host="127.0.0.1",
        port=8080,
        public_base_url="https://nebulaops-api.example.com",
        api_key=TEST_NEBULA_KEY,
        dify_base_url="https://dify.example.com/v1",
        dify_chatflow_api_key=TEST_CHATFLOW_KEY,
        dify_workflow_api_key=TEST_WORKFLOW_KEY,
    )
    values = {
        "host": base.host,
        "port": base.port,
        "public_base_url": base.public_base_url,
        "api_key": base.api_key,
        "header_auth_name": base.header_auth_name,
        "query_auth_param": base.query_auth_param,
        "dify_base_url": base.dify_base_url,
        "dify_chatflow_api_key": base.dify_chatflow_api_key,
        "dify_workflow_api_key": base.dify_workflow_api_key,
        "bff_client_token": base.bff_client_token,
        "cors_origins": base.cors_origins,
        "dify_proxy_timeout_seconds": base.dify_proxy_timeout_seconds,
    }
    values.update(overrides)
    return ApiSettings(**values)


def test_unconfigured_dify_keys_fail_closed_with_503_without_breaking_stage4() -> None:
    """未配置 Dify app-* 密钥时仅对代理接口快速失败返回 503，Stage 4 原有端点不受影响。"""
    app = create_app(_make_settings(dify_chatflow_api_key="", dify_workflow_api_key=""))
    client = TestClient(app)

    assert client.get("/healthz").status_code == 200
    assert client.get("/api/v1/services", headers={"X-Nebula-Key": TEST_NEBULA_KEY}).status_code == 200

    chat_resp = client.get("/bff/v1/chatflow/parameters")
    assert chat_resp.status_code == 503
    assert "DIFY_CHATFLOW_API_KEY" in chat_resp.json()["detail"]

    wf_resp = client.post("/bff/v1/workflow/run", json={"inputs": {}, "response_mode": "blocking"})
    assert wf_resp.status_code == 503
    assert "DIFY_WORKFLOW_API_KEY" in wf_resp.json()["detail"]


def test_bff_client_token_enforces_401_and_403_when_configured() -> None:
    """配置 NEBULAOPS_BFF_CLIENT_TOKEN 后，缺省返回 401、错牌或非法方案返回 403。"""
    mock = RecordingDifyMock()
    app = create_app(_make_settings(bff_client_token=TEST_BFF_CLIENT_TOKEN), dify_transport=mock.transport)
    client = TestClient(app)

    assert client.get("/bff/v1/chatflow/parameters").status_code == 401
    assert client.get("/bff/v1/chatflow/parameters", headers={"X-BFF-Token": "  "}).status_code == 401
    assert client.get("/bff/v1/chatflow/parameters", headers={"X-BFF-Token": "wrong"}).status_code == 403
    assert (
        client.get("/bff/v1/chatflow/parameters", headers={"Authorization": "Basic abc"}).status_code == 403
    )

    ok_header = client.get("/bff/v1/chatflow/parameters", headers={"X-BFF-Token": TEST_BFF_CLIENT_TOKEN})
    assert ok_header.status_code == 200
    assert mock.calls[0]["auth"] == f"Bearer {TEST_CHATFLOW_KEY}"

    ok_bearer = client.get(
        "/bff/v1/chatflow/parameters",
        headers={"Authorization": f"Bearer {TEST_BFF_CLIENT_TOKEN}"},
    )
    assert ok_bearer.status_code == 200


def test_chatflow_sse_streaming_and_blocking_proxy() -> None:
    """Chatflow 代理应完整透传 SSE 心跳与分块数据并禁用缓存缓冲，同时支持阻塞模式。"""
    mock = RecordingDifyMock()
    app = create_app(_make_settings(), dify_transport=mock.transport)
    client = TestClient(app)

    with client.stream(
        "POST",
        "/bff/v1/chatflow/messages",
        json={"query": "70B 怎么选型", "response_mode": "streaming", "user": "ops-tester"},
    ) as stream_resp:
        assert stream_resp.status_code == 200
        assert stream_resp.headers["content-type"].startswith("text/event-stream")
        assert stream_resp.headers["cache-control"] == "no-cache"
        assert stream_resp.headers["x-accel-buffering"] == "no"
        body_text = stream_resp.read().decode("utf-8")

    assert "event: ping\n\n" in body_text
    assert '"answer":"星云"' in body_text
    assert '"event":"message_end"' in body_text
    assert mock.calls[0]["auth"] == f"Bearer {TEST_CHATFLOW_KEY}"
    assert mock.calls[0]["body"]["user"] == "ops-tester"

    blocking_resp = client.post(
        "/bff/v1/chatflow/messages",
        json={"query": "hi", "response_mode": "blocking", "conversation_id": "conv-1"},
    )
    assert blocking_resp.status_code == 200
    assert blocking_resp.json()["answer"] == "阻塞模式答复成功"


def test_chatflow_stop_conversations_and_null_safe_history() -> None:
    """验证任务中止、会话列表/重命名/删除及历史消息列表空安全规约。"""
    mock = RecordingDifyMock()
    app = create_app(_make_settings(), dify_transport=mock.transport)
    client = TestClient(app)

    stop_resp = client.post("/bff/v1/chatflow/tasks/task-chat-1/stop", json={"user": "ops-tester"})
    assert stop_resp.status_code == 200
    assert stop_resp.json() == {"result": "success"}

    conv_resp = client.get("/bff/v1/chatflow/conversations", params={"user": "ops-tester", "limit": 10})
    assert conv_resp.status_code == 200
    assert len(conv_resp.json()["data"]) == 1

    rename_resp = client.post(
        "/bff/v1/chatflow/conversations/conv-1/name",
        json={"name": "已重命名会话", "user": "ops-tester"},
    )
    assert rename_resp.status_code == 200

    history_resp = client.get(
        "/bff/v1/chatflow/history",
        params={"conversation_id": "conv-1", "user": "ops-tester"},
    )
    assert history_resp.status_code == 200
    assert history_resp.json()["data"] == []

    del_resp = client.delete("/bff/v1/chatflow/conversations/conv-1", params={"user": "ops-tester"})
    assert del_resp.status_code == 204
    delete_call = next(c for c in mock.calls if c["method"] == "DELETE")
    assert delete_call["body"] == {"user": "ops-tester"}


def test_workflow_streaming_blocking_and_stop() -> None:
    """验证 Workflow streaming 节点流、blocking JSON 与停止接口使用 Workflow 密钥。"""
    mock = RecordingDifyMock()
    app = create_app(_make_settings(), dify_transport=mock.transport)
    client = TestClient(app)

    with client.stream(
        "POST",
        "/bff/v1/workflow/run",
        json={"inputs": {"ticket_text": "[P1] API 502", "priority_hint": "P1"}, "response_mode": "streaming"},
    ) as stream_resp:
        assert stream_resp.status_code == 200
        text = stream_resp.read().decode("utf-8")
    assert '"event":"workflow_started"' in text
    assert '"event":"workflow_finished"' in text
    assert mock.calls[0]["auth"] == f"Bearer {TEST_WORKFLOW_KEY}"

    blocking = client.post(
        "/bff/v1/workflow/run",
        json={"inputs": {"ticket_text": "test", "priority_hint": "P2"}, "response_mode": "blocking"},
    )
    assert blocking.status_code == 200
    assert blocking.json()["data"]["status"] == "succeeded"

    stop_wf = client.post("/bff/v1/workflow/tasks/task-wf-1/stop", json={"user": "ops-tester"})
    assert stop_wf.status_code == 200


def test_upstream_errors_and_timeouts_map_cleanly_and_openapi_stays_pure() -> None:
    """上游错误状态码透传、超时返回 504，且 Stage 4 OpenAPI Schema 不受 BFF 路由污染。"""
    timeout_mock = RecordingDifyMock(timeout_on_path="/chat-messages")
    timeout_app = create_app(_make_settings(), dify_transport=timeout_mock.transport)
    timeout_client = TestClient(timeout_app)
    resp_504 = timeout_client.post(
        "/bff/v1/chatflow/messages",
        json={"query": "timeout", "response_mode": "streaming"},
    )
    assert resp_504.status_code == 504

    err_mock = RecordingDifyMock(error_status=429)
    err_app = create_app(_make_settings(), dify_transport=err_mock.transport)
    err_client = TestClient(err_app)
    resp_429 = err_client.post(
        "/bff/v1/chatflow/messages",
        json={"query": "rate limit", "response_mode": "streaming"},
    )
    assert resp_429.status_code == 429
    assert resp_429.json()["detail"] == "Dify 服务异常"

    schema = err_app.openapi()
    assert all(not path.startswith("/bff/") for path in schema["paths"])
    operation_count = sum(
        1
        for item in schema["paths"].values()
        for method in item
        if method in {"get", "post", "put", "delete", "patch"}
    )
    assert operation_count == 10
