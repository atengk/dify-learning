/**
 * 原生 TypeScript 增量 SSE 解析器单元测试（不依赖任何 DOM 或测试框架）。
 *
 * @author Ateng
 * @since 2026-12-11
 */

import assert from 'node:assert/strict'
import { describe, it } from 'node:test'

import { parseDifyPayload, parseSseBlock, parseSseStream, type SseFrame } from '../src/sse.ts'

function createChunkedStream(chunks: Uint8Array[]): ReadableStream<Uint8Array> {
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(chunk)
      }
      controller.close()
    },
  })
}

async function collectFrames(
  stream: ReadableStream<Uint8Array>,
  signal?: AbortSignal,
): Promise<SseFrame[]> {
  const frames: SseFrame[] = []
  for await (const frame of parseSseStream(stream, signal)) {
    frames.push(frame)
  }
  return frames
}

describe('parseSseBlock', () => {
  it('解析标准 ping 心跳帧与忽略注释行', () => {
    const ping = parseSseBlock(': keep-alive\nevent: ping')
    assert.deepEqual(ping, {
      event: 'ping',
      data: '',
      raw: ': keep-alive\nevent: ping',
    })

    assert.equal(parseSseBlock(': only comment'), null)
  })

  it('支持多行 data 字段与 id/retry 元字段拼接', () => {
    const frame = parseSseBlock('id: evt-1\nretry: 3000\ndata: {"part":1,\ndata: "text":"ok"}')
    assert.ok(frame)
    assert.equal(frame.event, 'message')
    assert.equal(frame.id, 'evt-1')
    assert.equal(frame.retry, 3000)
    assert.equal(frame.data, '{"part":1,\n"text":"ok"}')
  })
})

describe('parseSseStream', () => {
  it('正确合并跨 chunk 切分的 UTF-8 中文多字节字符与粘包帧', async () => {
    const encoder = new TextEncoder()
    const payloadText =
      'event: ping\n\n' +
      'data: {"event":"message","answer":"星云智算"}\n\n' +
      'data: {"event":"message_end","metadata":{"usage":{"total_tokens":18}}}\n\n'

    const rawBytes = encoder.encode(payloadText)
    // 故意按极小固定步长切分字节流，强制打断中文 UTF-8 序列与边界换行符
    const chunks: Uint8Array[] = []
    for (let i = 0; i < rawBytes.length; i += 5) {
      chunks.push(rawBytes.slice(i, i + 5))
    }

    const frames = await collectFrames(createChunkedStream(chunks))
    assert.equal(frames.length, 3)

    const env0 = parseDifyPayload(frames[0]!)
    const env1 = parseDifyPayload(frames[1]!)
    const env2 = parseDifyPayload(frames[2]!)

    assert.equal(env0.kind, 'ping')
    assert.equal(env0.payload, null)
    assert.equal(env1.kind, 'message')
    assert.equal(env1.payload?.answer, '星云智算')
    assert.equal(env2.kind, 'message_end')
  })

  it('正确处理跨块切分的 CRLF (\\r 与 \\n) 换行边界', async () => {
    const encoder = new TextEncoder()
    const chunks = [
      encoder.encode('data: {"event":"workflow_started"}\r'),
      encoder.encode('\n\r\ndata: {"event":"workflow_finished"}\r\n\r\n'),
    ]

    const frames = await collectFrames(createChunkedStream(chunks))
    assert.equal(frames.length, 2)
    assert.equal(parseDifyPayload(frames[0]!).kind, 'workflow_started')
    assert.equal(parseDifyPayload(frames[1]!).kind, 'workflow_finished')
  })

  it('能优雅识别 error 与 [DONE] 帧并在 AbortSignal 取消时安全退出', async () => {
    const encoder = new TextEncoder()
    const controller = new AbortController()
    let cancelCalled = false

    const stream = new ReadableStream<Uint8Array>({
      start(ctrl) {
        ctrl.enqueue(encoder.encode('data: {"event":"error","message":"限流拦截"}\n\n'))
        ctrl.enqueue(encoder.encode('data: [DONE]\n\n'))
      },
      cancel() {
        cancelCalled = true
      },
    })

    const received: string[] = []
    for await (const frame of parseSseStream(stream, controller.signal)) {
      const env = parseDifyPayload(frame)
      received.push(env.kind)
      if (env.kind === 'error') {
        controller.abort()
      }
    }

    assert.deepEqual(received, ['error'])
    assert.equal(cancelCalled, true)
  })
})
