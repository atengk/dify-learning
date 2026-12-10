"""
基于黄金评测问答集的 Dify /retrieve 接口量化对比评测引擎（输出 Hit@K 与负例拦截率）。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from rag_corpus.client import DifyDatasetClient
from rag_corpus.models import (
    REQUIRED_DATASET_PREFIX,
    EvalCaseResult,
    EvalQuery,
    EvalSummary,
    RetrievalHit,
    RuntimeConfig,
)

AVAILABLE_STRATEGIES = (
    "semantic",
    "full_text",
    "hybrid",
    "hybrid_rerank",
    "hybrid_rerank_rewrite",
)


def load_eval_queries(queries_path: Path) -> list[EvalQuery]:
    """
    从 JSON 文件读取黄金评测问答集列表。

    Returns:
        已校验的 EvalQuery 对象列表，文件数组为空时返回 []
    """
    raw = json.loads(queries_path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"评测集文件格式无效，顶层必须为 JSON 数组: {queries_path}")
    return [EvalQuery.model_validate(item) for item in raw]


def build_retrieval_model(
    strategy: str,
    runtime: RuntimeConfig,
    *,
    top_k: int = 4,
    score_threshold: float | None = 0.35,
    metadata_filter: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    根据策略名称构造 Dify /v1/datasets/{id}/retrieve 所需的 retrieval_model 请求体。

    Args:
        strategy: 检索策略名称（semantic / full_text / hybrid / hybrid_rerank / hybrid_rerank_rewrite）
        runtime: 运行期配置（提供默认 Rerank 供应商与模型）
        top_k: 返回切片数量上限
        score_threshold: 最小相似度阈值；为 None 时关闭阈值过滤
        metadata_filter: 可选 Metadata 条件过滤对象

    Returns:
        可直接序列化的 retrieval_model 字典
    """
    if strategy not in AVAILABLE_STRATEGIES:
        raise ValueError(f"不支持的检索策略 {strategy!r}，可选: {AVAILABLE_STRATEGIES}")

    search_method = {
        "semantic": "semantic_search",
        "full_text": "full_text_search",
        "hybrid": "hybrid_search",
        "hybrid_rerank": "hybrid_search",
        "hybrid_rerank_rewrite": "hybrid_search",
    }[strategy]

    use_rerank = strategy in ("hybrid_rerank", "hybrid_rerank_rewrite")
    model: dict[str, Any] = {
        "search_method": search_method,
        "reranking_enable": use_rerank,
        "top_k": top_k,
        "score_threshold_enabled": score_threshold is not None,
    }
    if score_threshold is not None:
        model["score_threshold"] = score_threshold

    if use_rerank:
        model["reranking_mode"] = "reranking_model"
        model["reranking_model"] = {
            "reranking_provider_name": runtime.rerank_provider,
            "reranking_model_name": runtime.rerank_model,
        }
    elif search_method == "hybrid_search":
        model["reranking_mode"] = "weighted_score"
        model["weights"] = {
            "weight_type": "customized",
            "vector_setting": {
                "vector_weight": 0.6,
                "embedding_provider_name": runtime.embedding_provider,
                "embedding_model_name": runtime.embedding_model,
            },
            "keyword_setting": {
                "keyword_weight": 0.4,
            },
        }

    if metadata_filter is not None:
        model["metadata_filtering_conditions"] = metadata_filter

    return model


