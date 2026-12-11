---
title: 平台生产运维：高可用加固与 Qdrant / pgvector 调优
description: 基于 Dify v1.20.0 源码核验与真实虚拟机调优基准，系统拆解 Docker Compose 生产化改造（外部 PG 双库、Override 解耦外部 Redis、Nginx TLS 与 SSE 无缓冲透传）、Sandbox 网络边界及 Qdrant 与 pgvector 向量存储索引调优。
order: 3
prev:
  text: Service API 与流式 SSE 后端集成实战
  link: /05-production-and-projects/01-service-api-and-sse
next:
  text: Dify 版本升级、数据备份恢复与 difyctl CI/CD 迁移
  link: /05-production-and-projects/04-upgrade-backup-and-cicd
---

# 平台生产运维：高可用加固与 Qdrant / pgvector 调优

<div class="flex flex-wrap items-center gap-2 my-4">
  <VpBadge type="tip" text="生产高可用" />
  <VpBadge type="info" text="Dify v1.20.0 实测" />
  <VpBadge type="success" text="已发布" />
</div>

> **实机验证基线**：本文所有 Docker Compose 叠加规则、环境变量映射与 Nginx 模板均对照 `langgenius/dify` `v1.20.0` 官方编排核验；Qdrant 与 pgvector 检索/索引实测均在**本地实验环境**上同源导入 `examples/rag-corpus` 语料后真实执行并在测试后彻底复原，外部 PostgreSQL 双库、Redis 逐出策略及自签名 TLS 长流式压测均在隔离容器环境中完成闭环验证。

---

## 1. 应用场景与生产架构

在 `docker compose up -d` 的单机体验拓扑中，业务数据库（`db_postgres`）、任务队列与事件总线（`redis`）、代码沙箱（`sandbox`）、向量存储（`weaviate`/`qdrant`/`pgvector`）以及网关（`nginx`）共享同一宿主机生命周期：单盘损坏会导致元数据和文档切片同时丢失，默认未开启 TLS 的 `80` 端口无法满足内网零信任与公网加密要求，而默认向量参数也无法应对多租户高频删改或高并发 HNSW 召回需求。

迈向生产级部署时，推荐将有状态存储彻底外置、解耦网关与核心计算平面，并通过隔离代理锁死代码沙箱外呼边界：

```mermaid
flowchart TB
  Client["外部客户端 / BFF 服务<br/>(HTTPS TLSv1.2/TLSv1.3)"]
  Nginx["Nginx 反向代理<br/>proxy_buffering off · read_timeout 3600s"]

  subgraph Compute["无状态应用与异步计算层 (Compose Prod Override)"]
    API["api / api_websocket<br/>(Gevent Multi-Worker)"]
    Worker["worker / worker_beat<br/>(Celery 异步队列与定时)"]
    Plugin["plugin_daemon"]
    Agent["agent_backend"]
  end

  subgraph SandboxBoundary["代码沙箱隔离网络 (ssrf_proxy_network)"]
    Sandbox["sandbox (0.2.15)<br/>SANDBOX_ENABLE_NETWORK=true"]
    Squid["ssrf_proxy (Squid ACL)<br/>拦截 RFC1918 私网与云元数据"]
  end

  subgraph Stateful["外部高可用有状态基础设施"]
    PG[("托管 PostgreSQL 15/16<br/>双库：dify + dify_plugin")]
    Redis[("托管 Redis 6/7 / Sentinel<br/>noeviction · 独立 DB/EventBus")]
    VDB[("专用向量引擎 (二选一)<br/>Qdrant (nofile=524288) 或 pgvector")]
  end

  Client --> Nginx
  Nginx -->|"SSE / HTTP / WS"| API
  API <--> PG
  Worker <--> PG
  Plugin -->|"DB_PLUGIN_DATABASE=dify_plugin"| PG
  API <--> Redis
  Worker <--> Redis
  Agent <--> Redis
  API -->|"CODE_EXECUTION_API_KEY"| Sandbox
  Sandbox -->|"HTTP_PROXY"| Squid
  API <--> VDB
  Worker -->|"Embedding Batch"| VDB
```

完成本篇学习与实战后，你将掌握以下核心工程能力：

