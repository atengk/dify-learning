# Dify v1.20.0 生产运维、灾备校验与 `difyctl` CI/CD 资产工程 (`dify-cicd-ops`)

本目录承载 **Stage 5（第 3 篇 & 第 4 篇）** 全部可复用的生产级运维底座，已在 **Dify Community v1.20.0** 本地实验环境及隔离容器中逐项验证。

## 目录结构

| 子目录 | 定位与职责 | 核心文件 |
| :--- | :--- | :--- |
| `compose/` | 生产级 Docker Compose 叠加编排（外置 PG 双库、解耦内置 Redis、Nginx TLS/SSE 无缓冲） | `docker-compose.prod-override.yml`、`.env.prod.example`、`nginx.prod.env.example` |
| `backup/` | 主库与插件库冷/热备份、临时隔离 PG 还原校验与 `1.x` 升级预检 | `backup-dify.sh`、`verify-restore-isolated.sh`、`upgrade-preflight.sh` |
| `src/dify_cicd_ops/` | 基于 `difyctl` v1.20.0 的非交互 DSL / Workspace Skill CI/CD 迁移工具 | `runner.py`、`deploy_dsl.py`、`deploy_skill.py` |
| `cicd/workflows/` | GitHub Actions 流水线模板（PR 静态门禁 + Main 受控发布） | `dify-dsl-cd.yml`、`dify-skill-cd.yml` |
| `skills/nebulaops-incident-triage/` | 多文件 NebulaOps 故障分诊 Workspace Skill 示例包 | `SKILL.md`、`references/*`、`scripts/triage_summary.py` |
| `tests/` | 纯 Mock 单元测试（覆写/锁冲突/预检分支逻辑） | `test_cicd_helpers.py` |

## 快速环境准备（基于 `uv`）

```bash
cd examples/dify-cicd-ops
uv sync --all-groups
```

## 非交互认证环境变量契约（CI/CD）

在 GitHub Actions 或无交互 Runner 中使用 `difyctl` CLI 时，仅需注入以下凭据（切勿写入仓库文件）：

```bash
export DIFY_SERVER="https://your-dify-domain.example.com"
export DIFY_TOKEN="YOUR_DIFY_OPENAPI_OR_CLI_TOKEN"
# 可选：多工作区显式指定目标 Workspace UUID
export DIFY_WORKSPACE_ID="YOUR_WORKSPACE_UUID"
```
