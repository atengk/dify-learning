/**
 * 五阶段渐进式课程专题元数据定义（供内链悬浮预览与全局命令中心共享）
 *
 * @author Ateng
 * @since 2026-12-09
 */

export interface CurriculumStageMeta {
  /** 阶段唯一标识符 */
  id: string
  /** 目录路径名称 */
  dir: string
  /** 阶段规范展示标题 */
  title: string
  /** 阶段简短徽标 */
  badge: string
  /** 导航摘要描述 */
  description: string
  /** UnoCSS Lucide 图标类名（须处于主题图标扫描范围内） */
  icon: string
  /** 命令中心检索关键词 */
  keywords: readonly string[]
}

/**
 * 五阶段专题共享元数据表
 */
export const CURRICULUM_STAGES: readonly CurriculumStageMeta[] = [
  {
    id: 'stage-1',
    dir: '01-foundations',
    title: 'Stage 1 · 基础认知与部署',
    badge: 'Stage 1',
    description: 'Dify 1.20.0 核心架构、Docker Compose 部署、模型接入与 difyctl 环境准备',
    icon: 'i-lucide-server',
    keywords: ['stage1', 'foundations', 'docker', 'deploy', 'model', 'difyctl', '部署', '模型', '阶段一'],
  },
  {
    id: 'stage-2',
    dir: '02-prompt-and-rag',
    title: 'Stage 2 · Prompt 与 RAG 管线',
    badge: 'Stage 2',
    description: '结构化提示词、分段清洗、Knowledge Pipeline、混合检索与 Rerank 重排',
    icon: 'i-lucide-database',
    keywords: ['stage2', 'prompt', 'rag', 'knowledge', 'pipeline', 'rerank', '检索', '知识库', '阶段二'],
  },
  {
    id: 'stage-3',
    dir: '03-workflow',
    title: 'Stage 3 · Workflow 与 Chatflow 编排',
    badge: 'Stage 3',
    description: '变量生命周期、逻辑与异常分支、循环并发控制、Sandbox 代码与 difyctl 调试',
    icon: 'i-lucide-git-branch',
    keywords: ['stage3', 'workflow', 'chatflow', 'loop', 'iteration', 'dsl', '工作流', '编排', '阶段三'],
  },
  {
    id: 'stage-4',
    dir: '04-agent-and-tools',
    title: 'Stage 4 · Agent 与工具生态',
    badge: 'Stage 4',
    description: 'Function Calling / ReAct 推理、OpenAPI 工具、1.x 插件凭证治理与 MCP 集成',
    icon: 'i-lucide-bot',
    keywords: ['stage4', 'agent', 'openapi', 'plugin', 'mcp', 'tool', '智能体', '插件', '阶段四'],
  },
  {
    id: 'stage-5',
    dir: '05-production-and-projects',
    title: 'Stage 5 · 生产运维与项目实战',
    badge: 'Stage 5',
    description: 'Service API 流式集成、Langfuse 可观测评测、向量库调优与三大企业级项目',
    icon: 'i-lucide-rocket',
    keywords: ['stage5', 'production', 'langfuse', 'qdrant', 'pgvector', 'sse', '生产', '实战', '阶段五'],
  },
] as const
