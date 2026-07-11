import type { StreamEvent, Attachment } from '@/types'
import { API_BASE } from './api'

/**
 * SSE 流式对话客户端。
 *
 * 后端：POST /api/chat/stream，body = { message, session_id?, attachments? }
 * 响应：text/event-stream，帧格式 `data: {json}\n\n`
 *
 * 因为原生 EventSource 只支持 GET，这里用 fetch + ReadableStream 实现 POST SSE。
 */
export async function streamChat(opts: {
  message: string
  sessionId: string | null
  attachments?: Attachment[]
  signal: AbortSignal
  onEvent: (event: StreamEvent) => void
}): Promise<void> {
  const { message, sessionId, attachments, signal, onEvent } = opts

  const res = await fetch(`${API_BASE}/api/chat/stream`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
    },
    body: JSON.stringify({
      message,
      session_id: sessionId ?? undefined,
      attachments: attachments && attachments.length > 0 ? attachments : undefined,
    }),
    signal,
  })

  if (!res.ok || !res.body) {
    throw new Error(`HTTP ${res.status}: ${res.statusText}`)
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder('utf-8')
  let buffer = ''

  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) break

      // stream:true 防止多字节字符（如中文）在 chunk 边界被截断
      buffer += decoder.decode(value, { stream: true })

      // SSE 帧分隔符：sse-starlette / 标准用 \r\n\r\n（CRLF），部分实现用 \n\n（LF）。
      // 两种都要兼容——否则任一方换了实现，前端就解析不出帧。
      // 持续切出 buffer 里所有完整帧（一个 chunk 可能含多个帧）。
      while (true) {
        const crlf = buffer.indexOf('\r\n\r\n')
        const lf = buffer.indexOf('\n\n')
        let sep: number
        let sepLen: number
        if (crlf >= 0 && (lf < 0 || crlf <= lf)) {
          sep = crlf
          sepLen = 4
        } else if (lf >= 0) {
          sep = lf
          sepLen = 2
        } else {
          break // buffer 里暂无完整帧，等下一次 read
        }

        const frame = buffer.slice(0, sep)
        buffer = buffer.slice(sep + sepLen)

        // 单帧内可能有多行（行分隔同样兼容 \r\n 与 \n），只关心 data: 前缀的行
        const dataLines = frame
          .split(/\r?\n/)
          .filter((l) => l.startsWith('data:'))
          .map((l) => l.slice(5).trimStart())

        if (dataLines.length === 0) continue

        try {
          const event = JSON.parse(dataLines.join('\n')) as StreamEvent
          onEvent(event)
        } catch {
          // 忽略解析错误的帧，不中断流
        }
      }
    }
    // flush decoder（处理尾部不完整的多字节字符）
    buffer += decoder.decode()
  } finally {
    try {
      reader.releaseLock()
    } catch {
      /* 已释放则忽略 */
    }
  }
}
