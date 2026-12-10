/**
 * NebulaOps Service API 原生 TypeScript 工作台主入口（Chatflow / Workflow / SSE 帧探针）。
 *
 * @author Ateng
 * @since 2026-12-11
 */

import './style.css'
import {
  type BffClientConfig,
  type ChatParameters,
  type ConversationSummary,
  deleteConversation,
  fetchChatParameters,
  fetchConversationHistory,
  listConversations,
  runWorkflowBlocking,
  stopChatflowTask,
  stopWorkflowTask,
  streamChatflowMessage,
  streamWorkflowRun,
} from './api.ts'
import type { DifyPayloadEnvelope } from './sse.ts'

interface ChatEntry {
  role: 'user' | 'assistant'
  content: string
  citations?: string[]
}

interface FrameLog {
  seq: number
  elapsedMs: number
  frameEvent: string
  kind: string
  summary: string
}

interface WorkflowStep {
  nodeId: string
  title: string
  nodeType: string
  status: string
  elapsedSec?: number
}

const STORAGE_CONV_KEY = 'nebulaops_ts_chatflow_conversation_id'
const STORAGE_USER_KEY = 'nebulaops_ts_chatflow_user_id'

const appRoot = document.querySelector<HTMLDivElement>('#app')
if (!appRoot) {
  throw new Error('未找到 #app 挂载节点')
}
const rootEl: HTMLDivElement = appRoot

const state = {
  activeTab: 'chatflow' as 'chatflow' | 'workflow',
  user: localStorage.getItem(STORAGE_USER_KEY) || 'nebulaops-web-demo',
  bffToken: (import.meta.env.VITE_BFF_CLIENT_TOKEN as string | undefined) || '',
  conversationId: localStorage.getItem(STORAGE_CONV_KEY) || '',
  conversations: [] as ConversationSummary[],
  parameters: { opening_statement: null, suggested_questions: [] } as ChatParameters,
  messages: [] as ChatEntry[],
  chatInput: '',
  isChatStreaming: false,
  activeChatTaskId: '',
  chatAbort: null as AbortController | null,
  chatError: '',

  wfTicketText: '[P1] API-GW-01 returning 502 since 14:20 UTC; error_rate=18%',
  wfPriorityHint: 'P1',
  wfMode: 'streaming' as 'streaming' | 'blocking',
  isWfRunning: false,
  activeWfTaskId: '',
  wfAbort: null as AbortController | null,
  wfSteps: [] as WorkflowStep[],
  wfOutputText: '',
  wfError: '',

  frames: [] as FrameLog[],
  ttftMs: null as number | null,
  totalMs: null as number | null,
  lastTaskId: '-',
  totalTokens: null as number | null,
  streamStartPerf: 0,
}

function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;')
}

function getBffConfig(): BffClientConfig {
  return {
    basePath: '/bff/v1',
    bffToken: state.bffToken,
  }
}

function badgeClassForKind(kind: string): string {
  if (kind === 'ping') return 'badge badge-ping'
  if (kind === 'message' || kind === 'text_chunk') return 'badge badge-message'
  if (kind === 'message_end' || kind === 'workflow_finished') return 'badge badge-end'
  if (kind.startsWith('workflow_') || kind.startsWith('node_')) return 'badge badge-wf'
  if (kind === 'error') return 'badge badge-error'
  return 'badge'
}

function recordEnvelope(envelope: DifyPayloadEnvelope): void {
  const elapsedMs = Math.round(performance.now() - state.streamStartPerf)
  if (state.ttftMs === null && envelope.kind !== 'ping') {
    state.ttftMs = elapsedMs
  }

  const payload = envelope.payload
  if (payload && typeof payload.task_id === 'string' && payload.task_id) {
    state.lastTaskId = payload.task_id
  }
  const summary = payload
    ? JSON.stringify(payload).slice(0, 260)
    : envelope.frame.data || '(heartbeat no payload)'

  state.frames.push({
    seq: state.frames.length + 1,
    elapsedMs,
    frameEvent: envelope.frame.event,
    kind: envelope.kind,
    summary,
  })
}

