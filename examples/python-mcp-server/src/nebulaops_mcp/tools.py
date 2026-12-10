"""
NebulaOps FastMCP 工具注册器（挂载 3 个标准化诊断工具与 /healthz 探针）。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse

from nebulaops_mcp.config import McpServerSettings
from nebulaops_mcp.data import (
    evaluate_change_readiness,
    query_compute_metrics,
    query_sanitized_logs,
)


def create_nebulaops_mcp(settings: McpServerSettings) -> FastMCP:
    """构建并注册 NebulaOps 三大故障排查诊断工具与健康探针的 FastMCP 实例。"""
    mcp = FastMCP(
        name="nebulaops-mcp-server",
        instructions=(
            "NebulaOps（星云智算）只读故障诊断与变更前检 MCP 工具集："
            "提供脱敏日志检索、GPU/计算节点负载快照查询、变更前置健康与冻结窗口评估。"
        ),
        host=settings.host,
        port=settings.port,
        streamable_http_path=settings.streamable_http_path,
        json_response=settings.json_response,
        stateless_http=settings.stateless_http,
        transport_security=settings.build_transport_security(),
    )

    @mcp.tool(
        name="search_sanitized_logs",
        description="按服务名、严重级别（ALL/INFO/WARN/ERROR）与关键词检索 NebulaOps 已脱敏运行日志。",
    )
    def search_sanitized_logs(
        service_name: str = "all",
        level: str = "ALL",
        keyword: str = "",
        limit: int = 10,
    ) -> dict[str, Any]:
        """检索脱敏后的服务日志；未命中数据时返回空 logs 列表。"""
        return query_sanitized_logs(
            service_name=service_name,
            level=level,
            keyword=keyword,
            limit=limit,
        )

    @mcp.tool(
        name="get_compute_node_metrics",
        description="查询 NebulaOps 计算节点与 GPU 节点（CPU、内存、GPU 利用率与显存）负载快照。",
    )
    def get_compute_node_metrics(
        node_id: str = "",
        cluster: str = "",
    ) -> dict[str, Any]:
        """获取计算或 GPU 节点指标；可按 node_id（如 nebula-gpu-02）或 cluster 过滤。"""
        return query_compute_metrics(node_id=node_id, cluster=cluster)

    @mcp.tool(
        name="evaluate_change_precheck",
        description="校验指定服务变更前是否满足健康指标与冻结窗口约束，返回放行或拦截结论。",
    )
    def evaluate_change_precheck(
        service_name: str,
        change_type: str = "rolling-restart",
        target_version: str = "",
    ) -> dict[str, Any]:
        """评估变更前置条件并给出是否允许变更与处置建议。"""
        return evaluate_change_readiness(
            service_name=service_name,
            change_type=change_type,
            target_version=target_version,
        )

    @mcp.custom_route("/healthz", methods=["GET"])
    async def healthz(_request: Request) -> JSONResponse:
        """免鉴权服务存活探针，反馈当前挂载的 Streamable HTTP MCP 端点路径。"""
        return JSONResponse(
            {
                "status": "ok",
                "service": "nebulaops-mcp-server",
                "transport": "streamable-http",
                "mcp_path": settings.streamable_http_path,
            }
        )

    return mcp
