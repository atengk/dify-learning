"""
Stage 2 隔离测试知识库（dify-learning-s2-kb-*）的幂等初始化、Metadata 绑定与安全清理编排。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from rag_corpus.client import DifyDatasetClient
from rag_corpus.fixtures import generate_all_fixtures
from rag_corpus.models import (
    REQUIRED_DATASET_PREFIX,
    CorpusDatasetSpec,
    CorpusDocumentSpec,
    MetadataFieldSpec,
    RuntimeConfig,
)


@dataclass(slots=True)
class SeedActionRecord:
    """单个知识库在初始化或清理阶段的执行记录。"""

    dataset_name: str
    action: str
    dataset_id: str = ""
    documents_uploaded: list[str] = field(default_factory=list)
    metadata_fields_created: list[str] = field(default_factory=list)


def default_dataset_specs() -> list[CorpusDatasetSpec]:
    """
    构造 Stage 2 所需的四组隔离测试知识库规格定义。

    Returns:
        所有名称均以 dify-learning-s2-kb- 开头的知识库规格列表
    """
    return [
        CorpusDatasetSpec(
            name="dify-learning-s2-kb-product",
            description="星云智算 NebulaOps 产品规格与报价手册（含多级标题与对比表，用于分段及表格召回测试）",
            indexing_technique="high_quality",
            metadata_fields=[
                MetadataFieldSpec(name="department", field_type="string"),
                MetadataFieldSpec(name="version", field_type="string"),
                MetadataFieldSpec(name="status", field_type="string"),
            ],
            documents=[
                CorpusDocumentSpec(
                    name="product-pricing-guide.md",
                    relative_path=Path("raw/product-pricing-guide.md"),
                    source_kind="text",
                    metadata={
                        "department": "product",
                        "version": "2026-Q4",
                        "status": "active",
                    },
                ),
            ],
        ),
        CorpusDatasetSpec(
            name="dify-learning-s2-kb-ops",
            description="星云智算 NebulaOps 生产变更规范对比库（含现行 v3.2 与已废止 v2.0，专测 Metadata 过滤）",
            indexing_technique="high_quality",
            metadata_fields=[
                MetadataFieldSpec(name="department", field_type="string"),
                MetadataFieldSpec(name="version", field_type="string"),
                MetadataFieldSpec(name="status", field_type="string"),
                MetadataFieldSpec(name="effective_year", field_type="number"),
            ],
            documents=[
                CorpusDocumentSpec(
                    name="ops-change-policy.md",
                    relative_path=Path("raw/ops-change-policy.md"),
                    source_kind="text",
                    metadata={
                        "department": "ops",
                        "version": "v3.2",
                        "status": "active",
                        "effective_year": 2026,
                    },
                ),
                CorpusDocumentSpec(
                    name="ops-change-policy-v2-deprecated.md",
                    relative_path=Path("raw/ops-change-policy-v2-deprecated.md"),
                    source_kind="text",
                    metadata={
                        "department": "ops",
                        "version": "v2.0",
                        "status": "deprecated",
                        "effective_year": 2024,
                    },
                ),
            ],
        ),
        CorpusDatasetSpec(
            name="dify-learning-s2-kb-support",
            description="星云智算 NebulaOps 售后故障排查 FAQ 库（含精确错误码与口语化症状，专测混合检索与路由）",
            indexing_technique="high_quality",
            metadata_fields=[
                MetadataFieldSpec(name="department", field_type="string"),
                MetadataFieldSpec(name="version", field_type="string"),
                MetadataFieldSpec(name="status", field_type="string"),
            ],
            documents=[
                CorpusDocumentSpec(
                    name="support-faq.md",
                    relative_path=Path("raw/support-faq.md"),
                    source_kind="text",
                    metadata={
                        "department": "support",
                        "version": "v1.0",
                        "status": "active",
                    },
                ),
            ],
        ),
        CorpusDatasetSpec(
            name="dify-learning-s2-kb-noisy",
            description="含页眉页脚水印及跨页表格的 .docx/.pdf 多格式含噪夹具库，用于清洗与 Knowledge Pipeline 对照",
            indexing_technique="high_quality",
            metadata_fields=[
                MetadataFieldSpec(name="source_format", field_type="string"),
                MetadataFieldSpec(name="status", field_type="string"),
            ],
            documents=[
                CorpusDocumentSpec(
                    name="nebula-pricing-noisy.docx",
                    relative_path=Path("generated/nebula-pricing-noisy.docx"),
                    source_kind="file",
                    metadata={"source_format": "docx", "status": "active"},
                ),
                CorpusDocumentSpec(
                    name="nebula-ops-noisy.pdf",
                    relative_path=Path("generated/nebula-ops-noisy.pdf"),
                    source_kind="file",
                    metadata={"source_format": "pdf", "status": "active"},
                ),
            ],
        ),
    ]


def _ensure_metadata_schema(
    client: DifyDatasetClient,
    dataset_id: str,
    desired_fields: list[MetadataFieldSpec],
) -> tuple[dict[str, str], list[str]]:
    """确保目标知识库已存在所需 Metadata 字段并返回 name -> id 映射。"""
    existing = client.list_metadata_fields(dataset_id)
    field_id_map: dict[str, str] = {
        str(item["name"]): str(item["id"])
        for item in existing
        if item.get("name") and item.get("id")
    }
    created_names: list[str] = []

    for spec in desired_fields:
        if spec.name in field_id_map:
            continue
        created = client.create_metadata_field(dataset_id, spec.name, spec.field_type)
        if created.get("id"):
            field_id_map[spec.name] = str(created["id"])
        created_names.append(spec.name)

    return field_id_map, created_names


def _upload_and_tag_document(
    client: DifyDatasetClient,
    dataset_id: str,
    spec: CorpusDatasetSpec,
    doc_spec: CorpusDocumentSpec,
    data_dir: Path,
    field_id_map: dict[str, str],
) -> str:
    """上传单篇文档并在存在 Metadata 时绑定属性标签。"""
    source_path = data_dir / doc_spec.relative_path
    if not source_path.exists():
        raise FileNotFoundError(f"语料源文件不存在: {source_path}")

    if doc_spec.source_kind == "text":
        text_content = source_path.read_text(encoding="utf-8")
        result = client.create_document_by_text(
            dataset_id,
            doc_spec.name,
            text_content,
            indexing_technique=spec.indexing_technique,
        )
    else:
        result = client.create_document_by_file(
            dataset_id,
            source_path,
            indexing_technique=spec.indexing_technique,
        )

    doc_info: dict[str, Any] = result.get("document") or {}
    doc_id = str(doc_info.get("id") or "")
    if doc_id and doc_spec.metadata:
        metadata_items = [
            {
                "id": field_id_map[key],
                "name": key,
                "value": value,
            }
            for key, value in doc_spec.metadata.items()
            if key in field_id_map
        ]
        if metadata_items:
            client.assign_document_metadata(dataset_id, doc_id, metadata_items)

    return doc_spec.name


def seed_datasets(
    client: DifyDatasetClient,
    runtime: RuntimeConfig,
    data_dir: Path,
    *,
    specs: list[CorpusDatasetSpec] | None = None,
    dry_run: bool = False,
    recreate: bool = False,
) -> list[SeedActionRecord]:
    """
    幂等初始化 Stage 2 全部隔离测试知识库并导入脱敏企业语料。

    Args:
        client: 已鉴权的 Dify Dataset API 客户端
        runtime: 模型与接口运行配置
        data_dir: 语料包数据根目录（下含 raw/ 与 generated/）
        specs: 自定义知识库规格列表；为 None 时使用默认四组规格
        dry_run: 为 True 时仅输出计划动作而不执行任何写操作
        recreate: 为 True 时先删除同名隔离知识库再重新创建

    Returns:
        各知识库的执行结果记录列表
    """
    target_specs = specs if specs is not None else default_dataset_specs()
    # 1. 在非 dry-run 模式下先确保可控含噪 .docx/.pdf 夹具已经生成就绪
    if not dry_run:
        generate_all_fixtures(data_dir / "generated")

    existing_list = client.list_datasets()
    existing_by_name: dict[str, dict[str, Any]] = {
        str(item["name"]): item for item in existing_list if item.get("name")
    }

    records: list[SeedActionRecord] = []
    # 2. 逐个核对同名隔离知识库：存在则按策略跳过或重建，不存在则建库、建 Metadata 并导文档
    for spec in target_specs:
        if not spec.name.startswith(REQUIRED_DATASET_PREFIX):
            raise ValueError(f"安全拦截：拒绝操作非隔离前缀知识库 {spec.name!r}")

        existing = existing_by_name.get(spec.name)
        if existing and not recreate:
            records.append(
                SeedActionRecord(
                    dataset_name=spec.name,
                    action="skipped_existing" if not dry_run else "would_skip_existing",
                    dataset_id=str(existing.get("id") or ""),
                )
            )
            continue

        if dry_run:
            action = "would_recreate" if existing and recreate else "would_create"
            records.append(
                SeedActionRecord(
                    dataset_name=spec.name,
                    action=action,
                    documents_uploaded=[d.name for d in spec.documents],
                    metadata_fields_created=[f.name for f in spec.metadata_fields],
                )
            )
            continue

        if existing and recreate:
            client.delete_dataset(str(existing["id"]))

        created_ds = client.create_dataset(
            name=spec.name,
            description=spec.description,
            indexing_technique=spec.indexing_technique,
            embedding_model=runtime.embedding_model,
            embedding_model_provider=runtime.embedding_provider,
        )
        dataset_id = str(created_ds.get("id") or "")
        if not dataset_id:
            raise RuntimeError(f"创建知识库 {spec.name} 未返回有效 id")

        field_id_map, created_fields = _ensure_metadata_schema(
            client,
            dataset_id,
            spec.metadata_fields,
        )
        uploaded: list[str] = []
        for doc_spec in spec.documents:
            uploaded_name = _upload_and_tag_document(
                client,
                dataset_id,
                spec,
                doc_spec,
                data_dir,
                field_id_map,
            )
            uploaded.append(uploaded_name)

        records.append(
            SeedActionRecord(
                dataset_name=spec.name,
                action="recreated" if existing and recreate else "created",
                dataset_id=dataset_id,
                documents_uploaded=uploaded,
                metadata_fields_created=created_fields,
            )
        )

    return records


def clean_datasets(
    client: DifyDatasetClient,
    *,
    dry_run: bool = False,
) -> list[SeedActionRecord]:
    """
    仅清理工作区中名称以 dify-learning-s2-kb- 开头的隔离测试知识库，严格保护其他存量资产。

    Args:
        client: 已鉴权的 Dify Dataset API 客户端
        dry_run: 为 True 时仅返回拟清理列表而不实际删除

    Returns:
        已清理或拟清理的隔离知识库记录列表
    """
    datasets = client.list_datasets()
    records: list[SeedActionRecord] = []

    for item in datasets:
        name = str(item.get("name") or "")
        dataset_id = str(item.get("id") or "")
        if not name.startswith(REQUIRED_DATASET_PREFIX):
            continue
        if dry_run:
            records.append(
                SeedActionRecord(
                    dataset_name=name,
                    action="would_delete",
                    dataset_id=dataset_id,
                )
            )
        else:
            client.delete_dataset(dataset_id)
            records.append(
                SeedActionRecord(
                    dataset_name=name,
                    action="deleted",
                    dataset_id=dataset_id,
                )
            )

    return records
