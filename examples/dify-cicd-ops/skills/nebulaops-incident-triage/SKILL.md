---
name: nebulaops-incident-triage
description: NebulaOps 生产故障分级分诊、错误码排查（ERR-4012/ERR-5038/ERR-2091/ERR-6104/ERR-3025）与 Dify v1.20.0 升级回滚标准作业技能。当运维或值班工程师排查服务中断、504 SSE 断流或版本回退时激活使用。
---

# NebulaOps 生产故障分诊与平台运维技能（v1.0）

当接收到星云智算（NebulaOps）或自部署 Dify v1.20.0 平台的告警、异常错误码或变更复核请求时，请严格按以下四步执行标准化诊断与响应：

## 1. 快速定级（Severity Triage）

优先查阅 `references/severity-matrix.md` 核对影响范围与 SLA 响应时限：
- **P0（全站/核心推理链路不可用）**：5 分钟内拉通值班负责人并执行紧急回滚或隔离降级；
- **P1（核心 RAG/SSE 流式频繁超时，如 `ERR-5038`）**：15 分钟内排查反代 `proxy_buffering`、读取超时及上游队列积压；
- **P2（单类文档索引异常或精确词召回偏差，如 `ERR-2091` / `ERR-6104`）**：转工单队列结合混合检索与 `gte-rerank-v2` 调优；
- **P3（非阻塞网络策略或内网 SSRF 白名单拦截，如 `ERR-3025`）**：核查 `ssrf_proxy` Squid 规则与 `/32` 放行清单。

## 2. 平台升级与回退 SOP 核验

涉及 Dify 容器镜像升降级或数据库变更时，必须执行 `references/dify-upgrade-and-rollback-sop.md`：
1. 校验 PostgreSQL 双库（`dify` + `dify_plugin`）热/冷备份与独立隔离恢复确认；
2. 试跑 `dify-env-sync.py` 增量对齐 `.env.example` 与 `.env`；
3. 多副本部署下显式管控 `MIGRATION_ENABLED` 与 Redis `db_upgrade_lock`，避免并发迁移竞争。

## 3. 生成标准化分诊卡片

调用随附脚本 `scripts/triage_summary.py`，将告警字段格式化为统一的值班交接摘要（JSON 或 Markdown 表格），严禁在摘要中回填真实 API Key 或私网 IP。
