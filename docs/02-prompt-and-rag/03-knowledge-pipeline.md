---
title: Dify 1.x Knowledge Pipeline 知识管线实战
order: 3
prev:
  text: 知识库索引模式与文档分段清洗实战
  link: /02-prompt-and-rag/02-indexing-and-chunking
next:
  text: 混合检索、Rerank 重排与元数据过滤
  link: /02-prompt-and-rag/04-hybrid-search-rerank-and-metadata
---

# Dify 1.x Knowledge Pipeline 知识管线实战

> **本篇实战目标**：基于 **Dify Community v1.20.0** 从零构建并发布一条双分支 **知识管线（Knowledge Pipeline）**，打通“多格式数据源接入 → 按扩展名分支解析 → Python 正则去噪清洗 → 父子章节分块 → 通义 `text-embedding-v4` + `gte-rerank-v2` 混合检索入库”的完整工程流水线；同时实测 `dify_extractor` 与 Jina 数据源边界、`rag_pipeline` DSL 导出/重导入复用，以及它与 Dify v1.20.0 **智能体知识文件系统（Agent Knowledge Base）** 的定位差异。

在上一篇中，我们已经验证了分段结构与脏文本清洗对 RAG 召回质量的决定性影响。然而在真实团队协作中，依赖人工“上传前自己用脚本洗一遍 PDF、每次手动重填分隔符与最大长度”并不具备可持续性：一旦文档源扩大或新同学接手，入库规则就会迅速漂移。

**Knowledge Pipeline** 正是 Dify 1.x 为“文档入库治理”提供的一等公民解法：它将原本黑盒固化的三步上传向导，升级为一条**可视化、可分支、可代码清洗、可单步调试与导出分发的 DAG 数据处理流水线**。

---

## 1. 管线拓扑与核心概念（约 25% 理论基座）

### 1.1 双分支多格式入库流水线（Mermaid 架构图）

```mermaid
flowchart TD
    A["File 多格式本地上传<br/>(txt / md / pdf / docx / html / csv)"] --> B{"按扩展名分流<br/>file.extension == .pdf ?"}
    B -- "IF (.pdf)" --> C["文档提取器 (PDF 文本抽取)<br/>内置 in-process 解析"]
    C --> D["PDF 水印页眉正则清洗<br/>Python Code 节点移除行内合并水印"]
    D --> F["清洗文本聚合器<br/>Variable Aggregator (string)"]
    B -- "ELSE (.md / .docx 等)" --> E["文档提取器 (MD/DOCX 抽取)<br/>保留 Markdown 二级标题层级"]
    E --> F
    F --> G["父子文本分块 (章节聚合)<br/>parentchild_chunker + Global Inputs"]
    G --> H["知识库写入 (通义向量+重排)<br/>text-embedding-v4 + gte-rerank-v2"]
```

### 1.2 Unique Inputs vs Global Inputs：两类输入字段的职责解耦

在设计可复用的 Knowledge Pipeline 时，输入表单（`rag_pipeline_variables`）必须严格区分“数据源专属参数”与“全局共享参数”：