async function refreshChatMetadata(): Promise<void> {
  try {
    const [params, convs] = await Promise.all([
      fetchChatParameters(getBffConfig()),
      listConversations(state.user, getBffConfig()),
    ])
    state.parameters = params
    state.conversations = convs
    state.chatError = ''
  } catch (err) {
    state.chatError = err instanceof Error ? err.message : String(err)
  }
  render()
}

async function loadConversationMessages(convId: string): Promise<void> {
  state.conversationId = convId
  localStorage.setItem(STORAGE_CONV_KEY, convId)
  if (!convId) {
    state.messages = []
    render()
    return
  }

  try {
    const history = await fetchConversationHistory(convId, state.user, getBffConfig())
    const entries: ChatEntry[] = []
    for (const item of history) {
      if (item.query) {
        entries.push({ role: 'user', content: item.query })
      }
      if (item.answer) {
        entries.push({ role: 'assistant', content: item.answer })
      }
    }
    state.messages = entries
    state.chatError = ''
  } catch (err) {
    state.chatError = err instanceof Error ? err.message : String(err)
  }
  render()
}

async function handleSendChat(presetQuery?: string): Promise<void> {
  const queryText = (presetQuery ?? state.chatInput).trim()
  if (!queryText || state.isChatStreaming) {
    return
  }

  state.chatInput = ''
  state.chatError = ''
  state.isChatStreaming = true
  state.activeChatTaskId = ''
  state.ttftMs = null
  state.totalMs = null
  state.totalTokens = null
  state.streamStartPerf = performance.now()
  state.chatAbort = new AbortController()

  state.messages.push({ role: 'user', content: queryText })
  const assistantIdx = state.messages.push({ role: 'assistant', content: '' }) - 1
  render()

  try {
    await streamChatflowMessage(
      {
        query: queryText,
        user: state.user,
        conversationId: state.conversationId,
      },
      (envelope) => {
        recordEnvelope(envelope)
        const payload = envelope.payload
        const currentAssistant = state.messages[assistantIdx]
        if (!payload || !currentAssistant) {
          render()
          return
        }

        if (typeof payload.task_id === 'string') {
          state.activeChatTaskId = payload.task_id
        }
        if (typeof payload.conversation_id === 'string' && payload.conversation_id) {
          if (state.conversationId !== payload.conversation_id) {
            state.conversationId = payload.conversation_id
            localStorage.setItem(STORAGE_CONV_KEY, payload.conversation_id)
          }
        }

        if (envelope.kind === 'message' || envelope.kind === 'agent_message') {
          const delta = typeof payload.answer === 'string' ? payload.answer : ''
          currentAssistant.content += delta
        } else if (envelope.kind === 'message_end') {
          const meta = payload.metadata as Record<string, unknown> | undefined
          const usage = meta?.usage as Record<string, unknown> | undefined
          if (typeof usage?.total_tokens === 'number') {
            state.totalTokens = usage.total_tokens
          }
          const resources = meta?.retriever_resources
          if (Array.isArray(resources)) {
            currentAssistant.citations = resources
              .map((item) => {
                const rec = item as Record<string, unknown>
                return typeof rec.document_name === 'string' ? rec.document_name : ''
              })
              .filter(Boolean)
          }
        } else if (envelope.kind === 'error') {
          state.chatError =
            typeof payload.message === 'string' ? payload.message : '流式生成返回 error 事件'
        }
        render()
      },
      state.chatAbort.signal,
      getBffConfig(),
    )

    state.totalMs = Math.round(performance.now() - state.streamStartPerf)
    const convs = await listConversations(state.user, getBffConfig()).catch(() => state.conversations)
    state.conversations = convs
  } catch (err) {
    if (!(err instanceof DOMException && err.name === 'AbortError')) {
      state.chatError = err instanceof Error ? err.message : String(err)
    }
  } finally {
    state.isChatStreaming = false
    state.chatAbort = null
    render()
  }
}

async function handleStopChat(): Promise<void> {
  const taskId = state.activeChatTaskId
  state.chatAbort?.abort()
  if (taskId) {
    await stopChatflowTask(taskId, state.user, getBffConfig()).catch(() => undefined)
  }
}

