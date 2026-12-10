"""
组 3：运维工单列表查询与创建路由（Header 双兼容鉴权）。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, status

from nebulaops_api.auth import verify_header_auth
from nebulaops_api.models import CreateTicketRequest, OpsTicketRecord, TicketListResponse
from nebulaops_api.store import NebulaOpsStore

router = APIRouter(
    prefix="/api/v1/tickets",
    tags=["Tickets"],
    dependencies=[Depends(verify_header_auth)],
)


@router.get(
    "",
    operation_id="listOpsTickets",
    summary="查询 NebulaOps 运维工单列表",
    description="按可选服务名、工单状态或严重等级过滤查询运维工单；无匹配结果时返回空数组。",
    response_model=TicketListResponse,
)
def list_ops_tickets(
    request: Request,
    service_name: str = Query(
        default="",
        description="按服务名筛选（留空则不过滤），例如 gpu-scheduler 或 inference-gateway",
    ),
    status_filter: str = Query(
        default="",
        alias="status",
        description="按工单状态筛选：open / investigating / resolved（留空则不过滤）",
    ),
    severity: str = Query(
        default="",
        description="按严重等级筛选：low / medium / high / critical（留空则不过滤）",
    ),
) -> TicketListResponse:
    """筛选返回运维工单列表。"""
    store: NebulaOpsStore = request.app.state.store
    items = store.list_tickets(
        service_name=service_name,
        status_filter=status_filter,
        severity_filter=severity,
    )
    return TicketListResponse(total=len(items), items=items)


@router.post(
    "",
    operation_id="createOpsTicket",
    summary="创建标准化运维工单",
    description="为指定 NebulaOps 服务创建可追溯的运维事件或变更申请工单，返回新建工单编号与详情。",
    status_code=status.HTTP_201_CREATED,
    response_model=OpsTicketRecord,
)
def create_ops_ticket(request: Request, payload: CreateTicketRequest) -> OpsTicketRecord:
    """持久化新建工单并返回创建结果。"""
    store: NebulaOpsStore = request.app.state.store
    return store.create_ticket(payload)
