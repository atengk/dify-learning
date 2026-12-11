"""
difyctl 非交互执行器封装（JSON 协议解析、错误信封提取与二进制发现）。

@author Ateng
@since 2026-12-11
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from typing import Any


class DifyCtlError(RuntimeError):
    """封装 difyctl CLI 失败退出及结构化 JSON 错误信封。"""

    def __init__(
        self,
        *,
        command: list[str],
        exit_code: int,
        code: str,
        message: str,
        http_status: int | None = None,
        server_code: str | None = None,
        hints: list[dict[str, Any]] | None = None,
    ) -> None:
        self.command = command
        self.exit_code = exit_code
        self.code = code
        self.message = message
        self.http_status = http_status
        self.server_code = server_code
        self.hints = hints or []
        detail = f"exit={exit_code} code={code}"
        if http_status is not None:
            detail += f" http={http_status}"
        if server_code:
            detail += f" server_code={server_code}"
        super().__init__(f"{detail}: {message}")


def resolve_difyctl_binary(explicit_bin: str | None = None) -> str:
    """
    按显式参数 -> 系统 PATH -> Windows 默认安装路径解析 difyctl 可执行文件。

    Args:
        explicit_bin: 可选的显式可执行文件路径或命令名

    Returns:
        可直接传入 subprocess 的二进制路径
    """
    if explicit_bin:
        return explicit_bin

    from_path = shutil.which("difyctl")
    if from_path:
        return from_path

    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        win_candidate = Path(local_app_data) / "difyctl" / "bin" / "difyctl.exe"
        if win_candidate.is_file():
            return str(win_candidate)

    raise FileNotFoundError("未找到 difyctl 可执行文件，请将其加入 PATH 或通过 --difyctl-bin 指定")


def parse_error_envelope(stderr_text: str, stdout_text: str, exit_code: int) -> dict[str, Any]:
    """从 difyctl stderr/stdout 提取标准化 error 字段，支持多行 JSON 信封解析。"""
    for raw in (stderr_text.strip(), stdout_text.strip()):
        if not raw:
            continue
        try:
            parsed_full = json.loads(raw)
            if isinstance(parsed_full, dict) and isinstance(parsed_full.get("error"), dict):
                return parsed_full["error"]
        except json.JSONDecodeError:
            pass
        for line in reversed(raw.splitlines()):
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                parsed = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict) and isinstance(parsed.get("error"), dict):
                return parsed["error"]
    fallback_msg = stderr_text.strip() or stdout_text.strip() or f"difyctl exited with {exit_code}"
    return {"code": "unknown_error", "message": fallback_msg}


class DifyCtlRunner:
    """面向 CI/CD 的非交互 difyctl 执行器，支持 DIFY_SERVER / DIFY_TOKEN 令牌注入与 --input JSON 临时文件传参。"""

    def __init__(
        self,
        *,
        binary: str | None = None,
        server: str | None = None,
        token: str | None = None,
        workspace_id: str | None = None,
        insecure: bool = False,
        timeout_sec: float = 60.0,
    ) -> None:
        self.binary = resolve_difyctl_binary(binary)
        self.server = server
        self.token = token
        self.workspace_id = workspace_id
        self.insecure = insecure
        self.timeout_sec = timeout_sec

    def _build_env(self) -> dict[str, str]:
        env = os.environ.copy()
        # 强制 JSON 输出契约，并在不打印明文的情况下注入 CI/CD 令牌上下文
        env["DIFY_OUTPUT"] = "json"
        if self.server:
            env["DIFY_SERVER"] = self.server
        if self.token:
            env["DIFY_TOKEN"] = self.token
        if self.workspace_id:
            env["DIFY_WORKSPACE_ID"] = self.workspace_id
        return env

    def run_json(
        self,
        args: list[str],
        *,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        执行一条返回 JSON 对象的 difyctl 命令。

        Args:
            args: 子命令与位置/标记参数列表，例如 ["get", "skill"]
            payload: 可选操作入参字典；通过临时 @file.json 传入 --input 以规避跨平台长 YAML 转义问题

        Returns:
            解析后的 JSON 响应字典
        """
        cmd = [self.binary, *args, "--json"]

        tmp_path: Path | None = None
        try:
            if payload is not None:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    suffix=".json",
                    prefix="difyctl_input_",
                    delete=False,
                ) as fh:
                    json.dump(payload, fh, ensure_ascii=False)
                    tmp_path = Path(fh.name)
                cmd.extend(["--input", f"@{tmp_path}"])

            proc = subprocess.run(
                cmd,
                env=self._build_env(),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout_sec,
                check=False,
            )
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)

        if proc.returncode != 0:
            err = parse_error_envelope(proc.stderr, proc.stdout, proc.returncode)
            server = err.get("server") if isinstance(err.get("server"), dict) else {}
            hints = server.get("hints") if isinstance(server.get("hints"), list) else []
            raise DifyCtlError(
                command=cmd,
                exit_code=proc.returncode,
                code=str(err.get("code") or "cli_error"),
                message=str(err.get("message") or "Unknown difyctl error"),
                http_status=err.get("http_status") if isinstance(err.get("http_status"), int) else None,
                server_code=str(server.get("code")) if server.get("code") else None,
                hints=hints,
            )

        out = proc.stdout.strip()
        if not out:
            return {}
        parsed = json.loads(out)
        if not isinstance(parsed, dict):
            return {"data": parsed}
        return parsed