async function handleRunWorkflow(): Promise<void> {
  if (state.isWfRunning) {
    return
  }

  state.isWfRunning = true
  state.wfError = ''
  state.wfSteps = []
  state.wfOutputText = ''
  state.activeWfTaskId = ''
  state.ttftMs = null
  state.totalMs = null
  state.totalTokens = null
  state.streamStartPerf = performance.now()
  state.wfAbort = new AbortController()
  render()

  const inputs = {
    ticket_text: state.wfTicketText,
    priority_hint: state.wfPriorityHint,
  }

  try {
    if (state.wfMode === 'blocking') {
      const result = await runWorkflowBlocking({ inputs, user: state.user }, getBffConfig())
      state.totalMs = Math.round(performance.now() - state.streamStartPerf)
      state.ttftMs = state.totalMs
      state.wfOutputText = JSON.stringify(result, null, 2)
      const dataObj = result.data as Record<string, unknown> | undefined
      if (typeof dataObj?.total_tokens === 'number') {
        state.totalTokens = dataObj.total_tokens
      }
    } else {
      await streamWorkflowRun(
        { inputs, user: state.user },
        (envelope) => {
          recordEnvelope(envelope)
          const payload = envelope.payload
          if (!payload) {
            render()
            return
          }
          if (typeof payload.task_id === 'string') {
            state.activeWfTaskId = payload.task_id
          }
          const dataObj = payload.data as Record<string, unknown> | undefined
          if (envelope.kind === 'node_started' && dataObj) {
            state.wfSteps.push({
              nodeId: String(dataObj.node_id ?? ''),
              title: String(dataObj.title ?? 'Node'),
              nodeType: String(dataObj.node_type ?? ''),
              status: 'running',
            })
          } else if (envelope.kind === 'node_finished' && dataObj) {
            const nodeId = String(dataObj.node_id ?? '')
            const target = [...state.wfSteps].reverse().find((s) => s.nodeId === nodeId)
            if (target) {
              target.status = String(dataObj.status ?? 'succeeded')
              if (typeof dataObj.elapsed_time === 'number') {
                target.elapsedSec = dataObj.elapsed_time
              }
            }
          } else if (envelope.kind === 'workflow_finished' && dataObj) {
            state.wfOutputText = JSON.stringify(dataObj.outputs ?? dataObj, null, 2)
            if (typeof dataObj.total_tokens === 'number') {
              state.totalTokens = dataObj.total_tokens
            }
          } else if (envelope.kind === 'error') {
            state.wfError =
              typeof payload.message === 'string' ? payload.message : 'Workflow 运行报错'
          }
          render()
        },
        state.wfAbort.signal,
        getBffConfig(),
      )
      state.totalMs = Math.round(performance.now() - state.streamStartPerf)
    }
  } catch (err) {
    if (!(err instanceof DOMException && err.name === 'AbortError')) {
      state.wfError = err instanceof Error ? err.message : String(err)
    }
  } finally {
    state.isWfRunning = false
    state.wfAbort = null
    render()
  }
}

async function handleStopWorkflow(): Promise<void> {
  const taskId = state.activeWfTaskId
  state.wfAbort?.abort()
  if (taskId) {
    await stopWorkflowTask(taskId, state.user, getBffConfig()).catch(() => undefined)
  }
}

