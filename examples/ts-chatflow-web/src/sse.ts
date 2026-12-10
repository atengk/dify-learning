/**
 * 无 DOM 依赖的原生 ReadableStream 增量 SSE 分片解析器与 Dify 事件识别器。
 *
 * @author Ateng
 * @since 2026-12-11
 */

export interface SseFrame {
  /** 事件名称，省略 `event:` 行时按 WHATWG SSE 规范默认取 `"message"` */
  event: string
  /** 合并多行 `data:` 字段后的载荷正文 */
  data: string
  /** 可选服务端事件 ID */
  id?: string
  /** 可选重连间隔（毫秒） */
  retry?: number
  /** 原始帧块文本（便于探针展示） */
  raw: string
}

export interface DifyPayloadEnvelope {
  /** 原始 SSE 帧结构 */
  frame: SseFrame
  /** 归一化后的事件分类（如 ping / message / message_end / workflow_finished / error） */
  kind: string
  /** 解析后的 JSON 对象；心跳帧或非 JSON 帧时为 null */
  payload: Record<string, unknown> | null
}

/**
 * 将单个以空行分隔的 SSE 文本块解析为结构化 `SseFrame`。
 *
 * @param block 不含尾部 `\n\n` 的原始事件文本块
 * @returns 解析出的事件帧；若仅包含注释或全空行则返回 `null`
 */
export function parseSseBlock(block: string): SseFrame | null {
  const lines = block.split('\n')
  let eventName = 'message'
  let hasExplicitField = false
  const dataLines: string[] = []
  let eventId: string | undefined
  let retryMs: number | undefined

  for (const line of lines) {
    if (!line || line.startsWith(':')) {
      continue
    }

    const colonIdx = line.indexOf(':')
    const field = colonIdx === -1 ? line : line.slice(0, colonIdx)
    let value = colonIdx === -1 ? '' : line.slice(colonIdx + 1)
    if (value.startsWith(' ')) {
      value = value.slice(1)
    }

    if (field === 'event') {
      eventName = value || 'message'
      hasExplicitField = true
    } else if (field === 'data') {
      dataLines.push(value)
      hasExplicitField = true
    } else if (field === 'id') {
      if (!value.includes('\0')) {
        eventId = value
        hasExplicitField = true
      }
    } else if (field === 'retry') {
      const parsedRetry = Number.parseInt(value, 10)
      if (/^\d+$/.test(value) && Number.isFinite(parsedRetry)) {
        retryMs = parsedRetry
        hasExplicitField = true
      }
    }
  }

  if (!hasExplicitField) {
    return null
  }

  const frame: SseFrame = {
    event: eventName,
    data: dataLines.join('\n'),
    raw: block,
  }
  if (eventId !== undefined) {
    frame.id = eventId
  }
  if (retryMs !== undefined) {
    frame.retry = retryMs
  }
  return frame
}

/**
 * 增量读取二进制流并按标准 SSE 帧边界吐出解析后的 `SseFrame`。
 *
 * 支持处理跨 chunk 的 UTF-8 多字节字符、`\r\n` 跨块拆行、多行 `data:` 拼接及 `AbortSignal` 取消。
 *
 * @param stream `fetch` 响应体 `ReadableStream<Uint8Array>`
 * @param signal 可选取消信号，触发后安全释放流锁并退出迭代
 */
export async function* parseSseStream(
  stream: ReadableStream<Uint8Array>,
  signal?: AbortSignal,
): AsyncGenerator<SseFrame, void, void> {
  const reader = stream.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''
  let wasAborted = false

  const handleAbort = () => {
    wasAborted = true
    void reader.cancel().catch(() => undefined)
  }

  if (signal) {
    if (signal.aborted) {
      handleAbort()
      reader.releaseLock()
      return
    }
    signal.addEventListener('abort', handleAbort, { once: true })
  }

  try {
    while (true) {
      if (signal?.aborted) {
        wasAborted = true
        break
      }

      const { value, done } = await reader.read()
      if (done) {
        buffer += decoder.decode()
        break
      }

      if (value) {
        buffer += decoder.decode(value, { stream: true })
      }

      // 避免单独留在块尾的 `\r` 提前转成 `\n` 而与下一块起始 `\n` 误判为空行边界
      let trailingCr = ''
      if (buffer.endsWith('\r')) {
        trailingCr = '\r'
        buffer = buffer.slice(0, -1)
      }

      buffer = buffer.replace(/\r\n/g, '\n').replace(/\r/g, '\n')

      let boundaryIdx = buffer.indexOf('\n\n')
      while (boundaryIdx !== -1) {
        const block = buffer.slice(0, boundaryIdx)
        buffer = buffer.slice(boundaryIdx + 2)
        const frame = parseSseBlock(block)
        if (frame) {
          yield frame
        }
        boundaryIdx = buffer.indexOf('\n\n')
      }

      buffer += trailingCr
    }

    if (!wasAborted && buffer.length > 0) {
      const normalizedTail = buffer.replace(/\r\n/g, '\n').replace(/\r/g, '\n')
      const blocks = normalizedTail.split('\n\n')
      for (const tailBlock of blocks) {
        if (!tailBlock.trim()) {
          continue
        }
        const frame = parseSseBlock(tailBlock)
        if (frame) {
          yield frame
        }
      }
    }
  } finally {
    if (signal) {
      signal.removeEventListener('abort', handleAbort)
    }
    if (wasAborted) {
      await reader.cancel().catch(() => undefined)
    }
    reader.releaseLock()
  }
}

/**
 * 将通用 `SseFrame` 识别为强语义的 Dify 事件信封对象。
 *
 * @param frame 解析后的原始 SSE 帧
 */
export function parseDifyPayload(frame: SseFrame): DifyPayloadEnvelope {
  const trimmed = frame.data.trim()
  if (!trimmed) {
    return {
      frame,
      kind: frame.event || 'empty',
      payload: null,
    }
  }

  if (trimmed === '[DONE]') {
    return {
      frame,
      kind: 'done',
      payload: null,
    }
  }

  try {
    const parsed: unknown = JSON.parse(trimmed)
    if (parsed !== null && typeof parsed === 'object' && !Array.isArray(parsed)) {
      const record = parsed as Record<string, unknown>
      const eventField = typeof record.event === 'string' && record.event.trim()
        ? record.event.trim()
        : frame.event
      return {
        frame,
        kind: eventField || 'message',
        payload: record,
      }
    }
  } catch {
    // 非 JSON 载荷按原始文本降级透传，不中断流式界面渲染
  }

  return {
    frame,
    kind: frame.event === 'message' ? 'raw' : frame.event,
    payload: null,
  }
}
