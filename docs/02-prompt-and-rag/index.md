---
title: Stage 2 导读
order: 0
prev:
  text: difyctl CLI 与 AI Agent 协同环境准备
  link: /01-foundations/04-difyctl-and-agent-setup
next:
  text: 结构化 Prompt 工程与上下文变量设计
  link: /02-prompt-and-rag/01-structured-prompt-and-variables
---

# Stage 2 · Prompt 与 RAG 管线

> [!NOTE]
> 本阶段严格遵循 **先验证后入库** 原则：所有提示词工程、知识库分段调参、Knowledge Pipeline 编排与召回评测结果均需基于真实 **Dify Community v1.20.0** 实例实测后随 Phase C 逐篇发布。当前页面作为**阶段导读**呈现阶段边界与章节规划，不预设未建章节链接。

---

## 1. 学习目标与前置条件

本阶段聚焦**检索增强生成 (RAG)** 全链路质量调优，从结构化提示词工程逐步深入至 Dify 1.x **知识管线 (Knowledge Pipeline)** 与混合重排策略：

- **学习目标**：掌握系统提示词与变量注入设计规范；厘清高质量与经济索引、通用分段与父子分段的召回差异；能够构建可复用的 Knowledge Pipeline 处理流；熟练调优向量检索 + 全文检索权重、Score 阈值、Rerank 重排、元数据过滤及多知识库问题重写（Query Rewrite）。
- **前置门槛**：建议先完成 [Stage 1 导读](../01-foundations/index.md) 中的本地部署与 LLM / Embedding / Rerank 模型接入。
- **实验语料初始化**：Stage 2 全阶段共用 `examples/rag-corpus` 提供的“星云智算 / NebulaOps”脱敏企业语料（含 4 组 `dify-learning-s2-kb-*` 隔离知识库）；进入 [第 1 篇实战](./01-structured-prompt-and-variables.md) 的 `4.1` 节即可按步骤完成一键幂等建库。
- **课程参考**：整体课程设计约束详见 [架构与五阶段课程规划蓝图](../guide/dify-learning-blueprint.md)。

---

## 2. 规划章节矩阵

| 序号 | 拟定章节主题 | 核心理论与实战重点 | 实测验证目标 | 当前状态 |
| :--- | :--- | :--- | :--- | :--- |
| `01` | [结构化 Prompt 工程与上下文变量设计](./01-structured-prompt-and-variables.md) | 系统提示词结构化模板、变量注入、开场白、对话前提示与引用归属配置 | 提示词编排面板截图 + 实测输出对比 | <VpBadge type="success" text="已发布" /> |
| `02` | [知识库索引模式与文档分段清洗实战](./02-indexing-and-chunking.md) | 高质量索引 vs 经济索引、通用分段 vs 父子分段、清洗规则与文档格式预处理 | 知识库分段预览截图 + 召回片段对照 | <VpBadge type="success" text="已发布" /> |
| `03` | [Dify 1.x Knowledge Pipeline 知识管线实战](./03-knowledge-pipeline.md) | 可编排知识处理管道原理、自定义文档解析流、多数据源同步管线构建 | Knowledge Pipeline 画布实测截图 + `difyctl` 知识库查询 | <VpBadge type="success" text="已发布" /> |
| `04` | [混合检索、Rerank 重排与元数据过滤](./04-hybrid-search-rerank-and-metadata.md) | 向量检索 + 全文检索权重调优、Top-K / Score 阈值调参、Metadata 精确过滤策略 | 控制台召回测试（Retrieval Testing）对比截图 | <VpBadge type="success" text="已发布" /> |
| `05` | [多知识库路由与 RAG 效果评估调优](./05-multi-kb-routing-and-rag-eval.md) | 问题重写（Query Rewrite）、多知识库联合召回策略与常见低召回排错清单 | 实测命中率对比记录与脱敏案例归档 | <VpBadge type="success" text="已发布" /> |

---

## 3. 拟交付配套制品规划

遵循 [ADR-0003 同构工程决策](../adr/0003-co-located-dsl-and-isolated-examples.md)，本阶段对应配套制品将在实测验证通过后按需创建：

- **实景截图资产**：沉淀于本阶段同级 `./assets/` 目录，覆盖提示词编排、分段预览、管线画布与召回测试面板；
- **应用编排定义 (DSL)**：归档于仓库根目录 `dsl/02-rag/`（已全量交付 `01-prompt-lab-chatbot.yml`、`03-knowledge-pipeline.yml` 与 `05-multi-kb-router-chatflow.yml`）；
- **隔离语料与评测工程**：存放于仓库根目录 `examples/rag-corpus/`（提供脱敏企业语料、含噪文档夹具生成与 `/v1/datasets` 建库评测工具）。
