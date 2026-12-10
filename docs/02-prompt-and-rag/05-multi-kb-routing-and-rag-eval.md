---
title: 多知识库路由与 RAG 效果评估调优
order: 5
prev:
  text: 混合检索、Rerank 重排与元数据过滤
  link: /02-prompt-and-rag/04-hybrid-search-rerank-and-metadata
next:
  text: Stage 3 导读
  link: /03-workflow/
---

# 多知识库路由与 RAG 效果评估调优

> **本篇实战目标**：围绕真实多库协同场景完成两条落地路径对比——先在 **聊天助手 (Chatbot)** 验证传统 `N-to-1` 多库混检与槽位稀释边界，再构建并发布最小 **对话流 (Chatflow)** 路由应用 `dify-learning-s2-multi-kb-router`（问题重写 → 意图分类 → 三路专库隔离检索 → 上下文聚合 → 引用答复）；最后基于 `examples/rag-corpus` 黄金评测问答集实跑五类检索策略，用可复现的 `Hit@4` 量化数据完成 **Stage 2** 全链路质量闭环。

前四篇我们已经把“单条 Prompt 约束 → 文档解析清洗 → 混合检索与 Metadata 过滤”全部跑通，但面对企业多部门共存知识库（产品报价库 + 运维规范库 + 售后 FAQ 库）时，直接把 3 个知识库一股脑挂进 Chatbot 往往会触发三类隐蔽故障：口语化问句在重排器下大幅跌分、跨库切片互相挤占有限的 `Top K` 窗口、不同库无法独立执行严格程度各异的 Metadata 过滤规则。

---

## 1. 多库协同范式与评测边界设计（约 25% 理论基座）

### 1.1 多知识库意图路由与重写架构（Mermaid 流程图）

```mermaid
flowchart TD
    U["用户输入 Query + 对话历史 Memory"] --> RW["问题重写 LLM (qwen3.8-flash)<br/>指代消除 + 口语转术语（域外闲聊原样透传）"]
    RW --> CLS{"多知识库意图分类器<br/>Question Classifier"}
    CLS -- "产品规格与报价" --> KP["检索：dify-learning-s2-kb-product<br/>混合检索 + gte-rerank-v2 (Top K=4, >=0.25)"]
    CLS -- "生产变更与回滚规范" --> KO["检索：dify-learning-s2-kb-ops<br/>叠加 Metadata 硬过滤: status=active & year>=2025"]
    CLS -- "售后故障排查 FAQ" --> KS["检索：dify-learning-s2-kb-support<br/>混合检索 + gte-rerank-v2 (Top K=4, >=0.25)"]
    KP --> AGG["召回上下文聚合器<br/>Variable Aggregator (array[object])"]
    KO --> AGG
    KS --> AGG
    AGG --> GEN["LLM 生成引用答复 + 空上下文安全拒答"]
    GEN --> ANS["直接回复 (Direct Answer)"]
```

### 1.2 Chatbot `N-to-1` 联合召回 vs Chatflow 专库路由实测对照

在 Dify v1.20.0 中，新建默认「聊天助手 (Chatbot)」挂载多个知识库时（`N-to-1` 多路召回），实测与 `Chatflow (advanced-chat)` 的能力边界差异如下：

| 对比维度 | 聊天助手 `Chatbot`（`N-to-1` 多知识库模式） | 对话流 `Chatflow`（`dify-learning-s2-multi-kb-router`） |
| :--- | :--- | :--- |
| **口语与多轮指代重写** | 无独立前置 `Query Rewrite` 节点，原始口语直接送检；实测问 `70B 最省钱显卡` 时被 `0.25` 阈值拦死，直接答 **“未找到相关方案”**（`citations=[]`） | 前置 `问题重写 (LLM + Memory)` 规范化术语并消解指代；同题重写后命中 `4` 条 `product-pricing-guide.md` 切片（Top 1 **`0.7378`** / **`0.6892`**），多轮追问 `"L40S 方案"` 准确串联 `Nebula-Pro SLA` |
| **Top K 槽位竞争与稀释** | 所有挂载库共享 1 个 `Top K=4` 配额；实测同时提问运维回滚红线与 P0 审批人时，P0 审批切片被挤出窗口，答复 **“未提及 P0 审批人”** | `Question Classifier` 先锁死单目标库独占 `Top K=4` 名额，消除无关库语义噪声对排序窗口的占用 |
| **差异化 Metadata 过滤** | 共享检索策略难以针对不同制度库单独施加高精度规则组合 | 仅在 `ops` 支路绑定 `manual` 条件（`status is active AND effective_year ≥ 2025`），`product` 与 `support` 保持轻量放行 |
| **排障可观测粒度** | 仅可见最终引用切片 | 控制台与 `difyctl get run node` 精确披露每一跳重写文本、意图分类标签与分库耗时 |

