"""
NebulaOps 故障排查与运维诊断领域数据及只读查询引擎（空安全集合约定）。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class SanitizedLogEntry:
    """已脱敏服务日志条目模型。"""

    timestamp: str
    service_name: str
    level: str
    trace_id: str
    host: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        """转为可 JSON 序列化字典。"""
        return {
            "timestamp": self.timestamp,
            "service_name": self.service_name,
            "level": self.level,
            "trace_id": self.trace_id,
            "host": self.host,
            "message": self.message,
        }


@dataclass(frozen=True, slots=True)
class ComputeNodeMetric:
    """计算/GPU 节点资源与显存负载快照模型。"""

    node_id: str
    cluster: str
    role: str
    status: str
    cpu_utilization_pct: float
    memory_used_gib: float
    memory_total_gib: float
    gpu_model: str
    gpu_count: int
    gpu_utilization_pct: float
    vram_used_gib: float
    vram_total_gib: float
    active_jobs: int
    captured_at: str

    def to_dict(self) -> dict[str, Any]:
        """转为可 JSON 序列化字典。"""
        return {
            "node_id": self.node_id,
            "cluster": self.cluster,
            "role": self.role,
            "status": self.status,
            "cpu_utilization_pct": self.cpu_utilization_pct,
            "memory_used_gib": self.memory_used_gib,
            "memory_total_gib": self.memory_total_gib,
            "gpu_model": self.gpu_model,
            "gpu_count": self.gpu_count,
            "gpu_utilization_pct": self.gpu_utilization_pct,
            "vram_used_gib": self.vram_used_gib,
            "vram_total_gib": self.vram_total_gib,
            "active_jobs": self.active_jobs,
            "captured_at": self.captured_at,
        }


@dataclass(frozen=True, slots=True)
class ServiceHealthState:
    """服务当前健康度与变更冻结窗口评估规则。"""

    service_name: str
    health: str
    error_rate_5m_pct: float
    latency_p95_ms: int
    freeze_active: bool
    freeze_window_name: str
    policy_level: str
    reason: str
    recommendation: str


_SANITIZED_LOGS: tuple[SanitizedLogEntry, ...] = (
    SanitizedLogEntry(
        timestamp="2026-12-10T14:21:08Z",
        service_name="inference-gateway",
        level="ERROR",
        trace_id="tr-9f41a8c2",
        host="gateway-east-b-02",
        message="Upstream streaming pool timeout after 15000ms (upstream=[MASKED_HOST], token=Bearer [REDACTED])",
    ),
    SanitizedLogEntry(
        timestamp="2026-12-10T14:22:15Z",
        service_name="inference-gateway",
        level="WARN",
        trace_id="tr-9f41b019",
        host="gateway-east-b-01",
        message="Circuit breaker half-open on route /v1/chat/completions; fallback queue engaged (caller=[MASKED_IP])",
    ),
    SanitizedLogEntry(
        timestamp="2026-12-10T14:25:42Z",
        service_name="gpu-scheduler",
        level="WARN",
        trace_id="tr-7c10e331",
        host="sched-core-01",
        message="Node nebula-gpu-02 VRAM utilization reached 89.4%; deferring new 80G pod placement",
    ),
    SanitizedLogEntry(
        timestamp="2026-12-10T14:26:03Z",
        service_name="gpu-scheduler",
        level="INFO",
        trace_id="tr-7c10e508",
        host="sched-core-01",
        message="Scheduled job job-train-4418 onto nebula-gpu-01 (gpus=4, tenant=[MASKED_UID])",
    ),
    SanitizedLogEntry(
        timestamp="2026-12-10T14:27:11Z",
        service_name="vector-db",
        level="INFO",
        trace_id="tr-3d82011a",
        host="qdrant-shard-01",
        message="Segment compaction completed cleanly; p95=19ms disk_usage_pct=46",
    ),
    SanitizedLogEntry(
        timestamp="2026-12-10T14:28:30Z",
        service_name="billing-core",
        level="ERROR",
        trace_id="tr-6a909ff0",
        host="billing-worker-01",
        message="Reconciliation checksum delayed for batch #20261210-B2; automatic retry succeeded (account=[MASKED_UID])",
    ),
)

_COMPUTE_NODES: tuple[ComputeNodeMetric, ...] = (
    ComputeNodeMetric(
        node_id="nebula-gpu-01",
        cluster="east-a",
        role="gpu-compute",
        status="healthy",
        cpu_utilization_pct=44.5,
        memory_used_gib=186.0,
        memory_total_gib=512.0,
        gpu_model="NVIDIA-A100-80GB",
        gpu_count=8,
        gpu_utilization_pct=62.5,
        vram_used_gib=384.0,
        vram_total_gib=640.0,
        active_jobs=6,
        captured_at="2026-12-10T14:30:00Z",
    ),
    ComputeNodeMetric(
        node_id="nebula-gpu-02",
        cluster="east-b",
        role="gpu-compute",
        status="degraded",
        cpu_utilization_pct=78.2,
        memory_used_gib=410.5,
        memory_total_gib=512.0,
        gpu_model="NVIDIA-H800-80GB",
        gpu_count=8,
        gpu_utilization_pct=91.8,
        vram_used_gib=572.2,
        vram_total_gib=640.0,
        active_jobs=11,
        captured_at="2026-12-10T14:30:00Z",
    ),
    ComputeNodeMetric(
        node_id="nebula-cpu-03",
        cluster="east-b",
        role="gateway-ingress",
        status="degraded",
        cpu_utilization_pct=71.0,
        memory_used_gib=49.2,
        memory_total_gib=64.0,
        gpu_model="none",
        gpu_count=0,
        gpu_utilization_pct=0.0,
        vram_used_gib=0.0,
        vram_total_gib=0.0,
        active_jobs=42,
        captured_at="2026-12-10T14:30:00Z",
    ),
)

_SERVICE_STATES: dict[str, ServiceHealthState] = {
    "gpu-scheduler": ServiceHealthState(
        service_name="gpu-scheduler",
        health="healthy",
        error_rate_5m_pct=0.04,
        latency_p95_ms=42,
        freeze_active=False,
        freeze_window_name="NORMAL-WINDOW",
        policy_level="ALLOW_LOW_RISK",
        reason="算力调度器健康且处于常规变更窗口，前置错误率远低于 0.5% 红线。",
        recommendation="允许执行低风险灰度或重启变更，建议按单个集群分批推进。",
    ),
    "vector-db": ServiceHealthState(
        service_name="vector-db",
        health="healthy",
        error_rate_5m_pct=0.01,
        latency_p95_ms=19,
        freeze_active=False,
        freeze_window_name="NORMAL-WINDOW",
        policy_level="ALLOW_LOW_RISK",
        reason="Qdrant 分片同步正常且磁盘水位 46%，无异常阻塞告警。",
        recommendation="可执行副本滚动维护，保持至少 1 个同步副本在线。",
    ),
    "inference-gateway": ServiceHealthState(
        service_name="inference-gateway",
        health="degraded",
        error_rate_5m_pct=1.28,
        latency_p95_ms=315,
        freeze_active=True,
        freeze_window_name="DEGRADED-GUARD-2026-W50",
        policy_level="BLOCK_NON_EMERGENCY",
        reason="华东 B 区流式上游波动（P95 延迟 315ms，错误率 1.28%），当前触发降级保护冻结。",
        recommendation="暂缓非紧急发布，优先排障或下线异常上游节点后再发起变更。",
    ),
    "billing-core": ServiceHealthState(
        service_name="billing-core",
        health="healthy",
        error_rate_5m_pct=0.00,
        latency_p95_ms=28,
        freeze_active=True,
        freeze_window_name="FINOPS-SETTLEMENT-2026-12",
        policy_level="BLOCK_ALL_CHANGES",
        reason="月度账单核对结算冻结窗口期内禁止非紧急生产发布。",
        recommendation="延后至 22:00 UTC+8 结算窗口关闭后再提交变更。",
    ),
}

_ALLOWED_LOG_LEVELS = frozenset({"ALL", "INFO", "WARN", "ERROR"})


def query_sanitized_logs(
    service_name: str = "",
    level: str = "ALL",
    keyword: str = "",
    limit: int = 10,
) -> dict[str, Any]:
    """按服务名、严重级别与关键词检索脱敏日志；无匹配时统一返回空列表。"""
    normalized_service = service_name.strip().lower()
    normalized_level = (level or "ALL").strip().upper()
    if normalized_level not in _ALLOWED_LOG_LEVELS:
        raise ValueError(f"不支持的日志级别：{level!r}，可选值：{sorted(_ALLOWED_LOG_LEVELS)}")
    if limit < 1 or limit > 50:
        raise ValueError("limit 参数必须在 1 到 50 之间")

    normalized_keyword = keyword.strip().lower()
    matched: list[dict[str, Any]] = []
    for entry in _SANITIZED_LOGS:
        if normalized_service and normalized_service != "all" and entry.service_name != normalized_service:
            continue
        if normalized_level != "ALL" and entry.level != normalized_level:
            continue
        if normalized_keyword and normalized_keyword not in entry.message.lower():
            continue
        matched.append(entry.to_dict())
        if len(matched) >= limit:
            break

    return {
        "filters": {
            "service_name": normalized_service or "all",
            "level": normalized_level,
            "keyword": keyword.strip(),
            "limit": limit,
        },
        "total": len(matched),
        "logs": matched,
    }


def query_compute_metrics(node_id: str = "", cluster: str = "") -> dict[str, Any]:
    """查询计算/GPU 节点负载与显存指标快照；无匹配时返回空列表与零计数。"""
    normalized_node = node_id.strip().lower()
    normalized_cluster = cluster.strip().lower()

    matched: list[dict[str, Any]] = []
    for item in _COMPUTE_NODES:
        if normalized_node and item.node_id != normalized_node:
            continue
        if normalized_cluster and item.cluster != normalized_cluster:
            continue
        matched.append(item.to_dict())

    degraded_count = sum(1 for item in matched if item["status"] != "healthy")
    return {
        "filters": {
            "node_id": normalized_node or "all",
            "cluster": normalized_cluster or "all",
        },
        "total": len(matched),
        "degraded_count": degraded_count,
        "nodes": matched,
    }


def evaluate_change_readiness(
    service_name: str,
    change_type: str = "rolling-restart",
    target_version: str = "",
) -> dict[str, Any]:
    """评估指定服务在发起变更前是否满足健康状态与变更窗口前置条件。"""
    normalized_service = service_name.strip().lower()
    normalized_change = (change_type or "rolling-restart").strip().lower()
    normalized_version = target_version.strip()

    state = _SERVICE_STATES.get(normalized_service)
    if state is None:
        return {
            "service_name": normalized_service,
            "known_service": False,
            "change_type": normalized_change,
            "target_version": normalized_version,
            "allowed": False,
            "decision": "UNKNOWN_SERVICE",
            "health": "unknown",
            "freeze_window": {"active": False, "window_name": "", "policy_level": ""},
            "blocking_reasons": [f"未在 NebulaOps 目录中登记服务：{service_name!r}"],
            "recommended_actions": ["先确认服务标识符，或检索可用服务（gpu-scheduler / inference-gateway / vector-db / billing-core）"],
        }

    blocking_reasons: list[str] = []
    if state.health != "healthy":
        blocking_reasons.append(
            f"服务当前处于 {state.health} 状态（5 分钟错误率 {state.error_rate_5m_pct}%，P95 延迟 {state.latency_p95_ms}ms）"
        )
    if state.freeze_active and normalized_change != "emergency-hotfix":
        blocking_reasons.append(
            f"当前命中变更冻结窗口 {state.freeze_window_name}（策略级别：{state.policy_level}）"
        )

    if blocking_reasons:
        decision = "BLOCKED"
        allowed = False
    elif state.freeze_active and normalized_change == "emergency-hotfix":
        decision = "MANUAL_REVIEW"
        allowed = False
        blocking_reasons.append(
            f"紧急热修变更命中冻结窗口 {state.freeze_window_name}，需值班 SRE 人工二次放行"
        )
    else:
        decision = "APPROVED"
        allowed = True

    return {
        "service_name": state.service_name,
        "known_service": True,
        "change_type": normalized_change,
        "target_version": normalized_version,
        "allowed": allowed,
        "decision": decision,
        "health": state.health,
        "freeze_window": {
            "active": state.freeze_active,
            "window_name": state.freeze_window_name,
            "policy_level": state.policy_level,
        },
        "blocking_reasons": blocking_reasons,
        "recommended_actions": [state.recommendation],
    }