function renderChatflowPanel(): string {
  const convItems = state.conversations.length
    ? state.conversations
        .map(
          (conv) => `
          <div class="conv-item ${conv.id === state.conversationId ? 'active' : ''}" data-conv-id="${escapeHtml(conv.id)}">
            <span class="conv-name">${escapeHtml(conv.name || '未命名会话')}</span>
            <button class="conv-del" type="button" data-del-conv="${escapeHtml(conv.id)}" title="删除会话">✕</button>
          </div>`,
        )
        .join('')
    : '<div style="padding: 12px; font-size: 12px; color: var(--text-muted);">暂无历史会话</div>'

  const openingHtml =
    state.messages.length === 0
      ? `<div class="opening-box">
          <div>${escapeHtml(state.parameters.opening_statement || '已接入 Dify Chatflow BFF 流式通道，可输入问题或点击下方推荐问开始测试。')}</div>
          ${
            state.parameters.suggested_questions.length
              ? `<div class="suggested-chips">
                  ${state.parameters.suggested_questions
                    .map(
                      (q) =>
                        `<button type="button" class="chip-btn" data-suggest="${escapeHtml(q)}">${escapeHtml(q)}</button>`,
                    )
                    .join('')}
                </div>`
              : ''
          }
        </div>`
      : ''

  const msgsHtml = state.messages
    .map((m) => {
      const citationsHtml =
        m.citations && m.citations.length > 0
          ? `<div class="msg-citations">引用来源：${escapeHtml(Array.from(new Set(m.citations)).join(' · '))}</div>`
          : ''
      return `
        <div class="msg-row ${m.role}">
          <div class="msg-bubble">${escapeHtml(m.content || (state.isChatStreaming && m.role === 'assistant' ? '正在思考与流式接收…' : ''))}</div>
          ${citationsHtml}
        </div>`
    })
    .join('')

  const errBanner = state.chatError ? `<div class="error-banner">${escapeHtml(state.chatError)}</div>` : ''

  return `
    <div class="chat-layout">
      <aside class="conv-sidebar">
        <div class="sidebar-header">
          <button type="button" class="btn btn-primary" id="btn-new-conv" style="flex:1;">+ 新建对话</button>
          <button type="button" class="btn" id="btn-refresh-meta" title="同步会话与参数">↻</button>
        </div>
        <div class="conv-list">${convItems}</div>
      </aside>
      <div class="chat-main">
        <div class="chat-meta-bar">
          <span>conversation_id: <code>${escapeHtml(state.conversationId || '(新会话自动签发)')}</code></span>
          <span>模式：POST /bff/v1/chatflow/messages (SSE)</span>
        </div>
        ${errBanner}
        <div class="messages-scroll" id="messages-scroll">
          ${openingHtml}
          ${msgsHtml}
        </div>
        <div class="composer">
          <textarea id="chat-input" placeholder="输入问题测试 SSE 流式输出（Enter 发送，Shift+Enter 换行）" ${state.isChatStreaming ? 'disabled' : ''}>${escapeHtml(state.chatInput)}</textarea>
          ${
            state.isChatStreaming
              ? '<button type="button" class="btn btn-danger" id="btn-stop-chat">停止生成</button>'
              : '<button type="button" class="btn btn-primary" id="btn-send-chat">发送</button>'
          }
        </div>
      </div>
    </div>`
}

function renderWorkflowPanel(): string {
  const errBanner = state.wfError ? `<div class="error-banner">${escapeHtml(state.wfError)}</div>` : ''
  const stepsHtml = state.wfSteps.length
    ? `<div class="waterfall">
        ${state.wfSteps
          .map(
            (s) => `
          <div class="node-step">
            <span><strong>${escapeHtml(s.title)}</strong> <small style="color:var(--text-muted)">(${escapeHtml(s.nodeType || s.nodeId)})</small></span>
            <span class="badge ${s.status === 'succeeded' ? 'badge-end' : s.status === 'running' ? 'badge-message' : 'badge-error'}">
              ${escapeHtml(s.status)}${s.elapsedSec !== undefined ? ` · ${s.elapsedSec.toFixed(2)}s` : ''}
            </span>
          </div>`,
          )
          .join('')}
      </div>`
    : '<div style="font-size:12px; color:var(--text-muted);">选择 streaming 模式运行后将在此实时显示节点执行瀑布流。</div>'

  return `
    ${errBanner}
    <div class="workflow-body">
      <div>
        <label class="field-label" for="wf-ticket">工单原文 (inputs.ticket_text)</label>
        <textarea id="wf-ticket" class="wf-textarea">${escapeHtml(state.wfTicketText)}</textarea>
      </div>
      <div class="wf-row">
        <div>
          <label class="field-label" for="wf-priority">优先级提示 (inputs.priority_hint)</label>
          <select id="wf-priority" class="wf-select">
            <option value="P1" ${state.wfPriorityHint === 'P1' ? 'selected' : ''}>P1</option>
            <option value="P2" ${state.wfPriorityHint === 'P2' ? 'selected' : ''}>P2</option>
            <option value="P3" ${state.wfPriorityHint === 'P3' ? 'selected' : ''}>P3</option>
          </select>
        </div>
        <div>
          <label class="field-label" for="wf-mode">响应模式 (response_mode)</label>
          <select id="wf-mode" class="wf-select">
            <option value="streaming" ${state.wfMode === 'streaming' ? 'selected' : ''}>streaming (SSE 节点事件流)</option>
            <option value="blocking" ${state.wfMode === 'blocking' ? 'selected' : ''}>blocking (阻塞同步 JSON)</option>
          </select>
        </div>
        <div style="margin-top: 18px; display:flex; gap:8px;">
          ${
            state.isWfRunning
              ? '<button type="button" class="btn btn-danger" id="btn-stop-wf">停止运行</button>'
              : '<button type="button" class="btn btn-primary" id="btn-run-wf">运行工作流</button>'
          }
        </div>
      </div>
      <div>
        <div class="field-label">节点执行瀑布流</div>
        ${stepsHtml}
      </div>
      <div>
        <div class="field-label">Workflow 最终输出</div>
        <pre class="json-box">${escapeHtml(state.wfOutputText || '// 尚未运行')}</pre>
      </div>
    </div>`
}

