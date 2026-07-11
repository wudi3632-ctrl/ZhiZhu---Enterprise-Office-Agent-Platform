import { defineStore } from 'pinia'
import type { Message, Session, Thought, Task, Theme, StreamEvent, Attachment } from '@/types'
import { SessionsAPI } from '@/services/api'
import { streamChat } from '@/services/sse'
import { uid, deriveTitle } from '@/utils/format'
import router from '@/router'

interface ChatState {
  sessions: Session[]
  currentSessionId: string | null
  messages: Message[]
  isStreaming: boolean
  streamingMessageId: string | null
  thoughts: Thought[]
  tasks: Task[]
  activeAgent: string
  theme: Theme
  sidebarCollapsed: boolean
  abortController: AbortController | null
  error: string | null
  /** 发送序号：每次用户发送消息自增，用于触发列表强制滚到底部 */
  sendSeq: number
}

// 模块级内存缓存：session_id → messages[]（保留 thoughts/tasks 快照，
// 在不刷新页面的前提下，切回这个会话仍能看到完整思考过程）
const sessionMsgCache: Record<string, Message[]> = {}

// localStorage 标题持久化（前端独有，后端不存 title）
const TITLE_KEY = 'chat_titles'
function loadTitles(): Record<string, string> {
  try {
    return JSON.parse(localStorage.getItem(TITLE_KEY) || '{}')
  } catch {
    return {}
  }
}
function saveTitles(map: Record<string, string>) {
  try {
    localStorage.setItem(TITLE_KEY, JSON.stringify(map))
  } catch {
    /* quota 超限静默忽略 */
  }
}