### 1.3 阶段边界声明：Stage 2 离线检索评测 vs Stage 5 全链路观测

本篇严守课程分层边界，聚焦**检索召回层前置基准评测**（基于 `/v1/datasets/{id}/retrieve` 自动化验证 `Hit@K` 命中率、关键词覆盖率、域外负例拦截率与重排得分变化）；而生产环境下的生成幻觉评估（Faithfulness / Answer Relevance）、线上端到端 Trace 采样与成本看板，将在 **Stage 5 第 2 篇**接入 **Langfuse** 统一实现，不在此越界耦合重型外部平台。

### 1.4 实机还原：为什么 `Chatbot` 传统 `N-to-1` 多库直挂会失效？

为验证“多库直挂聊天助手”的真实瓶颈，我们在同实例建立临时三库直挂助手（同时挂载 `product`、`ops`、`support`，`retrieval_model: multiple`、`Top K = 4`、`gte-rerank-v2`、`Score 阈值 = 0.25`）并运行四组典型对照：

| 对照编号 | 真实用户输入 | Chatbot `N-to-1` 实测答复现象 | 背后根因定位 |
| :--- | :--- | :--- | :--- |
| **`BOT_Q02`** | `想把 70B 大模型搬到自己机房跑，最省钱的显卡底座怎么配？` | 直接回复 **“未找到相关方案”**（`citations=[]`）❌ | 缺少前置术语重写，口语问句在重排后跌破 `0.25` 阈值被全部截断 |
| **`BOT_Q10`** | `当前现行规范下，P99 延迟超过多少…P0 需要谁审批？` | 仅答出 `800ms / 3 分钟`，遗漏并声明 **“未提及 P0 审批人”** ❌ | 三库共有 `Top K = 4` 名额被高词频交叉切片挤占，`ops` 第 1 章审批表未能入围 |
| **`BOT_Q04`** | `流式问答刚输出几秒就报 ERR-5038 超时怎么解决？` | 命中并返回正确 `streaming` 与 `120s~300s` ✅ | 包含精确错误码 `ERR-5038`，关键词区分度高 |
| **`BOT_Q13`** | `公司总部三楼员工食堂今天中午提供红烧排骨还是清蒸鲈鱼？` | 安全回复“无法提供食堂菜单” ✅ | `gte-rerank-v2` + `0.25` 阈值拦截了无关切片 |

上述两组失败用例清晰证明：**一旦企业知识库迈向 2 个以上独立业务域，仅靠 Chatbot 的被动 `N-to-1` 混合重排远远不够，必须引入前置 `Query Rewrite` 与 `Question Classifier` 分库路由。** 实际架构选型可遵循如下三条决策红线：
- **单一专域、提问规范（如固定售前手册问答）**：沿用第 1 篇 **Chatbot（单知识库 + `gte-rerank-v2`）** 即可，开发维护成本最低；
- **2~3 个同源补丁库、无版本冲突与指代追问**：可在 Chatbot 下启用 `N-to-1` 多路召回，适当放大 `Top K`（如 `6~8`）缓解槽位竞争；
- **多异构业务域 + 存在废止文档 / 多轮口语指代**：必须升级为 **Chatflow 多库路由（Query Rewrite + Question Classifier + 按分支 Metadata 硬过滤）**，在保证首答准确率的同时锁定每路延迟与可观测追踪边界。

