/**
 * 面向 FastAPI BFF 代理（/bff/v1/*）的强类型 HTTP 与 SSE 调用封装。
 *
 * 浏览器端全程不接触 Dify `app-*` 密钥，仅按需附带可选客户端代理令牌。
 *
 * @author Ateng
 * @since 2026-12-11
 */

import { type DifyPayloadEnvelope, parseDifyPayload, parseSseStream } from './sse.ts'

export interface BffClientConfig {
  /** BFF 基础前缀，默认通过 Vite 代理指向 `/bff/v1` */
  basePath?: string
  /** 可选客户端令牌，对应服务端 `NEBULAOPS_BFF_CLIENT_TOKEN` */
  bffToken?: string
}

export interface ChatParameters {
  opening_statement: string | null
  suggested_questions: string[]
}

export interface ConversationSummary {
  id: string
  name: string
  status?: string
  created_at?: number
  updated_at?: number
}

export interface HistoryMessage {
  id: string
  conversation_id: string
  query: string
  answer: string
  created_at?: number
}

export interface BffErrorDetail {
  status: number
  message: string
}

const REQUEST_TIMEOUT_MS = 30_000

function resolveBasePath(config?: BffClientConfig): string {
  const raw = config?.basePath?.trim() || '/bff/v1'
  return raw.endsWith('/') ? raw.slice(0, -1) : raw
}

function buildHeaders(config?: BffClientConfig, hasJsonBody = false): Record<string, string> {
  const headers: Record<string, string> = {
    Accept: 'application/json, text/event-stream',
  }
  if (hasJsonBody) {
    headers['Content-Type'] = 'application/json'
  }
  const token = config?.bffToken?.trim()
  if (token) {
    headers['X-BFF-Token'] = token
  }
  return headers
}

async function readErrorMessage(response: Response): Promise<string> {
  const text = await response.text()
  if (!text.trim()) {
    return `HTTP ${response.status} ${response.statusText}`.trim()
  }
  try {
    const parsed: unknown = JSON.parse(text)
    if (parsed !== null && typeof parsed === 'object') {
      const record = parsed as Record<string, unknown>
      const detail = record.detail ?? record.message
      if (typeof detail === 'string' && detail.trim()) {
        return detail.trim()
      }
    }
  } catch {
    // 保留文本错误回退
  }
  return text.slice(0, 300)
}

async function fetchJsonWithTimeout<T>(
  url: string,
  init: RequestInit,
): Promise<T> {
  const controller = new AbortController()
  const timer = window.setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS)

  try {
    const response = await fetch(url, {
      ...init,
      signal: controller.signal,
    })
    if (!response.ok) {
      const message = await readErrorMessage(response)
      throw new Error(`[HTTP ${response.status}] ${message}`)
    }
    if (response.status === 204) {
      return undefined as T
    }
    return (await response.json()) as T
  } finally {
    window.clearTimeout(timer)
  }
}

/**
 * 拉取目标 Chatflow 应用的开场白与推荐问元信息。
 */
export async function fetchChatParameters(config?: BffClientConfig): Promise<ChatParameters> {
  const base = resolveBasePath(config)
  const raw = await fetchJsonWithTimeout<Record<string, unknown>>(`${base}/chatflow/parameters`, {
    method: 'GET',
    headers: buildHeaders(config),
  })
  const suggested = Array.isArray(raw.suggested_questions)
    ? raw.suggested_questions.filter((item): item is string => typeof item === 'string')
    : []
  return {
    opening_statement: typeof raw.opening_statement === 'string' ? raw.opening_statement : null,
    suggested_questions: suggested,
  }
}

/**
 * 查询当前用户的会话历史列表（空结果安全返回空数组）。
 */
export async function listConversations(
  user: string,
  config?: BffClientConfig,
): Promise<ConversationSummary[]> {
  const base = resolveBasePath(config)
  const params = new URLSearchParams({ user, limit: '20', sort_by: '-updated_at' })
  const raw = await fetchJsonWithTimeout<{ data?: ConversationSummary[] | null }>(
    `${base}/chatflow/conversations?${params.toString()}`,
    {
      method: 'GET',
      headers: buildHeaders(config),
    },
  )
  return Array.isArray(raw.data) ? raw.data : []
}

/**
 * 拉取指定会话内的历史问答记录（空结果安全返回空数组）。
 */
export async function fetchConversationHistory(
  conversationId: string,
  user: string,
  config?: BffClientConfig,
): Promise<HistoryMessage[]> {
  const base = resolveBasePath(config)
  const params = new URLSearchParams({ conversation_id: conversationId, user, limit: '50' })
  const raw = await fetchJsonWithTimeout<{ data?: HistoryMessage[] | null }>(
    `${base}/chatflow/history?${params.toString()}`,
    {
      method: 'GET',
      headers: buildHeaders(config),
    },
  )
  return Array.isArray(raw.data) ? raw.data : []
}

