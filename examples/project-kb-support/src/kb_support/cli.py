"""
智能客服网关命令行入口（kb-support serve）。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path
import sys

import uvicorn

from kb_support.app import create_app
from kb_support.config import SupportSettings


def build_parser() -> argparse.ArgumentParser:
    """构建命令行参数解析器。"""
    parser = argparse.ArgumentParser(
        prog="kb-support",
        description="NebulaOps 智能客服 BFF 网关与人工坐席工作台 CLI",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    serve_parser = subparsers.add_parser("serve", help="启动智能客服网关与双栏控制台")
    serve_parser.add_argument("--host", default=None, help="覆写监听地址（如 0.0.0.0）")
    serve_parser.add_argument("--port", type=int, default=None, help="覆写监听端口（默认 8082）")
    serve_parser.add_argument("--env-file", type=Path, default=None, help="指定额外 .env 配置文件路径")
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI 主入口。"""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "serve":
        base_settings = SupportSettings.from_env(args.env_file)
        resolved = replace(
            base_settings,
            host=args.host or base_settings.host,
            port=args.port if args.port is not None else base_settings.port,
        )
        runtime_app = create_app(settings=resolved)
        uvicorn.run(runtime_app, host=resolved.host, port=resolved.port)
        return 0

    return 1


if __name__ == "__main__":
    sys.exit(main())
