"""
NebulaOps OpenAPI 后端命令行入口（支持服务启动与 OpenAPI 3.1 Schema 导出）。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

import argparse
from dataclasses import replace
import json
from pathlib import Path
import sys
import uvicorn

from nebulaops_api.app import create_app
from nebulaops_api.config import ApiSettings


def _build_parser() -> argparse.ArgumentParser:
    """构建 CLI 子命令解析器。"""
    parser = argparse.ArgumentParser(
        prog="nebulaops-api",
        description="NebulaOps OpenAPI 工具后端服务与 Schema 导出工具",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    serve_parser = subparsers.add_parser("serve", help="启动 FastAPI OpenAPI 后端服务")
    serve_parser.add_argument("--host", default=None, help="覆盖监听地址（默认读 NEBULAOPS_HOST）")
    serve_parser.add_argument("--port", type=int, default=None, help="覆盖监听端口（默认读 NEBULAOPS_PORT）")
    serve_parser.add_argument(
        "--server-url",
        default=None,
        help="覆盖 OpenAPI servers[0].url（供外部或局域网 Dify 访问时指定）",
    )

    export_parser = subparsers.add_parser("export-openapi", help="导出符合 Dify 校验规范的 OpenAPI 3.1 JSON Schema")
    export_parser.add_argument(
        "--output",
        type=Path,
        default=Path("openapi/nebulaops-openapi.json"),
        help="Schema 输出路径（默认：openapi/nebulaops-openapi.json）",
    )
    export_parser.add_argument(
        "--server-url",
        default="http://127.0.0.1:8080",
        help="写入 OpenAPI servers[0].url 的服务地址（默认：http://127.0.0.1:8080）",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI 主入口。"""
    parser = _build_parser()
    args = parser.parse_args(argv)
    base_settings = ApiSettings.from_env()

    if args.command == "export-openapi":
        target_settings = replace(
            base_settings,
            public_base_url=str(args.server_url).strip().rstrip("/"),
        )
        app = create_app(target_settings)
        schema = app.openapi()
        output_path: Path = args.output
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(schema, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"已导出 OpenAPI 3.1 Schema 至: {output_path.as_posix()} (servers={schema.get('servers')})")
        return 0

    host = args.host.strip() if args.host else base_settings.host
    port = args.port if args.port is not None else base_settings.port
    server_url = (
        str(args.server_url).strip().rstrip("/")
        if args.server_url
        else base_settings.public_base_url
    )
    resolved_settings = replace(base_settings, host=host, port=port, public_base_url=server_url)

    if not resolved_settings.api_key:
        print(
            "错误：未配置 NEBULAOPS_API_KEY。请先复制 .env.example 为 .env 并设置测试令牌，"
            "或在当前终端导出环境变量 NEBULAOPS_API_KEY 后再启动服务。",
            file=sys.stderr,
        )
        return 1

    app = create_app(resolved_settings)
    uvicorn.run(app, host=resolved_settings.host, port=resolved_settings.port, log_level="info")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
