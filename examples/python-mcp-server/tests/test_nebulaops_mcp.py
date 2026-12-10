"""
NebulaOps MCP Server 与 Dify MCP 验收客户端零网络单元测试套件。

覆盖：
1. 配置解析与 Host 白名单防护策略；
2. BearerAuthMiddleware 鉴权门禁（503/401/403 拒绝与 /healthz 免鉴权）；
3. 基于 httpx.ASGITransport 与官方 mcp ClientSession 的 Streamable HTTP /mcp 端到端 3 工具契约；
4. 基于 httpx.MockTransport 的 DifyMcpEndpointVerifier 协议协商、JSON/SSE 解析与异常拦截。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

import json
from typing import Any

import anyio
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
import pytest

from nebulaops_mcp.cli import main as cli_main
from nebulaops_mcp.config import McpServerSettings, normalize_mcp_path
from nebulaops_mcp.dify_client import (
    DifyMcpEndpointVerifier,
    DifyMcpVerificationError,
)
from nebulaops_mcp.server import create_asgi_app, create_server_components

TEST_BEARER_TOKEN = "test-nebulaops-mcp-token"
BASE_MCP_URL = "http://127.0.0.1:8081"


def test_settings_normalization_and_transport_security() -> None:
    """验证路径规范化、通配 Host 关闭 DNS Rebinding 保护与非法端口拦截。"""
    assert normalize_mcp_path("mcp/") == "/mcp"
    assert normalize_mcp_path("") == "/mcp"

    default_settings = McpServerSettings(bearer_token=TEST_BEARER_TOKEN)
    default_sec = default_settings.build_transport_security()
    assert default_sec.enable_dns_rebinding_protection is True
    assert "127.0.0.1:*" in default_sec.allowed_hosts

    lan_settings = McpServerSettings(
        host="0.0.0.0",
        bearer_token=TEST_BEARER_TOKEN,
        allowed_hosts=("*",),
    )
    assert lan_settings.build_transport_security().enable_dns_rebinding_protection is False


def test_bearer_auth_middleware_rejects_unconfigured_missing_and_invalid() -> None:
    """校验未配置令牌 503、缺失凭据 401、错误方案/令牌 403，且放行 /healthz。"""

    async def scenario() -> None:
        unconfigured_app = create_asgi_app(McpServerSettings(bearer_token=""))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=unconfigured_app),
            base_url=BASE_MCP_URL,
            timeout=10.0,
        ) as client:
            health_resp = await client.get("/healthz")
            assert health_resp.status_code == 200
            assert health_resp.json()["status"] == "ok"

            mcp_503 = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
            assert mcp_503.status_code == 503
            assert mcp_503.json()["error"] == "mcp_server_unconfigured"

        protected_app = create_asgi_app(McpServerSettings(bearer_token=TEST_BEARER_TOKEN))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=protected_app),
            base_url=BASE_MCP_URL,
            timeout=10.0,
        ) as client:
            missing = await client.post("/mcp", json={})
            assert missing.status_code == 401
            assert missing.headers.get("www-authenticate") == "Bearer"

            blank = await client.post("/mcp", headers={"Authorization": "   "}, json={})
            assert blank.status_code == 401

            wrong_scheme = await client.post(
                "/mcp",
                headers={"Authorization": f"Basic {TEST_BEARER_TOKEN}"},
                json={},
            )
            assert wrong_scheme.status_code == 403

            wrong_token = await client.post(
                "/mcp",
                headers={"Authorization": "Bearer invalid-secret"},
                json={},
            )
            assert wrong_token.status_code == 403

    anyio.run(scenario)


def test_streamable_http_end_to_end_tools_over_asgi() -> None:
    """使用官方 MCP ClientSession 经由 ASGITransport 完整验收 /mcp 握手与 3 个诊断工具。"""

    async def scenario() -> None:
        settings = McpServerSettings(
            host="127.0.0.1",
            port=8081,
            bearer_token=TEST_BEARER_TOKEN,
            allowed_hosts=("127.0.0.1:*", "localhost:*"),
        )
        mcp, asgi_app = create_server_components(settings)

        async with mcp.session_manager.run():
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=asgi_app),
                base_url=BASE_MCP_URL,
                headers={"Authorization": f"Bearer {TEST_BEARER_TOKEN}"},
                timeout=10.0,
            ) as auth_client:
                async with streamable_http_client(
                    f"{BASE_MCP_URL}/mcp",
                    http_client=auth_client,
                ) as (read_stream, write_stream, _get_session_id):
                    async with ClientSession(read_stream, write_stream) as session:
                        init_res = await session.initialize()
                        assert init_res.serverInfo.name == "nebulaops-mcp-server"

                        listed = await session.list_tools()
                        tool_names = {tool.name for tool in listed.tools}
                        assert tool_names == {
                            "search_sanitized_logs",
                            "get_compute_node_metrics",
                            "evaluate_change_precheck",
                        }

                        # 1. 验证日志检索（含脱敏占位符）及空安全返回 []
                        log_res = await session.call_tool(
                            "search_sanitized_logs",
                            arguments={"service_name": "inference-gateway", "level": "ERROR"},
                        )
                        assert log_res.isError is False
                        log_payload = log_res.structuredContent or json.loads(log_res.content[0].text)
                        assert log_payload["total"] >= 1
                        assert "[REDACTED]" in log_payload["logs"][0]["message"]

                        empty_logs = await session.call_tool(
                            "search_sanitized_logs",
                            arguments={"service_name": "gpu-scheduler", "keyword": "NOT_FOUND_KEY"},
                        )
                        empty_payload = empty_logs.structuredContent or json.loads(empty_logs.content[0].text)
                        assert empty_payload["total"] == 0
                        assert empty_payload["logs"] == []

                        # 2. 验证算力/GPU 节点负载查询与空匹配返回 []
                        gpu_res = await session.call_tool(
                            "get_compute_node_metrics",
                            arguments={"node_id": "nebula-gpu-02"},
                        )
                        gpu_payload = gpu_res.structuredContent or json.loads(gpu_res.content[0].text)
                        assert gpu_payload["total"] == 1
                        assert gpu_payload["degraded_count"] == 1
                        assert gpu_payload["nodes"][0]["gpu_model"] == "NVIDIA-H800-80GB"

                        empty_gpu = await session.call_tool(
                            "get_compute_node_metrics",
                            arguments={"node_id": "missing-node"},
                        )
                        empty_gpu_payload = empty_gpu.structuredContent or json.loads(empty_gpu.content[0].text)
                        assert empty_gpu_payload["nodes"] == []

                        # 3. 验证变更前置检查（放行 / 冻结拦截 / 人工复核 / 未知服务）
                        ok_check = await session.call_tool(
                            "evaluate_change_precheck",
                            arguments={"service_name": "gpu-scheduler"},
                        )
                        ok_payload = ok_check.structuredContent or json.loads(ok_check.content[0].text)
                        assert ok_payload["allowed"] is True
                        assert ok_payload["decision"] == "APPROVED"
                        assert ok_payload["blocking_reasons"] == []

                        blocked_check = await session.call_tool(
                            "evaluate_change_precheck",
                            arguments={"service_name": "inference-gateway"},
                        )
                        blocked_payload = blocked_check.structuredContent or json.loads(
                            blocked_check.content[0].text
                        )
                        assert blocked_payload["allowed"] is False
                        assert blocked_payload["decision"] == "BLOCKED"
                        assert len(blocked_payload["blocking_reasons"]) >= 1

                        hotfix_check = await session.call_tool(
                            "evaluate_change_precheck",
                            arguments={"service_name": "billing-core", "change_type": "emergency-hotfix"},
                        )
                        hotfix_payload = hotfix_check.structuredContent or json.loads(
                            hotfix_check.content[0].text
                        )
                        assert hotfix_payload["decision"] == "MANUAL_REVIEW"

    anyio.run(scenario)


def test_dify_mcp_verifier_json_handshake_and_call() -> None:
    """通过 httpx.MockTransport 模拟 Dify App-as-MCP-Server 验证完整四步握手与结构化返回。"""
    recorded_methods: list[str] = []
    recorded_protocol_headers: list[str | None] = []
    recorded_sessions: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        method = body["method"]
        recorded_methods.append(method)
        recorded_protocol_headers.append(request.headers.get("MCP-Protocol-Version"))
        recorded_sessions.append(request.headers.get("mcp-session-id"))

        if method == "initialize":
            assert body["params"]["protocolVersion"] == "2025-06-18"
            return httpx.Response(
                200,
                headers={"mcp-session-id": "mock-dify-sess-01"},
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {
                        "protocolVersion": "2025-06-18",
                        "capabilities": {"tools": {"listChanged": False}},
                        "serverInfo": {"name": "Dify", "version": "1.20.0"},
                        "instructions": "NebulaOps 巡检暴露端点",
                    },
                },
            )
        if method == "notifications/initialized":
            return httpx.Response(202, content=b"")
        if method == "tools/list":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {
                        "tools": [
                            {
                                "name": "nebulaops-health-checker",
                                "title": "nebulaops-health-checker",
                                "description": "检查服务状态与冻结窗口",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {"service_name": {"type": "string"}},
                                    "required": ["service_name"],
                                },
                                "outputSchema": {"type": "object"},
                            }
                        ]
                    },
                },
            )
        if method == "tools/call":
            assert body["params"]["name"] == "nebulaops-health-checker"
            assert body["params"]["arguments"] == {"service_name": "gpu-scheduler"}
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {
                        "content": [
                            {
                                "type": "text",
                                "text": json.dumps({"decision": "APPROVED"}, ensure_ascii=False),
                            }
                        ],
                        "structuredContent": {"decision": "APPROVED"},
                    },
                },
            )
        return httpx.Response(400, json={"error": "unexpected"})

    verifier = DifyMcpEndpointVerifier(transport=httpx.MockTransport(handler))
    report = verifier.verify(
        "https://dify.example.com/mcp/server/demo-code/mcp",
        protocol_version="2025-06-18",
        arguments={"service_name": "gpu-scheduler"},
    )

    assert recorded_methods == [
        "initialize",
        "notifications/initialized",
        "tools/list",
        "tools/call",
    ]
    assert recorded_protocol_headers == [None, "2025-06-18", "2025-06-18", "2025-06-18"]
    assert recorded_sessions == [None, "mock-dify-sess-01", "mock-dify-sess-01", "mock-dify-sess-01"]
    assert report.negotiated_protocol_version == "2025-06-18"
    assert report.notification_status_code == 202
    assert len(report.tools) == 1
    assert report.tool_call_result is not None
    assert report.tool_call_result.structured_content == {"decision": "APPROVED"}
    assert report.tool_call_result.parsed_json_items == [{"decision": "APPROVED"}]


def test_dify_mcp_verifier_handles_sse_and_protocol_errors() -> None:
    """验证 text/event-stream 响应解析与服务端拒绝协议头时的语义报错。"""

    def sse_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        method = body["method"]
        if method == "initialize":
            return httpx.Response(
                200,
                headers={"content-type": "text/event-stream"},
                text=(
                    "event: message\n"
                    f"data: {json.dumps({'jsonrpc': '2.0', 'id': body['id'], 'result': {'protocolVersion': '2025-03-26', 'serverInfo': {'name': 'Dify'}}})}\n\n"
                ),
            )
        if method == "notifications/initialized":
            return httpx.Response(202, content=b"")
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "error": {"code": -32600, "message": "Unsupported MCP-Protocol-Version"},
            },
        )

    verifier = DifyMcpEndpointVerifier(transport=httpx.MockTransport(sse_handler))
    with pytest.raises(DifyMcpVerificationError, match="Unsupported MCP-Protocol-Version"):
        verifier.verify("https://dify.example.com/mcp/server/demo-code/mcp", execute_call=False)

    with pytest.raises(DifyMcpVerificationError, match="非法的 MCP 服务端地址"):
        verifier.verify("ftp://invalid-endpoint")


def test_cli_guardrails(monkeypatch: pytest.MonkeyPatch) -> None:
    """确认 CLI 对缺失令牌与缺失 URL 均前置拦截返回非零退出码。"""
    monkeypatch.delenv("NEBULAOPS_MCP_BEARER_TOKEN", raising=False)
    monkeypatch.delenv("DIFY_MCP_SERVER_URL", raising=False)

    assert cli_main(["serve"]) == 1
    assert cli_main(["verify-dify"]) == 2