| 输入类型 | `belong_to_node_id` 归属 | 出现阶段 | 典型用途与本篇实战绑定 |
| :--- | :--- | :--- | :--- |
| **Unique Inputs（节点独占输入）** | 绑定到具体 `datasource` 节点 ID | 向导第 1 步（选择数据源） | 仅随某一种数据源生效，如 Jina Reader 目标 URL、抓取深度或 Notion Workspace；更换数据源即切换对应表单 |
| **Global Inputs（全局共享输入）** | `shared`（引用变量 <code v-pre>{{#rag.shared.*#}}</code>） | 向导第 2 步（处理文档） | **所有数据源分支汇聚后共用一套下游治理参数**——本篇统一声明 `parent_mode`、`parent_delimiter`（`\n## `）、`parent_length`（`2048`）、`child_length`（`200`）与空格清洗开关 |

### 1.3 知识库 (Dataset) vs 智能体知识文件系统 (Agent Knowledge Base)

进入 Dify v1.20.0 后，许多开发者容易混淆侧边栏并存的两套知识体系。下表基于当前实例节点 Schema 与 CLI 能力给出明确边界：

| 对比维度 | 传统知识库 (`Dataset`) + Knowledge Pipeline | 智能体知识文件系统 (`Agent Knowledge Base`) |
| :--- | :--- | :--- |
| **核心交互范式** | **切片索引与向量/混合检索**：文档经 Pipeline 解析清洗并切片后写入向量库，按语义 + 关键词相似度召回片段 | **虚拟路径与结构化读写**：面向 Agent 自主探索，通过 `/sources`、`/knowledge`、`/evidence`、`/workspaces` 路径体系读写目录与证据 |
| **Workflow 检索节点** | `knowledge-retrieval`（核心字段为 `dataset_ids`、`retrieval_mode`、`multiple_retrieval_config`） | `knowledge-retrieval-v2`（核心字段为 `control_space_ids`、`mode`、`metadata_filters`、`top_n`） |
| **一致性与 CLI 纳管** | 通过 `difyctl get knowledge_base` 列出已发布的 Dataset，直接复制 `node_data` 接入工作流；适用高频 FAQ 与固定 SOP 文档 | 通过 `difyctl knowledge_fs` 系列命令（`ls`/`tree`/`find`/`stat`/`cat`/`grep`/`diff`）操作，显式支持 `consistency_class` 读一致性分级（如 `path-consistent`、`snapshot-consistent`、`cache-consistent`、`eventual-preview`） |

> [!TIP]
> **选型建议**：当你的核心诉求是“多格式合同/手册批量预处理、表结构不截断、高精度混合召回”时，**Knowledge Pipeline + Dataset** 依然是最稳定可控的生产首选；需要让自治智能体按目录巡检并留存审计证据链时，再在 Stage 4/5 结合 `Agent Knowledge Base` 使用。

---

## 2. 分步实战：构建 8 节点双分支清洗入库管线

本篇使用 `examples/rag-corpus` 中的两类典型样本验证同一条流水线的多路处理能力：
- **分支一（`.pdf` 含噪路径）**：`nebula-ops-noisy.pdf`（含跨页表格、页眉水印与页脚页码）；
- **分支二（`.md` 干净路径）**：`product-pricing-guide.md`（含二级标题章节与产品报价表）。

### 2.1 新建知识流水线并装配 8 节点拓扑

在 Dify 控制台进入「知识库 → 构建自定义知识流水线」，选择 **空白知识流水线**，依次命名并创建 `dify-learning-s2-pipeline`。为避免后期维护混淆，建议按如下节点链路完成编排（完整可导入模板见仓库 `dsl/02-rag/03-knowledge-pipeline.yml`）：

1. **数据源节点 `File (多格式本地上传)`**：选择内置 `langgenius/file` 插件，保留常用扩展名（`txt`、`markdown`、`mdx`、`pdf`、`html`、`docx`、`csv`、`md`）。
2. **条件分支节点 `按扩展名分流`**：添加条件 `<File / file.extension>` **`is`** `.pdf`，命中 `IF` 分支走 PDF 专属清洗链，其余格式全部走 `ELSE` 快速通道。
3. **IF 分支解析与正则清洗**：
   - 接入内置 **`文档提取器 (PDF 文本抽取)`**，输入绑定 `File / file`；
   - 后接 Python3 代码节点 **`PDF 水印页眉正则清洗`**，输入变量 `raw_text` 绑定上游抽取器的 `text`，声明输出字符串字段 `cleaned_text`：

```python
import re


def main(raw_text: str) -> dict:
    text = raw_text.replace('\r\n', '\n')
    # 同时剥离独立成行及与跨页表格末尾粘连在同一行的 PDF 水印与页脚
    text = re.sub(r'[ \t]*NEBULAOPS INTERNAL AUDIT DRAFT // DO NOT REDISTRIBUTE[ \t]*', '\n', text)
    text = re.sub(r'[ \t]*Confidential - Page\s*\d+[^\n]*', '', text)
    # 收敛多余空白行，保留段落结构边界
    text = re.sub(r'[ \t]+\n', '\n', text)
    text = re.sub(r'\n{3,}', '\n\n', text).strip()
    return {'cleaned_text': text}
```

4. **ELSE 分支直通解析**：接入内置 **`文档提取器 (MD/DOCX 抽取)`**，输入同样绑定 `File / file`，保留原生 Markdown 标题（`##`）结构不被改动。
5. **变量汇聚节点 `清洗文本聚合器`**：类型选 `string`，依次添加两条候选路径 `PDF 水印页眉正则清洗 / cleaned_text` 与 `文档提取器 (MD/DOCX 抽取) / text`。无论请求从哪一条互斥分支进入，下游只需统一读取该聚合器输出。

![Dify Knowledge Pipeline 双分支 8 节点画布总览](./assets/pipeline-canvas-overview.png)

### 2.2 配置 Global Inputs 与通义主线知识库写入节点

点击右上角 **输入字段**，新增 7 个 **Global Inputs**（`belong_to_node_id: shared`）变量。它们会在向导第 2 步渲染为统一的“分段设置”表单，并直接映射到 **父子文本分块 (`langgenius/parentchild_chunker`)** 节点参数：

| 变量键名 (`variable`) | 表单展示名称 (`label`) | 组件类型 / 约束 | 默认值 | 绑定至 `parentchild_chunker` 参数 |
| :--- | :--- | :--- | :--- | :--- |
| `parent_mode` | 父块模式 (Parent Mode) | `select`（必填） | `paragraph` | `parent_mode`（`paragraph` / `full_doc`） |
| `parent_delimiter` | 父块分隔符 (Parent Delimiter) | `text-input` | `\n## ` | `separator`（<code v-pre>{{#rag.shared.parent_delimiter#}}</code>） |
| `parent_length` | 最大父块长度 | `number`（必填 / `tokens`） | `2048` | `max_length` |
| `child_delimiter` | 子块分隔符 | `text-input`（必填） | `\n` | `subchunk_separator`（<code v-pre>{{#rag.shared.child_delimiter#}}</code>） |
| `child_length` | 最大子块长度 | `number`（必填 / `tokens`） | `200` | `subchunk_max_length` |
| `remove_extra_spaces` | 替换连续空格、换行符和制表符 | `checkbox` | `true` | `remove_extra_spaces` |
| `remove_urls_emails` | 删除所有 URL 和电子邮件地址 | `checkbox` | `false` | `remove_urls_emails` |

> [!TIP]
> 注意 `parentchild_chunker` 的 **`input_text`** 不属于表单字段，而是在节点内以变量插值模式直接绑定上游聚合器输出 <code v-pre>{{#1760000001006.output#}}</code>；将 `remove_urls_emails` 默认保持 `false` 则可避免误删运维手册中的真实排错链接与回调说明。

最后在末端 **`知识库写入 (通义向量+重排)`**（`knowledge-index`）节点完成持久化与检索配置：
- **分段变量**：绑定 `父子文本分块 (章节聚合) / result`；
- **分段结构 & 索引方式**：`父子分段 (hierarchical_model)` + `高质量 (high_quality)`；
- **Embedding 模型**：`通义 text-embedding-v4`（`langgenius/tongyi/tongyi`）；
- **检索设置**：开启 `混合检索 (hybrid_search)` + `gte-rerank-v2` 重排，`Top K` 设为 `3`、`score_threshold` 设为 `0.5`（开关默认按需关闭，先看纯重排排序分布）。

### 2.3 画布双分支单步追踪实测

点击工具栏 **测试运行**，分别上传样本执行草稿全链路调试，控制台「追踪」面板录得如下真实节点耗时与输出体积：

| 执行路径 | 上传样本 | 各节点实际执行轨迹与耗时 (`ms`) | 最终产出分段验证 |
| :--- | :--- | :--- | :--- |
| **`IF` 分支 (`.pdf`)** | `nebula-ops-noisy.pdf` (`4.86 KB`) | `FILE` (`4.706`) → `按扩展名分流` (`0.203`) → `PDF 提取器` (`30.626`) → `正则清洗` (`93.299`) → `聚合器` (`0.105`) → `父子分块` (`20.147`) → `知识库写入` (`8.319`) | 输出 `1` 个洁净父块 `Chunk-01`（**`578` 字符**，含 `C-1`~`C-13` 子块），`C-9` 表格末行水印零残留 |
| **`ELSE` 分支 (`.md`)** | `product-pricing-guide.md` (`3.09 KB`) | `FILE` (`3.753`) → `按扩展名分流` (`0.150`) → `MD/DOCX 提取器` (`104.344`) → `聚合器` (`0.087`) → `父子分块` (`15.758`) → `知识库写入` (`2.921`) | 输出 `4` 个父块（`116`、`506` / 7 子块完整报价表、`679` 含 `L40S`、`296` 字符），合计 `1,597` 字符 |

---

## 3. 发布运行、批量入库与 `difyctl` 联合验收

### 3.1 检查清单、发布并执行多文件混合入库

许多初次使用 Knowledge Pipeline 的开发者会在画布中反复执行「测试运行」后奇怪“为什么知识库文档列表还是空的”。在 Dify v1.20.0 中，Pipeline 明确区分**草稿仿真态**与**发布持久化态**：

| 运行模式 | 触发方式 | 单次文件上限 | 是否真实写入向量库 | 可观测/调试能力 |
| :--- | :--- | :--- | :--- | :--- |
| **草稿测试运行 (`Draft`)** | 画布右上角 **测试运行** | 单文件试跑 | 否（仅在「结果」预览分块） | 提供逐节点输入输出、Python Code 清洗结果与毫秒级 **追踪** 耗时 |
| **正式发布入库 (`Published`)** | **检查清单** 通过后点击 **发布**，再于「文档 → 添加文件」执行 | 多文件批处理（本流水线单批最多 `5` 个、`<= 15 MB`） | 是（异步向量化后写入 Dataset） | 解锁 **文档** 列表、**召回测试** 与 `difyctl get knowledge_base` 发现 |

点击画布右上角 **检查清单** 确认 `0` 项阻塞错误后点击 **发布**。发布完成后，左侧导航会自动解锁 **文档** 与 **召回测试** 入口——此时这条 Pipeline 已经等价于一个自带完整预处理流水线的生产级 **知识库 (Dataset)**。

进入「文档 → 添加文件」，同时拖入 `nebula-ops-noisy.pdf` 与 `product-pricing-guide.md` 点击 **下一步**，系统会自动渲染我们在 Global Inputs 中编排好的「分段设置」交互表单。对 `nebula-ops-noisy.pdf` 点击 **预览分段**，即可在入库落盘前直观核验水印剥离后的纯净文本：

![处理文档 Global Inputs 表单与 PDF 水印清洗预览](./assets/pipeline-pdf-cleaning-preview.png)

确认无误后点击 **保存并处理**，等待后台异步向量化完成：两个异构格式文件在「文档」列表中均显示为 `可用`（字数分别为 `578` 与 `1,597`）。随后切换至 **召回测试**，选择 `混合检索` 输入复杂查询：

> `P1 常规发布 Knowledge Pipeline 变更审批及 ERR-6104 如何处理`

可以看到 `dify-learning-s2-pipeline` 精准命中 `Parent-Chunk-01`（`578` 字符，`SCORE 0.37`），子段落 `C-9`（P1 审批表行，**已彻底脱离页脚水印**）、`C-12`（跨页后的 `ERR-6104` 处置方案）与 `C-4` 同时回填至上下文窗口：

![dify-learning-s2-pipeline 混合检索与 gte-rerank-v2 召回验证](./assets/pipeline-hit-testing-verify.png)

### 3.2 验证管线 DSL 导出、重导入与 `difyctl` 协同边界

将画布菜单导出（或直接使用仓库已脱敏归档的 `dsl/02-rag/03-knowledge-pipeline.yml`），在「知识库 → 构建自定义知识库 → 从 DSL 文件导入」重导入实测时，Dify v1.20.0 可一次性完整还原 8 节点拓扑、插件依赖声明（`langgenius/tongyi:0.2.31`、`langgenius/parentchild_chunker:0.0.16`）与 7 项 `rag_pipeline_variables` Global Inputs 表单。与常规工作流相同，`dsl/02-rag/03-knowledge-pipeline.yml` 的核心结构分为三段：
- **`dependencies`**：锁定插件版本与 Marketplace 哈希摘要，跨环境导入自动提示对齐依赖（实测 `0.2.31` 导出的模板在已升级 `0.2.32` 的实例上可直接无警告兼容导入）；
- **`kind: rag_pipeline` / `rag_pipeline`**：声明流水线名称、图标等元数据（区别于应用类的 `kind: app`）；
- **`workflow.graph` & `workflow.rag_pipeline_variables`**：分别持久化画布节点/连线以及 `shared` 全局输入表单定义。

在终端运维与 CI/CD 编排侧，需要特别区分 **`difyctl` 对 Pipeline DSL 校验 与 发布态 Dataset 发现** 两条边界（Windows PowerShell 实测）：

```powershell
# 1. 验证 Knowledge Pipeline 发布后是否已注册为工作流可用的标准 Dataset
difyctl get knowledge_base --json
# 实测输出包含:
#   "id": "<pipeline-dataset-id>",
#   "name": "dify-learning-s2-pipeline",
#   "indexing_technique": "high_quality",
#   "document_count": 2,
#   "usable": true,
#   "node_data": { "dataset_ids": ["<pipeline-dataset-id>"], "retrieval_mode": "multiple", ... }

# 2. 若尝试用应用 DSL 校验命令检查 rag_pipeline YAML，会命中类型边界提示
# （PowerShell 5.1 下须用 [string] 剥离 Get-Content 的 PSPath 附加属性再转 JSON）
$yaml = [string](Get-Content -Path "dsl/02-rag/03-knowledge-pipeline.yml" -Raw -Encoding UTF8)
@{ yaml_content = $yaml } | ConvertTo-Json | difyctl check console_app dsl --input '@-' --json
# 返回: bad_request - "Only workflow or advanced-chat DSLs can be checked"
```

> [!NOTE]
> **CLI 边界备忘**：`difyctl check/import/export console_app dsl` 面向 `workflow` / `advanced-chat` 应用定义；流水线模板本身走控制台「从 DSL 文件导入」（或 Console API `/console/api/rag/pipelines/imports`），而**一旦管线发布**，产出的 **Dataset** 即刻拥有标准 `dataset_ids`，可直接由 `difyctl get knowledge_base` 发现并挂载到 Stage 3 工作流节点中。

---

## 4. 实测踩坑与生产排错指南

以下四条均为本篇在 **Dify v1.20.0** 容器化环境真实触发并定位根因的高频问题：

1. **条件分流失效：`file.extension` 自带前导点号（`.pdf` vs `pdf`）**
   - **现象**：若在 `按扩展名分流`（`if-else`）节点将匹配值误填为不带点号的 `pdf`，上传 `nebula-ops-noisy.pdf` 时条件判断会全部落入 `ELSE` 分支，导致正则清洗节点被彻底跳过。
   - **根因**：Dify `datasource` 输出的 `file.extension` 属性包含前导英文句点（对应导出 DSL `value: .pdf`），与 `fileExtensions` 声明列表中的无点后缀名（`pdf`）格式不一致。
   - **解法**：使用 **`is`** 条件时务必写入 `.pdf`（或采用 `in` / `contains` 兼容大小写变体），并在调试追踪面板确认 `IF` 连线亮绿后再发布。

2. **PDF 水印正则失效：`^` 锚点漏抓与表格行尾粘连**
   - **现象**：首次配置正则 `r'^NEBULAOPS INTERNAL AUDIT DRAFT // DO NOT REDISTRIBUTE'` 后，`nebula-ops-noisy.pdf` 清洗后仍为 `630` 字符，检索时 `C-9` 末尾依然粘着整串水印。
   - **根因**：PDF 解析器抽取第 2 页眉水印时没有先输出换行符，而是直接拼在上一页表格最后一格（`...值班经理审批NEBULAOPS INTERNAL...`）同一行，`^` 行首锚点直接失效。
   - **解法**：去掉 `^` 与 `$` 硬锚点，改用 `[ \t]*水印全文[ \t]*` 匹配并替换为 `\n`，最终字符数收敛至纯净的 `578` 字符。

3. **插件提取器报错：`dify_extractor` 与容器 `INTERNAL_FILES_URL` / `FILES_URL` 回路不通（已实机复现并闭环修复）**
   - **现象**：将分支中的解析器换为市场插件 `langgenius/dify_extractor`（`0.1.5`）测试 `nebula-ops-noisy.pdf` 时，传给插件节点的 `file.url` 仅为无协议相对路径 `/files/<id>/file-preview?...`，约 `1.33s`（不同环境波动约 `1.3s~2.4s`）后节点抛出 `ExtractionError: Failed to read file. Check that Dify FILES_URL is reachable from the plugin runtime`；`plugin_daemon` 容器后端日志明确记录底层触发 `httpx.UnsupportedProtocol: Request URL is missing an 'http://' or 'https://' protocol.`（`dify_plugin/file/file.py` 要求补全可访问协议地址）。
   - **源码级根因**：官方 `v1.20.0` 的 `envs/core-services/api-worker.defaults` 中 `FILES_URL` 与 `INTERNAL_FILES_URL` 默认均为注释留空状态（应用配置默认值为 `""`）。当工作流或 Pipeline 将 `File` 对象传入插件节点时，`graphon.file.File.to_plugin_parameter()` 会调用 `generate_url(for_external=False)`，内部按 `INTERNAL_FILES_URL or FILES_URL` 拼接下载前缀；两者均为空时即退化为无主机名的相对路径（而如 `parentchild_chunker` 这类仅传输纯文本字符串的插件不受此限）。
   - **实机修复与验证闭环**：私有化 Docker Compose 环境下只需在 `envs/core-services/api-worker.env`（或根目录 `docker/.env`）补充容器内网地址并重建 `api`、`worker`、`worker_beat`（不影响浏览器公开域名与外部链接行为）：
     ```dotenv
     INTERNAL_FILES_URL=http://api:5001
     ```
     配置生效后在本地实验环境重跑完整 7 步 Pipeline 全部通过（总耗时 `3.376s`），其中 `dify_extractor` 节点耗时 **`699 ms`**（`0.699s`）并成功抽出 2 页 PDF 文本；随后发布流水线并完成 `nebula-ops-noisy.pdf`（`578` 词、`completed`）与 `product-pricing-guide.md`（`1597` 词、`completed`）双文件入库，针对 `"ERR-6104 召回偏差 如何处理"` 执行混合检索 + `gte-rerank-v2` 召回测试命中对应子分块，得分达 **`0.704`**。日常常规 PDF / Word / Markdown 场景仍推荐直接采用内置 **`文档提取器 (document-extractor)`**（API 进程内直读本地文件，实测 PDF 仅 `30.6 ms`，零跨容器网络开销）。

![配置 INTERNAL_FILES_URL 修复 dify_extractor 后的流水线全链路运行追踪](./assets/pipeline-dify-extractor-fix.png)

4. **在线数据源权限阻断：`Jina Reader` 空密钥占位在发布检查中被拦截**
   - **现象**：在容器联网连通性实测中，使用 `HTTP 请求` 节点直连 `GET https://r.jina.ai/https://example.com` 可正常返回 `200 OK`（正文含 `Title: Example Domain`），证明容器出口网络畅通；而安装 `langgenius/jina_datasource`（`0.0.13`）后，即使插件说明标注“允许不填 API Key 保存凭据”，保存空凭据（`credential: {}`）且单节点变量探测通过（`0.0086s`），但在点击 **发布** 时 `/console/api/rag/pipelines/datasource-plugins` 仍返回 `is_authorized: false`，检查清单报错 `请先授权`。
   - **解法**：若需稳定发布含在线网页抓取的 Knowledge Pipeline，必须在 `Jina Reader` 凭据中填入有效 API Key（或改在下游 Workflow 使用 `HTTP 请求 + Code` 拉取后调用数据集 OpenAPI 写文档）；本篇仓库归档的 `dsl/02-rag/03-knowledge-pipeline.yml` 采用**零外部第三方凭据**的多格式本地文件双分支架构，确保任意自建 v1.20.0 实例一键导入即用。

---

## 5. 小结与下一步

至此，我们完成了从“Prompt 注入 & 引用展示（第 1 篇）”→“索引与分段原理对比（第 2 篇）”→“可编程清洗与入库管线工程化（第 3 篇）”的 **Stage 2 全链路闭环**。后续篇目与归档资源如下：

| 关联载体 | 仓库路径 / 说明 |
| :--- | :--- |
| **下一篇（混合检索与 Metadata 过滤）** | [混合检索、Rerank 重排与元数据过滤](./04-hybrid-search-rerank-and-metadata.md) — 基于 `dify-learning-s2-pipeline` 及隔离语料继续打通重排与元数据硬过滤防线 |
| **可导入 Knowledge Pipeline 模板** | `dsl/02-rag/03-knowledge-pipeline.yml`（已脱敏，Dify v1.20.0 导出一键重导入验证通过） |
| **可控评测语料工程** | `examples/rag-corpus`（含本篇 `.pdf` 与 `.md` 测试夹具） |
