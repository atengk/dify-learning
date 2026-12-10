"""
NebulaOps MCP Server 启动与外部 Dify MCP 端点验收命令行入口。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

import argparse
from dataclasses import replace
import json
from pathlib import Path
import sys
from typing import Any

import uvicorn

from nebulaops_mcp.config import (
    DifyMcpVerifySettings,
    McpServerSettings,
    normalize_mcp_path,
)
from nebulaops_mcp.dify_client import (
    DifyMcpEndpointVerifier,
    DifyMcpVerificationError,
    format_verification_report,
)
from nebulaops_mcp.server import create_asgi_app


def _parse_json_arguments(raw_arg: str | None) -> dict[str, Any]:
    """解析 --arguments 参数（支持直接 JSON 字符串或 @path.json 文件读取）。"""
    if raw_arg is None or not raw_arg.strip():
        return {}
    stripped = raw_arg.strip()
    if stripped.startswith("@"):
        file_path = Path(stripped[1:].strip())
        if not file_path.is_file():
            raise ValueError(f"找不到参数 JSON 文件：{file_path}")
        raw_text = file_path.read_text(encoding="utf-8")
    else:
        raw_text = stripped

    try:
        parsed = json.loads(raw_text)
    except ValueError as exc:
        raise ValueError(f"工具调用参数必须为合法 JSON 对象：{exc}") from exc
    if not isinstance(parsed, dict):
        raise ValueError("--arguments 解析结果必须为 JSON 对象")
    return parsed


def _parse_headers(raw_headers: list[str] | None) -> dict[str, str]:
    """解析重复传入的 Key: Value HTTP 请求头参数。"""
    headers: dict[str, str] = {}
    for item in raw_headers or []:
        if ":" not in item:
            raise ValueError(f"请求头格式无效（应为 'Header: Value'）：{item!r}")
        key, val = item.split(":", 1)
        clean_key = key.strip()
        if not clean_key:
            raise ValueError(f"请求头名称不能为空：{item!r}")
        headers[clean_key] = val.strip()
    return headers


def _build_parser() -> argparse.ArgumentParser:
    """构建 nebulaops-mcp 命令行子命令解析器。"""
    parser = argparse.ArgumentParser(
        prog="nebulaops-mcp",
        description="NebulaOps Streamable HTTP MCP 服务端与 Dify App-as-MCP-Server 验收工具",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    serve_parser = subparsers.add_parser("serve", help="启动 NebulaOps Streamable HTTP MCP Server")
    serve_parser.add_argument("--host", default=None, help="覆盖监听地址（默认读 NEBULAOPS_MCP_HOST）")
    serve_parser.add_argument("--port", type=int, default=None, help="覆盖监听端口（默认读 NEBULAOPS_MCP_PORT）")
    serve_parser.add_argument("--path", default=None, help="覆盖 MCP 挂载路径（默认 /mcp）")
    serve_parser.add_argument(
        "--allowed-hosts",
        default=None,
        help="覆盖 Host 白名单（逗号分隔，传入 '*' 允许局域网任意 Host 访问）",
    )

    verify_parser = subparsers.add_parser(
        "verify-dify",
        help="从外部验收 Dify 原生暴露的 /mcp/server/<server_code>/mcp 端点",
    )
    verify_parser.add_argument(
        "--url",
        default=None,
        help="目标 Dify MCP 端点完整 URL（默认读 DIFY_MCP_SERVER_URL）",
    )
    verify_parser.add_argument(
        "--protocol-version",
        default=None,
        help="声明请求的 MCP 协议版本（默认读 DIFY_MCP_PROTOCOL_VERSION 或 2025-06-18）",
    )
    verify_parser.add_argument(
        "--tool-name",
        default=None,
        help="指定待调用工具名称；目标仅暴露 1 个工具时可省略并自动选择",
    )
    verify_parser.add_argument(
        "--arguments",
        default=None,
        help="tools/call 入参 JSON 字符串或 @payload.json 文件路径",
    )
    verify_parser.add_argument(
        "--header",
        action="append",
        default=[],
        help="附加请求头（格式 'Key: Value'，可多次传入）",
    )
    verify_parser.add_argument(
        "--skip-call",
        action="store_true",
        help="仅执行 initialize 与 tools/list 握手发现，跳过 tools/call 执行",
    )
    verify_parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="读取超时时间（秒，默认 30.0）",
    )
    verify_parser.add_argument(
        "--json",
        action="store_true",
        help="以结构化 JSON 格式输出验收报告",
    )
    return parser


def _run_serve(args: argparse.Namespace) -> int:
    """校验服务端静态令牌后启动 Uvicorn Streamable HTTP 服务。"""
    settings = McpServerSettings.from_env()
    host = args.host.strip() if args.host else settings.host
    port = args.port if args.port is not None else settings.port
    path = normalize_mcp_path(args.path, settings.streamable_http_path) if args.path else settings.streamable_http_path
    allowed_hosts = (
        tuple(item.strip() for item in str(args.allowed_hosts).split(",") if item.strip())
        if args.allowed_hosts is not None
        else settings.allowed_hosts
    )
    resolved = replace(
        settings,
        host=host,
        port=port,
        streamable_http_path=path,
        allowed_hosts=allowed_hosts or settings.allowed_hosts,
    )

    if not resolved.bearer_token:
        print(
            "错误：未配置 NEBULAOPS_MCP_BEARER_TOKEN。请先复制 .env.example 为 .env 并填入测试令牌，"
            "或在当前终端环境变量设置 NEBULAOPS_MCP_BEARER_TOKEN 后重试。",
            file=sys.stderr,
        )
        return 1

    app = create_asgi_app(resolved)
    uvicorn.run(app, host=resolved.host, port=resolved.port, log_level="info")
    return 0


def _run_verify_dify(args: argparse.Namespace) -> int:
    """执行外部 Dify MCP 端点握手与调用验收并输出报告。"""
    defaults = DifyMcpVerifySettings.from_env()
    target_url = (args.url.strip() if args.url else defaults.server_url).strip()
    protocol_version = (
        args.protocol_version.strip()
        if args.protocol_version
        else defaults.protocol_version
    )

    if not target_url:
        print("错误：请通过 --url 或环境变量 DIFY_MCP_SERVER_URL 提供目标 MCP 端点地址。", file=sys.stderr)
        return 2

    try:
        call_args = _parse_json_arguments(args.arguments)
        extra_headers = _parse_headers(args.header)
    except ValueError as exc:
        print(f"参数错误：{exc}", file=sys.stderr)
        return 2

    verifier = DifyMcpEndpointVerifier(
        connect_timeout_sec=defaults.connect_timeout_sec,
        read_timeout_sec=float(args.timeout),
    )
    try:
        report = verifier.verify(
            target_url,
            protocol_version=protocol_version,
            extra_headers=extra_headers or None,
            tool_name=args.tool_name,
            arguments=call_args,
            execute_call=not bool(args.skip_call),
        )
    except DifyMcpVerificationError as exc:
        print(f"验收失败：{exc}", file=sys.stderr)
        return 1

    if args.json:
        print(report.model_dump_json(indent=2))
    else:
        print(format_verification_report(report))
    return 0


def main(argv: list[str] | None = None) -> int:
    """命令行总入口，路由 serve 与 verify-dify 子命令。"""
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "serve":
        return _run_serve(args)
    if args.command == "verify-dify":
        return _run_verify_dify(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
