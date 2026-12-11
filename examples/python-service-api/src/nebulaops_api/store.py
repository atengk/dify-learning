"""
NebulaOps 线程安全内存数据仓库（服务目录、冻结窗口规则与可重置运维工单）。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import threading

from nebulaops_api.models import (
    ChangeFreezeCheckResponse,
    CreateTicketRequest,
    DocCallbackPayload,
    OpsTicketRecord,
    QueryAuthAuditEvent,
    ServiceStatusRecord,
    WebhookCallbackRecord,
)


@dataclass(frozen=True, slots=True)
class _FreezeRule:
    """内部冻结窗口规则定义。"""

    frozen: bool
    window_name: str
    policy_level: str
    reason: str
    recommendation: str

_SEED_SERVICES: dict[str, ServiceStatusRecord] = {
    "gpu-scheduler": ServiceStatusRecord(
        service_name="gpu-scheduler",
        display_name="算力调度器 (GPU Scheduler)",
        health="healthy",
        oncall_engineer="林致远 (Oncall-A)",
        oncall_channel="#nebulaops-gpu-sre",
        shift_window="Asia/Shanghai 09:00-21:00 主班",
        error_rate_5m_pct=0.04,
        latency_p95_ms=42,
        summary="A100/H800 算力队列分配正常，当前无排队阻塞。",
    ),
    "inference-gateway": ServiceStatusRecord(
        service_name="inference-gateway",
        display_name="模型推理网关 (Inference Gateway)",
        health="degraded",
        oncall_engineer="陈思敏 (Oncall-B)",
        oncall_channel="#nebulaops-gateway-sre",
        shift_window="Asia/Shanghai 24h 轮值备班",
        error_rate_5m_pct=1.28,
        latency_p95_ms=315,
        summary="华东 B 区部分流式上游连接波动，P95 延迟轻度抬升。",
    ),
    "vector-db": ServiceStatusRecord(
        service_name="vector-db",
        display_name="向量检索集群 (Vector DB)",
        health="healthy",
        oncall_engineer="周明轩 (Oncall-C)",
        oncall_channel="#nebulaops-storage-sre",
        shift_window="Asia/Shanghai 09:00-21:00 主班",
        error_rate_5m_pct=0.01,
        latency_p95_ms=19,
        summary="Qdrant 分片副本同步健康，磁盘水位 46%。",
    ),
    "billing-core": ServiceStatusRecord(
        service_name="billing-core",
        display_name="计费与配额中心 (Billing Core)",
        health="healthy",
        oncall_engineer="许若晴 (Oncall-D)",
        oncall_channel="#nebulaops-finops-sre",
        shift_window="Asia/Shanghai 工作日主班",
        error_rate_5m_pct=0.00,
        latency_p95_ms=28,
        summary="Token 计量流水消费平稳，零积压。",
    ),
}

_SEED_TICKETS: tuple[OpsTicketRecord, ...] = (
    OpsTicketRecord(
        ticket_id="INC-2026-0001",
        title="推理网关华东节点偶发 TLS 握手超时排查",
        service_name="inference-gateway",
        severity="high",
        status="investigating",
        summary="巡检观测到 14:10~14:15 UTC 上游模型网关 P95 延迟上升至 315ms，已切流备用线路。",
        requester="nebulaops-monitor",
        created_at="2026-12-10T06:15:00Z",
    ),
    OpsTicketRecord(
        ticket_id="INC-2026-0002",
        title="GPU 算力池周末扩缩容参数核对",
        service_name="gpu-scheduler",
        severity="low",
        status="resolved",
        summary="已完成弹性节点池最小预留配额参数更新与压测确认。",
        requester="platform-ops",
        created_at="2026-12-10T02:30:00Z",
    ),
)

_FREEZE_RULES: dict[str, _FreezeRule] = {
    "gpu-scheduler": _FreezeRule(
        frozen=True,
        window_name="核心算力峰值保障冻结窗口 (Core-Compute-Freeze)",
        policy_level="strict_freeze",
        reason="gpu-scheduler 当前处于高峰训练任务保障期（每日 18:00-24:00 CST 与大型模型作业期间严禁未审批变更）。",
        recommendation="禁止直接执行生产发版，请创建变更豁免审批工单并通知主值班林致远评估窗口期。",
    ),
    "inference-gateway": _FreezeRule(
        frozen=True,
        window_name="网关异常观察期管控窗口 (Degraded-Guard-Freeze)",
        policy_level="approval_required",
        reason="inference-gateway 处于 degraded 观察状态，临时冻结常规配置推送以免叠加扰动。",
        recommendation="仅允许以紧急止血回滚类工单进入人工复核流程，常规功能发布延后。",
    ),
    "vector-db": _FreezeRule(
        frozen=False,
        window_name="常规可变更窗口 (Standard-Release-Window)",
        policy_level="open_window",
        reason="vector-db 状态健康，当前未命中大促或维护冻结规则。",
        recommendation="允许按标准灰度变更流程提交执行并附回滚方案。",
    ),
    "billing-core": _FreezeRule(
        frozen=False,
        window_name="常规可变更窗口 (Standard-Release-Window)",
        policy_level="open_window",
        reason="billing-core 非月底结算日，当前允许受控变更。",
        recommendation="确认单测与配额校验基线后可推进变更发布。",
    ),
}

_AUDIT_EVENTS: tuple[QueryAuthAuditEvent, ...] = (
    QueryAuthAuditEvent(
        event_id="AUD-9001",
        action="change_window.verify",
        actor="svc-dify-custom-tool",
        timestamp_utc="2026-12-10T14:00:00Z",
    ),
    QueryAuthAuditEvent(
        event_id="AUD-9002",
        action="ticket.create",
        actor="nebulaops-agent",
        timestamp_utc="2026-12-10T14:12:00Z",
    ),
)


class NebulaOpsStore:
    """线程安全的 NebulaOps 内存态运维数据仓库。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._tickets: list[OpsTicketRecord] = []
        self._next_seq = 1
        self._callbacks: list[WebhookCallbackRecord] = []
        self._callbacks_by_run: dict[str, WebhookCallbackRecord] = {}
        self._next_callback_seq = 1
        self.reset()

    def reset(self) -> int:
        """清空并恢复种子运维工单，保证重复演示与单测幂等。"""
        with self._lock:
            self._tickets = [item.model_copy(deep=True) for item in _SEED_TICKETS]
            self._next_seq = len(self._tickets) + 1
            self._callbacks.clear()
            self._callbacks_by_run.clear()
            self._next_callback_seq = 1
            return len(self._tickets)

    def ticket_count(self) -> int:
        """返回当前工单总数。"""
        with self._lock:
            return len(self._tickets)

    def list_services(self) -> list[ServiceStatusRecord]:
        """返回全部已知核心服务的健康状态列表（始终返回新列表副本）。"""
        return [record.model_copy(deep=True) for record in _SEED_SERVICES.values()]

    def get_service_status(self, service_name: str) -> ServiceStatusRecord | None:
        """按服务名查询实时状态；不存在时返回 None 由路由层转 404。"""
        record = _SEED_SERVICES.get(service_name.strip().lower())
        return record.model_copy(deep=True) if record is not None else None

    def list_tickets(
        self,
        service_name: str = "",
        status_filter: str = "",
        severity_filter: str = "",
    ) -> list[OpsTicketRecord]:
        """按可选条件检索运维工单列表，无匹配时统一返回空列表 []。"""
        svc = service_name.strip().lower()
        st = status_filter.strip().lower()
        sev = severity_filter.strip().lower()

        with self._lock:
            matched: list[OpsTicketRecord] = []
            for ticket in self._tickets:
                if svc and ticket.service_name.lower() != svc:
                    continue
                if st and ticket.status.lower() != st:
                    continue
                if sev and ticket.severity.lower() != sev:
                    continue
                matched.append(ticket.model_copy(deep=True))
            return matched

    def create_ticket(self, payload: CreateTicketRequest) -> OpsTicketRecord:
        """创建并持久化一条标准化运维工单。"""
        with self._lock:
            ticket_id = f"INC-2026-{self._next_seq:04d}"
            self._next_seq += 1
            created = OpsTicketRecord(
                ticket_id=ticket_id,
                title=payload.title.strip(),
                service_name=payload.service_name.strip().lower(),
                severity=payload.severity,
                status="open",
                summary=payload.summary.strip(),
                requester=payload.requester.strip(),
                created_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            )
            self._tickets.append(created)
            return created.model_copy(deep=True)

    def check_change_window(self, service_name: str, target_time: str = "") -> ChangeFreezeCheckResponse:
        """
        核查服务在目标时间是否处于变更冻结窗口。

        Args:
            service_name: NebulaOps 服务名。
            target_time: 可选 ISO-8601 目标时间；为空时按当前 UTC 时间核查。
        """
        normalized_svc = service_name.strip().lower()
        checked_at = target_time.strip() or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        rule = _FREEZE_RULES.get(normalized_svc)
        if rule is not None:
            return ChangeFreezeCheckResponse(
                service_name=normalized_svc,
                checked_at=checked_at,
                frozen=rule.frozen,
                window_name=rule.window_name,
                policy_level=rule.policy_level,  # type: ignore[arg-type]
                reason=rule.reason,
                recommendation=rule.recommendation,
            )

        return ChangeFreezeCheckResponse(
            service_name=normalized_svc,
            checked_at=checked_at,
            frozen=True,
            window_name="未登记服务默认保护策略 (Unregistered-Guard)",
            policy_level="approval_required",
            reason=f"服务 {normalized_svc} 尚未在发布管控矩阵注册，按安全默认规则暂冻结自动变更。",
            recommendation="请先核对服务标识（如 gpu-scheduler、inference-gateway、vector-db、billing-core）或提交人工变更工单。",
        )

    def recent_audit_events(self) -> list[QueryAuthAuditEvent]:
        """返回脱敏审计回执样本列表。"""
        return [event.model_copy(deep=True) for event in _AUDIT_EVENTS]

    def record_webhook_callback(
        self, payload: DocCallbackPayload, auth_mode: str
    ) -> tuple[WebhookCallbackRecord, bool]:
        """
        基于 workflow_run_id 幂等写入长文档解析异步回调记录。

        Returns:
            `(record, deduplicated)` 二元组。
        """
        run_id = payload.workflow_run_id.strip()
        with self._lock:
            existing = self._callbacks_by_run.get(run_id)
            if existing is not None:
                return existing.model_copy(deep=True), True

            cb_id = f"CBK-2026-{self._next_callback_seq:04d}"
            self._next_callback_seq += 1
            record = WebhookCallbackRecord(
                callback_id=cb_id,
                workflow_run_id=run_id,
                task_id=payload.task_id.strip(),
                document_name=payload.document_name.strip() or "unknown",
                auth_mode=auth_mode,
                status=payload.status,
                total_chunks=payload.total_chunks,
                failed_chunks=payload.failed_chunks,
                report_summary=payload.report_summary.strip(),
                structured_report=dict(payload.structured_report),
                received_at=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            )
            self._callbacks.append(record)
            self._callbacks_by_run[run_id] = record
            return record.model_copy(deep=True), False

    def list_webhook_callbacks(self, workflow_run_id: str = "") -> list[WebhookCallbackRecord]:
        """检索异步回调接收记录（倒序），无匹配时统一返回 []。"""
        target_run = workflow_run_id.strip()
        with self._lock:
            matched: list[WebhookCallbackRecord] = []
            for record in reversed(self._callbacks):
                if target_run and record.workflow_run_id != target_run:
                    continue
                matched.append(record.model_copy(deep=True))
            return matched
