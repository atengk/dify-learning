"""
NebulaOps MCP Server 与 Dify MCP 客户端配置解析（严格拒绝硬编码密钥回退）。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv
from mcp.server.transport_security import TransportSecuritySettings


def _parse_port(raw: str | None, default: int) -> int:
    """解析并校验监听端口范围，非法值直接抛出明确配置错误。"""
    if raw is None or not raw.strip():
        return default
    try:
        port = int(raw.strip())
    except ValueError as exc:
        raise ValueError(f"环境变量端口号格式无效：{raw!r}") from exc
    if not 1 <= port <= 65535:
        raise ValueError(f"环境变量端口号超出范围 (1-65535)：{port}")
    return port


def normalize_mcp_path(raw_path: str | None, default: str = "/mcp") -> str:
    """规范化 Streamable HTTP 端点路径，确保以 '/' 开头且不保留多余尾斜杠。"""
    candidate = (raw_path or default).strip()
    if not candidate:
        return default
    if not candidate.startswith("/"):
        candidate = f"/{candidate}"
    if len(candidate) > 1:
        candidate = candidate.rstrip("/")
    return candidate


def _parse_allowed_hosts(raw: str | None) -> tuple[str, ...]:
    """解析逗号分隔的 Host 白名单，默认仅放行本机回环地址。"""
    if raw is None or not raw.strip():
        return ("127.0.0.1:*", "localhost:*")
    hosts = tuple(item.strip() for item in raw.split(",") if item.strip())
    return hosts or ("127.0.0.1:*", "localhost:*")


def _load_optional_env_file(env_file: Path | None) -> None:
    """按需加载 .env 文件（存在即加载，不覆盖进程内已显式导出的变量）。"""
    if env_file is not None and env_file.is_file():
        load_dotenv(dotenv_path=env_file, override=False)
        return
    default_env = Path.cwd() / ".env"
    if default_env.is_file():
        load_dotenv(dotenv_path=default_env, override=False)


@dataclass(frozen=True, slots=True)
class McpServerSettings:
    """NebulaOps Streamable HTTP MCP 服务端配置。"""

    host: str = "127.0.0.1"
    port: int = 8081
    streamable_http_path: str = "/mcp"
    bearer_token: str = ""
    allowed_hosts: tuple[str, ...] = ("127.0.0.1:*", "localhost:*")
    stateless_http: bool = False
    json_response: bool = False

    def build_transport_security(self) -> TransportSecuritySettings:
        """构造 MCP SDK DNS Rebinding 防护策略；显式传入 '*' 时放行自定义 Host。"""
        if "*" in self.allowed_hosts:
            return TransportSecuritySettings(enable_dns_rebinding_protection=False)
        return TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=list(self.allowed_hosts),
        )

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> McpServerSettings:
        """从环境变量与可选 .env 文件读取服务端运行期配置。"""
        _load_optional_env_file(env_file)
        host = os.getenv("NEBULAOPS_MCP_HOST", "127.0.0.1").strip() or "127.0.0.1"
        port = _parse_port(os.getenv("NEBULAOPS_MCP_PORT"), 8081)
        path = normalize_mcp_path(os.getenv("NEBULAOPS_MCP_PATH"), "/mcp")
        bearer_token = os.getenv("NEBULAOPS_MCP_BEARER_TOKEN", "").strip()
        allowed_hosts = _parse_allowed_hosts(os.getenv("NEBULAOPS_MCP_ALLOWED_HOSTS"))
        return cls(
            host=host,
            port=port,
            streamable_http_path=path,
            bearer_token=bearer_token,
            allowed_hosts=allowed_hosts,
        )


@dataclass(frozen=True, slots=True)
class DifyMcpVerifySettings:
    """外部 Dify App-as-MCP-Server 验收客户端配置。"""

    server_url: str = ""
    protocol_version: str = "2025-06-18"
    connect_timeout_sec: float = 10.0
    read_timeout_sec: float = 30.0

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> DifyMcpVerifySettings:
        """从环境变量加载默认 Dify MCP 端点与协议版本配置。"""
        _load_optional_env_file(env_file)
        server_url = os.getenv("DIFY_MCP_SERVER_URL", "").strip()
        protocol_version = os.getenv("DIFY_MCP_PROTOCOL_VERSION", "2025-06-18").strip() or "2025-06-18"
        return cls(server_url=server_url, protocol_version=protocol_version)