1. **掌握 `Qdrant` 与 `pgvector` 在 Dify 内的真实表结构与调优开关**：基于实机对比明确两者在语义延迟、中文全文分词、连字符编号召回与连接池/句柄上限上的差异；
2. **安全拆分有状态服务**：看懂 v1.20.0 中 `db_postgres` 与 `redis` 的 Profile 机制差异，通过 Compose Override 解耦全部 7 个强依赖内部 `redis` 的核心服务；
3. **打通 HTTPS TLS 与无缓冲 SSE 链路**：配置 `nginx.prod.env` 与 `proxy_buffering off`，避免流式对话在网关侧静默积压触发 `504 Gateway Timeout`；
4. **守住 Sandbox 与凭据底线**：厘清 `dify-sandbox:0.2.15` 不可盲关网络的源码约束，通过 `ssrf_proxy` 与共享密钥轮换落实生产加固。

---

## 2. 核心原理解析：Dify v1.20.0 编排机制与双向量库实现

### 2.1 模块化环境变量分层与内置 Redis 解耦陷阱

与早期版本将数千行配置塞入单一 `.env` 不同，**Dify Community v1.20.0** 全面采用了分层 `env_file` 机制：根目录 `.env` 仅承载 `COMPOSE_PROFILES`、`DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN` 及用户显式覆盖项，其余默认参数按领域拆分在 `docker/envs/**/*.defaults`（如 `databases/db-postgres.defaults`、`databases/redis.defaults`、`infrastructure/nginx.defaults`、`vectorstores/qdrant.defaults`）中按服务粒度挂载。

这一设计在切分外部托管中间件时有一个必须提前识破的编排差异：

- **`db_postgres` 原生支持 Profile 开关**：官方 `docker-compose.yaml` 中 `db_postgres` 自带 `profiles: ["postgresql"]`，各依赖服务也将其 `depends_on` 声明为 `required: false`。因此只要在 `COMPOSE_PROFILES` 中移除 `postgresql`，内置 PostgreSQL 容器就不会启动。
- **`redis` 未设置 `profiles` 且被 7 个服务硬依赖**：官方编排中 `redis` 服务没有任何 `profiles` 声明，同时 `api`、`api_websocket`、`worker`、`worker_external_agents`、`worker_knowledge_fs_upgrade`、`worker_beat` 与 `agent_backend` 的 `depends_on.redis` 全部写死了 `condition: service_started`（缺少 `required: false`）。如果仅在 `.env` 里将 `REDIS_HOST` 指向外部云 Redis，内置 `docker-redis-1` 依然会被强制拉起空转。

更深一步，在编写 Compose Override 解耦这 7 个服务的 `depends_on` 时，直接裸写服务名覆写会触发 Docker Compose 报错：

```text
service "worker_external_agents" has neither an image nor a build context specified: invalid compose project
```

根因在于官方文件中 `api_websocket`（`collaboration`）、`worker_external_agents`（`external-agents`）与 `worker_knowledge_fs_upgrade`（`knowledge-fs`）均挂了 `profiles`。当主配置里某个带 Profile 的服务未被激活时，若 Override 文件中出现同名块却未声明相同的 `profiles`，Compose 会误将其当作“未激活 Profile 的孤立新建服务”。因此 Override 文件中覆写上述服务时**必须同步保留原始 `profiles` 声明**。

### 2.2 Qdrant 与 pgvector 在 Dify 中的真实索引模型

对照 Dify 源码 `api/providers/vdb/vdb-qdrant` 与 `vdb-pgvector` 的实现逻辑，两者在底层存储结构上存在根本分叉：

