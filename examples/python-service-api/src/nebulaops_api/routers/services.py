"""
组 2：核心服务健康状态与值班人查询路由（Header 双兼容鉴权）。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, Request, status

from nebulaops_api.auth import verify_header_auth
from nebulaops_api.models import ServiceCatalogResponse, ServiceStatusRecord
from nebulaops_api.store import NebulaOpsStore

router = APIRouter(
    prefix="/api/v1/services",
    tags=["Services"],
    dependencies=[Depends(verify_header_auth)],
)


@router.get(
    "",
    operation_id="listServices",
    summary="获取 NebulaOps 核心服务目录与状态概览",
    description="列出已登记核心服务的健康状态、主值班工程师与实时错误率指标，用于定位可用服务标识。",
    response_model=ServiceCatalogResponse,
)
def list_services(request: Request) -> ServiceCatalogResponse:
    """返回核心服务状态清单。"""
    store: NebulaOpsStore = request.app.state.store
    items = store.list_services()
    return ServiceCatalogResponse(total=len(items), items=items)


@router.get(
    "/{service_name}/status",
    operation_id="getServiceStatus",
    summary="查询指定服务的健康状态与值班人",
    description="根据服务名查询健康级别、当前值班工程师、通知渠道、5 分钟错误率与 P95 延迟。",
    response_model=ServiceStatusRecord,
)
def get_service_status(
    request: Request,
    service_name: str = Path(
        ...,
        description="目标服务名，例如 gpu-scheduler、inference-gateway、vector-db、billing-core",
    ),
) -> ServiceStatusRecord:
    """查询单个服务实时状态，未找到时返回语义化 HTTP 404。"""
    store: NebulaOpsStore = request.app.state.store
    record = store.get_service_status(service_name)
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"未找到名为 {service_name!r} 的 NebulaOps 服务，请先调用 listServices 核对有效服务名。",
        )
    return record
