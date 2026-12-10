"""
RAG 语料包配置、文档规格与评测结果数据模型定义。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

REQUIRED_DATASET_PREFIX = "dify-learning-s2-kb-"


class RuntimeConfig(BaseModel):
    """Dify 知识库运行期客户端与模型配置。"""

    base_url: str = Field(..., min_length=1, description="Dify 服务基地址（不含尾部斜杠）")
    dataset_api_key: str = Field(..., min_length=1, description="Dataset Service API 密钥")
    embedding_provider: str = Field(
        default="langgenius/tongyi/tongyi",
        description="默认向量化模型供应商标识符",
    )
    embedding_model: str = Field(
        default="text-embedding-v4",
        description="默认向量化模型名称",
    )
    rerank_provider: str = Field(
        default="langgenius/tongyi/tongyi",
        description="默认重排模型供应商标识符",
    )
    rerank_model: str = Field(
        default="gte-rerank-v2",
        description="默认重排模型名称",
    )

    @field_validator("base_url")
    @classmethod
    def _strip_trailing_slash(cls, value: str) -> str:
        return value.strip().rstrip("/")


class MetadataFieldSpec(BaseModel):
    """知识库自定义 Metadata 字段声明。"""

    name: str = Field(..., min_length=1, pattern=r"^[a-z][a-z0-9_]*$")
    field_type: Literal["string", "number", "time"] = "string"


class CorpusDocumentSpec(BaseModel):
    """单个待导入语料文档的描述与元数据。"""

    name: str = Field(..., min_length=1, description="文档展示名称")
    relative_path: Path = Field(..., description="相对数据根目录的源文件路径")
    source_kind: Literal["text", "file"] = Field(
        default="text",
        description="上传模式：text 走 create-by-text，file 走 create-by-file",
    )
    metadata: dict[str, str | int | float] = Field(
        default_factory=dict,
        description="绑定至该文档的 Metadata 键值映射",
    )


class CorpusDatasetSpec(BaseModel):
    """隔离测试知识库定义规格。"""

    name: str = Field(..., min_length=1, description="知识库名称，必须以 dify-learning-s2-kb- 开头")
    description: str = Field(..., min_length=1, description="知识库用途说明")
    indexing_technique: Literal["high_quality", "economy"] = "high_quality"
    metadata_fields: list[MetadataFieldSpec] = Field(default_factory=list)
    documents: list[CorpusDocumentSpec] = Field(default_factory=list)

    @field_validator("name")
    @classmethod
    def _validate_isolated_prefix(cls, value: str) -> str:
        if not value.startswith(REQUIRED_DATASET_PREFIX):
            raise ValueError(
                f"隔离知识库名称必须以 {REQUIRED_DATASET_PREFIX!r} 开头，收到: {value!r}"
            )
        return value


class EvalQuery(BaseModel):
    """黄金评测集单条测试用例。"""

    id: str
    category: Literal[
        "synonym_rewrite",
        "exact_metric_code",
        "table_cross_row",
        "metadata_scoped",
        "negative_out_of_domain",
    ]
    target_dataset: str
    query: str
    rewritten_query: str
    expected_keywords: list[str] = Field(default_factory=list)
    expected_doc_name: str | None = None
    metadata_filter: dict[str, Any] | None = None
    is_negative: bool = False


class RetrievalHit(BaseModel):
    """单条召回片段响应结构。"""

    segment_id: str = ""
    document_name: str = ""
    content: str = ""
    score: float = 0.0


class EvalCaseResult(BaseModel):
    """单条黄金评测题在特定策略下的判定结果。"""

    query_id: str
    category: str
    target_dataset: str
    passed: bool
    top_score: float = 0.0
    matched_doc: bool = False
    matched_keywords: list[str] = Field(default_factory=list)
    hits_count: int = 0


class EvalSummary(BaseModel):
    """单套检索策略在黄金评测集上的汇总指标。"""

    strategy_name: str
    total_queries: int
    positive_queries: int
    positive_hits: int
    hit_rate: float
    negative_queries: int
    negative_blocked: int
    negative_block_rate: float
    avg_top_score: float
    results: list[EvalCaseResult] = Field(default_factory=list)