| 维度 | Qdrant（`langgenius/qdrant:v1.8.3`） | pgvector（`pgvector/pgvector:pg16`） |
| :--- | :--- | :--- |
| **物理隔离粒度** | 每个数据集独立 Collection（`Vector_index_<uuid>_Node`） | 每个数据集独立表（`embedding_vector_index_<uuid>_nod`，见下文 63 字节截断现象） |
| **向量 HNSW 构建参数** | 源码强制 `m=0, payload_m=16, ef_construct=100, full_scan_threshold=10000`；关闭全局图转而构建多租户 Payload 分组 HNSW | 向量维度 `<= 2000` 时自动创建 `USING hnsw (embedding vector_cosine_ops) WITH (m = 16, ef_construction = 64)` |
| **过滤与多租户索引** | 自动建立 `group_id`、`metadata.doc_id`、`metadata.document_id` 的 `KEYWORD` Payload 索引 | `meta` 字段为 `jsonb`，默认不建额外 GIN 索引，由独立表承担隔离 |
| **全文检索与分词机理** | 对 `page_content` 建立 `multilingual` 全文索引（`min_token_len=2`, `max_token_len=20`, `lowercase=true`），查询走 `scroll + MatchText` | 默认（`PGVECTOR_PG_BIGM=false`）使用 PostgreSQL 内置 `to_tsvector('simple', text) @@ plainto_tsquery('simple', query)` |
| **评分与排序行为** | `search_by_full_text` 仅过滤不打分，Dify 对全文返回片段记为 `0.0000` | `ts_rank` 给出词频相关分（如 `0.0991`），受 `simple` 解析器断词规则直接制约 |

---

## 3. 实战一：Qdrant 与 pgvector 调优对比实测

为确保对比结果具有客观工程参考价值，我们在同一台虚拟机上先后切换 `VECTOR_STORE=qdrant` 与 `VECTOR_STORE=pgvector`，基于同一批通义基线模型（`text-embedding-v4` 1024 维向量 + `gte-rerank-v2` 重排）分别创建临时知识库，并注入完全相同的 3 份 NebulaOps Markdown 语料（`product-pricing-guide.md`、`ops-change-policy.md`、`support-faq.md`，共 **14 个切片 / 7,120 tokens**），连续执行多轮 `/v1/datasets/{id}/retrieve` 检索对比。

### 3.1 实机量化基准与典型分化现象

以下是两套引擎在相同查询与检索模式下的中位延迟与召回命中实测汇总（每组策略连续采样 5 轮）：

| 评测维度（测试文本） | 检索模式 | Qdrant 命中 / Top 得分 | Qdrant 中位延迟 | pgvector（默认）命中 / Top 得分 | pgvector 中位延迟 | 差异归因与工程含义 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `70B 大模型本地部署最低显卡和内存底座要求` | `semantic_search` (`top_k=4`) | `4` 条 / `0.6741` | `264.5 ms` | `4` 条 / `0.6741` | `464.1 ms` | 均准确召回 `product-pricing-guide.md`；Qdrant 纯检索耗时更低 |
| `推理底座`（无空格中文词组） | `full_text_search` (`top_k=4`) | `1` 条 / `0.0000` | `182.2 ms` | **`0` 条** / `-` | `335.0 ms` | Qdrant `multilingual` 能切出中文词；pgvector `simple` 分词器将整句视作单 Token 导致中文漏召回 |
| `ERR-5038`（带连字符错误码） | `full_text_search` (`top_k=4`) | **`0` 条** / `-` | `199.9 ms` | `2` 条 / `0.0991` | `314.9 ms` | Qdrant `multilingual` 未命中 `ERR-5038`；pgvector 切分出了 `err` 与 `-5038` |
| `5038`（纯数字局部切片） | `full_text_search` (`top_k=4`) | `0` 条 / `-` | `148.1 ms` | `0` 条 / `-` | `276.9 ms` | Qdrant `multilingual` 与 PostgreSQL 将 `-5038` 视作带符号数字（而非 `5038`）均无法单数字命中 |
| `流式输出几秒报 ERR-5038 超时如何处理` | `hybrid_search` + `gte-rerank-v2` | `2` 条 / `0.7254` | `752.9 ms` | `2` 条 / `0.7254` | `1241.7 ms` | 引入语义与 `gte-rerank-v2` 重排后，两者均稳健置顶 `support-faq.md` |
| `70B 大模型本地部署最低显卡和内存底座要求` | `hybrid_search` (`weighted_score` `0.6/0.4`) | `4` 条 / `0.4045` | `300.7 ms` | `4` 条 / `0.4045` | `405.7 ms` | 权重融合稳定召回，总延迟由上游向量化与节点硬件共同决定 |

在 Dify 控制台的召回测试界面上，这种语义 + 重排兜底的互补特性表现得非常直观：

![Qdrant 语义向量检索召回实测](./assets/vdb-qdrant-retrieval-test.png)

