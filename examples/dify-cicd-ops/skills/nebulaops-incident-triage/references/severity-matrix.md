# NebulaOps 故障定级矩阵与常见错误码对照表

| 级别 | 响应 SLA | 典型错误码 | 根因速查锚点 | 第一时间处置动作 |
| :--- | :--- | :--- | :--- | :--- |
| **P0** | 5 分钟介入 / 15 分钟恢复 | `HTTP 502` / DB Down | 容器 OOM、`dify_plugin` 失联或错误迁移 | 回切上一已知健康镜像 Tag，若涉及 Schema 变更则使用最近双库备份回滚 |
| **P1** | 15 分钟介入 | `ERR-5038` (`504`) | 代理层 `proxy_buffering on` 或 `proxy_read_timeout` 过短 | 全链路强制 `proxy_buffering off`、检查 `X-Accel-Buffering: no` 并调高超时至 `300s~3600s` |
| **P1** | 15 分钟介入 | `ERR-4012` (`401`) | 误将控制台短效令牌当作 `app-`/`dataset-` 长期密钥 | 校验 `Authorization: Bearer` 前缀并在 BFF Proxy 层轮换有效密钥 |
| **P2** | 2 小时介入 | `ERR-2091` / `ERR-6104` | 大文件解析超限或纯向量召回缺失精确编号 | 切换混合检索 + `gte-rerank-v2`（或 Qdrant/pgvector 分调）并控制批处理分块上限 |
| **P3** | 1 工作日内处理 | `ERR-3025` | `sandbox` / `api` 外呼内网被 `ssrf_proxy` 拦截 | 核验目标端口与 Squid ACL 精确放行范围，严禁全局开放 RFC1918 私网 |
