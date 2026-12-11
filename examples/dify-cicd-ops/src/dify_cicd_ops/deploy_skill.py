"""
基于 difyctl 的 Workspace Skill 全生命周期 CI/CD 管理（导入、乐观锁覆盖、版本发布与回滚）。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from typing import Any
import zipfile

from dify_cicd_ops.runner import DifyCtlError, DifyCtlRunner


IGNORED_DIR_NAMES = {"__pycache__", "__MACOSX"}
IGNORED_FILE_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}


def find_skill_by_name(runner: DifyCtlRunner, name: str) -> dict[str, Any] | None:
    """按精确 name 检索当前工作区中的 Workspace Skill，未找到返回 None。"""
    listed = runner.run_json(["get", "skill", "--keyword", name, "--limit", "50"])
    for item in listed.get("data") or []:
        if isinstance(item, dict) and item.get("name") == name:
            return item
    return None


def build_skill_file_map(skill_dir: Path) -> dict[str, str]:
    """
    将本地多文件 Workspace Skill 目录展开为 difyctl import.skill 所需的 {POSIX相对路径: 绝对路径} 映射。
    """
    if not (skill_dir / "SKILL.md").is_file():
        raise FileNotFoundError(f"Workspace Skill 根目录缺少必需的 SKILL.md: {skill_dir}")

    resolved_root = skill_dir.resolve()
    file_map: dict[str, str] = {}
    for item in sorted(resolved_root.rglob("*")):
        if not item.is_file():
            continue
        if any(part in IGNORED_DIR_NAMES for part in item.parts) or item.name in IGNORED_FILE_NAMES:
            continue
        rel_posix = item.relative_to(resolved_root).as_posix()
        file_map[rel_posix] = str(item)
    return file_map


def _run_import_skill_dir(
    runner: DifyCtlRunner,
    skill_dir: Path,
    *,
    skill_id: str | None = None,
    draft_hash: str | None = None,
) -> dict[str, Any]:
    """调用 difyctl import skill（通过 --input @json 传入 {rel_path: file_path} 映射）上传多文件技能。"""
    payload: dict[str, Any] = {"files": build_skill_file_map(skill_dir)}
    if skill_id:
        payload["skill_id"] = skill_id
    if draft_hash:
        payload["draft_hash"] = draft_hash
    return runner.run_json(["import", "skill"], payload=payload)


def _run_export_skill_zip(
    runner: DifyCtlRunner,
    skill_id: str,
    zip_path: Path,
    *,
    version_id: str | None = None,
) -> Path:
    """下载指定技能（草稿或某个历史 version_id）归档至 zip_path。"""
    cmd = [
        runner.binary,
        "export",
        "skill",
        "--skill-id",
        skill_id,
        "--output",
        str(zip_path),
        "--json",
    ]
    if version_id:
        cmd.extend(["--version-id", version_id])

    proc = subprocess.run(
        cmd,
        env=runner._build_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=runner.timeout_sec,
        check=False,
    )
    if proc.returncode != 0:
        from dify_cicd_ops.runner import parse_error_envelope

        err = parse_error_envelope(proc.stderr, proc.stdout, proc.returncode)
        raise DifyCtlError(
            command=cmd,
            exit_code=proc.returncode,
            code=str(err.get("code") or "cli_error"),
            message=str(err.get("message") or "export skill failed"),
            http_status=err.get("http_status") if isinstance(err.get("http_status"), int) else None,
        )
    return zip_path


def deploy_skill_package(
    runner: DifyCtlRunner,
    skill_dir: Path,
    *,
    skill_name: str,
    skill_id: str | None = None,
    draft_hash: str | None = None,
    version_name: str | None = None,
    publish_note: str = "",
    skip_publish: bool = False,
) -> dict[str, Any]:
    """创建或基于 draft_hash 乐观锁更新 Workspace Skill 并发布版本。"""
    target_id = skill_id
    resolved_hash = draft_hash
    if not target_id:
        existing = find_skill_by_name(runner, skill_name)
        if existing:
            target_id = str(existing["id"])

    if target_id and not resolved_hash:
        desc = runner.run_json(["describe", "skill", "--skill-id", target_id])
        resolved_hash = str(desc.get("draft_hash") or "") or None

    import_res = _run_import_skill_dir(
        runner,
        skill_dir,
        skill_id=target_id,
        draft_hash=resolved_hash if target_id else None,
    )
    final_id = str(import_res.get("id") or target_id or "")
    result: dict[str, Any] = {"skill_id": final_id, "import": import_res}

    if skip_publish:
        return result

    pub_payload: dict[str, Any] = {"skill_id": final_id, "publish_note": publish_note}
    if version_name:
        pub_payload["version_name"] = version_name
    pub_res = runner.run_json(["publish", "skill"], payload=pub_payload)
    result["publish"] = pub_res
    return result


def rollback_skill_version(
    runner: DifyCtlRunner,
    *,
    skill_id: str,
    version_id: str,
    version_name: str | None = None,
    publish_note: str = "",
) -> dict[str, Any]:
    """按历史 version_id 导出归档、校验 draft_hash 覆盖草稿并重新发布回滚版本。"""
    desc = runner.run_json(["describe", "skill", "--skill-id", skill_id])
    current_hash = str(desc.get("draft_hash") or "")
    if not current_hash:
        raise RuntimeError(f"无法获取技能 {skill_id} 的当前 draft_hash")

    tmp_dir = Path(tempfile.mkdtemp(prefix="dify_skill_rollback_"))
    try:
        zip_path = _run_export_skill_zip(
            runner,
            skill_id,
            tmp_dir / "target_version.zip",
            version_id=version_id,
        )
        extract_dir = tmp_dir / "extracted"
        extract_dir.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(extract_dir)

        # 兼容 zip 直接包含 SKILL.md 或外包一层技能目录两种归档布局
        skill_root = extract_dir
        if not (skill_root / "SKILL.md").is_file():
            candidates = list(extract_dir.glob("*/SKILL.md"))
            if not candidates:
                raise FileNotFoundError("导出的 Skill 归档中未找到 SKILL.md")
            skill_root = candidates[0].parent

        import_res = _run_import_skill_dir(
            runner,
            skill_root,
            skill_id=skill_id,
            draft_hash=current_hash,
        )
        pub_payload: dict[str, Any] = {
            "skill_id": skill_id,
            "publish_note": publish_note or f"Rollback to version {version_id}",
        }
        if version_name:
            pub_payload["version_name"] = version_name
        pub_res = runner.run_json(["publish", "skill"], payload=pub_payload)
        return {"skill_id": skill_id, "rolled_back_from": version_id, "import": import_res, "publish": pub_res}
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Workspace Skill 非交互部署与版本回滚 CLI")
    parser.add_argument("--skill-dir", type=Path, help="本地 Workspace Skill 目录（含 SKILL.md）")
    parser.add_argument("--skill-name", default="", help="按名称自动检索现有 Skill")
    parser.add_argument("--skill-id", default=None, help="显式指定目标 skill_id")
    parser.add_argument("--draft-hash", default=None, help="显式锁定 draft_hash（测试 409 冲突时可传旧值）")
    parser.add_argument("--version-name", default=None, help="发布版本名称，例如 v1 / v2")
    parser.add_argument("--publish-note", default="", help="发布说明")
    parser.add_argument("--skip-publish", action="store_true", help="仅导入草稿，不发布")
    parser.add_argument("--rollback-version-id", default=None, help="指定历史 version_id 执行回滚发布")
    parser.add_argument("--difyctl-bin", default=None, help="可选 difyctl 二进制路径")
    args = parser.parse_args()

    runner = DifyCtlRunner(binary=args.difyctl_bin)
    try:
        if args.rollback_version_id:
            if not args.skill_id:
                raise ValueError("回滚模式必须指定 --skill-id")
            res = rollback_skill_version(
                runner,
                skill_id=args.skill_id,
                version_id=args.rollback_version_id,
                version_name=args.version_name,
                publish_note=args.publish_note,
            )
        else:
            if not args.skill_dir:
                raise ValueError("部署模式必须指定 --skill-dir")
            name = args.skill_name or args.skill_dir.name
            res = deploy_skill_package(
                runner,
                args.skill_dir,
                skill_name=name,
                skill_id=args.skill_id,
                draft_hash=args.draft_hash,
                version_name=args.version_name,
                publish_note=args.publish_note,
                skip_publish=args.skip_publish,
            )
    except (DifyCtlError, ValueError, FileNotFoundError, RuntimeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1

    print(json.dumps({"ok": True, **res}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