![pgvector 混合检索与 gte-rerank-v2 重排召回 ERR-5038 实测](./assets/vdb-pgvector-hybrid-retrieval.png)

> **关键结论**：无论选择 Qdrant 还是 pgvector，**都绝对不要在生产知识库中依赖裸 `full_text_search` 单路支撑中文与专有错误码问答**；至少应采用 `hybrid_search` 并绑定 `gte-rerank-v2` 等独立重排模型，才能同时覆盖语义泛化与精确编号（`0.7254` 高置信置顶）。

### 3.2 Qdrant 内核状态查验与关键参数调优

在 Qdrant 压测期间，直接向容器内 `http://qdrant:6333/collections/Vector_index_<id>_Node` 发起管理查询，可以清晰观测到 Dify 默认创建的 Schema 与 HNSW 行为：

```json
{
  "status": "green",
  "points_count": 14,
  "indexed_vectors_count": 0,
  "vectors": {
    "size": 1024,
    "distance": "Cosine"
  },
  "hnsw_config": {
    "m": 0,
    "ef_construct": 100,
    "full_scan_threshold": 10000,
    "max_indexing_threads": 0,
    "on_disk": false,
    "payload_m": 16
  },
  "payload_schema": {
    "group_id": { "data_type": "keyword", "points": 14 },
    "metadata.doc_id": { "data_type": "keyword", "points": 14 },
    "metadata.document_id": { "data_type": "keyword", "points": 14 },
    "page_content": {
      "data_type": "text",
      "params": {
        "type": "text",
        "tokenizer": "multilingual",
        "min_token_len": 2,
        "max_token_len": 20,
        "lowercase": true
      },
      "points": 14
    }
  }
}
```

实操排查与调优重点如下：

1. **为什么 `indexed_vectors_count` 为 `0`？**  
   Qdrant 默认设置 `full_scan_threshold=10000`（单位 KB）。当单个分段（Segment）内向量数据量低于约 `10 MB`（例如本文 14 条 1024 维向量仅几十 KB）时，Qdrant 自动回退为内存精确暴力扫描，避免无谓消耗 HNSW 建图开销；一旦切片规模达到万级以上，Qdrant 会自动异步触发 HNSW 图构建。
2. **文件描述符（`nofile`）红线**：  
   Qdrant 基于 mmap 与分片多文件句柄运行，生产环境若未抬升句柄上限会在并发写入时触发 `Too many open files`。Dify 官方 `docker-compose.yaml` 已默认配置 `ulimits.nofile` 为 `524288`（实测容器内 `ulimit -n` 为 `524288`），切忌在自定义 Compose 中覆盖丢弃该限制。
3. **`MatchText` 分词行为实测与直连搜索验证**：  
   在容器内直接测试 Qdrant `/points/scroll` 文本匹配时，`ERR` 命中 6 条、`Gateway` 命中 2 条、`推理底座` 命中 1 条、`流式输出` 命中 2 条，而 `ERR-5038` 与 `5038` 均返回 `0`；直连 `/points/search` 验证搜索精度参数 `hnsw_ef=32` 与 `128` 在小数据集下引擎内部耗时均稳定在 `3.7~6.6 ms` 级，绝大多数端到端耗时来自上游 Embedding API 网络往返。
4. **gRPC 与高可用扩展**：  
   百万级切片高并发场景下，可将 `.env` 中的 `QDRANT_GRPC_ENABLED` 由默认 `false` 改为 `true`（端口 `6334`）降低反序列化开销，并通过 `QDRANT_REPLICATION_FACTOR=2` 配合多节点 Qdrant Cluster 实现副本容灾。

### 3.3 pgvector Schema 陷阱、HNSW 调优与 `PG_BIGM` 坑点

切换到 `pgvector` 后，通过 `psql` 查验 Dify 自动创建的向量表结构与执行计划，暴露出 4 个极具价值的数据库一线坑点：

