"""
NebulaOps OpenAPI 后端配置解析与运行期默认参数定义。

@author Ateng
@since 2026-12-10
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv


def _parse_int(raw: str | None, default: int) -> int:
    """安全解析整型环境变量，非法值时抛出明确配置异常。"""
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise ValueError(f"环境变量端口号无效：{raw!r}") from exc


def _parse_non_negative_int(raw: str | None, default: int) -> int:
    """安全解析非负整型配置（支持设置为 0 用于立即过期测试）。"""
    if raw is None or not raw.strip():
        return default
    try:
        parsed = int(raw.strip())
    except ValueError as exc:
        raise ValueError(f"环境变量非负整数配置无效：{raw!r}") from exc
    if parsed < 0:
        raise ValueError(f"环境变量配置不能为负数：{raw!r}")
    return parsed


def _parse_positive_float(raw: str | None, default: float) -> float:
    """安全解析正浮点超时配置，避免非法或非正数阻塞流式通道。"""
    if raw is None or not raw.strip():
        return default
    try:
        parsed = float(raw.strip())
    except ValueError as exc:
        raise ValueError(f"环境变量超时配置无效：{raw!r}") from exc
    if parsed <= 0:
        raise ValueError(f"环境变量超时配置必须大于 0：{raw!r}")
    return parsed


def _parse_csv_tuple(raw: str | None, default: tuple[str, ...]) -> tuple[str, ...]:
    """解析逗号分隔的白名单配置，空白项自动剔除。"""
    if raw is None:
        return default
    items = tuple(item.strip() for item in raw.split(",") if item.strip())
    return items


@dataclass(frozen=True, slots=True)
class ApiSettings:
    """NebulaOps OpenAPI 与 Service API BFF 代理运行期配置。"""

    host: str = "127.0.0.1"
    port: int = 8080
    public_base_url: str = "http://127.0.0.1:8080"
    api_key: str = ""
    header_auth_name: str = "X-Nebula-Key"
    query_auth_param: str = "api_key"
    dify_base_url: str = "http://127.0.0.1/v1"
    dify_chatflow_api_key: str = ""
    dify_workflow_api_key: str = ""
    dify_doc_pipeline_api_key: str = ""
    bff_client_token: str = ""
    webhook_secret: str = ""
    action_token_ttl_seconds: int = 600
    cors_origins: tuple[str, ...] = ("http://127.0.0.1:5174", "http://localhost:5174")
    dify_proxy_timeout_seconds: float = 120.0

    def normalized_server_url(self) -> str:
        """返回去除尾部斜杠的 OpenAPI Server 基地址。"""
        return self.public_base_url.strip().rstrip("/") or f"http://{self.host}:{self.port}"

    def normalized_dify_base_url(self) -> str:
        """规范化 Dify Service API 基地址，确保统一对齐至 `/v1` 前缀。"""
        base = self.dify_base_url.strip().rstrip("/")
        if not base:
            return "http://127.0.0.1/v1"
        if base.endswith("/v1"):
            return base
        return f"{base}/v1"

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> ApiSettings:
        """从环境变量与可选 .env 文件加载配置，不写入硬编码密钥回退值。"""
        if env_file is not None and env_file.is_file():
            load_dotenv(dotenv_path=env_file, override=False)
        else:
            default_env = Path.cwd() / ".env"
            if default_env.is_file():
                load_dotenv(dotenv_path=default_env, override=False)

        host = os.getenv("NEBULAOPS_HOST", "127.0.0.1").strip() or "127.0.0.1"
        port = _parse_int(os.getenv("NEBULAOPS_PORT"), 8080)
        public_base_url = (
            os.getenv("NEBULAOPS_PUBLIC_BASE_URL", f"http://{host}:{port}").strip()
            or f"http://{host}:{port}"
        )
        default_origins = ("http://127.0.0.1:5174", "http://localhost:5174")
        return cls(
            host=host,
            port=port,
            public_base_url=public_base_url.rstrip("/"),
            api_key=os.getenv("NEBULAOPS_API_KEY", "").strip(),
            header_auth_name=os.getenv("NEBULAOPS_HEADER_AUTH_NAME", "X-Nebula-Key").strip()
            or "X-Nebula-Key",
            query_auth_param=os.getenv("NEBULAOPS_QUERY_AUTH_PARAM", "api_key").strip()
            or "api_key",
            dify_base_url=os.getenv("DIFY_BASE_URL", "http://127.0.0.1/v1").strip()
            or "http://127.0.0.1/v1",
            dify_chatflow_api_key=os.getenv("DIFY_CHATFLOW_API_KEY", "").strip(),
            dify_workflow_api_key=os.getenv("DIFY_WORKFLOW_API_KEY", "").strip(),
            dify_doc_pipeline_api_key=os.getenv("DIFY_DOC_PIPELINE_API_KEY", "").strip(),
            bff_client_token=os.getenv("NEBULAOPS_BFF_CLIENT_TOKEN", "").strip(),
            webhook_secret=os.getenv("NEBULAOPS_WEBHOOK_SECRET", "").strip(),
            action_token_ttl_seconds=_parse_non_negative_int(
                os.getenv("NEBULAOPS_ACTION_TOKEN_TTL_SECONDS"),
                600,
            ),
            cors_origins=_parse_csv_tuple(os.getenv("NEBULAOPS_CORS_ORIGINS"), default_origins),
            dify_proxy_timeout_seconds=_parse_positive_float(
                os.getenv("DIFY_PROXY_TIMEOUT_SECONDS"),
                120.0,
            ),
        )