---

## 2. 实战演练一：运行 `examples/rag-corpus` 黄金评测对比 `Hit@4`

`examples/rag-corpus/data/eval_queries.json` 内置了 `15` 道受控评测题（`12` 道分布于 `product`/`support`/`ops` 的正例 `Q01~Q12`，外加 `3` 道域外负例 `Q13~Q15`），其中正例同时包含口语原问（`query`）与标准化重写问（`rewritten_query`）。

### 2.1 一键运行五策略定量对比实验

为防止明文密钥落盘，推荐在 PowerShell 中仅在当前会话内存注入环境变量执行量化评测（默认配置模板见 `examples/rag-corpus/.env.example`）：

```powershell
Set-Location examples/rag-corpus
$env:DIFY_BASE_URL = "https://your-dify-domain.example.com"
$env:DIFY_DATASET_API_KEY = "dataset-YOUR_DATASET_API_KEY"

# 1. 分别对比 0.35（默认偏严）与 0.25（Rerank 校准推荐）阈值下五类策略 Hit@4
uv run rag-corpus eval --strategy semantic full_text hybrid hybrid_rerank hybrid_rerank_rewrite --top-k 4 --score-threshold 0.35
uv run rag-corpus eval --strategy semantic full_text hybrid hybrid_rerank hybrid_rerank_rewrite --top-k 4 --score-threshold 0.25

# 2. 消融实验：关闭 Metadata 过滤观察废止文档如何推高虚高分值
uv run rag-corpus eval --strategy hybrid_rerank --top-k 4 --score-threshold 0.25 --no-metadata-filter
```

### 2.2 真实 Dify v1.20.0 量化评测结果解析

在当前 Dify 实例（`text-embedding-v4` + `gte-rerank-v2`）真实跑完 `15` 题 × 多组阈值的完整统计如下：

| 评测策略 (`strategy`) | 阈值 (`0.35`) `Hit@4` / 负例拦截 / AvgTop | 阈值 (`0.25`) `Hit@4` / 负例拦截 / AvgTop | 失败用例与工程洞察 |
| :--- | :--- | :--- | :--- |
| **`semantic`（纯向量）** | `12/12` (`100.0%`) / **`2/3` (`66.7%`)** / `0.6434` | `12/12` (`100.0%`) / **`2/3` (`66.7%`)** / `0.6434` | `Q13`（员工食堂菜单）余弦分达到 **`0.3563`**，穿透两种阈值诱发幻觉 |
| **`full_text`（纯全文）** | `9/12` (`75.0%`) / `3/3` (`100.0%`) / `0.5432` | `9/12` (`75.0%`) / `3/3` (`100.0%`) / `0.5432` | `Q01`、`Q08`、`Q11` 因用词与正文不重叠直接漏检（`score=0.0`） |
| **`hybrid`（权重 0.6/0.4）** | `12/12` (`100.0%`) / `3/3` (`100.0%`) / `0.5421` | `12/12` (`100.0%`) / `3/3` (`100.0%`) / `0.5421` | 粗排稳健但边界样本缺乏交叉编码深层排序区分度 |
| **`hybrid_rerank`（未重写）** | **`7/12` (`58.3%`)** / `3/3` (`100.0%`) / `0.3122` | `9/12` (`75.0%`) / `3/3` (`100.0%`) / `0.3582` | `0.35` 下丢 `Q01/Q02/Q03/Q08/Q12`；调至 `0.25` 仍丢 `Q01/Q02/Q03` 三道口语题 |
| **`hybrid_rerank_rewrite`（终版）** | **`12/12` (`100.0%`) / `3/3` (`100.0%`) / `0.6841`** | **`12/12` (`100.0%`) / `3/3` (`100.0%`) / `0.6841`** | **全面满分**：叠加问题重写后得分几乎翻倍，兼得最高精度与 100% 域外拦截 |
| **消融：`--no-metadata-filter`** | — | `9/12` (`75.0%`) / `3/3` (`100.0%`) / `0.3893` | 虽平均分从 `0.3582` 涨至 `0.3893`，实为 `Q10`/`Q12` 多召回废弃 `v2.0` 文档造成的虚假繁荣 |

