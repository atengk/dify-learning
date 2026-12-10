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


@dataclass(frozen=True, slots=True)
class ApiSettings:
    """NebulaOps OpenAPI 服务运行期配置。"""

    host: str = "127.0.0.1"
    port: int = 8080
    public_base_url: str = "http://127.0.0.1:8080"
    api_key: str = ""
    header_auth_name: str = "X-Nebula-Key"
    query_auth_param: str = "api_key"

    def normalized_server_url(self) -> str:
        """返回去除尾部斜杠的 OpenAPI Server 基地址。"""
        return self.public_base_url.strip().rstrip("/") or f"http://{self.host}:{self.port}"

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
        return cls(
            host=host,
            port=port,
            public_base_url=public_base_url.rstrip("/"),
            api_key=os.getenv("NEBULAOPS_API_KEY", "").strip(),
            header_auth_name=os.getenv("NEBULAOPS_HEADER_AUTH_NAME", "X-Nebula-Key").strip()
            or "X-Nebula-Key",
            query_auth_param=os.getenv("NEBULAOPS_QUERY_AUTH_PARAM", "api_key").strip()
            or "api_key",
        )
