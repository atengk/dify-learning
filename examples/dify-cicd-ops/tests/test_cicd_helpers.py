"""
dify-cicd-ops CI/CD 编排逻辑单元测试（Mock difyctl 子进程响应，覆盖预检拦截、乐观锁与回滚流程）。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch
import zipfile

import pytest

from dify_cicd_ops.deploy_dsl import deploy_dsl_pipeline, preflight_check_dsl
from dify_cicd_ops.deploy_skill import deploy_skill_package, rollback_skill_version
from dify_cicd_ops.runner import DifyCtlError, DifyCtlRunner, parse_error_envelope


def test_parse_error_envelope_extracts_server_details() -> None:
    stderr_payload = json.dumps(
        {
            "error": {
                "code": "server_error",
                "http_status": 409,
                "message": "Draft changed since last read",
                "server": {"code": "draft_hash_conflict", "hints": []},
            }
        }
    )
    parsed = parse_error_envelope(stderr_payload, "", 1)
    assert parsed["code"] == "server_error"
    assert parsed["http_status"] == 409
    assert parsed["server"]["code"] == "draft_hash_conflict"


def test_preflight_check_dsl_raises_when_problems_reported() -> None:
    runner = DifyCtlRunner(binary="difyctl")
    with patch.object(runner, "run_json", return_value={"valid": False, "problems": [{"node": "llm_1"}]}):
        with pytest.raises(ValueError, match="DSL 静态预检未通过"):
            preflight_check_dsl(runner, "app:\n  mode: workflow\n")


def test_deploy_dsl_pipeline_dry_run_skips_import(tmp_path: Path) -> None:
    dsl_file = tmp_path / "demo.yml"
    dsl_file.write_text("app:\n  mode: workflow\n", encoding="utf-8")

    runner = DifyCtlRunner(binary="difyctl")
    with patch.object(runner, "run_json", return_value={"valid": True}) as mock_run:
        res = deploy_dsl_pipeline(runner, dsl_file, dry_run=True)

    assert res["dry_run"] is True
    assert mock_run.call_count == 1
    assert mock_run.call_args[0][0] == ["check", "console_app", "dsl"]


def test_deploy_skill_package_uses_existing_draft_hash_on_update(tmp_path: Path) -> None:
    skill_dir = tmp_path / "my-skill"
    skill_dir.mkdir()
    (skill_dir / "SKILL.md").write_text("---\nname: demo\ndescription: demo\n---\n", encoding="utf-8")

    runner = DifyCtlRunner(binary="difyctl")
    recorded_import: dict = {}

    def fake_run_json(args: list[str], *, payload=None):
        if args[:2] == ["get", "skill"]:
            return {"data": [{"id": "sk-1", "name": "demo"}]}
        if args[:2] == ["describe", "skill"]:
            return {"id": "sk-1", "draft_hash": "1761200001"}
        if args[:2] == ["import", "skill"]:
            recorded_import.update(payload or {})
            return {"id": "sk-1", "draft_hash": "1761200002"}
        if args[:2] == ["publish", "skill"]:
            return {"id": "ver-2", "version_name": "v2"}
        raise AssertionError(f"Unexpected args: {args}")

    with patch.object(runner, "run_json", side_effect=fake_run_json):
        res = deploy_skill_package(runner, skill_dir, skill_name="demo", version_name="v2")

    assert res["skill_id"] == "sk-1"
    assert res["publish"]["version_name"] == "v2"
    assert recorded_import["draft_hash"] == "1761200001"
    assert "SKILL.md" in recorded_import["files"]


def test_rollback_skill_version_unpacks_and_reimports_with_lock(tmp_path: Path) -> None:
    runner = DifyCtlRunner(binary="difyctl")

    def fake_run_json(args: list[str], *, payload=None):
        if args[:2] == ["describe", "skill"]:
            return {"id": "sk-1", "draft_hash": "1761200009"}
        if args[:2] == ["publish", "skill"]:
            return {"id": "ver-3", "version_name": "rollback-v1"}
        raise AssertionError(f"Unexpected args: {args}")

    def fake_export(runner_arg, skill_id, zip_path: Path, *, version_id=None):
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("SKILL.md", "---\nname: demo\ndescription: v1\n---\n")
        return zip_path

    with (
        patch.object(runner, "run_json", side_effect=fake_run_json),
        patch("dify_cicd_ops.deploy_skill._run_export_skill_zip", side_effect=fake_export),
        patch("dify_cicd_ops.deploy_skill._run_import_skill_dir", return_value={"id": "sk-1"}) as mock_imp,
    ):
        res = rollback_skill_version(runner, skill_id="sk-1", version_id="ver-1", version_name="rollback-v1")

    assert res["rolled_back_from"] == "ver-1"
    assert mock_imp.call_args.kwargs["draft_hash"] == "1761200009"


def test_dify_ctl_error_formats_http_and_server_code() -> None:
    err = DifyCtlError(
        command=["difyctl", "import", "skill"],
        exit_code=1,
        code="server_error",
        message="Conflict",
        http_status=409,
        server_code="draft_hash_conflict",
    )
    assert "http=409" in str(err)
    assert "draft_hash_conflict" in str(err)
