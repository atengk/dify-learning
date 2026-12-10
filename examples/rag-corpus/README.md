# RAG 语料初始化与检索评测工程（`examples/rag-corpus`）

> 本工程遵循仓库 [ADR-0003](../../docs/adr/0003-co-located-dsl-and-isolated-examples.md) 独立依赖隔离决策，专用于 **Dify Learning Stage 2**（Prompt 与 RAG 管线）实操语料建库、含噪文档夹具生成与检索命中率量化对照。

---

## 1. 语料构成与实验设计

围绕虚构企业 **星云智算（NebulaOps）** 构建四组隔离知识库（全部强制以 `dify-learning-s2-kb-` 前缀隔离）：

| 知识库名称 | 数据来源 | 核心实验目标 |
| :--- | :--- | :--- |
| `dify-learning-s2-kb-product` | `data/raw/product-pricing-guide.md` | 多级标题、对比表格切片完整性与语义同义词召回 |
| `dify-learning-s2-kb-ops` | `ops-change-policy.md`（`v3.2` active）+ `ops-change-policy-v2-deprecated.md`（`v2.0` deprecated） | Metadata 条件过滤拦截已废止历史文档 |
| `dify-learning-s2-kb-support` | `data/raw/support-faq.md` | 精确错误码（如 `ERR-5038`、`ERR-6104`）混合检索与多库路由 |
| `dify-learning-s2-kb-noisy` | `generate` 脚本可控生成的 `.docx` / `.pdf` | 注入页眉页脚水印、冗余空白与跨页表格噪声，用于清洗与 Knowledge Pipeline 实测 |

黄金评测问答集位于 `data/eval_queries.json`（共 15 条，覆盖同义词、精确数值/错误码、表格跨行、Metadata 限定与域外负例拦截）。

---

## 2. 环境准备与快速使用

### 2.1 安装独立 Python 依赖（使用 `uv`）

```bash
cd examples/rag-corpus
uv sync
```

### 2.2 配置环境变量（严禁提交真实 `.env`）

```bash
cp .env.example .env
```

在本地 `.env` 或当前终端内存中设置：
- `DIFY_BASE_URL`：你的 Dify 实例基地址（如 `https://your-dify-domain.example.com`）
- `DIFY_DATASET_API_KEY`：在 Dify Web 控制台 **「知识库 → API 访问」** 生成的知识库 API 密钥（`dataset-...`）

### 2.3 常用 CLI 命令

```bash
# 1. 仅在本地生成可控含噪 .docx / .pdf 夹具（输出至 data/generated/）
uv run rag-corpus generate

# 2. 预检建库计划（只读，不向 Dify 发送写请求）
uv run rag-corpus seed --dry-run

# 3. 幂等创建 dify-learning-s2-kb-* 隔离知识库、导入文档与绑定 Metadata
uv run rag-corpus seed

# 4. 运行黄金评测集，量化对比纯向量 / 混合 / 混合+Rerank / 问题重写 Hit@K
uv run rag-corpus eval --strategy semantic hybrid hybrid_rerank hybrid_rerank_rewrite

# 5. 安全清理所有 dify-learning-s2-kb-* 知识库（严格跳过其他存量库）
uv run rag-corpus clean --dry-run
uv run rag-corpus clean
```

---

## 3. 自动化行为验证（隔离测试）

工程内置基于 `pytest` 与 `httpx.MockTransport` 的零网络行为测试（核验 `.docx`/`.pdf` 夹具解析、`--dry-run`、幂等跳过、存量保护清理与评测计数）：

```bash
uv run pytest
```
