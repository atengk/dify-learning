"""
基于 difyctl 的非交互 DSL 静态预检、draft_hash 乐观锁导入与受控发布流水线工具。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

from dify_cicd_ops.runner import DifyCtlError, DifyCtlRunner


def preflight_check_dsl(
    runner: DifyCtlRunner,
    yaml_content: str,
    *,
    app_id: str | None = None,
) -> dict[str, Any]:
    """
    执行 import 前的无副作用 DSL 静态校验（check console_app dsl）。

    Returns:
        校验结果；若存在结构/模式阻断错误则抛出 ValueError
    """
    payload: dict[str, Any] = {"yaml_content": yaml_content}
    if app_id:
        payload["app_id"] = app_id

    result = runner.run_json(["check", "console_app", "dsl"], payload=payload)
    # 核对返回中可能出现的问题列表或失败标记
    problems = result.get("problems") or result.get("errors") or result.get("issues") or []
    is_valid = result.get("valid")
    if is_valid is False or (isinstance(problems, list) and len(problems) > 0):
        raise ValueError(f"DSL 静态预检未通过: {json.dumps(problems or result, ensure_ascii=False)}")
    return result


def deploy_dsl_pipeline(
    runner: DifyCtlRunner,
    dsl_path: Path,
    *,
    app_id: str | None = None,
    app_name: str | None = None,
    draft_hash: str | None = None,
    auto_confirm: bool = False,
    publish: bool = False,
    marked_name: str | None = None,
    marked_comment: str = "",
    dry_run: bool = False,
) -> dict[str, Any]:
    """
    执行完整的 GitOps DSL 迁移动作：
    1. 读取本地 .yml 并调用 check console_app dsl 做静态门禁检查；
    2. 非 dry-run 时调用 import console_app dsl（支持 --app-id + --draft-hash 并发锁保护）；
    3. 如因 DSL 版本跨度触发 pending confirmation 且开启 --auto-confirm，则执行 confirm；
    4. 开启 --publish 时检查 release readiness 并发布版本。
    """
    if not dsl_path.is_file():
        raise FileNotFoundError(f"DSL 文件不存在: {dsl_path}")

    yaml_content = dsl_path.read_text(encoding="utf-8")
    check_res = preflight_check_dsl(runner, yaml_content, app_id=app_id)
    summary: dict[str, Any] = {
        "dsl_file": str(dsl_path),
        "preflight": check_res,
        "dry_run": dry_run,
    }
    if dry_run:
        return summary

    # 1. 如果覆写既有应用且调用方未传 draft_hash，先从服务端导出草稿提取当前并发锁指纹
    resolved_hash = draft_hash
    if app_id and not resolved_hash:
        exported = runner.run_json(["export", "console_app", "dsl", "--app-id", app_id])
        if isinstance(exported.get("draft_hash"), str) and exported["draft_hash"]:
            resolved_hash = exported["draft_hash"]

    # 2. 执行 DSL 导入（覆写时附带 app_id 与 draft_hash）
    import_payload: dict[str, Any] = {
        "mode": "yaml-content",
        "yaml_content": yaml_content,
    }
    if app_name:
        import_payload["name"] = app_name
    if app_id:
        import_payload["app_id"] = app_id
    if resolved_hash:
        if not app_id:
            raise ValueError("指定 --draft-hash 时必须同时指定 --app-id")
        import_payload["draft_hash"] = resolved_hash

    import_res = runner.run_json(["import", "console_app", "dsl"], payload=import_payload)
    summary["import"] = import_res

    # 3. 处理跨版本待确认状态
    if import_res.get("status") == "pending":
        import_id = str(import_res.get("id") or "")
        if not auto_confirm:
            raise RuntimeError(f"DSL 导入处于 pending 状态（import_id={import_id}），请确认版本兼容或附加 --auto-confirm")
        confirm_res = runner.run_json(
            ["confirm", "console_app", "dsl_import"],
            payload={"import_id": import_id},
        )
        summary["confirm"] = confirm_res
        target_app_id = str(confirm_res.get("app_id") or import_res.get("app_id") or app_id or "")
    else:
        target_app_id = str(import_res.get("app_id") or app_id or "")

    summary["target_app_id"] = target_app_id
    if not publish:
        return summary

    if not target_app_id:
        raise RuntimeError("未能从导入响应解析目标 app_id，无法执行发布")

    # 4. 检查依赖并发布为在线版本
    dep_res = runner.run_json(["check", "console_app", "dependency", "--app-id", target_app_id])
    summary["dependency_check"] = dep_res

    pub_payload: dict[str, Any] = {"app_id": target_app_id}
    if marked_name:
        pub_payload["marked_name"] = marked_name
    if marked_comment:
        pub_payload["marked_comment"] = marked_comment

    publish_res = runner.run_json(["publish", "console_app"], payload=pub_payload)
    summary["publish"] = publish_res
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Dify difyctl 非交互 DSL 预检与发布 CLI")
    parser.add_argument("--dsl-file", required=True, type=Path, help="本地 DSL .yml 文件路径")
    parser.add_argument("--app-id", default=None, help="覆写既有应用时的目标 app_id")
    parser.add_argument("--name", default=None, help="创建新应用时可选覆盖的应用名称")
    parser.add_argument("--draft-hash", default=None, help="显式指定乐观锁 draft_hash；不传时覆写模式自动探测")
    parser.add_argument("--auto-confirm", action="store_true", help="遇到版本兼容 pending 状态时自动 confirm")
    parser.add_argument("--publish", action="store_true", help="导入成功后同步发布应用草稿")
    parser.add_argument("--marked-name", default=None, help="发布版本号标签（<= 20 字符）")
    parser.add_argument("--marked-comment", default="", help="发布说明（<= 100 字符）")
    parser.add_argument("--dry-run", action="store_true", help="仅运行 check console_app dsl 静态预检，不导入")
    parser.add_argument("--difyctl-bin", default=None, help="可选 difyctl 二进制路径")
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    runner = DifyCtlRunner(binary=args.difyctl_bin)
    try:
        result = deploy_dsl_pipeline(
            runner,
            args.dsl_file,
            app_id=args.app_id,
            app_name=args.name,
            draft_hash=args.draft_hash,
            auto_confirm=args.auto_confirm,
            publish=args.publish,
            marked_name=args.marked_name,
            marked_comment=args.marked_comment,
            dry_run=args.dry_run,
        )
    except (DifyCtlError, ValueError, FileNotFoundError, RuntimeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1

    print(json.dumps({"ok": True, **result}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
