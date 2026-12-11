#!/usr/bin/env python3
"""
NebulaOps 故障分诊摘要生成工具（Workspace Skill 随附脚本）。

根据错误码或服务症状输出脱敏后的标准化值班分诊 JSON 报告。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

import argparse
import json

KNOWN_CODES: dict[str, dict[str, str]] = {
    "ERR-4012": {
        "severity": "P1",
        "owner": "platform-auth",
        "action": "校验请求头 Authorization Bearer 前缀（app-/dataset-），在服务端 Proxy 轮换密钥",
    },
    "ERR-5038": {
        "severity": "P1",
        "owner": "gateway-sse",
        "action": "确认全链路关闭 proxy_buffering、透传 X-Accel-Buffering: no 并将读取超时设为 >= 300s",
    },
    "ERR-2091": {
        "severity": "P2",
        "owner": "rag-pipeline",
        "action": "切换 Knowledge Pipeline 清洗文档并下调单批 Embedding 并发与分块阈值",
    },
    "ERR-6104": {
        "severity": "P2",
        "owner": "rag-retrieval",
        "action": "启用 Hybrid Search 并配置 gte-rerank-v2 重排模型，补齐精确错误码召回",
    },
    "ERR-3025": {
        "severity": "P3",
        "owner": "secops-proxy",
        "action": "检查 ssrf_proxy Squid ACL 白名单，遵循最小 /32 权限放行测试网段",
    },
}


def build_triage_report(error_code: str, service: str) -> dict[str, str]:
    """根据错误码与受影响服务生成结构化分诊记录。"""
    normalized = error_code.strip().upper()
    entry = KNOWN_CODES.get(
        normalized,
        {
            "severity": "P2",
            "owner": "oncall-general",
            "action": "采集容器日志与 /health 接口状态，核对最新双库与容器发布记录",
        },
    )
    return {
        "error_code": normalized or "UNKNOWN",
        "service": service.strip() or "dify-platform",
        "severity": entry["severity"],
        "owner_team": entry["owner"],
        "recommended_action": entry["action"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="生成 NebulaOps 标准化分诊摘要")
    parser.add_argument("--code", required=True, help="故障错误码，例如 ERR-5038")
    parser.add_argument("--service", default="dify-api", help="受影响服务名称")
    args = parser.parse_args()
    print(json.dumps(build_triage_report(args.code, args.service), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
