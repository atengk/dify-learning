"""
Dify Service API 异步 HTTP 与 SSE 流式透传客户端封装。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

from collections.abc import AsyncIterator
import json
from typing import Any

from fastapi import HTTPException, status
from fastapi.responses import StreamingResponse
import httpx

from nebulaops_api.config import ApiSettings

SSE_RESPONSE_HEADERS: dict[str, str] = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def _extract_upstream_error_detail(raw_body: bytes, fallback_status: int) -> str:
    """从 Dify 上游非 2xx 响应体中安全提取可读错误信息。"""
    text = raw_body.decode("utf-8", errors="replace").strip()
    if not text:
        return f"Dify 上游返回异常状态码 HTTP {fallback_status}"
    try:
        parsed = json.loads(text)
    except ValueError:
        return text[:500]
    if isinstance(parsed, dict):
        message = parsed.get("message") or parsed.get("detail") or parsed.get("code")
        if message:
            return str(message)
    return text[:500]


class DifyProxyClient:
    """面向 Dify `/v1/*` Service API 的无状态异步代理客户端。"""

    def __init__(
        self,
        settings: ApiSettings,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = settings.normalized_dify_base_url()
        self._timeout = httpx.Timeout(
            connect=10.0,
            read=settings.dify_proxy_timeout_seconds,
            write=30.0,
            pool=10.0,
        )
        self._transport = transport

    def _build_client(self, api_key: str) -> httpx.AsyncClient:
        """构造带显式超时与上游 Bearer 鉴权头的 httpx 异步客户端。"""
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Accept": "application/json, text/event-stream",
        }
        return httpx.AsyncClient(
            base_url=self._base_url,
            headers=headers,
            timeout=self._timeout,
            transport=self._transport,
        )

    async def request_json(
        self,
        method: str,
        path: str,
        api_key: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> tuple[int, Any]:
        """
        调用上游 JSON / 无内容 REST 接口并透传错误语义。

        Args:
            method: HTTP 请求方法（GET / POST / DELETE 等）。
            path: 相对于 `/v1` 基地址的接口路径。
            api_key: Dify 对应应用的 Service API 密钥（仅服务端持有）。
            params: 可选查询参数字典。
            json_body: 可选 JSON 请求体。

        Returns:
            `(status_code, parsed_json_or_none)` 二元组。
        """
        async with self._build_client(api_key) as client:
            try:
                response = await client.request(
                    method=method,
                    url=path,
                    params=params,
                    json=json_body,
                )
            except httpx.TimeoutException as exc:
                raise HTTPException(
                    status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                    detail="请求 Dify Service API 超时",
                ) from exc
            except httpx.HTTPError as exc:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=f"连接 Dify Service API 失败：{exc}",
                ) from exc

            if response.status_code >= 400:
                detail = _extract_upstream_error_detail(response.content, response.status_code)
                raise HTTPException(status_code=response.status_code, detail=detail)

            if response.status_code == status.HTTP_204_NO_CONTENT or not response.content:
                return response.status_code, None

            try:
                return response.status_code, response.json()
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Dify 上游返回了非法的 JSON 响应体",
                ) from exc

    async def open_sse_stream(
        self,
        method: str,
        path: str,
        api_key: str,
        *,
        json_body: dict[str, Any],
    ) -> StreamingResponse:
        """
        建立上游 SSE 长连接并在响应首包返回前校验状态码，随后零缓冲流式转发字节块。

        Args:
            method: HTTP 请求方法（通常为 POST）。
            path: 相对于 `/v1` 基地址的流式端点路径。
            api_key: Dify 应用密钥。
            json_body: 请求载荷（需包含 `response_mode: "streaming"`）。

        Returns:
            禁用代理缓冲并自动托管连接释放的 FastAPI `StreamingResponse`。
        """
        client = self._build_client(api_key)
        request = client.build_request(method=method, url=path, json=json_body)

        try:
            upstream_resp = await client.send(request, stream=True)
        except httpx.TimeoutException as exc:
            await client.aclose()
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="建立 Dify SSE 流式连接超时",
            ) from exc
        except httpx.HTTPError as exc:
            await client.aclose()
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"连接 Dify SSE 端点失败：{exc}",
            ) from exc

        if upstream_resp.status_code >= 400:
            try:
                raw_error = await upstream_resp.aread()
            finally:
                await upstream_resp.aclose()
                await client.aclose()
            detail = _extract_upstream_error_detail(raw_error, upstream_resp.status_code)
            raise HTTPException(status_code=upstream_resp.status_code, detail=detail)

        async def _stream_bytes() -> AsyncIterator[bytes]:
            try:
                async for chunk in upstream_resp.aiter_bytes():
                    if chunk:
                        yield chunk
            finally:
                await upstream_resp.aclose()
                await client.aclose()

        return StreamingResponse(
            _stream_bytes(),
            status_code=upstream_resp.status_code,
            media_type="text/event-stream",
            headers=SSE_RESPONSE_HEADERS,
        )
