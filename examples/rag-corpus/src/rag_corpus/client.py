"""
Dify Dataset Service API (/v1/datasets) 客户端封装，显式配置超时且支持可替换传输层测试桩。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import httpx

from rag_corpus.models import RetrievalHit

DEFAULT_HTTP_TIMEOUT = httpx.Timeout(30.0, connect=10.0)


class DifyDatasetApiError(RuntimeError):
    """Dify Dataset API 调用返回异常状态码时抛出的语义化错误。"""

    def __init__(self, status_code: int, message: str, body: str = "") -> None:
        detail_suffix = f" | {body[:300]}" if body else ""
        super().__init__(f"Dify Dataset API 请求失败 (HTTP {status_code}): {message}{detail_suffix}")
        self.status_code = status_code
        self.body = body


class DifyDatasetClient:
    """面向 Dify Dataset Service API 的无状态 HTTP 客户端。"""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        timeout: httpx.Timeout = DEFAULT_HTTP_TIMEOUT,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._owns_transport = transport is None
        self._client = httpx.Client(
            base_url=self._base_url,
            headers={
                "Authorization": f"Bearer {api_key}",
            },
            timeout=timeout,
            transport=transport,
            trust_env=False if transport is None else True,
            limits=httpx.Limits(max_keepalive_connections=0) if transport is None else httpx.Limits(),
        )

    def __enter__(self) -> DifyDatasetClient:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def close(self) -> None:
        """显式关闭底层 HTTP 连接池。"""
        self._client.close()

    def _request_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        files: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        # 针对内网代理或短连接重置做最多 2 次退避重试；multipart files 需同步回退文件游标
        response: httpx.Response | None = None
        for attempt in range(3):
            if files and attempt > 0:
                for file_tuple in files.values():
                    if isinstance(file_tuple, tuple) and len(file_tuple) >= 2 and hasattr(file_tuple[1], "seek"):
                        file_tuple[1].seek(0)
            try:
                response = self._client.request(
                    method,
                    path,
                    params=params,
                    json=json_body,
                    files=files,
                    data=data,
                )
                break
            except httpx.TransportError:
                if not self._owns_transport or attempt == 2:
                    raise
                time.sleep(0.4 * (attempt + 1))

        assert response is not None
        if response.status_code >= 400:
            detail = response.text.strip()
            raise DifyDatasetApiError(response.status_code, f"{method} {path} 调用失败", detail)
        if response.status_code == 204 or not response.content:
            return {}
        return response.json()

    def list_datasets(self, page: int = 1, limit: int = 100) -> list[dict[str, Any]]:
        """
        分页列出当前工作区下可见的知识库集合。

        Returns:
            知识库字典列表；无匹配数据时返回空列表 []。
        """
        datasets: list[dict[str, Any]] = []
        current_page = page
        while True:
            payload = self._request_json(
                "GET",
                "/v1/datasets",
                params={"page": current_page, "limit": limit},
            )
            batch = payload.get("data") or []
            if not isinstance(batch, list):
                return datasets
            datasets.extend(batch)
            if not payload.get("has_more"):
                break
            current_page += 1
        return datasets

    def create_dataset(
        self,
        name: str,
        description: str,
        *,
        indexing_technique: str = "high_quality",
        embedding_model: str | None = None,
        embedding_model_provider: str | None = None,
        permission: str = "only_me",
    ) -> dict[str, Any]:
        """在当前工作区创建新知识库。"""
        body: dict[str, Any] = {
            "name": name,
            "description": description,
            "indexing_technique": indexing_technique,
            "permission": permission,
        }
        if indexing_technique == "high_quality" and embedding_model and embedding_model_provider:
            body["embedding_model"] = embedding_model
            body["embedding_model_provider"] = embedding_model_provider
        return self._request_json("POST", "/v1/datasets", json_body=body)

    def delete_dataset(self, dataset_id: str) -> None:
        """按 ID 删除指定知识库。"""
        self._request_json("DELETE", f"/v1/datasets/{dataset_id}")

    def create_document_by_text(
        self,
        dataset_id: str,
        name: str,
        text: str,
        *,
        indexing_technique: str = "high_quality",
        doc_language: str = "Chinese",
    ) -> dict[str, Any]:
        """通过纯文本直传方式在目标知识库中创建并索引文档。"""
        body = {
            "name": name,
            "text": text,
            "indexing_technique": indexing_technique,
            "doc_form": "text_model",
            "doc_language": doc_language,
            "process_rule": {"mode": "automatic"},
        }
        return self._request_json(
            "POST",
            f"/v1/datasets/{dataset_id}/document/create-by-text",
            json_body=body,
        )

    def create_document_by_file(
        self,
        dataset_id: str,
        file_path: Path,
        *,
        indexing_technique: str = "high_quality",
        doc_language: str = "Chinese",
    ) -> dict[str, Any]:
        """通过 multipart 上传方式向目标知识库写入本地文件文档（.docx/.pdf/.csv/.md）。"""
        metadata_json = json.dumps(
            {
                "indexing_technique": indexing_technique,
                "doc_form": "text_model",
                "doc_language": doc_language,
                "process_rule": {"mode": "automatic"},
            },
            ensure_ascii=False,
        )
        with file_path.open("rb") as fh:
            return self._request_json(
                "POST",
                f"/v1/datasets/{dataset_id}/document/create-by-file",
                files={"file": (file_path.name, fh, "application/octet-stream")},
                data={"data": metadata_json},
            )

    def list_metadata_fields(self, dataset_id: str) -> list[dict[str, Any]]:
        """获取知识库已定义的 Metadata 字段清单，无数据时返回 []。"""
        payload = self._request_json("GET", f"/v1/datasets/{dataset_id}/metadata")
        fields = payload.get("doc_metadata") or payload.get("data") or []
        return fields if isinstance(fields, list) else []

    def create_metadata_field(
        self,
        dataset_id: str,
        name: str,
        field_type: str = "string",
    ) -> dict[str, Any]:
        """在指定知识库中定义 Metadata 字段。"""
        return self._request_json(
            "POST",
            f"/v1/datasets/{dataset_id}/metadata",
            json_body={"type": field_type, "name": name},
        )

    def assign_document_metadata(
        self,
        dataset_id: str,
        document_id: str,
        metadata_items: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """批量为指定文档写入或更新 Metadata 属性标签。"""
        body = {
            "operation_data": [
                {
                    "document_id": document_id,
                    "metadata_list": metadata_items,
                }
            ]
        }
        return self._request_json(
            "POST",
            f"/v1/datasets/{dataset_id}/documents/metadata",
            json_body=body,
        )

    def retrieve(
        self,
        dataset_id: str,
        query: str,
        retrieval_model: dict[str, Any],
    ) -> list[RetrievalHit]:
        """
        对指定知识库执行检索测试并返回结构化切片命中列表（无命中时返回 []）。
        """
        payload = self._request_json(
            "POST",
            f"/v1/datasets/{dataset_id}/retrieve",
            json_body={
                "query": query,
                "retrieval_model": retrieval_model,
            },
        )
        records = payload.get("records") or []
        if not isinstance(records, list):
            return []

        hits: list[RetrievalHit] = []
        for record in records:
            segment = record.get("segment") or {}
            document = segment.get("document") or {}
            hits.append(
                RetrievalHit(
                    segment_id=str(segment.get("id") or ""),
                    document_name=str(document.get("name") or ""),
                    content=str(segment.get("content") or ""),
                    score=float(record.get("score") or 0.0),
                )
            )
        return hits