def _evaluate_single_case(
    case: EvalQuery,
    hits: list[RetrievalHit],
    *,
    negative_score_limit: float,
) -> EvalCaseResult:
    """判定单条评测用例在给定召回列表下是否达标。"""
    top_score = max((hit.score for hit in hits), default=0.0)

    if case.is_negative:
        # 负例：没有返回结果，或最高得分低于阈值拦截线，均视为成功拦截误召回
        blocked = len(hits) == 0 or top_score < negative_score_limit
        return EvalCaseResult(
            query_id=case.id,
            category=case.category,
            target_dataset=case.target_dataset,
            passed=blocked,
            top_score=round(top_score, 4),
            matched_doc=False,
            matched_keywords=[],
            hits_count=len(hits),
        )

    combined_text = "\n".join(hit.content for hit in hits).lower()
    matched_keywords = [
        kw for kw in case.expected_keywords if kw.lower() in combined_text
    ]
    matched_doc = (
        True
        if case.expected_doc_name is None
        else any(case.expected_doc_name in hit.document_name for hit in hits)
    )
    # 至少命中文档来源且命中不少于一半预期关键锚点，视为有效召回
    required_kw_count = max(1, (len(case.expected_keywords) + 1) // 2) if case.expected_keywords else 0
    passed = matched_doc and (len(matched_keywords) >= required_kw_count)

    return EvalCaseResult(
        query_id=case.id,
        category=case.category,
        target_dataset=case.target_dataset,
        passed=passed,
        top_score=round(top_score, 4),
        matched_doc=matched_doc,
        matched_keywords=matched_keywords,
        hits_count=len(hits),
    )


def evaluate_strategy(
    client: DifyDatasetClient,
    runtime: RuntimeConfig,
    queries: list[EvalQuery],
    *,
    strategy: str,
    top_k: int = 4,
    score_threshold: float | None = 0.35,
    apply_metadata_filter: bool = True,
) -> EvalSummary:
    """
    在真实或桩 Dify 知识库上运行指定检索策略，统计 Hit@K 与负例拦截率。

    Args:
        client: 已鉴权的 Dify Dataset API 客户端
        runtime: 模型与服务运行配置
        queries: 黄金评测集列表
        strategy: 评测策略名称
        top_k: 每题召回切片数
        score_threshold: 召回最低分数门槛；为 None 时不过滤低分结果
        apply_metadata_filter: 是否将测试用例中的 metadata_filter 下发至检索接口

    Returns:
        汇总统计结果 EvalSummary
    """
    datasets = client.list_datasets()
    dataset_ids = {
        str(item["name"]): str(item["id"])
        for item in datasets
        if str(item.get("name") or "").startswith(REQUIRED_DATASET_PREFIX) and item.get("id")
    }

    case_results: list[EvalCaseResult] = []
    negative_limit = score_threshold if score_threshold is not None else 0.35

    # 1. 逐题定位目标隔离知识库并按策略发起检索
    for case in queries:
        dataset_id = dataset_ids.get(case.target_dataset)
        if not dataset_id:
            raise ValueError(
                f"评测目标知识库 {case.target_dataset!r} 尚未初始化，请先执行 seed 命令"
            )

        query_text = case.rewritten_query if strategy == "hybrid_rerank_rewrite" else case.query
        filter_payload = case.metadata_filter if apply_metadata_filter else None
        retrieval_model = build_retrieval_model(
            strategy,
            runtime,
            top_k=top_k,
            score_threshold=score_threshold,
            metadata_filter=filter_payload,
        )
        hits = client.retrieve(dataset_id, query_text, retrieval_model)
        case_results.append(
            _evaluate_single_case(
                case,
                hits,
                negative_score_limit=negative_limit,
            )
        )

    # 2. 聚合正例 Hit@K 命中率、负例拦截率与平均 Top 分数
    positives = [r for r, q in zip(case_results, queries) if not q.is_negative]
    negatives = [r for r, q in zip(case_results, queries) if q.is_negative]

    positive_hits = sum(1 for r in positives if r.passed)
    negative_blocked = sum(1 for r in negatives if r.passed)
    avg_top_score = (
        round(sum(r.top_score for r in positives) / len(positives), 4) if positives else 0.0
    )

    return EvalSummary(
        strategy_name=strategy,
        total_queries=len(queries),
        positive_queries=len(positives),
        positive_hits=positive_hits,
        hit_rate=round(positive_hits / len(positives), 4) if positives else 0.0,
        negative_queries=len(negatives),
        negative_blocked=negative_blocked,
        negative_block_rate=round(negative_blocked / len(negatives), 4) if negatives else 0.0,
        avg_top_score=avg_top_score,
        results=case_results,
    )
