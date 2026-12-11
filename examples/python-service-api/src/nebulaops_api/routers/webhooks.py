"""
Stage 5 Phase C5（05-06）：长文档解析流水线异步 Webhook 回调接收与查询路由。

注意：路由显式声明 `include_in_schema=False`，保持 Stage 4 导出的 OpenAPI 3.1 工具 Schema 纯净。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import ValidationError

from nebulaops_api.auth import verify_webhook_query_auth, verify_webhook_signature_or_secret
from nebulaops_api.models import DocCallbackPayload, WebhookCallbackAck, WebhookCallbackListResponse
from nebulaops_api.store import NebulaOpsStore

router = APIRouter(
    prefix="/webhooks/v1",
    tags=["Webhooks"],
    include_in_schema=False,
)


@router.post("/dify-doc-callback", response_model=WebhookCallbackAck)
async def receive_dify_doc_callback(
    request: Request,
    response: Response,
    simulate_error: int = Query(
        default=0,
        ge=0,
        le=599,
        description="可选故障注入状态码（如 503），用于在鉴权通过后无损触发 Dify Fail Branch 降级",
    ),
) -> WebhookCallbackAck:
    """
    接收来自 Dify 长文档解析流水线 HTTP Request 节点的异步 Webhook 推送：
    1. 读取原始字节流并强制执行 HMAC-SHA256 签名或共享密钥校验；
    2. 若设置 `simulate_error >= 400`，在持久化前返回对应 HTTP 错误以触发上游重试与降级分支；
    3. 依据 `workflow_run_id` 执行幂等去重：首次入库返回 201，重复重放返回 200（`deduplicated=True`）。
    """
    raw_body = await request.body()
    auth_mode = verify_webhook_signature_or_secret(request, raw_body)

    if simulate_error >= 400:
        raise HTTPException(
            status_code=simulate_error,
            detail=f"模拟异步回调接收端异常（HTTP {simulate_error}），触发上游 Fail Branch 降级",
        )

    try:
        parsed_json = json.loads(raw_body.decode("utf-8"))
        payload = DocCallbackPayload.model_validate(parsed_json)
    except (UnicodeDecodeError, json.JSONDecodeError, ValidationError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Webhook JSON 载荷格式无效：{exc}",
        ) from exc

    store: NebulaOpsStore = request.app.state.store
    record, deduplicated = store.record_webhook_callback(payload, auth_mode=auth_mode)
    response.status_code = status.HTTP_200_OK if deduplicated else status.HTTP_201_CREATED
    return WebhookCallbackAck(accepted=True, deduplicated=deduplicated, callback=record)


@router.get(
    "/callbacks",
    response_model=WebhookCallbackListResponse,
    dependencies=[Depends(verify_webhook_query_auth)],
)
def list_doc_callbacks(
    request: Request,
    workflow_run_id: str = Query(default="", description="按 workflow_run_id 精确筛选（留空返回全部）"),
) -> WebhookCallbackListResponse:
    """检索异步回调落盘记录列表（空记录时统一返回 []）。"""
    store: NebulaOpsStore = request.app.state.store
    items = store.list_webhook_callbacks(workflow_run_id=workflow_run_id)
    return WebhookCallbackListResponse(total=len(items), items=items)
