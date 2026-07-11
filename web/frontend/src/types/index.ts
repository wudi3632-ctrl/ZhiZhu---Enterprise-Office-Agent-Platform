// 核心数据类型定义

export type Role = 'user' | 'assistant' | 'system'

export interface Message {
  id: string
  role: Role
  content: string
  agent?: string
  created_at: string
  error?: boolean
  attachments?: Attachment[]
  /** 流结束时快照的思考过程（仅 assistant 消息可能存在） */
  thoughts?: Thought[]
  /** 流结束时快照的任务列表（仅 assistant 消息可能存在） */
  tasks?: Task[]
}

export interface Attachment {
  filename: string
  path: string       // 后端返回的临时文件绝对路径
  size?: number
}

export interface Session {
  session_id: string
  created_at: string
  message_count: number
  title?: string
}

export type TaskStatus = 'pending' | 'in_progress' | 'completed'

export interface Task {
  id: string
  label: string
  status: TaskStatus
  index?: number
}

export interface Thought {
  agent: string
  content: string
  ts: string
}

export interface StreamEvent {
  type: string
  data: Record<string, any>
  timestamp: string
}

export type Theme = 'light' | 'dark'