function renderInspectorPanel(): string {
  const framesHtml = state.frames.length
    ? state.frames
        .slice()
        .reverse()
        .map(
          (f) => `
          <div class="frame-card">
            <div class="frame-head">
              <span><strong>#${f.seq}</strong> <span class="${badgeClassForKind(f.kind)}">${escapeHtml(f.kind)}</span></span>
              <span style="color:var(--text-muted);">+${f.elapsedMs} ms · sse:${escapeHtml(f.frameEvent)}</span>
            </div>
            <pre class="frame-raw">${escapeHtml(f.summary)}</pre>
          </div>`,
        )
        .join('')
    : '<div style="padding:16px; font-size:12px; color:var(--text-muted);">等待流式事件帧（将显示 event: ping 心跳、message、node_* 与结束指标）…</div>'

  return `
    <aside class="panel">
      <div class="inspector-header">
        <span>SSE 实时帧探针（ReadableStream）</span>
        <button type="button" class="btn" id="btn-clear-frames" style="padding:4px 10px; font-size:12px;">清空</button>
      </div>
      <div class="metrics-grid">
        <div class="metric-card">
          <div class="metric-label">首包 TTFT</div>
          <div class="metric-val">${state.ttftMs !== null ? `${state.ttftMs} ms` : '-'}</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">总耗时</div>
          <div class="metric-val">${state.totalMs !== null ? `${state.totalMs} ms` : '-'}</div>
        </div>
        <div class="metric-card">
          <div class="metric-label">总 Token / 帧数</div>
          <div class="metric-val">${state.totalTokens ?? '-'} / ${state.frames.length}</div>
        </div>
      </div>
      <div class="frame-list">${framesHtml}</div>
    </aside>`
}