```sql
-- 1. 实机查验表名与索引定义（注意末尾 _nod 的 63 字节截断！）
\d embedding_vector_index_49c47a85_4d6f_4d89_b803_f7c9f9556648_nod
-- Indexes:
--   "embedding_vector_index_49c47a85_4d6f_4d89_b803_f7c9f955664_pkey" PRIMARY KEY, btree (id)
--   "embedding_cosine_v1_idx_b89d6abb" hnsw (embedding vector_cosine_ops) WITH (m='16', ef_construction='64')

-- 2. 揭示中文全文漏召回与 ERR-5038 切词根因
SELECT to_tsvector('simple', '标准推理底座（单机多卡）') AS tsv_cn;
-- 结果：'单机多卡':2 '标准推理底座':1  --> 不包含独立词元 '推理底座'！

SELECT to_tsvector('simple', '错误编号：ERR-5038') AS tsv_code;
-- 结果：'-5038':3 'err':2 '错误编号':1  --> 包含 '-5038' 而非 '5038'！
```

核心调优与避坑规范如下：

1. **PostgreSQL 63 字节标识符自动截断（`_nod` 现象）**：  
   PostgreSQL 默认编译限制标识符最大长度为 `63` 字节（`NAMEDATALEN - 1`）。Dify 生成的表名 `embedding_vector_index_<uuid>_node` 恰好达到 `64` 字符，在数据库内部会被静默截断为 `..._nod`。编写运维巡检脚本或备份清理 SQL 时切勿硬编码 `_node` 后缀，务必先通过 `pg_tables WHERE tablename LIKE 'embedding_%'` 动态查询。
2. **动态加载限制：`SHOW hnsw.ef_search` 报错排查**：  
   在全新的 `psql` 会话中，若未执行任何涉及 `vector` 类型的查询或未配置 `shared_preload_libraries = 'vector'`，直接执行 `SHOW hnsw.ef_search;` 会立即报错 `ERROR: unrecognized configuration parameter "hnsw.ef_search"`。运维脚本调优前需先显式执行 `LOAD 'vector';` 再调整参数（默认 `hnsw.ef_search = 40`，高精度场景可按会话或数据库级别提升至 `64`~`100`）。
3. **小数据集强制走索引触发 PostgreSQL JIT 耗时尖刺**：  
   在测试环境使用 `SET enable_seqscan = off;` 强迫 HNSW 走索引时，优化器赋予 `Seq Scan` `1e10` 的天价惩罚分，意外跨过了 PostgreSQL 默认 `jit_above_cost=100000` 阈值，实测触发了 `JIT Total 1631.952 ms` 编译耗时（即使 `Index Scan` 本身 `actual time` 仅为 `0.266~1.002 ms`）。**建议在专用向量 PG 实例启动参数中显式设置 `jit=off`**。
4. **`PGVECTOR_PG_BIGM=true` 容器启动编译隐患与连接池配置**：  
   查阅 `docker/pgvector/docker-entrypoint.sh` 可知，开启 `PGVECTOR_PG_BIGM=true` 后容器在启动瞬间会在线执行 `apt-get install gcc` 并从 GitHub 拉取 `pg_bigm` `1.2-20240606` 源码编译且强改 `postgresql.conf`。**内网离线生产环境严禁直接开启 `PGVECTOR_PG_BIGM=true`**，如有二元组全文检索需求，务必提前离线构建好包含 `pg_bigm` 的定制基础镜像；同时将内置 `pgvector` 默认的 `PGVECTOR_MAX_CONNECTION=5` 按业务并发适度放宽至 `20`，避免多 Worker 并发入库阻塞。

### 3.4 生产选型决策矩阵

| 场景特征 | 首选向量存储 | 关键理由 |
| :--- | :--- | :--- |
| 千万级切片、多租户隔离、高频文档增删改与低延迟要求 | **Qdrant** | 原生 `payload_m=16` 多租户 HNSW 索引、文件句柄与内存映射可控、支持独立集群副本扩张 |
| 万级~百万级切片、团队熟悉 PostgreSQL 且追求极简备份运维栈 | **pgvector** | 复刻 PG 流复制与 PITR 时间点恢复体系，省去独立分布式向量库运维负担 |
| 沿用官方开箱即用单机默认态、快速原型与教学演练 | **Weaviate** | 与 Dify Compose 默认开箱体验深度绑定，免改 `.env` 即可快速起飞（但集群扩容与内存开销调优复杂度较高） |

---

## 4. 实战二：Docker Compose 生产级高可用改造

我们在项目仓 `examples/dify-cicd-ops/compose/`（使用说明见 `examples/dify-cicd-ops/compose/README.md`）中沉淀了一套与 Dify v1.20.0 严格对齐的生产叠加模板，彻底实现**外置托管 PostgreSQL（业务/插件双库） + 外置 Redis 解耦 + 向量库与沙箱资源限额**。

