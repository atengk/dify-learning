"""
Stage 5 Phase C5（05-06）异步 Webhook 回调与长文档流水线客户端契约测试。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

import hashlib
import hmac
import json
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
import httpx

from nebulaops_api.app import create_app
from nebulaops_api.config import ApiSettings
from nebulaops_api.doc_pipeline_client import DocPipelineRunner

TEST_NEBULA_KEY = "test-nebulaops-token"
TEST_WEBHOOK_SECRET = "test-webhook-hmac-secret"
TEST_DOC_APP_KEY = "app-mock-doc-pipeline-key"
FIXTURE_MD = Path(__file__).resolve().parent.parent / "fixtures" / "nebulaops-q4-ops-sla-review.md"


def _sign_hmac(secret: str, raw_body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


def _build_settings(**overrides: Any) -> ApiSettings:
    defaults: dict[str, Any] = {
        "host": "127.0.0.1",
        "port": 8080,
        "public_base_url": "https://nebulaops-api.example.com",
        "api_key": TEST_NEBULA_KEY,
        "webhook_secret": TEST_WEBHOOK_SECRET,
        "dify_base_url": "https://dify.example.test/v1",
    }
    defaults.update(overrides)
    return ApiSettings(**defaults)


def test_webhooks_hidden_from_openapi_schema_and_empty_returns_list() -> None:
    app = create_app(_build_settings())
    openapi_paths = app.openapi()["paths"]
    assert not any(path.startswith("/webhooks/") for path in openapi_paths)
    assert len(openapi_paths) == 9

    client = TestClient(app)
    resp = client.get(
        "/webhooks/v1/callbacks",
        headers={"X-Nebula-Webhook-Secret": TEST_WEBHOOK_SECRET},
    )
    assert resp.status_code == 200
    assert resp.json() == {"total": 0, "items": []}


def test_webhook_fail_closed_hmac_verification_and_idempotency() -> None:
    no_secret_client = TestClient(create_app(_build_settings(webhook_secret="")))
    assert (
        no_secret_client.post(
            "/webhooks/v1/dify-doc-callback",
            json={"workflow_run_id": "run-0"},
        ).status_code
        == 503
    )

    client = TestClient(create_app(_build_settings()))
    payload = {
        "workflow_run_id": "run-doc-2026-001",
        "task_id": "task-doc-001",
        "document_name": "nebulaops-q4-ops-sla-review.md",
        "status": "partial_success",
        "total_chunks": 6,
        "failed_chunks": 1,
        "report_summary": "季度复盘已完成，第 5 节容错降级记录 1 次。",
        "structured_report": {"overall_risk": "HIGH", "sla_highlights": ["gpu-scheduler 99.97%"]},
    }
    raw_bytes = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    valid_sig = _sign_hmac(TEST_WEBHOOK_SECRET, raw_bytes)

    # 1. 缺省凭据 401，错误签名 / 篡改载荷 403
    assert client.post("/webhooks/v1/dify-doc-callback", content=raw_bytes).status_code == 401
    assert (
        client.post(
            "/webhooks/v1/dify-doc-callback",
            content=raw_bytes,
            headers={"X-Nebula-Signature": "sha256=deadbeef"},
        ).status_code
        == 403
    )
    tampered = raw_bytes.replace(b'"failed_chunks":1', b'"failed_chunks":9')
    assert (
        client.post(
            "/webhooks/v1/dify-doc-callback",
            content=tampered,
            headers={"X-Nebula-Signature": valid_sig},
        ).status_code
        == 403
    )

    # 2. 合法 HMAC 首次入库 201，同 workflow_run_id 重放幂等返回 200
    first_resp = client.post(
        "/webhooks/v1/dify-doc-callback",
        content=raw_bytes,
        headers={
            "Content-Type": "application/json",
            "X-Nebula-Signature": valid_sig,
        },
    )
    assert first_resp.status_code == 201
    first_body = first_resp.json()
    assert first_body["accepted"] is True
    assert first_body["deduplicated"] is False
    assert first_body["callback"]["auth_mode"] == "hmac_sha256"

    replay_resp = client.post(
        "/webhooks/v1/dify-doc-callback",
        content=raw_bytes,
        headers={
            "Content-Type": "application/json",
            "X-Nebula-Signature": valid_sig,
        },
    )
    assert replay_resp.status_code == 200
    assert replay_resp.json()["deduplicated"] is True
    assert replay_resp.json()["callback"]["callback_id"] == first_body["callback"]["callback_id"]

    # 3. 故障注入 ?simulate_error=503 在鉴权后阻断且不写入重复脏数据
    sim_resp = client.post(
        "/webhooks/v1/dify-doc-callback?simulate_error=503",
        content=raw_bytes,
        headers={
            "Content-Type": "application/json",
            "X-Nebula-Webhook-Secret": TEST_WEBHOOK_SECRET,
        },
    )
    assert sim_resp.status_code == 503

    list_resp = client.get(
        "/webhooks/v1/callbacks",
        headers={"X-Nebula-Webhook-Secret": TEST_WEBHOOK_SECRET},
    )
    assert list_resp.status_code == 200
    assert list_resp.json()["total"] == 1


def test_doc_pipeline_runner_uploads_file_and_triggers_workflow() -> None:
    recorded_requests: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        recorded_requests.append(
            {
                "method": request.method,
                "path": request.url.path,
                "auth": request.headers.get("Authorization"),
                "content_type": request.headers.get("Content-Type"),
                "body": request.content.decode("utf-8", errors="replace"),
            }
        )
        if request.url.path == "/v1/files/upload":
            return httpx.Response(201, json={"id": "file-uuid-9001", "name": FIXTURE_MD.name})

        if request.url.path == "/v1/workflows/run":
            parsed = json.loads(request.content.decode("utf-8"))
            if parsed.get("response_mode") == "streaming":
                sse_text = (
                    'data: {"event":"workflow_started","workflow_run_id":"wfr-stream-1"}\n\n'
                    'data: {"event":"workflow_finished","workflow_run_id":"wfr-stream-1","data":{"status":"succeeded","outputs":{"delivery_status":"delivered"}}}\n\n'
                )
                return httpx.Response(200, text=sse_text, headers={"Content-Type": "text/event-stream"})
            return httpx.Response(
                200,
                json={
                    "workflow_run_id": "wfr-block-1",
                    "data": {"status": "succeeded", "outputs": {"delivery_status": "delivered"}},
                },
            )
        return httpx.Response(404)

    runner = DocPipelineRunner(_build_settings(), transport=httpx.MockTransport(handler))
    res_block = runner.run(
        file_path=FIXTURE_MD,
        api_key=TEST_DOC_APP_KEY,
        simulate_chunk_fail="yes",
        simulate_webhook_error="0",
        response_mode="blocking",
        user="doc-test-user",
    )
    assert res_block["upload_file_id"] == "file-uuid-9001"
    assert res_block["workflow_result"]["data"]["outputs"]["delivery_status"] == "delivered"

    upload_call, run_call = recorded_requests[0], recorded_requests[1]
    assert upload_call["path"] == "/v1/files/upload"
    assert upload_call["auth"] == f"Bearer {TEST_DOC_APP_KEY}"
    assert "doc-test-user" in upload_call["body"]

    run_json = json.loads(run_call["body"])
    assert run_json["inputs"]["doc_file"] == {
        "type": "document",
        "transfer_method": "local_file",
        "upload_file_id": "file-uuid-9001",
    }
    assert run_json["inputs"]["simulate_chunk_fail"] == "yes"

    res_stream = runner.run(
        file_path=FIXTURE_MD,
        api_key=TEST_DOC_APP_KEY,
        simulate_webhook_error="503",
        response_mode="streaming",
        user="doc-test-user",
    )
    assert res_stream["event_count"] == 2
    assert res_stream["workflow_finished"]["data"]["status"] == "succeeded"