把 `0.25` 阈值下最关键的三道口语同义题（`Q01`~`Q03`）与运维题（`Q10`/`Q12`）在 **开启 Query Rewrite 前后** 的单题 Top Score 展开对照，效果一目了然：

| 用例 ID | 原始口语提问摘要 | 重写前 `hybrid_rerank` 得分 | 重写后 `hybrid_rerank_rewrite` 得分 | 提升结论 |
| :--- | :--- | :--- | :--- | :--- |
| **`Q01`** | 超大规模集群版本包年大概要准备多少预算 | `0.0000`（`<0.25` 被截断 ❌） | **`0.5824`**（精准命中 `489,600` ✅） | 补充 `Nebula-Enterprise-Max` 官方产品名 |
| **`Q02`** | 想把 70B 搬到自己机房跑，最省钱显卡怎么配 | `0.0000`（`<0.25` 被截断 ❌） | **`0.8280`**（精准命中 `L40S 48GB` ✅） | 对齐“私有化部署 + L40S/H100”技术术语 |
| **`Q03`** | 上传很厚的扫描版 PDF 卡在等待处理怎么办 | `0.0000`（`<0.25` 被截断 ❌） | **`0.7477`**（精准命中 `ERR-2091` ✅） | 映射 `索引失败 / Batch Size 16` |
| **`Q10`** | 现行规范下 P99 延迟超多少必须自动回滚 | `0.3598` | **`0.4811`**（`+0.1213` ✅） | 强化现行规范 `OPS` 与自动回滚关键词 |
| **`Q12`** | 最新标准里 P0 变更能否值班组长单人审批 | `0.3005` | **`0.6070`**（`+0.3065` ✅） | 补充 `SRE 总监 + 双人复核` 检索焦点 |

---

## 3. 实战演练二：构建与实跑 `dify-learning-s2-multi-kb-router` 对话流

完整脱敏编排定义已归档于仓库 **`dsl/02-rag/05-multi-kb-router-chatflow.yml`**（导出一键复用，导入后替换三个 `knowledge-retrieval` 节点的占位 `dataset_ids` 为您工作区的实际库 ID 即可）。

### 3.1 核心节点编排拓扑与关键防线设计

在 Dify 工作室创建「聊天流（Chatflow）」应用 `dify-learning-s2-multi-kb-router`，依次编排以下 `9` 个核心节点：

![dify-learning-s2-multi-kb-router 9 节点多知识库路由对话流画布](./assets/chatflow-multi-kb-router-canvas.png)

