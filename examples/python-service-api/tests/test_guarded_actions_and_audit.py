"""
Stage 5 Phase C5（05-07）：受控写操作两阶段确认护栏与不可变审计流水契约测试。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from nebulaops_api.app import create_app
from nebulaops_api.config import ApiSettings

TEST_API_KEY = "test-nebulaops-guarded-token"


def _make_client(*, ttl_seconds: int = 600) -> TestClient:
    app = create_app(
        ApiSettings(
            host="127.0.0.1",
            port=8080,
            public_base_url="https://nebulaops-api.example.com",
            api_key=TEST_API_KEY,
            action_token_ttl_seconds=ttl_seconds,
        )
    )
    return TestClient(app)


def test_guarded_action_schema_exposes_10_flat_operations_without_anyof() -> None:
    """校验 OpenAPI 3.1 扩展为 10 个接口，且 3 个新增受控接口请求参数完全平坦无 anyOf。"""
    client = _make_client()
    schema = client.app.openapi()
    paths = schema["paths"]

    operation_ids: list[str] = []
    for path_item in paths.values():
        for method, operation in path_item.items():
            if method in {"get", "post", "put", "delete", "patch"}:
                operation_ids.append(operation["operationId"])
                for param in operation.get("parameters", []):
                    assert "anyOf" not in param.get("schema", {}), f"参数包含 anyOf: {param}"

    assert len(operation_ids) == 10
    assert {"prepareServiceAction", "executeServiceAction", "listAuditLogs"}.issubset(set(operation_ids))

    schemas = schema["components"]["schemas"]
    for model_name in ("PrepareServiceActionRequest", "ExecuteServiceActionRequest"):
        props = schemas[model_name]["properties"]
        for prop_name, prop_schema in props.items():
            assert "anyOf" not in prop_schema, f"{model_name}.{prop_name} 不得包含 anyOf"


def test_audit_logs_empty_returns_list_and_blocks_missing_or_forged_token() -> None:
    """无审计事件时返回空数组 []；未确认直写或伪造令牌强制拦截 403 并写入 blocked 审计。"""
    client = _make_client()
    headers = {"X-Nebula-Key": TEST_API_KEY}

    # 1. 初始空审计返回 []
    empty_resp = client.get("/api/v1/audit/operations", headers=headers)
    assert empty_resp.status_code == 200
    assert empty_resp.json() == {"total": 0, "items": []}

    # 2. 跳过预检（缺失 confirm_token）直接调用 executeServiceAction -> 403 + blocked 审计
    missing_resp = client.post(
        "/api/v1/actions/execute",
        headers=headers,
        json={
            "service_name": "inference-gateway",
            "action_type": "toggle_maintenance",
            "target_value": "maintenance",
            "confirm_token": "",
        },
    )
    assert missing_resp.status_code == 403

    # 3. 伪造无效 confirm_token -> 403 + blocked 审计（明文不入审计）
    forged_token = "cfm_forged_unregistered_token_9999"
    forged_resp = client.post(
        "/api/v1/actions/execute",
        headers=headers,
        json={
            "service_name": "inference-gateway",
            "action_type": "scale_quota",
            "target_value": "+30%",
            "confirm_token": forged_token,
        },
    )
    assert forged_resp.status_code == 403

    audits = client.get("/api/v1/audit/operations", params={"outcome": "blocked"}, headers=headers)
    assert audits.status_code == 200
    body = audits.json()
    assert body["total"] == 2
    assert body["items"][0]["token_preview"] != forged_token
    assert "***" in body["items"][0]["token_preview"]
    assert body["items"][1]["token_preview"] == "(none)"


def test_two_phase_confirm_execution_tamper_replay_and_expiry_guards() -> None:
    """全面验证：预检签发 -> 篡改参数(403) -> 正常执行(200) -> 令牌重放(409) -> 过期拦截(403)。"""
    client = _make_client()
    headers = {"Authorization": f"Bearer {TEST_API_KEY}"}

    # 1. 第一阶段预检：针对 vector-db 发起维护切换草案
    prep_resp = client.post(
        "/api/v1/actions/prepare",
        headers=headers,
        json={
            "service_name": "vector-db",
            "action_type": "toggle_maintenance",
            "target_value": "maintenance",
            "reason": "计划迁移 Qdrant 分片副本并临时切入维护观察窗口",
            "requester": "sre-alice",
        },
    )
    assert prep_resp.status_code == 200
    prep = prep_resp.json()
    token = prep["confirm_token"]
    assert token.startswith("cfm_")
    assert prep["requires_confirmation"] is True
    assert prep["frozen"] is False

    # 2. 参数篡改校验：携合法令牌但擅自将目标服务改为 gpu-scheduler -> 403 + blocked
    tamper_resp = client.post(
        "/api/v1/actions/execute",
        headers=headers,
        json={
            "service_name": "gpu-scheduler",
            "action_type": "toggle_maintenance",
            "target_value": "maintenance",
            "confirm_token": token,
        },
    )
    assert tamper_resp.status_code == 403

    # 3. 携原参数与有效令牌执行 -> 200 + executed 审计 + 实际服务健康态变更
    exec_resp = client.post(
        "/api/v1/actions/execute",
        headers=headers,
        json={
            "service_name": "vector-db",
            "action_type": "toggle_maintenance",
            "target_value": "maintenance",
            "confirm_token": token,
            "requester": "sre-alice",
        },
    )
    assert exec_resp.status_code == 200
    exec_body = exec_resp.json()
    assert exec_body["executed"] is True
    assert exec_body["proposal_id"] == prep["proposal_id"]

    svc_after = client.get("/api/v1/services/vector-db/status", headers=headers)
    assert svc_after.status_code == 200
    assert svc_after.json()["health"] == "maintenance"

    # 4. 重复使用已消费令牌 -> 409 Conflict + blocked 审计
    replay_resp = client.post(
        "/api/v1/actions/execute",
        headers=headers,
        json={
            "service_name": "vector-db",
            "action_type": "toggle_maintenance",
            "target_value": "maintenance",
            "confirm_token": token,
        },
    )
    assert replay_resp.status_code == 409

    # 5. 事件升级动作可真实写入高危工单并落盘审计
    esc_prep = client.post(
        "/api/v1/actions/prepare",
        headers=headers,
        json={
            "service_name": "inference-gateway",
            "action_type": "escalate_incident",
            "target_value": "critical",
            "reason": "错误率持续超过 1.2% 且上游节点负载告警",
        },
    ).json()
    esc_exec = client.post(
        "/api/v1/actions/execute",
        headers=headers,
        json={
            "service_name": "inference-gateway",
            "action_type": "escalate_incident",
            "target_value": "critical",
            "confirm_token": esc_prep["confirm_token"],
        },
    )
    assert esc_exec.status_code == 200
    assert "INC-2026-" in esc_exec.json()["effect_summary"]

    # 6. 按服务名与结果检索审计流水（确保 token 明文绝不出现）
    vec_audits = client.get(
        "/api/v1/audit/operations",
        params={"service_name": "vector-db"},
        headers=headers,
    ).json()
    assert vec_audits["total"] == 3
    assert {item["outcome"] for item in vec_audits["items"]} == {"prepared", "executed", "blocked"}
    assert all(item["token_preview"] != token for item in vec_audits["items"])

    # 7. TTL=0 立即过期拦截 -> 403 + blocked 审计
    expired_client = _make_client(ttl_seconds=0)
    exp_prep = expired_client.post(
        "/api/v1/actions/prepare",
        headers=headers,
        json={
            "service_name": "billing-core",
            "action_type": "scale_quota",
            "target_value": "+10%",
            "reason": "验证令牌超时立即过期阻断逻辑",
        },
    ).json()
    exp_exec = expired_client.post(
        "/api/v1/actions/execute",
        headers=headers,
        json={
            "service_name": "billing-core",
            "action_type": "scale_quota",
            "target_value": "+10%",
            "confirm_token": exp_prep["confirm_token"],
        },
    )
    assert exp_exec.status_code == 403
    exp_audits = expired_client.get(
        "/api/v1/audit/operations",
        params={"outcome": "blocked"},
        headers=headers,
    ).json()
    assert exp_audits["total"] == 1