### 4.1 外部 PostgreSQL 双库准备与连接池配额核算

外部数据库在启动 Dify 前，**必须同时创建业务库（`dify`）与插件守护进程库（`dify_plugin`）**（`plugin_daemon` 独立维护已安装插件元数据与凭证表）：

```sql
-- 在外部托管 PostgreSQL 15/16 中预先执行
CREATE USER dify_app WITH PASSWORD 'YOUR_EXTERNAL_PG_PASSWORD';
CREATE DATABASE dify OWNER dify_app;
CREATE DATABASE dify_plugin OWNER dify_app;
```

我们已在隔离 `postgres:15-alpine` 容器上实际验证上述双库创建与 `dify_app` 跨库连通性（两个库均已切为 `UTF8` 与 `dify_app` 属主）。

规划 PostgreSQL `max_connections` 时，须按以下实测可计算的并发上限公式预留 **20% 安全余量**：

$$
\text{总连接上限} \ge N_{\text{API/Worker 容器数}} \times (\text{SQLALCHEMY\_POOL\_SIZE} + \text{SQLALCHEMY\_MAX\_OVERFLOW}) + \text{PGVECTOR\_MAX\_CONNECTION}_{\text{若共库}} + 30_{\text{plugin 与监控管理预留}}
$$

例如 2 个 `api` 实例 + 2 个 `worker` 实例在默认 `POOL_SIZE=30` + `OVERFLOW=10` 下峰值可达 `160` 条并发短长连接，外部 PG 的 `max_connections` 至少应调大至 `300` 以上，并务必在 `.env` 中启用 `SQLALCHEMY_POOL_PRE_PING=true` 以防防火墙/负载均衡断开空闲连接后抛出 `SSL connection has been closed unexpectedly`。

### 4.2 通过 Compose Override 解耦内置 Redis 并切换 `.env`

查看完整叠加编排文件：`examples/dify-cicd-ops/compose/docker-compose.prod-override.yml` 与 `examples/dify-cicd-ops/compose/.env.prod.example`。核心解耦片段如下：

```yaml
services:
  # 为 redis 注入专属 Profile：只要 COMPOSE_PROFILES 不含 internal-redis 即不启动内置容器
  redis:
    profiles:
      - internal-redis

  # 覆盖全部 7 个强依赖 redis 的官方核心服务（注意保留自带 profiles）
  api:
    depends_on:
      redis:
        condition: service_started
        required: false
  api_websocket:
    profiles: [collaboration]
    depends_on:
      redis:
        condition: service_started
        required: false
  worker:
    depends_on:
      redis:
        condition: service_started
        required: false
  worker_external_agents:
    profiles: [external-agents]
    depends_on:
      redis:
        condition: service_started
        required: false
  worker_knowledge_fs_upgrade:
    profiles: [knowledge-fs]
    depends_on:
      redis:
        condition: service_started
        required: false
  worker_beat:
    depends_on:
      redis:
        condition: service_started
        required: false
  agent_backend:
    depends_on:
      redis:
        condition: service_started
        required: false
```

将上述叠加文件与外部 PostgreSQL/Redis 配置（同时在外部 Redis 中确认配置 `maxmemory-policy noeviction`，防止缓存满时逐出 Celery 异步任务状态键）投入验证，分别测试 `qdrant,collaboration` 与 `pgvector,collaboration` Profile 的静态合并结果：

```bash
docker compose -f docker-compose.yaml -f docker-compose.prod-override.yml \
  --env-file .env.prod.example config --quiet
# 输出：校验零报错（exit 0）

docker compose -f docker-compose.yaml -f docker-compose.prod-override.yml \
  --env-file .env.prod.example config --services
# 启用 Qdrant 时实际生效服务列表：
# agent_backend agent_ssrf_proxy api api_websocket init_permissions local_sandbox nginx plugin_daemon qdrant sandbox ssrf_proxy web worker worker_beat
```

可以看到：**`db_postgres` 与 `redis` 均已彻底从生产容器列表中剔除**。

---

## 5. 实战三：Nginx TLS 加固、SSE 无缓冲与 Sandbox 边界

