"""
rag-corpus 命令行入口，负责语料夹具生成、幂等建库、安全清理与黄金评测对比。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from rag_corpus.client import DifyDatasetClient
from rag_corpus.evaluator import AVAILABLE_STRATEGIES, evaluate_strategy, load_eval_queries
from rag_corpus.fixtures import generate_all_fixtures
from rag_corpus.models import RuntimeConfig
from rag_corpus.seeder import clean_datasets, seed_datasets

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def _load_runtime_config() -> RuntimeConfig:
    """从当前环境与 .env 文件读取运行配置并校验必填密钥。"""
    load_dotenv(override=False)
    base_url = os.environ.get("DIFY_BASE_URL", "").strip()
    api_key = os.environ.get("DIFY_DATASET_API_KEY", "").strip()
    if not base_url or not api_key:
        raise ValueError(
            "缺少必填环境变量 DIFY_BASE_URL 或 DIFY_DATASET_API_KEY，请参照 .env.example 配置。"
        )
    return RuntimeConfig(
        base_url=base_url,
        dataset_api_key=api_key,
        embedding_provider=os.environ.get("DIFY_EMBEDDING_PROVIDER", "langgenius/tongyi/tongyi"),
        embedding_model=os.environ.get("DIFY_EMBEDDING_MODEL", "text-embedding-v4"),
        rerank_provider=os.environ.get("DIFY_RERANK_PROVIDER", "langgenius/tongyi/tongyi"),
        rerank_model=os.environ.get("DIFY_RERANK_MODEL", "gte-rerank-v2"),
    )


def build_parser() -> argparse.ArgumentParser:
    """构建 CLI 命令行参数解析器（全局选项支持置于子命令前或后）。"""
    common_flags = argparse.ArgumentParser(add_help=False)
    common_flags.add_argument(
        "--data-dir",
        type=Path,
        default=argparse.SUPPRESS,
        help="语料根目录路径（默认: examples/rag-corpus/data）",
    )
    common_flags.add_argument(
        "--json",
        action="store_true",
        default=argparse.SUPPRESS,
        help="以标准 JSON 格式输出结果",
    )

    parser = argparse.ArgumentParser(
        prog="rag-corpus",
        description="Dify Learning Stage 2 合成企业语料初始化与 RAG 检索评测工具",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help="语料根目录路径（默认: examples/rag-corpus/data）",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="以标准 JSON 格式输出结果",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("generate", parents=[common_flags], help="仅生成可控含噪 .docx 与 .pdf 夹具文件")

    seed_cmd = subparsers.add_parser("seed", parents=[common_flags], help="初始化隔离测试知识库并导入语料与 Metadata")
    seed_cmd.add_argument("--dry-run", action="store_true", help="仅预检计划，不向 Dify 发写请求")
    seed_cmd.add_argument("--recreate", action="store_true", help="删除同名隔离库后重新创建")

    clean_cmd = subparsers.add_parser("clean", parents=[common_flags], help="安全清理全部 dify-learning-s2-kb-* 知识库")
    clean_cmd.add_argument("--dry-run", action="store_true", help="仅预览拟删除的隔离知识库")

    eval_cmd = subparsers.add_parser("eval", parents=[common_flags], help="运行黄金评测集并对比各检索策略 Hit@K")
    eval_cmd.add_argument(
        "--strategy",
        nargs="+",
        choices=AVAILABLE_STRATEGIES,
        default=["semantic", "hybrid", "hybrid_rerank", "hybrid_rerank_rewrite"],
        help="要对比的一个或多个检索策略",
    )
    eval_cmd.add_argument("--top-k", type=int, default=4, help="每次召回返回条数（默认 4）")
    eval_cmd.add_argument(
        "--score-threshold",
        type=float,
        default=0.35,
        help="召回分数阈值（传入负数则禁用阈值拦截）",
    )
    eval_cmd.add_argument(
        "--no-metadata-filter",
        action="store_true",
        help="对比关闭 Metadata 过滤时的旧版文档误召回现象",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI 主入口函数。"""
    parser = build_parser()
    args = parser.parse_args(argv)
    data_dir: Path = args.data_dir

    if args.command == "generate":
        paths = generate_all_fixtures(data_dir / "generated")
        payload = {"generated": [p.name for p in paths]}
        print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else f"已生成 {len(paths)} 份含噪夹具: {[p.name for p in paths]}")
        return 0

    try:
        runtime = _load_runtime_config()
    except ValueError as exc:
        print(f"配置错误: {exc}", file=sys.stderr)
        return 2

    with DifyDatasetClient(runtime.base_url, runtime.dataset_api_key) as client:
        if args.command == "seed":
            records = seed_datasets(
                client,
                runtime,
                data_dir,
                dry_run=args.dry_run,
                recreate=args.recreate,
            )
            output = [
                {
                    "dataset_name": r.dataset_name,
                    "action": r.action,
                    "dataset_id": r.dataset_id,
                    "documents_uploaded": r.documents_uploaded,
                    "metadata_fields_created": r.metadata_fields_created,
                }
                for r in records
            ]
            if args.json:
                print(json.dumps(output, ensure_ascii=False, indent=2))
            else:
                for item in output:
                    print(f"[{item['action']}] {item['dataset_name']} (docs={len(item['documents_uploaded'])})")
            return 0

        if args.command == "clean":
            records = clean_datasets(client, dry_run=args.dry_run)
            output = [
                {
                    "dataset_name": r.dataset_name,
                    "action": r.action,
                    "dataset_id": r.dataset_id,
                }
                for r in records
            ]
            if args.json:
                print(json.dumps(output, ensure_ascii=False, indent=2))
            else:
                for item in output:
                    print(f"[{item['action']}] {item['dataset_name']}")
            return 0

        if args.command == "eval":
            queries = load_eval_queries(data_dir / "eval_queries.json")
            threshold = None if args.score_threshold < 0 else args.score_threshold
            summaries = [
                evaluate_strategy(
                    client,
                    runtime,
                    queries,
                    strategy=strategy,
                    top_k=args.top_k,
                    score_threshold=threshold,
                    apply_metadata_filter=not args.no_metadata_filter,
                )
                for strategy in args.strategy
            ]
            if args.json:
                print(json.dumps([s.model_dump() for s in summaries], ensure_ascii=False, indent=2))
            else:
                for s in summaries:
                    print(
                        f"{s.strategy_name:<22} | Hit@{args.top_k}={s.positive_hits}/{s.positive_queries} ({s.hit_rate:.1%}) "
                        f"| 负例拦截={s.negative_blocked}/{s.negative_queries} ({s.negative_block_rate:.1%}) "
                        f"| 平均Top分={s.avg_top_score:.4f}"
                    )
            return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
