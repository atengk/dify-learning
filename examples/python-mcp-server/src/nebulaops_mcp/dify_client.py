"""
外部 Dify App-as-MCP-Server 端点验收客户端（覆盖版本协商、工具发现与结构化调用）。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, Field

_MAX_LIST_PAGES = 20


class DifyMcpVerificationError(RuntimeError):
    """Dify MCP 端点协议握手、版本协商或工具调用失败异常。"""


class McpToolSummary(BaseModel):
    """MCP tools/list 返回的单条工具定义摘要。"""

    name: str
    title: str | None = None
    description: str = ""
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] | None = None


class McpToolCallOutput(BaseModel):
    """MCP tools/call 调用响应封装。"""

    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    is_error: bool = False
    text_items: list[str] = Field(default_factory=list)
    parsed_json_items: list[Any] = Field(default_factory=list)
    structured_content: dict[str, Any] | None = None


class DifyMcpVerificationReport(BaseModel):
    """外部 Dify MCP 端点全链路验收报告。"""

    server_url: str
    requested_protocol_version: str
    negotiated_protocol_version: str
    session_id: str | None = None
    server_info: dict[str, Any] = Field(default_factory=dict)
    instructions: str | None = None
    notification_status_code: int
    tools: list[McpToolSummary] = Field(default_factory=list)
    tool_call_result: McpToolCallOutput | None = None


def _validate_http_url(url: str) -> str:
    """校验目标 MCP 服务端 URL 格式，拦截空串或非 HTTP/HTTPS 协议。"""
    candidate = url.strip()
    parsed = urlparse(candidate)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise DifyMcpVerificationError(f"非法的 MCP 服务端地址：{url!r}，必须以 http:// 或 https:// 开头")
    return candidate


def _decode_jsonrpc_response(response: httpx.Response, expected_id: int | str) -> dict[str, Any]:
    """统一解析 application/json 或 text/event-stream 中的 JSON-RPC 2.0 响应消息。"""
    if response.status_code >= 400:
        preview = response.text.strip()[:400]
        raise DifyMcpVerificationError(
            f"MCP 请求失败 (HTTP {response.status_code})：{preview or response.reason_phrase}"
        )

    content_type = response.headers.get("content-type", "").lower()
    if "text/event-stream" in content_type:
        payload = _extract_sse_jsonrpc(response.text, expected_id)
    else:
        try:
            payload = response.json()
        except ValueError as exc:
            raise DifyMcpVerificationError(
                f"服务端返回的非合法 JSON 响应：{response.text[:300]!r}"
            ) from exc

    if not isinstance(payload, dict):
        raise DifyMcpVerificationError(f"JSON-RPC 响应根节点必须为对象：{type(payload).__name__}")

    if "error" in payload and payload["error"] is not None:
        err = payload["error"]
        code = err.get("code") if isinstance(err, dict) else None
        message = err.get("message") if isinstance(err, dict) else str(err)
        raise DifyMcpVerificationError(f"JSON-RPC 错误 ({code}): {message}")

    result = payload.get("result")
    if not isinstance(result, dict):
        raise DifyMcpVerificationError("JSON-RPC 响应缺少 result 对象")
    return result


def _extract_sse_jsonrpc(body: str, expected_id: int | str) -> dict[str, Any]:
    """从 SSE 文本事件流提取对应 JSON-RPC 响应载荷。"""
    last_message: dict[str, Any] | None = None
    data_lines: list[str] = []

    def flush_event() -> dict[str, Any] | None:
        nonlocal data_lines
        if not data_lines:
            return None
        raw = "\n".join(data_lines).strip()
        data_lines = []
        if not raw:
            return None
        try:
            parsed = json.loads(raw)
        except ValueError:
            return None
        return parsed if isinstance(parsed, dict) else None

    for raw_line in body.splitlines():
        line = raw_line.rstrip("\r")
        if not line:
            parsed = flush_event()
            if parsed is not None:
                last_message = parsed
                if parsed.get("id") == expected_id and ("result" in parsed or "error" in parsed):
                    return parsed
        elif line.startswith("data:"):
            data_lines.append(line[5:].lstrip())

    tail = flush_event()
    if tail is not None:
        last_message = tail
        if tail.get("id") == expected_id and ("result" in tail or "error" in tail):
            return tail

    if last_message is not None:
        return last_message
    raise DifyMcpVerificationError("SSE 响应流中未解析到任何有效 JSON-RPC 消息")


class DifyMcpEndpointVerifier:
    """面向 Dify 原生 `/mcp/server/<server_code>/mcp` 端点的协议验收客户端。"""

    def __init__(
        self,
        *,
        connect_timeout_sec: float = 10.0,
        read_timeout_sec: float = 30.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._timeout = httpx.Timeout(
            connect=connect_timeout_sec,
            read=read_timeout_sec,
            write=connect_timeout_sec,
            pool=connect_timeout_sec,
        )
        self._transport = transport
        self._next_id = 1

    def _allocate_id(self) -> int:
        req_id = self._next_id
        self._next_id += 1
        return req_id

    def verify(
        self,
        server_url: str,
        *,
        protocol_version: str = "2025-06-18",
        extra_headers: dict[str, str] | None = None,
        tool_name: str | None = None,
        arguments: dict[str, Any] | None = None,
        execute_call: bool = True,
    ) -> DifyMcpVerificationReport:
        """执行完整 MCP 握手、协议版本协商、工具列表发现与可选工具调用。"""
        target_url = _validate_http_url(server_url)
        base_headers: dict[str, str] = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
        }
        if extra_headers:
            base_headers.update(extra_headers)

        client_kwargs: dict[str, Any] = {"timeout": self._timeout}
        if self._transport is not None:
            client_kwargs["transport"] = self._transport

        with httpx.Client(**client_kwargs) as client:
            # 1. initialize：发起协议版本协商并读取可选会话 ID
            init_id = self._allocate_id()
            init_resp = client.post(
                target_url,
                headers=base_headers,
                json={
                    "jsonrpc": "2.0",
                    "id": init_id,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": protocol_version,
                        "capabilities": {},
                        "clientInfo": {
                            "name": "nebulaops-dify-mcp-verifier",
                            "version": "0.1.0",
                        },
                    },
                },
            )
            init_result = _decode_jsonrpc_response(init_resp, init_id)
            negotiated_version = str(init_result.get("protocolVersion") or protocol_version)
            session_id = init_resp.headers.get("mcp-session-id")

            session_headers = dict(base_headers)
            session_headers["MCP-Protocol-Version"] = negotiated_version
            if session_id:
                session_headers["mcp-session-id"] = session_id

            # 2. notifications/initialized：携带协商版本头完成生命周期确认
            notify_resp = client.post(
                target_url,
                headers=session_headers,
                json={
                    "jsonrpc": "2.0",
                    "method": "notifications/initialized",
                },
            )
            if notify_resp.status_code not in {200, 202, 204}:
                raise DifyMcpVerificationError(
                    f"notifications/initialized 通知被拒绝 (HTTP {notify_resp.status_code})：{notify_resp.text[:200]}"
                )

            # 3. tools/list：拉取端点暴露的工具列表与 Schema
            tools = self._list_all_tools(client, target_url, session_headers)

            # 4. tools/call：按显式指定工具或单一导出工具执行端到端调用验收
            call_output: McpToolCallOutput | None = None
            if execute_call:
                chosen_tool = self._resolve_target_tool(tools, tool_name)
                if chosen_tool is not None:
                    call_output = self._call_tool(
                        client,
                        target_url,
                        session_headers,
                        chosen_tool,
                        arguments or {},
                    )

            return DifyMcpVerificationReport(
                server_url=target_url,
                requested_protocol_version=protocol_version,
                negotiated_protocol_version=negotiated_version,
                session_id=session_id,
                server_info=dict(init_result.get("serverInfo") or {}),
                instructions=init_result.get("instructions"),
                notification_status_code=notify_resp.status_code,
                tools=tools,
                tool_call_result=call_output,
            )

    def _list_all_tools(
        self,
        client: httpx.Client,
        target_url: str,
        headers: dict[str, str],
    ) -> list[McpToolSummary]:
        """分页枚举服务端暴露的全部 MCP 工具，带翻页死循环保护。"""
        discovered: list[McpToolSummary] = []
        cursor: str | None = None
        seen_cursors: set[str] = set()

        for _ in range(_MAX_LIST_PAGES):
            req_id = self._allocate_id()
            params: dict[str, Any] = {"cursor": cursor} if cursor else {}
            resp = client.post(
                target_url,
                headers=headers,
                json={
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "method": "tools/list",
                    "params": params,
                },
            )
            result = _decode_jsonrpc_response(resp, req_id)
            raw_tools = result.get("tools") or []
            for item in raw_tools:
                if isinstance(item, dict):
                    discovered.append(
                        McpToolSummary(
                            name=str(item.get("name") or ""),
                            title=item.get("title"),
                            description=str(item.get("description") or ""),
                            input_schema=dict(item.get("inputSchema") or {}),
                            output_schema=item.get("outputSchema"),
                        )
                    )

            next_cursor = result.get("nextCursor")
            if not next_cursor:
                return discovered
            cursor_str = str(next_cursor)
            if cursor_str in seen_cursors:
                raise DifyMcpVerificationError("tools/list 返回重复分页游标 nextCursor，已中止枚举")
            seen_cursors.add(cursor_str)
            cursor = cursor_str

        raise DifyMcpVerificationError(f"tools/list 超过最大分页上限 ({_MAX_LIST_PAGES})")

    @staticmethod
    def _resolve_target_tool(tools: list[McpToolSummary], requested_name: str | None) -> str | None:
        """确定待调用的工具名：显式传入优先，否则当服务端仅暴露 1 个工具时自动选中。"""
        if requested_name and requested_name.strip():
            target = requested_name.strip()
            available = {item.name for item in tools}
            if target not in available:
                raise DifyMcpVerificationError(
                    f"工具 {target!r} 不在服务端返回列表内（可用：{sorted(available)}）"
                )
            return target
        if len(tools) == 1:
            return tools[0].name
        if not tools:
            return None
        raise DifyMcpVerificationError(
            f"服务端共返回 {len(tools)} 个工具，请通过 --tool-name 显式指定目标工具：{sorted(t.name for t in tools)}"
        )

    def _call_tool(
        self,
        client: httpx.Client,
        target_url: str,
        headers: dict[str, str],
        tool_name: str,
        arguments: dict[str, Any],
    ) -> McpToolCallOutput:
        """执行 tools/call 并同时提取文本内容、内嵌 JSON 与 structuredContent。"""
        req_id = self._allocate_id()
        resp = client.post(
            target_url,
            headers=headers,
            json={
                "jsonrpc": "2.0",
                "id": req_id,
                "method": "tools/call",
                "params": {
                    "name": tool_name,
                    "arguments": arguments,
                },
            },
        )
        result = _decode_jsonrpc_response(resp, req_id)
        text_items: list[str] = []
        parsed_json_items: list[Any] = []

        for block in result.get("content") or []:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text":
                text_val = str(block.get("text") or "")
                text_items.append(text_val)
                stripped = text_val.strip()
                if stripped.startswith("{") or stripped.startswith("["):
                    try:
                        parsed_json_items.append(json.loads(stripped))
                    except ValueError:
                        pass

        structured = result.get("structuredContent")
        return McpToolCallOutput(
            tool_name=tool_name,
            arguments=arguments,
            is_error=bool(result.get("isError", False)),
            text_items=text_items,
            parsed_json_items=parsed_json_items,
            structured_content=structured if isinstance(structured, dict) else None,
        )


def format_verification_report(report: DifyMcpVerificationReport) -> str:
    """将 Dify MCP 验收结果格式化为可读性良好的结构化终端输出。"""
    lines: list[str] = [
        f"服务端地址: {report.server_url}",
        (
            f"协议版本协商: 请求 {report.requested_protocol_version} -> "
            f"协商 {report.negotiated_protocol_version}"
        ),
        f"服务端信息: {json.dumps(report.server_info, ensure_ascii=False)}",
        f"initialized 通知状态码: {report.notification_status_code}",
        f"发现工具数: {len(report.tools)}",
    ]
    if report.session_id:
        lines.append(f"会话标识 (mcp-session-id): {report.session_id}")
    if report.instructions:
        lines.append(f"服务端说明: {report.instructions}")

    for idx, tool in enumerate(report.tools, start=1):
        title_suffix = f" ({tool.title})" if tool.title else ""
        lines.append(f"  [{idx}] {tool.name}{title_suffix}: {tool.description}")
        lines.append(
            f"      inputSchema={json.dumps(tool.input_schema, ensure_ascii=False)}"
        )

    if report.tool_call_result is not None:
        call = report.tool_call_result
        lines.append(f"tools/call 执行结果 ({call.tool_name}, is_error={call.is_error}):")
        if call.text_items:
            lines.append(f"  content.text: {json.dumps(call.text_items, ensure_ascii=False)}")
        if call.structured_content is not None:
            lines.append(
                f"  structuredContent: {json.dumps(call.structured_content, ensure_ascii=False)}"
            )
    return "\n".join(lines)
