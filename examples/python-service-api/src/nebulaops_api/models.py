"""
NebulaOps 运维业务与审计探针 Pydantic v2 请求响应模型定义。

注意：为完全兼容 Dify `ApiBasedToolSchemaParser._get_tool_parameter_type`，
请求参数避免使用 `str | None`（会生成 OpenAPI 3.1 `anyOf` 联合类型），
统一采用基础标量类型配合显式默认值与参数说明。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

ServiceHealthLevel = Literal["healthy", "degraded", "maintenance"]
TicketSeverity = Literal["low", "medium", "high", "critical"]
TicketStatus = Literal["open", "investigating", "resolved"]


class HealthProbeResponse(BaseModel):
    """免鉴权系统健康探针响应。"""

    status: Literal["ok"] = Field(default="ok", description="服务运行状态")
    service: str = Field(..., description="服务标识符")
    version: str = Field(..., description="当前服务端版本")
    ticket_count: int = Field(..., ge=0, description="当前内存工单总数")


class ServiceStatusRecord(BaseModel):
    """NebulaOps 核心服务实时健康状态与值班人信息。"""

    service_name: str = Field(..., description="服务唯一标识名称")
    display_name: str = Field(..., description="服务中文展示名称")
    health: ServiceHealthLevel = Field(..., description="服务当前健康级别")
    oncall_engineer: str = Field(..., description="当前主值班工程师姓名")
    oncall_channel: str = Field(..., description="值班响应群组或升级渠道")
    shift_window: str = Field(..., description="当前值班时段描述")
    error_rate_5m_pct: float = Field(..., ge=0.0, le=100.0, description="近 5 分钟错误率（百分比）")
    latency_p95_ms: int = Field(..., ge=0, description="近 5 分钟 P95 延迟（毫秒）")
    summary: str = Field(..., description="服务运行摘要说明")


class ServiceCatalogResponse(BaseModel):
    """核心服务目录列表响应。"""

    total: int = Field(..., ge=0, description="返回服务总数")
    items: list[ServiceStatusRecord] = Field(default_factory=list, description="服务状态列表")


class OpsTicketRecord(BaseModel):
    """运维工单明细记录。"""

    ticket_id: str = Field(..., description="工单编号，如 INC-2026-0001")
    title: str = Field(..., description="工单标题")
    service_name: str = Field(..., description="关联 NebulaOps 服务名")
    severity: TicketSeverity = Field(..., description="工单严重等级")
    status: TicketStatus = Field(..., description="工单处理状态")
    summary: str = Field(..., description="故障现象或变更处置摘要")
    requester: str = Field(..., description="提单发起方标识")
    created_at: str = Field(..., description="工单创建 UTC ISO-8601 时间戳")


class TicketListResponse(BaseModel):
    """运维工单查询列表响应（无匹配时返回空数组）。"""

    total: int = Field(..., ge=0, description="匹配的工单总数")
    items: list[OpsTicketRecord] = Field(default_factory=list, description="工单明细列表")


class CreateTicketRequest(BaseModel):
    """创建运维工单请求载荷。"""

    title: str = Field(..., min_length=2, max_length=120, description="工单简明标题")
    service_name: str = Field(..., min_length=2, max_length=64, description="目标 NebulaOps 服务名称")
    severity: TicketSeverity = Field(default="medium", description="严重等级：low / medium / high / critical")
    summary: str = Field(..., min_length=4, max_length=1000, description="详细问题描述或操作诉求")
    requester: str = Field(
        default="nebulaops-agent",
        min_length=1,
        max_length=64,
        description="提单人或触发智能体标识",
    )


class ChangeFreezeCheckResponse(BaseModel):
    """变更冻结窗口核查结果。"""

    service_name: str = Field(..., description="待核查服务名")
    checked_at: str = Field(..., description="核查基准时间（ISO-8601）")
    frozen: bool = Field(..., description="是否处于变更冻结状态")
    window_name: str = Field(..., description="命中或适用的变更策略窗口名称")
    policy_level: Literal["strict_freeze", "approval_required", "open_window"] = Field(
        ...,
        description="变更管控等级",
    )
    reason: str = Field(..., description="判定原因与窗口时段说明")
    recommendation: str = Field(..., description="对值班操作与工单审批的建议")


class QueryAuthAuditEvent(BaseModel):
    """审计事件概要条目。"""

    event_id: str = Field(..., description="审计事件 ID")
    action: str = Field(..., description="执行动作标识")
    actor: str = Field(..., description="脱敏操作主体")
    timestamp_utc: str = Field(..., description="事件发生 UTC 时间")


class QueryAuthProbeResponse(BaseModel):
    """Query 参数鉴权审计探针成功回执。"""

    authenticated: bool = Field(default=True, description="是否通过查询参数鉴权")
    auth_method: Literal["api_key_query"] = Field(default="api_key_query", description="实际命中的鉴权方式")
    query_param_name: str = Field(..., description="当前生效的查询参数名称")
    scope: str = Field(default="read:audit", description="探针授予的最小权限范围")
    server_time_utc: str = Field(..., description="服务端当前 UTC 时间")
    recent_events: list[QueryAuthAuditEvent] = Field(default_factory=list, description="近期脱敏审计回执条目")


class ResetStateResponse(BaseModel):
    """内存演示数据重置结果。"""

    status: Literal["reset"] = Field(default="reset", description="重置完成状态")
    restored_tickets: int = Field(..., ge=0, description="重置后的种子工单数量")
