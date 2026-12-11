"""
NebulaOps OpenAPI 工具后端零网络契约单元测试（基于 FastAPI TestClient）。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

import json
from pathlib import Path
import re

from fastapi.testclient import TestClient
import pytest

from nebulaops_api.app import create_app
from nebulaops_api.config import ApiSettings

TEST_TOKEN = "test-nebulaops-token"
OPERATION_ID_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


@pytest.fixture
def client() -> TestClient:
    """构造带测试共享令牌的隔离 FastAPI TestClient。"""
    settings = ApiSettings(
        host="127.0.0.1",
        port=8080,
        public_base_url="https://nebulaops-api.example.com",
        api_key=TEST_TOKEN,
    )
    app = create_app(settings)
    return TestClient(app)


def test_healthz_is_public_without_credentials(client: TestClient) -> None:
    """免鉴权健康探针无需任何令牌即可访问，并反馈当前工单数量。"""
    resp = client.get("/healthz")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["service"] == "nebulaops-service-api"
    assert body["ticket_count"] == 2


def test_header_auth_rejects_missing_and_invalid_tokens(client: TestClient) -> None:
    """请求头鉴权对缺省凭据返回 401，对错误或非法方案令牌返回 403。"""
    missing_resp = client.get("/api/v1/services")
    assert missing_resp.status_code == 401

    empty_resp = client.get("/api/v1/services", headers={"X-Nebula-Key": "   "})
    assert empty_resp.status_code == 401

    bad_custom_resp = client.get("/api/v1/services", headers={"X-Nebula-Key": "wrong-token"})
    assert bad_custom_resp.status_code == 403

    bad_bearer_resp = client.get("/api/v1/services", headers={"Authorization": "Bearer wrong-token"})
    assert bad_bearer_resp.status_code == 403

    wrong_scheme_resp = client.get("/api/v1/services", headers={"Authorization": "Basic dXNlcjpwYXNz"})
    assert wrong_scheme_resp.status_code == 403


def test_header_auth_accepts_custom_header_and_bearer(client: TestClient) -> None:
    """请求头鉴权同时兼容 X-Nebula-Key（Custom）与 Authorization: Bearer 两种方式。"""
    custom_resp = client.get("/api/v1/services", headers={"X-Nebula-Key": TEST_TOKEN})
    assert custom_resp.status_code == 200
    assert custom_resp.json()["total"] >= 4

    bearer_resp = client.get("/api/v1/services", headers={"Authorization": f"Bearer {TEST_TOKEN}"})
    assert bearer_resp.status_code == 200
    assert bearer_resp.json()["total"] == custom_resp.json()["total"]


def test_unconfigured_api_key_fails_closed() -> None:
    """服务端未配置 NEBULAOPS_API_KEY 时强制拒绝受保护接口调用，严禁空密钥绕过。"""
    unconfigured_app = create_app(ApiSettings(api_key=""))
    unconfigured_client = TestClient(unconfigured_app)
    resp = unconfigured_client.get("/api/v1/services", headers={"X-Nebula-Key": ""})
    assert resp.status_code == 503


def test_custom_header_name_override() -> None:
    """验证通过 NEBULAOPS_HEADER_AUTH_NAME 自定义请求头名称。"""
    app = create_app(ApiSettings(api_key=TEST_TOKEN, header_auth_name="X-Ops-Auth"))
    custom_client = TestClient(app)

    ok_resp = custom_client.get("/api/v1/services", headers={"X-Ops-Auth": TEST_TOKEN})
    assert ok_resp.status_code == 200

    wrong_resp = custom_client.get("/api/v1/services", headers={"X-Ops-Auth": "bad"})
    assert wrong_resp.status_code == 403


def test_query_auth_probe_contract(client: TestClient) -> None:
    """审计探针强制检验查询参数令牌，不受请求头影响。"""
    missing_resp = client.get("/api/v1/audit/query-auth-probe")
    assert missing_resp.status_code == 401

    header_only_resp = client.get("/api/v1/audit/query-auth-probe", headers={"X-Nebula-Key": TEST_TOKEN})
    assert header_only_resp.status_code == 401

    wrong_query_resp = client.get("/api/v1/audit/query-auth-probe", params={"api_key": "wrong-token"})
    assert wrong_query_resp.status_code == 403

    ok_resp = client.get("/api/v1/audit/query-auth-probe", params={"api_key": TEST_TOKEN})
    assert ok_resp.status_code == 200
    payload = ok_resp.json()
    assert payload["authenticated"] is True
    assert payload["auth_method"] == "api_key_query"
    assert payload["query_param_name"] == "api_key"
    assert len(payload["recent_events"]) >= 1


def test_services_status_and_404_behavior(client: TestClient) -> None:
    """服务健康查询返回结构化值班信息，不存在的服务返回 404。"""
    headers = {"X-Nebula-Key": TEST_TOKEN}
    ok_resp = client.get("/api/v1/services/gpu-scheduler/status", headers=headers)
    assert ok_resp.status_code == 200
    data = ok_resp.json()
    assert data["service_name"] == "gpu-scheduler"
    assert data["health"] == "healthy"
    assert data["oncall_engineer"]

    missing_resp = client.get("/api/v1/services/nonexistent-svc/status", headers=headers)
    assert missing_resp.status_code == 404


def test_tickets_lifecycle_empty_list_and_reset(client: TestClient) -> None:
    """验证工单查询空安全数组返回、创建持久化及幂等重置能力。"""
    headers = {"Authorization": f"Bearer {TEST_TOKEN}"}

    empty_resp = client.get(
        "/api/v1/tickets",
        params={"service_name": "no-such-service"},
        headers=headers,
    )
    assert empty_resp.status_code == 200
    assert empty_resp.json() == {"total": 0, "items": []}

    create_resp = client.post(
        "/api/v1/tickets",
        headers=headers,
        json={
            "title": "申请紧急扩充推理节点配额",
            "service_name": "gpu-scheduler",
            "severity": "high",
            "summary": "大促高峰前评估扩容请求，触发值班审批工单。",
            "requester": "sre-agent",
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    assert created["ticket_id"] == "INC-2026-0003"
    assert created["status"] == "open"

    filtered_resp = client.get(
        "/api/v1/tickets",
        params={"service_name": "gpu-scheduler", "status": "open"},
        headers=headers,
    )
    assert filtered_resp.status_code == 200
    assert filtered_resp.json()["total"] == 1

    reset_resp = client.post("/api/v1/admin/reset", headers=headers)
    assert reset_resp.status_code == 200
    assert reset_resp.json() == {"status": "reset", "restored_tickets": 2}

    after_reset = client.get("/api/v1/tickets", headers=headers)
    assert after_reset.json()["total"] == 2


def test_change_freeze_window_check(client: TestClient) -> None:
    """变更冻结窗口核查应区分冻结服务、开放服务及显式核查时间。"""
    headers = {"X-Nebula-Key": TEST_TOKEN}

    frozen_resp = client.get(
        "/api/v1/change-windows/check",
        params={"service_name": "gpu-scheduler", "target_time": "2026-12-10T22:00:00+08:00"},
        headers=headers,
    )
    assert frozen_resp.status_code == 200
    frozen_body = frozen_resp.json()
    assert frozen_body["frozen"] is True
    assert frozen_body["policy_level"] == "strict_freeze"
    assert frozen_body["checked_at"] == "2026-12-10T22:00:00+08:00"

    open_resp = client.get(
        "/api/v1/change-windows/check",
        params={"service_name": "billing-core"},
        headers=headers,
    )
    assert open_resp.status_code == 200
    assert open_resp.json()["frozen"] is False
    assert open_resp.json()["policy_level"] == "open_window"


def test_openapi_schema_meets_dify_constraints(client: TestClient) -> None:
    """校验导出 OpenAPI 3.1 Schema 符合 Dify servers、operationId 与接口数量上限约束。"""
    schema = client.app.openapi()
    assert schema["openapi"].startswith("3.1")
    assert schema["servers"] == [
        {
            "url": "https://nebulaops-api.example.com",
            "description": "NebulaOps OpenAPI 服务访问基地址（可在导出或启动时覆盖）",
        }
    ]

    security_schemes = schema["components"]["securitySchemes"]
    assert "NebulaCustomHeaderAuth" in security_schemes
    assert "NebulaBearerAuth" in security_schemes
    assert "NebulaQueryParamAuth" in security_schemes

    paths = schema["paths"]
    assert "/api/v1/admin/reset" not in paths

    operation_ids: list[str] = []
    for path_item in paths.values():
        for method, operation in path_item.items():
            if method in {"get", "post", "put", "delete", "patch"}:
                op_id = operation.get("operationId", "")
                assert OPERATION_ID_PATTERN.match(op_id), f"非法 operationId: {op_id}"
                operation_ids.append(op_id)
                for param in operation.get("parameters", []):
                    assert "anyOf" not in param.get("schema", {}), f"参数 {param} 不应含 anyOf 联合类型"

    assert len(operation_ids) == 10
    assert {"prepareServiceAction", "executeServiceAction", "listAuditLogs"}.issubset(set(operation_ids))
    assert len(operation_ids) < 100
    assert len(set(operation_ids)) == len(operation_ids)


def test_checked_in_openapi_artifact_matches_schema() -> None:
    """验证随仓库归档的 openapi/nebulaops-openapi.json 文件结构与合法性。"""
    artifact_path = Path(__file__).resolve().parents[1] / "openapi" / "nebulaops-openapi.json"
    assert artifact_path.is_file()
    raw = json.loads(artifact_path.read_text(encoding="utf-8"))
    assert raw["openapi"].startswith("3.1")
    assert len(raw["servers"]) >= 1
    assert raw["servers"][0]["url"] == "http://127.0.0.1:8080"
