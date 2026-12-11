"""
NebulaOps 线程安全内存数据仓库（服务目录、冻结窗口规则与可重置运维工单）。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import secrets
import threading
import time

from nebulaops_api.models import (
    ActionRiskLevel,
    AuditOperationOutcome,
    ChangeFreezeCheckResponse,
    CreateTicketRequest,
    DocCallbackPayload,
    ExecuteServiceActionRequest,
    ExecuteServiceActionResponse,
    OperationAuditRecord,
    OpsTicketRecord,
    PrepareServiceActionRequest,
    PrepareServiceActionResponse,
    QueryAuthAuditEvent,
    ServiceStatusRecord,
    WebhookCallbackRecord,
)


class ActionGuardError(Exception):
    """受控写操作安全护栏阻断异常（由路由层转为对应 HTTP 403 / 404 / 409）。"""

    def __init__(self, status_code: int, detail: str, audit_id: str = "") -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail
        self.audit_id = audit_id


@dataclass(frozen=True, slots=True)
class _FreezeRule:
    """内部冻结窗口规则定义。"""

    frozen: bool
    window_name: str
    policy_level: str
    reason: str
    recommendation: str


@dataclass(slots=True)
class _ActionProposal:
    """两阶段受控写操作预检草案与一次性令牌状态。"""

    proposal_id: str
    confirm_token: str
    token_preview: str
    service_name: str
    action_type: str
    target_value: str
    reason: str
    requester: str
    expires_at: str
    expires_at_epoch: float
    consumed: bool = False


_RISK_BY_POLICY: dict[str, ActionRiskLevel] = {
    "strict_freeze": "critical",
    "approval_required": "high",
    "open_window": "medium",
}


def _mask_confirm_token(raw_token: str) -> str:
    """将确认令牌脱敏为审计可见摘要，绝不在审计流水中保留明文令牌。"""
    tok = raw_token.strip()
    if not tok:
        return "(none)"
    if len(tok) <= 8:
        return "***"
    return f"{tok[:6]}***{tok[-4:]}"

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
        self._services: dict[str, ServiceStatusRecord] = {}
        self._tickets: list[OpsTicketRecord] = []
        self._next_seq = 1
        self._callbacks: list[WebhookCallbackRecord] = []
        self._callbacks_by_run: dict[str, WebhookCallbackRecord] = {}
        self._next_callback_seq = 1
        self._proposals_by_token: dict[str, _ActionProposal] = {}
        self._next_proposal_seq = 1
        self._operation_audits: list[OperationAuditRecord] = []
        self._next_audit_seq = 1
        self.reset()

    def reset(self) -> int:
        """清空并恢复种子运维工单与服务状态，保证重复演示与单测幂等。"""
        with self._lock:
            self._services = {k: v.model_copy(deep=True) for k, v in _SEED_SERVICES.items()}
            self._tickets = [item.model_copy(deep=True) for item in _SEED_TICKETS]
            self._next_seq = len(self._tickets) + 1
            self._callbacks.clear()
            self._callbacks_by_run.clear()
            self._next_callback_seq = 1
            self._proposals_by_token.clear()
            self._next_proposal_seq = 1
            self._operation_audits.clear()
            self._next_audit_seq = 1
            return len(self._tickets)

    def ticket_count(self) -> int:
        """返回当前工单总数。"""
        with self._lock:
            return len(self._tickets)

    def list_services(self) -> list[ServiceStatusRecord]:
        """返回全部已知核心服务的健康状态列表（始终返回新列表副本）。"""
        with self._lock:
            return [record.model_copy(deep=True) for record in self._services.values()]

    def get_service_status(self, service_name: str) -> ServiceStatusRecord | None:
        """按服务名查询实时状态；不存在时返回 None 由路由层转 404。"""
        with self._lock:
            record = self._services.get(service_name.strip().lower())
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

    def _append_operation_audit(
        self,
        *,
        proposal_id: str,
        service_name: str,
        action_type: str,
        target_value: str,
        outcome: AuditOperationOutcome,
        token_preview: str,
        requester: str,
        detail: str,
    ) -> OperationAuditRecord:
        """在持锁状态下追加不可变受控写操作审计事件。"""
        audit_id = f"OPA-2026-{self._next_audit_seq:04d}"
        self._next_audit_seq += 1
        record = OperationAuditRecord(
            audit_id=audit_id,
            proposal_id=proposal_id,
            service_name=service_name,
            action_type=action_type,
            target_value=target_value,
            outcome=outcome,
            token_preview=token_preview,
            requester=requester,
            detail=detail,
            timestamp_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )
        self._operation_audits.append(record)
        return record

    def prepare_service_action(
        self,
        payload: PrepareServiceActionRequest,
        *,
        ttl_seconds: int = 600,
    ) -> PrepareServiceActionResponse | None:
        """
        两阶段写操作第一阶段：核查目标服务与冻结策略、签发一次性 confirm_token 并写入 prepared 审计。
        若目标服务不存在则返回 None。
        """
        svc = payload.service_name.strip().lower()
        target = payload.target_value.strip()
        reason = payload.reason.strip()
        requester = payload.requester.strip() or "nebulaops-agent"

        with self._lock:
            svc_record = self._services.get(svc)
            if svc_record is None:
                return None

            rule = _FREEZE_RULES.get(svc)
            frozen = rule.frozen if rule is not None else True
            policy_level = rule.policy_level if rule is not None else "approval_required"
            risk_level = _RISK_BY_POLICY.get(policy_level, "high")

            proposal_id = f"PRP-2026-{self._next_proposal_seq:04d}"
            self._next_proposal_seq += 1
            confirm_token = f"cfm_{secrets.token_urlsafe(18)}"
            token_preview = _mask_confirm_token(confirm_token)
            effective_ttl = max(0, ttl_seconds)
            now_utc = datetime.now(timezone.utc)
            expires_at = (now_utc + timedelta(seconds=effective_ttl)).strftime("%Y-%m-%dT%H:%M:%SZ")
            expires_at_epoch = time.time() + effective_ttl

            proposal = _ActionProposal(
                proposal_id=proposal_id,
                confirm_token=confirm_token,
                token_preview=token_preview,
                service_name=svc,
                action_type=payload.action_type,
                target_value=target,
                reason=reason,
                requester=requester,
                expires_at=expires_at,
                expires_at_epoch=expires_at_epoch,
                consumed=False,
            )
            self._proposals_by_token[confirm_token] = proposal

            freeze_note = (
                f"当前服务命中冻结策略 ({policy_level})：{rule.reason}"
                if rule is not None and rule.frozen
                else f"当前服务处于可变更窗口 ({policy_level})，健康状态为 {svc_record.health}。"
            )
            risk_summary = (
                f"[{risk_level.upper()}] 拟对 {svc} 执行 {payload.action_type} -> {target!r}；"
                f"依据：{reason}。{freeze_note}"
            )
            confirmation_prompt = (
                f"请在明确核对以上风险后向用户二次确认：服务={svc}，动作={payload.action_type}，"
                f"目标值={target}，预检编号={proposal_id}，确认令牌={confirm_token}。"
            )

            self._append_operation_audit(
                proposal_id=proposal_id,
                service_name=svc,
                action_type=payload.action_type,
                target_value=target,
                outcome="prepared",
                token_preview=token_preview,
                requester=requester,
                detail=f"预检草案签发成功（{risk_level} / {policy_level}），等待二次确认。",
            )
            return PrepareServiceActionResponse(
                proposal_id=proposal_id,
                confirm_token=confirm_token,
                token_preview=token_preview,
                expires_at=expires_at,
                service_name=svc,
                action_type=payload.action_type,
                target_value=target,
                frozen=frozen,
                policy_level=policy_level,
                risk_level=risk_level,
                risk_summary=risk_summary,
                requires_confirmation=True,
                confirmation_prompt=confirmation_prompt,
            )

    def execute_service_action(
        self,
        payload: ExecuteServiceActionRequest,
    ) -> ExecuteServiceActionResponse:
        """
        两阶段写操作第二阶段：严格校验 confirm_token（存在性/未消费/未过期/参数一致性），
        任何违规立即记录 blocked 不可变审计并抛出 ActionGuardError；校验通过则原子消费令牌并应用变更。
        """
        svc = payload.service_name.strip().lower()
        target = payload.target_value.strip()
        requester = payload.requester.strip() or "nebulaops-agent"
        tok = payload.confirm_token.strip()
        submitted_preview = _mask_confirm_token(tok)

        with self._lock:
            # 1. 缺失令牌拦截 -> 403 + blocked 审计
            if not tok:
                audit = self._append_operation_audit(
                    proposal_id="(missing)",
                    service_name=svc,
                    action_type=payload.action_type,
                    target_value=target,
                    outcome="blocked",
                    token_preview="(none)",
                    requester=requester,
                    detail="拦截未确认直写：缺少 confirm_token，须先调用 prepareServiceAction 并获用户确认。",
                )
                raise ActionGuardError(
                    status_code=403,
                    audit_id=audit.audit_id,
                    detail=(
                        f"受控写操作已被护栏拦截（审计 {audit.audit_id}）：缺少一次性 confirm_token，"
                        "请先调用 prepareServiceAction 并在用户明确确认后再携带令牌执行。"
                    ),
                )

            # 2. 不存在或伪造令牌拦截 -> 403 + blocked 审计
            proposal = self._proposals_by_token.get(tok)
            if proposal is None:
                audit = self._append_operation_audit(
                    proposal_id="(unknown)",
                    service_name=svc,
                    action_type=payload.action_type,
                    target_value=target,
                    outcome="blocked",
                    token_preview=submitted_preview,
                    requester=requester,
                    detail="拦截无效或伪造令牌：confirm_token 未在预检中心登记。",
                )
                raise ActionGuardError(
                    status_code=403,
                    audit_id=audit.audit_id,
                    detail=(
                        f"受控写操作已被护栏拦截（审计 {audit.audit_id}）：confirm_token 无效或未通过预检。"
                    ),
                )

            # 3. 令牌重放（已消费）拦截 -> 409 + blocked 审计
            if proposal.consumed:
                audit = self._append_operation_audit(
                    proposal_id=proposal.proposal_id,
                    service_name=svc,
                    action_type=payload.action_type,
                    target_value=target,
                    outcome="blocked",
                    token_preview=proposal.token_preview,
                    requester=requester,
                    detail="拦截令牌重放：confirm_token 已被消费，禁止重复执行相同变更。",
                )
                raise ActionGuardError(
                    status_code=409,
                    audit_id=audit.audit_id,
                    detail=(
                        f"受控写操作已被幂等护栏拦截（审计 {audit.audit_id}）："
                        f"令牌 {proposal.token_preview} 已消费，请重新发起 prepareServiceAction。"
                    ),
                )

            # 4. 令牌过期拦截 -> 403 + blocked 审计
            if time.time() >= proposal.expires_at_epoch:
                audit = self._append_operation_audit(
                    proposal_id=proposal.proposal_id,
                    service_name=svc,
                    action_type=payload.action_type,
                    target_value=target,
                    outcome="blocked",
                    token_preview=proposal.token_preview,
                    requester=requester,
                    detail="拦截过期令牌：confirm_token 已超过有效确认窗口。",
                )
                raise ActionGuardError(
                    status_code=403,
                    audit_id=audit.audit_id,
                    detail=(
                        f"受控写操作已被护栏拦截（审计 {audit.audit_id}）："
                        "confirm_token 已过期，请重新执行 prepareServiceAction 生成新令牌。"
                    ),
                )

            # 5. 参数一致性校验（防 LLM 幻觉或中间篡改目标服务/动作/值）-> 403 + blocked 审计
            if (
                proposal.service_name != svc
                or proposal.action_type != payload.action_type
                or proposal.target_value != target
            ):
                audit = self._append_operation_audit(
                    proposal_id=proposal.proposal_id,
                    service_name=svc,
                    action_type=payload.action_type,
                    target_value=target,
                    outcome="blocked",
                    token_preview=proposal.token_preview,
                    requester=requester,
                    detail=(
                        "拦截参数篡改：令牌绑定 "
                        f"({proposal.service_name}/{proposal.action_type}/{proposal.target_value}) "
                        f"与提交参数 ({svc}/{payload.action_type}/{target}) 不一致。"
                    ),
                )
                raise ActionGuardError(
                    status_code=403,
                    audit_id=audit.audit_id,
                    detail=(
                        f"受控写操作已被护栏拦截（审计 {audit.audit_id}）："
                        "执行参数与预检草案不一致，禁止修改确认范围。"
                    ),
                )

            # 6. 原子消费令牌并实施业务状态变更 -> 写入 executed 审计
            current_svc = self._services.get(svc)
            if current_svc is None:
                raise ActionGuardError(
                    status_code=404,
                    detail=f"未找到名为 {svc!r} 的 NebulaOps 服务。",
                )

            proposal.consumed = True
            executed_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

            if payload.action_type == "toggle_maintenance":
                normalized_health = target.lower()
                if normalized_health in {"healthy", "degraded", "maintenance"}:
                    new_health = normalized_health
                else:
                    new_health = "maintenance"
                updated = current_svc.model_copy(
                    update={
                        "health": new_health,
                        "summary": f"{current_svc.summary} [维护状态已切换为 {new_health}，草案 {proposal.proposal_id}]",
                    }
                )
                self._services[svc] = updated
                effect_summary = (
                    f"已将服务 {svc} 健康状态切换为 {new_health}（草案 {proposal.proposal_id}，目标值={target}）。"
                )
            elif payload.action_type == "scale_quota":
                updated = current_svc.model_copy(
                    update={
                        "summary": f"{current_svc.summary} [已完成受控配额调整 {target}，草案 {proposal.proposal_id}]",
                    }
                )
                self._services[svc] = updated
                effect_summary = (
                    f"已完成服务 {svc} 受控配额调整 {target}（草案 {proposal.proposal_id}）。"
                )
            else:
                ticket_id = f"INC-2026-{self._next_seq:04d}"
                self._next_seq += 1
                sev = target.lower() if target.lower() in {"low", "medium", "high", "critical"} else "critical"
                escalated = OpsTicketRecord(
                    ticket_id=ticket_id,
                    title=f"[受控升级] {svc} 事件等级提升至 {sev}",
                    service_name=svc,
                    severity=sev,  # type: ignore[arg-type]
                    status="investigating",
                    summary=f"经 confirm_token 确认升级：{proposal.reason}（草案 {proposal.proposal_id}）",
                    requester=requester,
                    created_at=executed_at,
                )
                self._tickets.append(escalated)
                effect_summary = (
                    f"已将 {svc} 关联事件升级为 {sev} 并生成跟踪工单 {ticket_id}（草案 {proposal.proposal_id}）。"
                )

            audit = self._append_operation_audit(
                proposal_id=proposal.proposal_id,
                service_name=svc,
                action_type=payload.action_type,
                target_value=target,
                outcome="executed",
                token_preview=proposal.token_preview,
                requester=requester,
                detail=effect_summary,
            )
            return ExecuteServiceActionResponse(
                executed=True,
                audit_id=audit.audit_id,
                proposal_id=proposal.proposal_id,
                service_name=svc,
                action_type=payload.action_type,
                target_value=target,
                token_preview=proposal.token_preview,
                effect_summary=effect_summary,
                executed_at=executed_at,
            )

    def list_operation_audits(
        self,
        *,
        service_name: str = "",
        outcome: str = "",
        action_type: str = "",
        limit: int = 20,
    ) -> list[OperationAuditRecord]:
        """按可选条件倒序检索不可变操作审计流水，无匹配时统一返回空数组 []。"""
        target_svc = service_name.strip().lower()
        target_outcome = outcome.strip().lower()
        target_action = action_type.strip().lower()
        cap = max(1, min(limit, 100))

        with self._lock:
            matched: list[OperationAuditRecord] = []
            for record in reversed(self._operation_audits):
                if target_svc and record.service_name.lower() != target_svc:
                    continue
                if target_outcome and record.outcome.lower() != target_outcome:
                    continue
                if target_action and record.action_type.lower() != target_action:
                    continue
                matched.append(record.model_copy(deep=True))
                if len(matched) >= cap:
                    break
            return matched