/**
 * 删除指定会话。
 */
export async function deleteConversation(
  conversationId: string,
  user: string,
  config?: BffClientConfig,
): Promise<void> {
  const base = resolveBasePath(config)
  const params = new URLSearchParams({ user })
  await fetchJsonWithTimeout<void>(
    `${base}/chatflow/conversations/${encodeURIComponent(conversationId)}?${params.toString()}`,
    {
      method: 'DELETE',
      headers: buildHeaders(config),
    },
  )
}

/**
 * 中止运行中的 Chatflow 流式生成任务。
 */
export async function stopChatflowTask(
  taskId: string,
  user: string,
  config?: BffClientConfig,
): Promise<void> {
  const base = resolveBasePath(config)
  await fetchJsonWithTimeout<unknown>(
    `${base}/chatflow/tasks/${encodeURIComponent(taskId)}/stop`,
    {
      method: 'POST',
      headers: buildHeaders(config, true),
      body: JSON.stringify({ user }),
    },
  )
}

/**
 * 以 SSE 流式模式发起 Chatflow 对话并逐帧回调结构化事件。
 */
export async function streamChatflowMessage(
  params: {
    query: string
    user: string
    conversationId?: string
    inputs?: Record<string, unknown>
  },
  onEvent: (envelope: DifyPayloadEnvelope) => void,
  signal?: AbortSignal,
  config?: BffClientConfig,
): Promise<void> {
  const base = resolveBasePath(config)
  const response = await fetch(`${base}/chatflow/messages`, {
    method: 'POST',
    headers: buildHeaders(config, true),
    body: JSON.stringify({
      query: params.query,
      user: params.user,
      conversation_id: params.conversationId || '',
      inputs: params.inputs ?? {},
      response_mode: 'streaming',
      auto_generate_name: true,
    }),
    signal,
  })

  if (!response.ok) {
    const message = await readErrorMessage(response)
    throw new Error(`[HTTP ${response.status}] ${message}`)
  }
  if (!response.body) {
    throw new Error('浏览器未收到可读 SSE 响应流 (response.body 为空)')
  }

  for await (const frame of parseSseStream(response.body, signal)) {
    onEvent(parseDifyPayload(frame))
  }
}

/**
 * 阻塞模式执行 Workflow 并直接返回完整 JSON 响应。
 */
export async function runWorkflowBlocking(
  params: {
    inputs: Record<string, unknown>
    user: string
  },
  config?: BffClientConfig,
): Promise<Record<string, unknown>> {
  const base = resolveBasePath(config)
  return await fetchJsonWithTimeout<Record<string, unknown>>(`${base}/workflow/run`, {
    method: 'POST',
    headers: buildHeaders(config, true),
    body: JSON.stringify({
      inputs: params.inputs,
      user: params.user,
      response_mode: 'blocking',
    }),
  })
}

/**
 * 流式模式执行 Workflow 并逐帧回调节点与状态事件。
 */
export async function streamWorkflowRun(
  params: {
    inputs: Record<string, unknown>
    user: string
  },
  onEvent: (envelope: DifyPayloadEnvelope) => void,
  signal?: AbortSignal,
  config?: BffClientConfig,
): Promise<void> {
  const base = resolveBasePath(config)
  const response = await fetch(`${base}/workflow/run`, {
    method: 'POST',
    headers: buildHeaders(config, true),
    body: JSON.stringify({
      inputs: params.inputs,
      user: params.user,
      response_mode: 'streaming',
    }),
    signal,
  })

  if (!response.ok) {
    const message = await readErrorMessage(response)
    throw new Error(`[HTTP ${response.status}] ${message}`)
  }
  if (!response.body) {
    throw new Error('浏览器未收到可读 SSE 响应流 (response.body 为空)')
  }

  for await (const frame of parseSseStream(response.body, signal)) {
    onEvent(parseDifyPayload(frame))
  }
}

/**
 * 中止运行中的 Workflow 流式任务。
 */
export async function stopWorkflowTask(
  taskId: string,
  user: string,
  config?: BffClientConfig,
): Promise<void> {
  const base = resolveBasePath(config)
  await fetchJsonWithTimeout<unknown>(
    `${base}/workflow/tasks/${encodeURIComponent(taskId)}/stop`,
    {
      method: 'POST',
      headers: buildHeaders(config, true),
      body: JSON.stringify({ user }),
    },
  )
}
