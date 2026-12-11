"""
Phase C5（05-06）：长文档解析流水线一键上传与 Service API 触发客户端。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

import httpx

from nebulaops_api.config import ApiSettings

_MIME_BY_SUFFIX: dict[str, str] = {
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".txt": "text/plain",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


class DocPipelineRunner:
    """负责先上传长文档夹具至 `/v1/files/upload`，再触发 `/v1/workflows/run` 的客户端。"""

    def __init__(
        self,
        settings: ApiSettings,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = settings.normalized_dify_base_url()
        self._timeout = httpx.Timeout(
            connect=10.0,
            read=settings.dify_proxy_timeout_seconds,
            write=30.0,
            pool=10.0,
        )
        self._transport = transport

    def run(
        self,
        *,
        file_path: Path,
        api_key: str,
        callback_url: str = "",
        simulate_chunk_fail: Literal["no", "yes"] = "no",
        simulate_webhook_error: Literal["0", "503"] = "0",
        response_mode: Literal["blocking", "streaming"] = "blocking",
        user: str = "nebulaops-doc-runner",
    ) -> dict[str, Any]:
        """
        执行端到端文件上传并触发长文档解析工作流。

        Args:
            file_path: 本地待上传的长文档路径（如 .md 或 .pdf）。
            api_key: Dify 长文档解析工作流的 Service API 密钥。
            callback_url: 可选覆盖的 Webhook 回调地址；留空使用工作流环境变量默认值。
            simulate_chunk_fail: 是否在边界章节注入单片故障（no / yes）。
            simulate_webhook_error: 是否对 Webhook 回调注入故障状态码（0 / 503）。
            response_mode: blocking 或 streaming。
            user: 终端用户标识（上传与运行必须保持一致）。

        Returns:
            包含 `upload_file_id` 与工作流运行输出的结构化摘要字典。
        """
        resolved_key = api_key.strip()
        if not resolved_key:
            raise ValueError("缺少 Dify 应用 API 密钥，请通过 --api-key 或 DIFY_DOC_PIPELINE_API_KEY 指定")
        if not file_path.is_file():
            raise FileNotFoundError(f"长文档夹具不存在：{file_path}")

        mime_type = _MIME_BY_SUFFIX.get(file_path.suffix.lower(), "application/octet-stream")
        file_bytes = file_path.read_bytes()

        headers = {"Authorization": f"Bearer {resolved_key}"}
        with httpx.Client(
            base_url=self._base_url,
            headers=headers,
            timeout=self._timeout,
            transport=self._transport,
        ) as client:
            # 1. 上传本地长文档至 Dify 文件存储并获取 upload_file_id
            upload_resp = client.post(
                "/files/upload",
                data={"user": user},
                files={"file": (file_path.name, file_bytes, mime_type)},
            )
            upload_resp.raise_for_status()
            upload_json = upload_resp.json()
            upload_file_id = str(upload_json["id"])

            # 2. 携带 local_file 文件对象触发长文档解析工作流
            run_body: dict[str, Any] = {
                "inputs": {
                    "doc_file": {
                        "type": "document",
                        "transfer_method": "local_file",
                        "upload_file_id": upload_file_id,
                    },
                    "callback_url": callback_url.strip(),
                    "simulate_chunk_fail": simulate_chunk_fail,
                    "simulate_webhook_error": simulate_webhook_error,
                },
                "response_mode": response_mode,
                "user": user,
            }

            if response_mode == "blocking":
                run_resp = client.post("/workflows/run", json=run_body)
                run_resp.raise_for_status()
                return {
                    "upload_file_id": upload_file_id,
                    "file_name": file_path.name,
                    "response_mode": "blocking",
                    "workflow_result": run_resp.json(),
                }

            events: list[dict[str, Any]] = []
            finished_event: dict[str, Any] | None = None
            with client.stream("POST", "/workflows/run", json=run_body) as stream_resp:
                stream_resp.raise_for_status()
                for line in stream_resp.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    raw_payload = line[5:].strip()
                    if not raw_payload or raw_payload == "[DONE]":
                        continue
                    try:
                        parsed = json.loads(raw_payload)
                    except ValueError:
                        continue
                    events.append(parsed)
                    if parsed.get("event") == "workflow_finished":
                        finished_event = parsed

            return {
                "upload_file_id": upload_file_id,
                "file_name": file_path.name,
                "response_mode": "streaming",
                "event_count": len(events),
                "workflow_finished": finished_event,
            }