function bindEvents(): void {
  rootEl.querySelectorAll<HTMLButtonElement>('[data-tab]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const target = btn.dataset.tab
      if (target === 'chatflow' || target === 'workflow') {
        state.activeTab = target
        render()
      }
    })
  })

  rootEl.querySelector<HTMLInputElement>('#input-user')?.addEventListener('change', (e) => {
    const val = (e.target as HTMLInputElement).value.trim() || 'nebulaops-web-demo'
    state.user = val
    localStorage.setItem(STORAGE_USER_KEY, val)
    void refreshChatMetadata()
  })

  rootEl.querySelector<HTMLInputElement>('#input-bff-token')?.addEventListener('input', (e) => {
    state.bffToken = (e.target as HTMLInputElement).value
  })

  rootEl.querySelector<HTMLButtonElement>('#btn-new-conv')?.addEventListener('click', () => {
    void loadConversationMessages('')
  })

  rootEl.querySelector<HTMLButtonElement>('#btn-refresh-meta')?.addEventListener('click', () => {
    void refreshChatMetadata()
  })

  rootEl.querySelectorAll<HTMLElement>('[data-conv-id]').forEach((el) => {
    el.addEventListener('click', (e) => {
      if ((e.target as HTMLElement).closest('[data-del-conv]')) {
        return
      }
      const id = el.dataset.convId || ''
      void loadConversationMessages(id)
    })
  })

  rootEl.querySelectorAll<HTMLButtonElement>('[data-del-conv]').forEach((btn) => {
    btn.addEventListener('click', async () => {
      const id = btn.dataset.delConv
      if (!id) return
      try {
        await deleteConversation(id, state.user, getBffConfig())
        if (state.conversationId === id) {
          state.conversationId = ''
          localStorage.removeItem(STORAGE_CONV_KEY)
          state.messages = []
        }
        await refreshChatMetadata()
      } catch (err) {
        state.chatError = err instanceof Error ? err.message : String(err)
        render()
      }
    })
  })

  rootEl.querySelectorAll<HTMLButtonElement>('[data-suggest]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const q = btn.dataset.suggest
      if (q) {
        void handleSendChat(q)
      }
    })
  })

  const chatInputEl = rootEl.querySelector<HTMLTextAreaElement>('#chat-input')
  if (chatInputEl) {
    chatInputEl.addEventListener('input', () => {
      state.chatInput = chatInputEl.value
    })
    chatInputEl.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault()
        void handleSendChat()
      }
    })
  }

  rootEl.querySelector<HTMLButtonElement>('#btn-send-chat')?.addEventListener('click', () => {
    void handleSendChat()
  })
  rootEl.querySelector<HTMLButtonElement>('#btn-stop-chat')?.addEventListener('click', () => {
    void handleStopChat()
  })

  rootEl.querySelector<HTMLTextAreaElement>('#wf-ticket')?.addEventListener('input', (e) => {
    state.wfTicketText = (e.target as HTMLTextAreaElement).value
  })
  rootEl.querySelector<HTMLSelectElement>('#wf-priority')?.addEventListener('change', (e) => {
    state.wfPriorityHint = (e.target as HTMLSelectElement).value
  })
  rootEl.querySelector<HTMLSelectElement>('#wf-mode')?.addEventListener('change', (e) => {
    const val = (e.target as HTMLSelectElement).value
    state.wfMode = val === 'blocking' ? 'blocking' : 'streaming'
  })
  rootEl.querySelector<HTMLButtonElement>('#btn-run-wf')?.addEventListener('click', () => {
    void handleRunWorkflow()
  })
  rootEl.querySelector<HTMLButtonElement>('#btn-stop-wf')?.addEventListener('click', () => {
    void handleStopWorkflow()
  })

  rootEl.querySelector<HTMLButtonElement>('#btn-clear-frames')?.addEventListener('click', () => {
    state.frames = []
    state.ttftMs = null
    state.totalMs = null
    state.totalTokens = null
    render()
  })

  const msgScroll = rootEl.querySelector<HTMLDivElement>('#messages-scroll')
  if (msgScroll) {
    msgScroll.scrollTop = msgScroll.scrollHeight
  }
}

function render(): void {
  rootEl.innerHTML = `
    <div class="app-shell">
      <header class="topbar">
        <div class="brand-group">
          <h1 class="brand-title">NebulaOps Service API 工作台</h1>
          <span class="arch-pill">Browser (零密钥) → BFF Proxy → Dify v1</span>
        </div>
        <div class="controls-group">
          <div class="tab-group">
            <button type="button" class="tab-btn ${state.activeTab === 'chatflow' ? 'active' : ''}" data-tab="chatflow">Chatflow 流式对话</button>
            <button type="button" class="tab-btn ${state.activeTab === 'workflow' ? 'active' : ''}" data-tab="workflow">Workflow 双模式</button>
          </div>
          <input id="input-user" class="compact-input" value="${escapeHtml(state.user)}" placeholder="user 标识" title="Dify 终端用户标识" />
          <input id="input-bff-token" class="compact-input" type="password" value="${escapeHtml(state.bffToken)}" placeholder="可选 X-BFF-Token" title="后端启用客户端鉴权时填写" />
        </div>
      </header>
      <main class="main-grid">
        <section class="panel">
          ${state.activeTab === 'chatflow' ? renderChatflowPanel() : renderWorkflowPanel()}
        </section>
        ${renderInspectorPanel()}
      </main>
    </div>`

  bindEvents()
}

render()
void refreshChatMetadata()
if (state.conversationId) {
  void loadConversationMessages(state.conversationId)
}
