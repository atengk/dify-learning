"""
rag-corpus 外部行为自动化测试套件（基于 pytest + httpx.MockTransport）。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import httpx
import pytest
from docx import Document
from pypdf import PdfReader

from rag_corpus.client import DifyDatasetClient
from rag_corpus.evaluator import evaluate_strategy, load_eval_queries
from rag_corpus.fixtures import DOCX_HEADER_NOISE, PDF_HEADER_WATERMARK, generate_all_fixtures
from rag_corpus.models import REQUIRED_DATASET_PREFIX, RuntimeConfig
from rag_corpus.seeder import clean_datasets, seed_datasets

DATA_DIR = Path(__file__).resolve().parents[1] / "data"


class FakeDifyState:
    """在内存中模拟 Dify Dataset Service API 的外部可观测行为。"""

    def __init__(self, initial_datasets: list[dict] | None = None) -> None:
        self.datasets: list[dict] = list(initial_datasets or [])
        self.metadata_fields: dict[str, list[dict]] = {}
        self.documents: dict[str, list[dict]] = {}
        self.doc_metadata_bindings: list[dict] = []
        self.deleted_dataset_ids: list[str] = []
        self.write_requests: list[tuple[str, str]] = []
        self.retrieve_requests: list[dict] = []
        self._counter = 0

    def _next_id(self, prefix: str) -> str:
        self._counter += 1
        return f"{prefix}-{self._counter}"

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        method = request.method

        if method == "GET" and path == "/v1/datasets":
            return httpx.Response(200, json={"data": self.datasets, "has_more": False, "total": len(self.datasets)})

        if method == "POST" and path == "/v1/datasets":
            self.write_requests.append((method, path))
            body = json.loads(request.content.decode("utf-8"))
            ds = {"id": self._next_id("ds"), "name": body["name"], "description": body.get("description", "")}
            self.datasets.append(ds)
            return httpx.Response(200, json=ds)

        if method == "DELETE" and path.startswith("/v1/datasets/"):
            self.write_requests.append((method, path))
            dataset_id = path.split("/")[-1]
            self.deleted_dataset_ids.append(dataset_id)
            self.datasets = [d for d in self.datasets if d["id"] != dataset_id]
            return httpx.Response(204)

        if method == "GET" and path.endswith("/metadata"):
            dataset_id = path.split("/")[3]
            return httpx.Response(200, json={"doc_metadata": self.metadata_fields.get(dataset_id, [])})

        if method == "POST" and path.endswith("/metadata") and "/documents/" not in path:
            self.write_requests.append((method, path))
            dataset_id = path.split("/")[3]
            body = json.loads(request.content.decode("utf-8"))
            field = {"id": self._next_id("meta"), "name": body["name"], "type": body["type"]}
            self.metadata_fields.setdefault(dataset_id, []).append(field)
            return httpx.Response(200, json=field)

        if method == "POST" and path.endswith("/document/create-by-text"):
            self.write_requests.append((method, path))
            dataset_id = path.split("/")[3]
            body = json.loads(request.content.decode("utf-8"))
            doc = {"id": self._next_id("doc"), "name": body["name"]}
            self.documents.setdefault(dataset_id, []).append(doc)
            return httpx.Response(200, json={"document": doc, "batch": "batch-1"})

        if method == "POST" and path.endswith("/document/create-by-file"):
            self.write_requests.append((method, path))
            dataset_id = path.split("/")[3]
            doc = {"id": self._next_id("doc"), "name": "uploaded-file"}
            self.documents.setdefault(dataset_id, []).append(doc)
            return httpx.Response(200, json={"document": doc, "batch": "batch-2"})

        if method == "POST" and path.endswith("/documents/metadata"):
            self.write_requests.append((method, path))
            body = json.loads(request.content.decode("utf-8"))
            self.doc_metadata_bindings.extend(body.get("operation_data", []))
            return httpx.Response(200, json={"result": "success"})

        if method == "POST" and path.endswith("/retrieve"):
            dataset_id = path.split("/")[3]
            body = json.loads(request.content.decode("utf-8"))
            self.retrieve_requests.append({"dataset_id": dataset_id, **body})
            return httpx.Response(200, json=self._simulate_retrieve(dataset_id, body))

        return httpx.Response(404, json={"error": f"unhandled {method} {path}"})

    def _simulate_retrieve(self, dataset_id: str, body: dict) -> dict:
        ds_name = next((d["name"] for d in self.datasets if d["id"] == dataset_id), "")
        query = body.get("query", "")
        retrieval_model = body.get("retrieval_model", {})
        has_rerank = bool(retrieval_model.get("reranking_enable"))
        has_metadata_filter = "metadata_filtering_conditions" in retrieval_model

        if "员工食堂" in query or "公积金" in query or "高铁" in query:
            return {"query": {"content": query}, "records": []}

        if ds_name == "dify-learning-s2-kb-product":
            return {
                "query": {"content": query},
                "records": [
                    {
                        "score": 0.91 if has_rerank else 0.78,
                        "segment": {
                            "id": "seg-prod-1",
                            "content": (
                                "Nebula-Enterprise-Max 489,600 L40S 48GB 256 GB 99.95% 20 万切片 "
                                "Nebula-Pro 2,000 QPS SIEM 6,500 不享受年度包年叠加折扣 Nebula-Lite 2,800 12,000 不中断"
                            ),
                            "document": {"id": "doc-p", "name": "product-pricing-guide.md"},
                        },
                    }
                ],
            }

        if ds_name == "dify-learning-s2-kb-ops":
            doc_name = "ops-change-policy.md" if has_metadata_filter else "ops-change-policy-v2-deprecated.md"
            content = (
                "800ms 3 分钟 每周二 02:00 至 05:00 SRE 总监 双人复核"
                if has_metadata_filter
                else "1,200ms 10 分钟 每周五 23:00 值班组长单人审批"
            )
            return {
                "query": {"content": query},
                "records": [
                    {
                        "score": 0.88 if has_metadata_filter else 0.72,
                        "segment": {
                            "id": "seg-ops-1",
                            "content": content,
                            "document": {"id": "doc-o", "name": doc_name},
                        },
                    }
                ],
            }

        if ds_name == "dify-learning-s2-kb-support":
            return {
                "query": {"content": query},
                "records": [
                    {
                        "score": 0.89,
                        "segment": {
                            "id": "seg-sup-1",
                            "content": "ERR-2091 Knowledge Pipeline 16 ERR-5038 SSE 120s ERR-6104 0.4 gte-rerank-v2",
                            "document": {"id": "doc-s", "name": "support-faq.md"},
                        },
                    }
                ],
            }

        return {"query": {"content": query}, "records": []}


@pytest.fixture()
def runtime_config() -> RuntimeConfig:
    return RuntimeConfig(
        base_url="https://your-dify-domain.example.com",
        dataset_api_key="dataset-mock-test-key",
    )


def _prepare_temp_data_dir(tmp_path: Path) -> Path:
    data_copy = tmp_path / "data"
    shutil.copytree(DATA_DIR / "raw", data_copy / "raw")
    shutil.copy2(DATA_DIR / "eval_queries.json", data_copy / "eval_queries.json")
    return data_copy


def test_generate_noisy_docx_and_pdf_fixtures(tmp_path: Path) -> None:
    """验证生成的 .docx 与 .pdf 可正常解析，且确切包含正文表与页眉页脚噪声。"""
    paths = generate_all_fixtures(tmp_path)
    docx_path, pdf_path = paths[0], paths[1]

    assert docx_path.exists() and pdf_path.exists()

    doc = Document(str(docx_path))
    header_text = doc.sections[0].header.paragraphs[0].text
    table_text = " ".join(cell.text for table in doc.tables for row in table.rows for cell in row.cells)
    assert DOCX_HEADER_NOISE in header_text
    assert "Nebula-Enterprise-Max" in table_text
    assert "489,600" in table_text

    reader = PdfReader(str(pdf_path))
    assert len(reader.pages) == 2
    full_pdf_text = "\n".join(page.extract_text() or "" for page in reader.pages)
    assert PDF_HEADER_WATERMARK in full_pdf_text
    assert "ERR-5038" in full_pdf_text
    assert "800ms" in full_pdf_text


def test_seed_dry_run_and_idempotency(tmp_path: Path, runtime_config: RuntimeConfig) -> None:
    """验证 --dry-run 不产生写请求，首次建库全量上传，二次运行幂等跳过。"""
    data_dir = _prepare_temp_data_dir(tmp_path)
    state = FakeDifyState()
    transport = httpx.MockTransport(state.handler)

    with DifyDatasetClient(runtime_config.base_url, runtime_config.dataset_api_key, transport=transport) as client:
        dry_records = seed_datasets(client, runtime_config, data_dir, dry_run=True)
        assert len(dry_records) == 4
        assert all(r.action == "would_create" for r in dry_records)
        assert state.write_requests == []

        first_records = seed_datasets(client, runtime_config, data_dir, dry_run=False)
        assert len(first_records) == 4
        assert all(r.action == "created" for r in first_records)
        assert len(state.datasets) == 4
        assert len(state.doc_metadata_bindings) >= 4

        write_count_after_first = len(state.write_requests)
        second_records = seed_datasets(client, runtime_config, data_dir, dry_run=False)
        assert all(r.action == "skipped_existing" for r in second_records)
        assert len(state.write_requests) == write_count_after_first


def test_clean_datasets_protects_non_prefixed_assets(runtime_config: RuntimeConfig) -> None:
    """验证清理流程仅删除 dify-learning-s2-kb-*，绝不触碰工作区存量知识库。"""
    state = FakeDifyState(
        initial_datasets=[
            {"id": "ds-existing-1", "name": "company-prod-kb"},
            {"id": "ds-s2-1", "name": f"{REQUIRED_DATASET_PREFIX}product"},
            {"id": "ds-s2-2", "name": f"{REQUIRED_DATASET_PREFIX}ops"},
        ]
    )
    transport = httpx.MockTransport(state.handler)

    with DifyDatasetClient(runtime_config.base_url, runtime_config.dataset_api_key, transport=transport) as client:
        deleted = clean_datasets(client, dry_run=False)
        assert [r.dataset_name for r in deleted] == [
            f"{REQUIRED_DATASET_PREFIX}product",
            f"{REQUIRED_DATASET_PREFIX}ops",
        ]
        assert state.deleted_dataset_ids == ["ds-s2-1", "ds-s2-2"]
        assert [d["name"] for d in state.datasets] == ["company-prod-kb"]


def test_eval_strategy_quantifies_hit_rate_and_metadata_impact(
    tmp_path: Path, runtime_config: RuntimeConfig
) -> None:
    """验证评测引擎统计 Hit@K、负例拦截率，以及关闭 Metadata 过滤导致旧版文档误召回的场景。"""
    data_dir = _prepare_temp_data_dir(tmp_path)
    state = FakeDifyState()
    transport = httpx.MockTransport(state.handler)
    queries = load_eval_queries(data_dir / "eval_queries.json")

    with DifyDatasetClient(runtime_config.base_url, runtime_config.dataset_api_key, transport=transport) as client:
        seed_datasets(client, runtime_config, data_dir)

        summary_with_filter = evaluate_strategy(
            client,
            runtime_config,
            queries,
            strategy="hybrid_rerank",
            apply_metadata_filter=True,
        )
        assert summary_with_filter.positive_queries == 12
        assert summary_with_filter.negative_queries == 3
        assert summary_with_filter.hit_rate == 1.0
        assert summary_with_filter.negative_block_rate == 1.0

        summary_without_filter = evaluate_strategy(
            client,
            runtime_config,
            queries,
            strategy="semantic",
            apply_metadata_filter=False,
        )
        # 未开启 Metadata 过滤时，ops 组 3 条命中旧版 v2.0 文档导致判定未达标
        assert summary_without_filter.positive_hits == 9
        assert summary_without_filter.hit_rate == 0.75