### 5.1 开启 Nginx TLSv1.3 与 SSE `proxy_buffering off` 实测验证

核验官方 `docker/nginx/conf.d/default.conf.template` 与 `docker/nginx/proxy.conf.template` 可见，Dify v1.20.0 已在底层统一 `include proxy.conf;` 并内置了关键流式参数：

- `proxy_http_version 1.1;` 与 `proxy_set_header Connection "";`
- `proxy_buffering off;`
- `proxy_read_timeout ${NGINX_PROXY_READ_TIMEOUT};`（默认 `3600s`）

将证书文件 `dify.crt` 与 `dify.key` 放入宿主 `/opt/dify/docker/nginx/ssl/` 目录后，仅需使用 `examples/dify-cicd-ops/compose/nginx.prod.env.example` 中的变量即可在 `nginx/docker-entrypoint.sh` 启动阶段自动注入 `https.conf.template`（`TLSv1.2 TLSv1.3`）：

```ini
NGINX_SERVER_NAME=dify.example.com
NGINX_HTTPS_ENABLED=true
NGINX_SSL_CERT_FILENAME=dify.crt
NGINX_SSL_CERT_KEY_FILENAME=dify.key
NGINX_SSL_PROTOCOLS=TLSv1.2 TLSv1.3
NGINX_PROXY_READ_TIMEOUT=3600s
NGINX_PROXY_SEND_TIMEOUT=3600s
```

**为什么外部额外挂载 Nginx Ingress、ALB 或云 WAF 时必须透传禁用缓冲？** 我们在隔离的 `nginx:latest` 自签名 HTTPS 环境下（实测协商为 **`TLSv1.3 TLS_AES_256_GCM_SHA384`**），用模拟每 `0.8s` 吐出 1 个小分片（共 4 片）的 SSE 上游分别对比了 `proxy_buffering off` 与 `proxy_buffering on` 两条路径的客户端字节到达时间线：

| 反代路由配置 | TLS 协议实测 | Chunk 0 到达耗时 | Chunk 1 到达耗时 | Chunk 2 到达耗时 | Chunk 3 到达耗时 | 表现与线上故障映射 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `/v1/sse-off`（`proxy_buffering off`） | `TLSv1.3` | **`67.7 ms`** | **`864.1 ms`** | **`1683.5 ms`** | **`2484.9 ms`** | 首字毫秒级落屏，随生成节奏匀速增量吐字 |
| `/v1/sse-on`（外部代理默认开启缓冲） | `TLSv1.3` | **`2466.5 ms`** | **`2466.5 ms`** | **`2466.5 ms`** | **`2466.5 ms`** | 代理攒满 `4KB/8KB` 缓冲区或等流结束才整批倒出，前端长时间白屏甚至引发超时（`ERR-5038`） |

> **多层网关必查项**：当 Dify 前方还架设了公司统一的 Kubernetes Ingress-Nginx、APISIX 或阿里云 SLB/ALB 时，务必在最外层同样补充 `proxy_buffering off;`（或 Ingress 注解 `nginx.ingress.kubernetes.io/proxy-buffering: "off"`）与至少 `300s`~`3600s` 的读取超时配置，同时保持后端 `Service API` / `BFF Proxy` 下发的 `X-Accel-Buffering: no` 响应头不被剥离。

### 5.2 Sandbox 出网机制（`dify-sandbox:0.2.15`）与密钥轮换清单

1. **切勿误关 `SANDBOX_ENABLE_NETWORK`**  
   官方 `docker/envs/core-services/sandbox.defaults` 明确记录了一项容易踩雷的架构限制：`dify-sandbox:0.2.15` 在 ARM64 与 AMD64 上均仅在开启网络时允许 `epoll_pwait` 系统调用；若强行将 `SANDBOX_ENABLE_NETWORK` 设为 `false`，Workflow 的 Python 代码节点与模板节点请求会报错 `operation not permitted`。正确的安全加固做法是：
   - 保持 `SANDBOX_ENABLE_NETWORK=true`；
   - 确保 `sandbox` 仅挂载在隔离网络 `ssrf_proxy_network`（不上 `default` 业务内网），并将 `SANDBOX_HTTP_PROXY` / `SANDBOX_HTTPS_PROXY` 指向 `http://ssrf_proxy:3128`；
   - 按实际业务出网需求收口 `ssrf_proxy/squid.conf.template` 中的私网黑名单与白名单域名，防止恶意用户通过 Python Code 节点探测内网管理面或云厂商实例元数据地址 `169.254.169.254`。