export const useChatStore = defineStore('chat', {
  state: (): ChatState => ({
    sessions: [],
    currentSessionId: null,
    messages: [],
    isStreaming: false,
    streamingMessageId: null,
    thoughts: [],
    tasks: [],
    activeAgent: '',
    theme: 'dark',
    sidebarCollapsed: false,
    abortController: null,
    error: null,
    sendSeq: 0,
  }),

  getters: {
    currentSession: (s) => s.sessions.find((x) => x.session_id === s.currentSessionId) || null,
    hasMessages: (s) => s.messages.length > 0,
    lastUserMessage: (s) => {
      for (let i = s.messages.length - 1; i >= 0; i--) {
        if (s.messages[i].role === 'user') return s.messages[i]
      }
      return null
    },
  },

  actions: {
    // ===== 主题 =====
    initThemeFromStorage() {
      const saved = localStorage.getItem('theme') as Theme | null
      this.theme = saved ?? 'dark'
      this._applyThemeClass()
    },

    setTheme(t: Theme) {
      this.theme = t
      localStorage.setItem('theme', t)
      this._applyThemeClass()
    },

    toggleTheme() {
      this.setTheme(this.theme === 'dark' ? 'light' : 'dark')
    },

    _applyThemeClass() {
      const html = document.documentElement
      if (this.theme === 'dark') html.classList.add('dark')
      else html.classList.remove('dark')
    },

    toggleSidebar() {
      this.sidebarCollapsed = !this.sidebarCollapsed
    },

    // ===== 会话管理 =====
    async fetchSessions() {
      try {
        const list = await SessionsAPI.list()
        // 按 created_at 倒序
        const sorted = list
          .slice()
          .sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime())
        // 合并 localStorage 中的 title
        const titleMap = loadTitles()
        this.sessions = sorted.map((s) => ({
          ...s,
          title: titleMap[s.session_id] || s.title || '',
        }))
      } catch (e) {
        console.error('fetchSessions failed:', e)
      }
    },

    async createSession() {
      // 流式中新建对话：先中止当前流，避免旧流事件/绑定污染新会话
      if (this.isStreaming) this.stopStreaming()
      // 客户端先创建一个"新会话"占位，发送首条消息时后端会真正创建
      this.currentSessionId = null
      this.messages = []
      this.thoughts = []
      this.tasks = []
      this.activeAgent = ''
      router.push('/session/new')
    },

    async switchSession(id: string) {
      // tmp_ 前缀是乐观插入的临时会话（就是当前进行中的新对话），点它等于 no-op
      if (id === 'new' || id === this.currentSessionId || id.startsWith('tmp_')) return
      // 流式中切会话：先中止当前流，避免旧流事件/绑定污染新会话
      if (this.isStreaming) this.stopStreaming()
      this.currentSessionId = id
      // 优先用内存缓存（保留 thoughts/tasks 快照）
      if (sessionMsgCache[id]) {
        this.messages = sessionMsgCache[id].map((m) => ({ ...m }))
      } else {
        try {
          const detail = await SessionsAPI.get(id)
          // 后端存储的 messages 简陋：没有 thoughts/tasks 快照
          this.messages = (detail.messages || []).map((m) => ({
            id: uid('m_'),
            role: m.role as Message['role'],
            content: m.content,
            created_at: m.timestamp || detail.created_at,
          }))
        } catch (e) {
          console.error('switchSession failed:', e)
          this.error = '会话加载失败'
        }
      }
      this.thoughts = []
      this.tasks = []
      this.activeAgent = ''
      router.push(`/session/${id}`)
    },

    async deleteSession(id: string) {
      try {
        await SessionsAPI.remove(id)
        // 清理本地缓存与 title
        delete sessionMsgCache[id]
        const titleMap = loadTitles()
        delete titleMap[id]
        saveTitles(titleMap)
        this.sessions = this.sessions.filter((s) => s.session_id !== id)
        if (this.currentSessionId === id) {
          await this.createSession()
        }
      } catch (e) {
        console.error('deleteSession failed:', e)
      }
    },

    // ===== 发送消息 / 流式接收 =====
    async sendMessage(text: string, attachments: Attachment[] = []) {
      const trimmed = text.trim()
      if ((!trimmed && attachments.length === 0) || this.isStreaming) return

      // 新会话：乐观地在侧边栏插入一条临时会话 + 立刻生成标题，
      // 让用户发出首句话就能看到这条会话（不必等整段回复流结束）
      const isNewSession = this.currentSessionId === null
      let optimisticTempId: string | null = null
      if (isNewSession) {
        optimisticTempId = 'tmp_' + uid()
        this.sessions.unshift({
          session_id: optimisticTempId,
          created_at: new Date().toISOString(),
          message_count: 0,
          title: deriveTitle(trimmed),
        })
      }

      // 用户主动发送：通知滚动层强制回到底部（即使之前上滑浏览了历史）
      this.sendSeq++

      // 推入用户消息
      const userMsg: Message = {
        id: uid('m_'),
        role: 'user',
        content: trimmed,
        created_at: new Date().toISOString(),
        attachments: attachments.length > 0 ? attachments : undefined,
      }
      this.messages.push(userMsg)

      // 准备接收回复的占位 assistant 消息
      const assistantId = uid('a_')
      const assistantMsg: Message = {
        id: assistantId,
        role: 'assistant',
        content: '',
        created_at: new Date().toISOString(),
        agent: '',
      }
      this.messages.push(assistantMsg)
      this.streamingMessageId = assistantId
      this.isStreaming = true
      this.error = null
      this.thoughts = []
      this.tasks = []

      this.abortController = new AbortController()

      try {
        await streamChat({
          message: trimmed,
          sessionId: this.currentSessionId,
          attachments,
          signal: this.abortController.signal,
          onEvent: (ev) => this._handleEvent(ev),
        })
      } catch (e: any) {
        if (e?.name === 'AbortError') {
          // 用户主动停止，把已积累的内容定稿（不要丢弃）
          this._finalizeStreamingMessage()
        } else {
          this._pushError(e?.message ?? '未知错误')
        }
      } finally {
        // 把 thoughts/tasks 快照到 assistant 消息上，长期持久
        this._snapshotTransientToMessage()
        this.isStreaming = false
        this.streamingMessageId = null
        this.abortController = null

        // 若用户在流期间切到了别的会话（或新建了对话），本次发送的
        // 占位消息已不在当前界面——丢弃这次流的绑定/缓存，避免污染新会话，
        // 并清掉乐观插入的临时条目
        const stillInView = this.messages.some((m) => m.id === assistantId)
        if (!stillInView) {
          if (optimisticTempId) {
            this.sessions = this.sessions.filter((s) => s.session_id !== optimisticTempId)
          }
          return
        }

        // 流结束后刷新 sessions 列表，绑定可能新建的服务端 session
        // （fetchSessions 会用真实条目替换上面的乐观临时条目）
        await this._bindSessionAfterStream()
        // 兜底：若 fetchSessions 未替换掉临时条目（如网络失败），手动清掉
        if (optimisticTempId) {
          this.sessions = this.sessions.filter((s) => s.session_id !== optimisticTempId)
        }
        // 缓存当前 session 的 messages（含 thoughts/tasks 快照）
        if (this.currentSessionId) {
          sessionMsgCache[this.currentSessionId] = this.messages.map((m) => ({ ...m }))
        }
        // 延迟清空 live 思考/任务（让用户看到最终状态）
        setTimeout(() => this._resetTransient(), 3500)
      }
    },

    stopStreaming() {
      this.abortController?.abort()
    },

    async regenerateLast() {
      const last = this.lastUserMessage
      if (!last || this.isStreaming) return
      // 弹出最后的 assistant msg
      const lastIdx = this.messages.length - 1
      if (lastIdx >= 0 && this.messages[lastIdx].role === 'assistant') {
        this.messages.pop()
      }
      // 弹出最后的 user msg（sendMessage 会重新推入）
      if (this.messages.length && this.messages[this.messages.length - 1].role === 'user') {
        const popped = this.messages.pop()!
        await this.sendMessage(popped.content, popped.attachments || [])
      }
    },

    // ===== SSE 事件中央 reducer =====
    _handleEvent(ev: StreamEvent) {
      const { type, data } = ev

      switch (type) {
        case 'thought_start':
          this.isStreaming = true
          // 不暴露 supervisor 字样，统一显示为通用思考
          this.thoughts.unshift({
            agent: '',
            content: data.message || '正在分析…',
            ts: ev.timestamp,
          })
          break

        case 'agent_switch':
          // 不显示子 agent 角色，只作为流式活跃指示
          this.activeAgent = ''
          break

        case 'task_progress':
          this._upsertTask({
            id: data.id ?? data.task,
            label: data.task,
            status: 'in_progress',
          })
          break

        case 'task_complete':
          this._upsertTask({
            id: data.id ?? data.task,
            label: data.task,
            status: 'completed',
          })
          break

        case 'thought_content':
          if (this.thoughts.length > 0) {
            const last = this.thoughts[this.thoughts.length - 1]
            last.content += data.content
          } else {
            this.thoughts.push({
              agent: '',
              content: data.content,
              ts: ev.timestamp,
            })
          }
          break

        case 'final_chunk':
          // 流式块：增量拼接到当前 streaming 消息
          this._appendChunk(data.content || '')
          break

        case 'final':
          // 完整文本兜底（防止 chunk 丢失）；同时作为流结束信号
          this._finalizeWith(data.content || '')
          break

        case 'error':
          this._pushError(data.message || data.error || '处理失败')
          break

        default:
          // 未知事件忽略
          break
      }
    },

    _upsertTask(t: Task) {
      const idx = this.tasks.findIndex((x) => x.id === t.id)
      if (idx >= 0) {
        this.tasks[idx] = { ...this.tasks[idx], ...t }
      } else {
        this.tasks.push(t)
      }
    },

    _finalizeWith(content: string) {
      if (!this.streamingMessageId) return
      const msg = this.messages.find((m) => m.id === this.streamingMessageId)
      if (msg) {
        // 仅在 chunk 没拼够时用 final 的完整内容补齐；
        // 已通过 chunk 拼出来的情况下不动它（避免覆盖时整段刷新抖动）
        if (content && msg.content.length < content.length) {
          msg.content = content
        }
        msg.agent = this.activeAgent || msg.agent
      }
    },

    _appendChunk(chunk: string) {
      if (!this.streamingMessageId) return
      const msg = this.messages.find((m) => m.id === this.streamingMessageId)
      if (msg) {
        msg.content += chunk
      }
    },

    _snapshotTransientToMessage() {
      // 把 live 的 thoughts/tasks 快照到当前 streaming 的 assistant 消息上
      // 这样回复完成后、切换会话再切回来时，思考过程仍可见（折叠态）
      if (!this.streamingMessageId) return
      const msg = this.messages.find((m) => m.id === this.streamingMessageId)
      if (!msg) return
      msg.thoughts = this.thoughts.map((t) => ({ ...t }))
      msg.tasks = this.tasks.map((t) => ({ ...t }))
    },

    _finalizeStreamingMessage() {
      // AbortError 路径：保留已积累的 partial 内容
      if (!this.streamingMessageId) return
      const msg = this.messages.find((m) => m.id === this.streamingMessageId)
      if (msg && !msg.content.trim()) {
        msg.content = '_（已中止）_'
      }
    },

    _pushError(message: string) {
      this.error = message
      if (this.streamingMessageId) {
        const msg = this.messages.find((m) => m.id === this.streamingMessageId)
        if (msg) {
          msg.content = `**错误**：${message}`
          msg.error = true
        }
      }
    },

    _resetTransient() {
      // 任务保留 3.5s 后清空（除非新一轮开始）
      if (!this.isStreaming) {
        this.thoughts = []
        this.tasks = []
        this.activeAgent = ''
      }
    },

    async _bindSessionAfterStream() {
      // 后端不回传新 session_id，刷新列表后绑定最新一条
      const wasNew = this.currentSessionId === null
      await this.fetchSessions()
      if (wasNew && this.sessions.length > 0) {
        const newest = this.sessions[0]
        this.currentSessionId = newest.session_id
        // 给会话生成标题，并写入 localStorage 持久化
        if (this.messages[0]) {
          const title = deriveTitle(this.messages[0].content)
          newest.title = title
          const titleMap = loadTitles()
          titleMap[newest.session_id] = title
          saveTitles(titleMap)
        }
        // 静默更新 URL，不重新触发 switchSession
        router.replace(`/session/${newest.session_id}`)
      }
    },
  },
})