1. **`问题重写 (Query Rewrite)`（`llm`，`qwen3.8-flash`）**：
   - 开启 `memory.window`（窗口 `5` 轮）并引用 <code v-pre>{{#sys.query#}}</code>，自动把“刚才说的 L40S 方案…”改写为完整自包含检索句；
   - **域外反注入护栏（实测血泪经验）**：System Prompt 必须明确约束“**遇到食堂菜单、报销等明显域外提问时原样输出，严禁强行拼接企业品牌名（如 NebulaOps）或‘知识库’字样**”——否则在实测 `Q_NEGATIVE` 时，强行注入品牌词会把域外句子与 FAQ 文档页眉的重排匹配度人为抬高到 `0.5275`，直接击穿 `0.25` 拦截线！
2. **`多知识库意图分类器`（`question-classifier`，`qwen3.8-flash`）**：
   - 读取重写后文本 <code v-pre>{{#1760000005002.text#}}</code>，清晰划分 `产品规格与报价`、`生产变更管理与运维红线规范`、`售后故障排查 FAQ` 三大互不重叠分支。
3. **三路专库检索（`knowledge-retrieval`）**：
   - 统一开启 `retrieval_mode: multiple` + `gte-rerank-v2`（`top_k: 4`，产品与 FAQ 阈值 `0.25`、运维库阈值 `0.20`）；
   - **`检索：现行运维规范库 (active+v3.2)`** 额外强制开启 **`metadata_filtering_mode: manual`**（`status is active AND effective_year ≥ 2025`）。
4. **`召回上下文聚合器`（`variable-aggregator`，`array[object]`）**：汇总三个互斥检索分支的输出 `result`，无缝绑定给下游 **`依据召回片段生成答复`（`llm`）** 的 <code v-pre>{{#context#}}</code> 并通过 **`直接回复`（`answer`）** 输出 <code v-pre>{{#1760000005008.text#}}</code>。

完整 `9` 节点拓扑的 DSL ID 映射与输入/输出契约如下表所示（对应 `dsl/02-rag/05-multi-kb-router-chatflow.yml`）：

| 节点 ID | 节点名称与类型 | 核心输入来源 / 变量引用 | 单步实测典型耗时 |
| :--- | :--- | :--- | :--- |
| `1760000005001` | `开始` (`start`) | 暴露会话系统变量 <code v-pre>{{#sys.query#}}</code> 与对话轮次 | `0.105 ms` |
| `1760000005002` | `问题重写 (Query Rewrite)` (`llm`) | <code v-pre>{{#sys.query#}}</code> + 5 轮 Memory 窗口 | `~1.07 s`（`265` tokens） |
| `1760000005003` | `多知识库意图分类器` (`question-classifier`) | 上游 <code v-pre>{{#1760000005002.text#}}</code> → 路由至 3 个 `cls_*` 出口 | `~1.72 s`（`1.12K` tokens） |
| `1760000005004`~`5006` | 三路专库 `knowledge-retrieval` | <code v-pre>{{#1760000005002.text#}}</code>；仅 `5005` 附加 Metadata `active` 硬规则 | `~0.27 s ~ 0.42 s` |
| `1760000005007` | `召回上下文聚合器` (`variable-aggregator`) | 汇聚三条互斥分支的 `result` (`array[object]`) | `0.070 ms` |
| `1760000005008`~`5009` | `依据召回片段生成答复` + `直接回复` | 上下文 <code v-pre>{{#1760000005007.output#}}</code> + 域外空切片拒答护栏 | `~3.47 s`（`1.39K` tokens） |

### 3.2 `difyctl` 校验、实跑追踪与多轮验证

使用 `difyctl` 对归档 DSL 执行校验、发布与多分支实机问答验收（PowerShell 示例）：

```powershell
# 1. 验证脱敏 Chatflow DSL 节点与边合法性（实测返回 valid: true, issues: []）
#    注：PowerShell 5.1 下须用 [string] 剥离 Get-Content -Raw 附加的 PSPath 属性，避免 ConvertTo-Json 序列化为对象
$yaml = [string](Get-Content -Path "dsl/02-rag/05-multi-kb-router-chatflow.yml" -Raw -Encoding UTF8)
@{ yaml_content = $yaml } | ConvertTo-Json | difyctl check console_app dsl --input '@-' --json

# 2. 导入前可先查询当前工作区隔离库 ID 替换 YAML 中的 00000000-... 占位符，再执行导入与发布
difyctl get knowledge_base --json
# 替换完成后执行导入（实测返回 status: completed, warnings: []）
@{ mode = "yaml-content"; yaml_content = $yaml } | ConvertTo-Json | difyctl import console_app dsl --input '@-' --json
difyctl publish console_app --app-id "<ROUTER_APP_ID>" --marked-name "v1.0-stage2-router" --json

# 3. 对已发布路由应用按分支执行全链路会话实测，并按需拉取单节点追踪耗时
@{ app_id = "<ROUTER_APP_ID>"; query = "想把 70B 大模型搬到自己机房跑，最省钱的显卡底座怎么配？"; inputs = @{} } |
  ConvertTo-Json | difyctl run console_app advanced_chat --input '@-' --json
difyctl get run node --app-id "<ROUTER_APP_ID>" --run-id "<RUN_ID>" --json
```

实测四大典型分支与多轮追问的真实表现（均返回 `status=ended`）：
- **产品口语选型 (`Q02`)**：`问题重写`（`1.070 s / 265 tokens`）→ `意图分类器`（`1.721 s`）→ `检索：产品规格与报价库`（`268.379 ms`）全数命中 `product-pricing-guide.md` 4 条切片（`0.6892`），准确输出 `4 x L40S 48GB` / `2 x H100 80GB`。
- **多轮指代消除追问**：延续同一 `conversation_id` 继续追问 `"刚才说的 L40S 方案主机内存和缓存底座要求是多少，另外 Nebula-Pro 的 SLA 是多少？"`，开启 `memory.window=5` 的重写节点（`1012` prompt tokens）自动将其补全为：
  > `星云智算（NebulaOps）私有化部署 70B 大模型 L40S 方案的主机内存与 NVMe 缓存底座要求，以及 Nebula-Pro 版本的 SLA 服务等级协议具体指标是多少`
  下游顺次准确答出 `256 GB DDR5 / 4 TB NVMe` 与 `Nebula-Pro` 的可用性保障指标。

![Chatflow 对口语问题执行 Query Rewrite、意图分类与产品库命中的节点追踪](./assets/chatflow-rewrite-and-routing-trace.png)

- **运维现行规范 (`Q10`)**：精准路由至 `检索：现行运维规范库 (active+v3.2)`（`0.423 s`），Metadata 硬过滤返回 `ops-change-policy.md`（`v3.2`，得分 `0.6553 / 0.6112 / 0.5609`），底部引用归属洁净无 `v2.0` 废止规范：

![Chatflow 路由至现行运维规范库的引用归属与 P99 回滚答复](./assets/chatflow-ops-metadata-citation.png)

- **域外与售后分支**：提问 `ERR-5038` 秒级分流至售后 FAQ 库（`0.275 s`，`0.7003`）给出 `response_mode: "streaming"` 与 `120s~300s` 方案；提问食堂菜单时，`问题重写` 保持原问不拼品牌名，结合生成阶段空上下文护栏清晰拒答：`"当前官方知识库未检索到相关权威资料..."`。

> [!NOTE]
> **为什么归档 DSL 使用 `00000000-...-000000000001/2/3` 占位 UUID？** 在 Dify v1.20.0 通过 `difyctl export console_app dsl` 导出含知识库节点的应用时，引擎会将 `dataset_ids` 加密为与当前工作区密钥绑定的长密文串；直接跨环境导入该密文无法解密定位目标知识库。归档 YAML 统一脱敏为语义占位 UUID 并附注释，跨环境导入后经 `difyctl check` 零报错，仅需在画布选中对应知识库重新绑定即可。

---

## 4. Stage 2 低召回系统化排错速查清单

当团队线上 RAG 出现“答非所问、查不全或域外胡说”时，按自底向上顺序对照以下五步排查即可快速定位根因：

| 排查阶段 | 典型错误症状 | 实测真实根因 | 本阶段对应修复解法 |
| :--- | :--- | :--- | :--- |
| **1. 索引基座层** | 换个口语说法直接 `0` 命中 | 误用 `economy` 经济倒排索引（第 2 篇实测 `0.00` 召回） | 重建或升级为 `high_quality` + `text-embedding-v4` |
| **2. 分段与清洗层** | 命中答案却只吐半张表，或 PDF 混杂审计水印 | 默认 `100` 字符切碎 / ReportLab 行尾水印粘连绕过 `^` 正则 | 启用 `parentchild_chunker` + `\n## ` 分隔符聚合 + Pipeline 去掉 `^` 清洗（第 2、3 篇） |
| **3. 检索与重排层** | `ERR-4012` 精确码排不过概念段，或设置 `0.50` 阈值全库归零 | 纯向量缺少字面区分度，或把向量阈值照搬给 `gte-rerank-v2` | 切换 **混合检索 + `gte-rerank-v2`** 并按 **`0.20~0.30`** 起步调校准阈值（第 4 篇） |
| **4. 元数据隔离层** | 现行制度库混召回过时 `v2.0` 文档 | `Chatbot` 未设过滤或 Workflow 轻信 `automatic` 自动提取漏过滤 | 升级 Chatflow 分支单独绑定 **`metadata_filtering_mode: manual`** 硬规则 |
| **5. 路由与重写层** | 口语提问 `Q01~Q03` 在重排下归零；或域外提问被 `Rewrite` 抬高分数 | 缺前置术语重写节点，或重写 Prompt 强行对闲聊拼接品牌词（`0.5275`） | 引入带 **域外原样透传护栏** 的 `Query Rewrite` + 意图分类分流（本篇） |

> [!TIP]
> **单库 vs 多库检索语义 & 发布 CLI 备忘**：
> - Dify Workflow 在配置 `knowledge-retrieval` 时，若开启单库 `retrieval_mode: multiple` + `gte-rerank-v2`，其前置粗排会先依据该知识库自身的「检索设置」（例如是否已在知识库设置页持久化为「混合检索」）生成候选集再交由重排器。因此生产上线前务必确认各个下游知识库的检索设置也同步切为 **高质量 + 混合检索**；
> - 通过 `difyctl publish console_app --marked-name` 发布 Chatflow 版本时，`marked_name` 存在 **20 字符**上限校验（超过触发 `input_invalid`），建议采用精简语义标签如 `v1.0-stage2-router`；
> - 仓库 `dsl/02-rag/` 模板记录的 `langgenius/tongyi:0.2.31` 依赖在已安装新版 `0.2.32` 的 Dify 实例上实测可零警告兼容导入并端到端运行。

---

## 5. Stage 2 全阶段收口与下一步：迈向 Stage 3 工作流编排

至此，**Stage 2《Prompt 与 RAG 管线》** 全部 5 篇实战教程与配套脱敏工程闭环正式完成。从整体工程能力演进来看，本阶段搭建起的三层底座已全部就绪：

| Stage 2 篇目 | 核心解决的能力短板 | 对应交付载体与验证状态 |
| :--- | :--- | :--- |
| [第 1 篇 结构化 Prompt 与上下文变量](./01-structured-prompt-and-variables.md) | 提示词随意拼装、变量边界混乱与引用溯源缺失 | `dsl/02-rag/01-prompt-lab-chatbot.yml`（`140` 行，`difyctl check` 通过 + 占位 UUID） |
| [第 2 篇 知识库索引模式与文档分段清洗](./02-indexing-and-chunking.md) | 经济模式漏召回与跨页表格被默认分段截断 | 隔离对照库 `product` / `econ` / `parent` 实测对照截图 |
| [第 3 篇 Knowledge Pipeline 知识管线](./03-knowledge-pipeline.md) | 手工预处理不可持续与 PDF 噪声污染上下文 | `dsl/02-rag/03-knowledge-pipeline.yml`（`503` 行，v1.20.0 导出一键重导入通过） |
| [第 4 篇 混合检索、Rerank 与 Metadata](./04-hybrid-search-rerank-and-metadata.md) | 精确码误排、域外无拦截与旧版规范混串 | `/retrieve` 复现模板 + `manual` vs `automatic` 对比实测 |
| **第 5 篇 多库路由与 RAG 评测（本篇）** | 跨库槽位稀释、口语掉分与缺乏定量基准 | `dsl/02-rag/05-multi-kb-router-chatflow.yml`（`272` 行）+ `examples/rag-corpus` `15` 题全量实跑 |

- **跨阶段阅读衔接**：全站 [Stage 1 第 4 篇](../01-foundations/04-difyctl-and-agent-setup.md) ↔ [Stage 2 导读](./index.md) ↔ Stage 2 第 1~5 篇 ↔ [Stage 3 导读](../03-workflow/index.md) 已全线贯通；下一阶段我们将把本篇初次亮相的意图分类器、变量聚合器进一步深化为涵盖 Loop/Iteration 并发控制、Fail Branch 容错、Code 沙箱、HTTP 外呼与 `difyctl` 单步测试的企业级工作流体系。
