"""
面向 Dify 客服 Chatflow 的无状态异步 Service API 代理客户端封装。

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

from kb_support.config import SupportSettings

SSE_RESPONSE_HEADERS: dict[str, str] = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


def _extract_error_detail(raw_body: bytes, fallback_status: int) -> str:
    """提取上游 Dify 错误说明并防止回显任何敏感凭据上下文。"""
    text = raw_body.decode("utf-8", errors="replace").strip()
    if not text:
        return f"Dify 上游返回异常状态码 HTTP {fallback_status}"
    try:
        parsed = json.loads(text)
    except ValueError:
        return text[:400]
    if isinstance(parsed, dict):
        msg = parsed.get("message") or parsed.get("detail") or parsed.get("code")
        if msg:
            return str(msg)[:400]
    return text[:400]


class DifySupportClient:
    """负责转发客服访客对话、元信息及中止指令至上游 Dify Service API。"""

    def __init__(
        self,
        settings: SupportSettings,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = settings.normalized_dify_base_url()
        self._api_key = settings.dify_support_api_key.strip()
        self._timeout = httpx.Timeout(
            connect=10.0,
            read=settings.dify_proxy_timeout_seconds,
            write=30.0,
            pool=10.0,
        )
        self._transport = transport

    def _require_api_key(self) -> str:
        """校验服务端已配置 DIFY_SUPPORT_API_KEY，缺省时快速失败返回 503。"""
        if not self._api_key:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="客服网关尚未配置 DIFY_SUPPORT_API_KEY，请在服务端环境变量填入客服应用密钥",
            )
        return self._api_key

    def _build_client(self) -> httpx.AsyncClient:
        api_key = self._require_api_key()
        return httpx.AsyncClient(
            base_url=self._base_url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Accept": "application/json, text/event-stream",
            },
            timeout=self._timeout,
            transport=self._transport,
        )

    async def request_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        """代理执行阻塞 JSON REST 请求。"""
        async with self._build_client() as client:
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
                    detail="请求上游 Dify 客服接口超时",
                ) from exc
            except httpx.HTTPError as exc:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail=f"连接上游 Dify 客服接口失败：{exc}",
                ) from exc

            if response.status_code >= 400:
                raise HTTPException(
                    status_code=response.status_code,
                    detail=_extract_error_detail(response.content, response.status_code),
                )

            if response.status_code == status.HTTP_204_NO_CONTENT or not response.content:
                return None

            try:
                return response.json()
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Dify 上游返回非法 JSON 响应",
                ) from exc

    async def open_chat_stream(self, json_body: dict[str, Any]) -> StreamingResponse:
        """前置校验上游状态码后零缓冲透传 Chatflow SSE 字节流。"""
        client = self._build_client()
        request = client.build_request("POST", "/chat-messages", json=json_body)

        try:
            upstream_resp = await client.send(request, stream=True)
        except httpx.TimeoutException as exc:
            await client.aclose()
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="建立 Dify 客服流式通道超时",
            ) from exc
        except httpx.HTTPError as exc:
            await client.aclose()
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"连接 Dify 客服流式通道失败：{exc}",
            ) from exc

        if upstream_resp.status_code >= 400:
            try:
                raw_error = await upstream_resp.aread()
            finally:
                await upstream_resp.aclose()
                await client.aclose()
            raise HTTPException(
                status_code=upstream_resp.status_code,
                detail=_extract_error_detail(raw_error, upstream_resp.status_code),
            )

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