2. **生产部署前必改 5 组敏感密钥（零默认凭据上线检查）**

| 环境变量名 | 影响范围 | 上线加固建议 |
| :--- | :--- | :--- |
| `SECRET_KEY` | 数据库加密字段与用户登录 JWT 签名 | `openssl rand -base64 42` 生成并双机持久化备份；更换前需确认对既有模型凭据加解密的影响 |
| `DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN` | `agent_backend` 与 `local_sandbox` (`shellctl`) 鉴权 | 使用 `openssl rand -hex 32` 替换空值或测试占位串 |
| `PLUGIN_DAEMON_KEY` / `PLUGIN_DIFY_INNER_API_KEY` | `api`、`worker`、`agent_backend` 与 `plugin_daemon` 双向内呼 | 使用 `openssl rand -base64 42` 生成并确保上述各服务与插件进程持有完全一致的共享密钥 |
| `SANDBOX_API_KEY` / `CODE_EXECUTION_API_KEY` | `api`/`worker` 调用 `sandbox:8194` 代码执行 | 替换默认的 `dify-sandbox`，并保证服务端 `CODE_EXECUTION_API_KEY` 与沙箱 `SANDBOX_API_KEY` 同步更新 |
| `QDRANT_API_KEY` / 外部数据库与 Redis 口令 | 有状态存储防未授权访问 | 替换默认口令 `difyai123456`，禁止将无鉴权数据库/Qdrant 端口 `EXPOSE` 暴露至公网宿主机接口 |

---

## 6. 生产注意事项与常见排错

| 异常现象 | 触发根因 | 实测定位与修复方案 |
| :--- | :--- | :--- |
| `pgvector` 开启 `PG_BIGM=true` 后容器启动卡死或失败 | `docker-entrypoint.sh` 在容器启动时联网安装 `gcc` 并从 GitHub 编译源码 | 离线或受限网络改回 `PGVECTOR_PG_BIGM=false` 并用 `hybrid_search` + `gte-rerank-v2`；确需强精确模糊匹配时提前离线编译自定义镜像 |
| `psql` 查询 `embedding_..._node` 报错表不存在 | PostgreSQL `NAMEDATALEN=64` 静默截断为 63 字节 `..._nod` | 改用 `SELECT tablename FROM pg_tables WHERE tablename LIKE 'embedding_%';` 检索真实表名 |
| 执行 `SHOW hnsw.ef_search` 提示 unrecognized parameter | 会话尚未加载 `vector.so` 动态库 | 先执行一次 `LOAD 'vector';` 或向量表查询后再 `SET hnsw.ef_search = 64;` |
| Compose 合并校验报 `worker_external_agents has neither an image` | Override 覆写了官方带 `profiles` 的服务但遗漏 `profiles` 字段 | 在 Override 对应服务下补充原始 `profiles`（参考 `examples/dify-cicd-ops/compose/docker-compose.prod-override.yml`） |
| 切换外部 PG 后 `plugin_daemon` 不断重启 | 外部 PostgreSQL 仅建了 `dify` 库，漏建 `dify_plugin` 库 | 补建 `CREATE DATABASE dify_plugin OWNER dify_app;` 并核对 `DB_PLUGIN_DATABASE` 与 `DB_SSL_MODE` |
| 客户端 SSE 长时间静默后整段突然输出甚至报 504 | 链路中某层 Nginx/WAF 开启了 `proxy_buffering on` 或读取超时过短 | 全链路强制 `proxy_buffering off;`、透传 `X-Accel-Buffering: no`，并将 `proxy_read_timeout` 设为 `300s`~`3600s` |

---

> 下一篇请继续阅读 [第 4 篇：Dify 版本升级、数据备份恢复与 `difyctl` CI/CD 迁移](./04-upgrade-backup-and-cicd.md)（本阶段暂置第 2 篇 Langfuse 可观测专题，待独立观测基础设施就绪后增补），完成双库备份隔离验证、平滑升级 Checklist 与 GitOps 治理闭环。
