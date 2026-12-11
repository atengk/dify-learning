"""
业务级智能客服 BFF 网关运行期配置加载与校验模块。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

from dotenv import load_dotenv


def _parse_positive_int(raw: str | None, default: int, field_name: str) -> int:
    """解析正整数配置项，防止非法或非正数破坏端口或限流边界。"""
    if raw is None or not raw.strip():
        return default
    try:
        parsed = int(raw.strip())
    except ValueError as exc:
        raise ValueError(f"环境变量 {field_name} 必须为整数：{raw!r}") from exc
    if parsed <= 0:
        raise ValueError(f"环境变量 {field_name} 必须大于 0：{raw!r}")
    return parsed


def _parse_positive_float(raw: str | None, default: float, field_name: str) -> float:
    """解析正浮点超时配置项。"""
    if raw is None or not raw.strip():
        return default
    try:
        parsed = float(raw.strip())
    except ValueError as exc:
        raise ValueError(f"环境变量 {field_name} 必须为数值：{raw!r}") from exc
    if parsed <= 0:
        raise ValueError(f"环境变量 {field_name} 必须大于 0：{raw!r}")
    return parsed


def _parse_csv_tuple(raw: str | None, default: tuple[str, ...]) -> tuple[str, ...]:
    """解析逗号分隔白名单配置，自动过滤空白条目。"""
    if raw is None:
        return default
    return tuple(item.strip() for item in raw.split(",") if item.strip())


@dataclass(frozen=True, slots=True)
class SupportSettings:
    """智能客服 BFF 网关、限流策略与人工转接回调配置。"""

    host: str = "127.0.0.1"
    port: int = 8082
    visitor_token: str = ""
    handoff_secret: str = ""
    agent_token: str = ""
    dify_base_url: str = "http://127.0.0.1/v1"
    dify_support_api_key: str = ""
    rate_limit_max_requests: int = 12
    rate_limit_window_seconds: int = 60
    cors_origins: tuple[str, ...] = ("http://127.0.0.1:8082", "http://localhost:8082")
    dify_proxy_timeout_seconds: float = 120.0

    def effective_agent_token(self) -> str:
        """返回坐席工作台鉴权令牌（未单独配置时回退至转接密钥）。"""
        return self.agent_token.strip() or self.handoff_secret.strip()

    def normalized_dify_base_url(self) -> str:
        """规范化上游 Dify Service API 基地址，统一收敛至 `/v1` 前缀。"""
        base = self.dify_base_url.strip().rstrip("/")
        if not base:
            return "http://127.0.0.1/v1"
        if base.endswith("/v1"):
            return base
        return f"{base}/v1"

    @classmethod
    def from_env(cls, env_file: Path | None = None) -> SupportSettings:
        """从系统环境变量或本地 .env 文件加载配置，不包含硬编码生产凭据。"""
        if env_file is not None and env_file.is_file():
            load_dotenv(dotenv_path=env_file, override=False)
        else:
            default_env = Path.cwd() / ".env"
            if default_env.is_file():
                load_dotenv(dotenv_path=default_env, override=False)

        host = os.getenv("KB_SUPPORT_HOST", "127.0.0.1").strip() or "127.0.0.1"
        port = _parse_positive_int(os.getenv("KB_SUPPORT_PORT"), 8082, "KB_SUPPORT_PORT")
        default_origins = (f"http://127.0.0.1:{port}", f"http://localhost:{port}")

        return cls(
            host=host,
            port=port,
            visitor_token=os.getenv("KB_SUPPORT_VISITOR_TOKEN", "").strip(),
            handoff_secret=os.getenv("KB_SUPPORT_HANDOFF_SECRET", "").strip(),
            agent_token=os.getenv("KB_SUPPORT_AGENT_TOKEN", "").strip(),
            dify_base_url=os.getenv("DIFY_BASE_URL", "http://127.0.0.1/v1").strip()
            or "http://127.0.0.1/v1",
            dify_support_api_key=os.getenv("DIFY_SUPPORT_API_KEY", "").strip(),
            rate_limit_max_requests=_parse_positive_int(
                os.getenv("KB_SUPPORT_RATE_LIMIT_MAX_REQUESTS"),
                12,
                "KB_SUPPORT_RATE_LIMIT_MAX_REQUESTS",
            ),
            rate_limit_window_seconds=_parse_positive_int(
                os.getenv("KB_SUPPORT_RATE_LIMIT_WINDOW_SECONDS"),
                60,
                "KB_SUPPORT_RATE_LIMIT_WINDOW_SECONDS",
            ),
            cors_origins=_parse_csv_tuple(os.getenv("KB_SUPPORT_CORS_ORIGINS"), default_origins),
            dify_proxy_timeout_seconds=_parse_positive_float(
                os.getenv("DIFY_PROXY_TIMEOUT_SECONDS"),
                120.0,
                "DIFY_PROXY_TIMEOUT_SECONDS",
            ),
        )
