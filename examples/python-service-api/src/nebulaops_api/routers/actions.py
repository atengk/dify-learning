"""
Stage 5 Phase C5（05-07）：受控写操作两阶段确认（prepare / execute）与不可变审计日志 OpenAPI 路由。

注意：路由挂接 verify_header_auth（X-Nebula-Key / Bearer）且暴露至 OpenAPI 3.1 工具 Schema，
与既有 Stage 4 7 个工具共同构成 10 个平铺参数兼容 Operation。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from nebulaops_api.auth import verify_header_auth
from nebulaops_api.config import ApiSettings
from nebulaops_api.models import (
    ExecuteServiceActionRequest,
    ExecuteServiceActionResponse,
    OperationAuditListResponse,
    PrepareServiceActionRequest,
    PrepareServiceActionResponse,
)
from nebulaops_api.store import ActionGuardError, NebulaOpsStore

router = APIRouter(
    prefix="/api/v1",
    dependencies=[Depends(verify_header_auth)],
)


@router.post(
    "/actions/prepare",
    tags=["GuardedActions"],
    operation_id="prepareServiceAction",
    summary="预检受控写操作并签发一次性确认令牌",
    description=(
        "受控写操作第一阶段：结合变更冻结窗口评估影响风险，生成变更草案、risk_summary 与短期一次性 confirm_token，"
        "并记入 prepared 审计日志。在拿到用户显式确认前严禁调用 executeServiceAction。"
    ),
    response_model=PrepareServiceActionResponse,
)
def prepare_service_action(
    request: Request,
    payload: PrepareServiceActionRequest,
) -> PrepareServiceActionResponse:
    """生成受控写操作预检草案与一次性确认令牌。"""
    store: NebulaOpsStore = request.app.state.store
    settings: ApiSettings = request.app.state.settings
    result = store.prepare_service_action(
        payload,
        ttl_seconds=settings.action_token_ttl_seconds,
    )
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"未找到名为 {payload.service_name!r} 的 NebulaOps 服务，请先调用 listServices 核对有效服务名。",
        )
    return result


@router.post(
    "/actions/execute",
    tags=["GuardedActions"],
    operation_id="executeServiceAction",
    summary="凭一次性 confirm_token 执行已确认的服务变更",
    description=(
        "受控写操作第二阶段：严格校验 confirm_token 存在性、未过期、未消费及目标参数一致性。"
        "跳过预检、令牌失效、参数篡改或重复提交均强制返回 403/409 并落盘 blocked 审计；"
        "校验通过则原子消费令牌执行状态变更并写入 executed 审计。"
    ),
    response_model=ExecuteServiceActionResponse,
)
def execute_service_action(
    request: Request,
    payload: ExecuteServiceActionRequest,
) -> ExecuteServiceActionResponse:
    """校验 confirm_token 后执行受控服务变更；任何异常立即拦截并审计。"""
    store: NebulaOpsStore = request.app.state.store
    try:
        return store.execute_service_action(payload)
    except ActionGuardError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get(
    "/audit/operations",
    tags=["Audit"],
    operation_id="listAuditLogs",
    summary="检索受控写操作不可变审计日志",
    description=(
        "按可选服务名、结果状态（prepared / blocked / executed）与操作类型倒序检索受控操作审计流水；"
        "令牌字段仅展示脱敏摘要，无匹配时返回空数组 []。"
    ),
    response_model=OperationAuditListResponse,
)
def list_audit_logs(
    request: Request,
    service_name: str = Query(
        default="",
        description="按 NebulaOps 服务名过滤（留空返回全部）",
    ),
    outcome: str = Query(
        default="",
        description="按审计结果过滤：prepared / blocked / executed（留空返回全部）",
    ),
    action_type: str = Query(
        default="",
        description="按受控动作类型过滤：scale_quota / toggle_maintenance / escalate_incident（留空返回全部）",
    ),
    limit: int = Query(
        default=20,
        ge=1,
        le=100,
        description="最大返回审计条数（1~100，默认 20）",
    ),
) -> OperationAuditListResponse:
    """检索不可变审计日志列表（空匹配返回 []）。"""
    store: NebulaOpsStore = request.app.state.store
    items = store.list_operation_audits(
        service_name=service_name,
        outcome=outcome,
        action_type=action_type,
        limit=limit,
    )
    return OperationAuditListResponse(total=len(items), items=items)
