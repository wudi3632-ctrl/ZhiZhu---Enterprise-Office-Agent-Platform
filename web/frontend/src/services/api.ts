import axios from 'axios'
import type { Attachment } from '@/types'

// 切换后端：只需改这一行（或 .env 的 VITE_API_BASE）
// 开发期为空字符串（走 Vite 代理），生产期指向实际地址
export const API_BASE = import.meta.env.VITE_API_BASE ?? ''

export const http = axios.create({
  baseURL: `${API_BASE}/api`,
  timeout: 15000,
})

export interface SessionListItem {
  session_id: string
  created_at: string
  message_count: number
  /** 后端可能不返回，前端用 localStorage 维护 */
  title?: string
}

export interface SessionDetail extends SessionListItem {
  messages: Array<{ role: string; content: string; timestamp: string }>
  state: {
    tasks: string[]
    finished_tasks: string[]
    next_agent: string
  }
}

export const SessionsAPI = {
  list: () =>
    http.get<{ sessions: SessionListItem[] }>('/sessions').then((r) => r.data.sessions),

  get: (id: string) =>
    http.get<SessionDetail>(`/sessions/${id}`).then((r) => r.data),

  remove: (id: string) => http.delete(`/sessions/${id}`).then((r) => r.data),
}

export const HealthAPI = {
  check: () => http.get('/health').then((r) => r.data),
}

// 文件上传：multipart/form-data，后端保存到 uploads/ 临时目录并返回路径
// 后端会有后台线程按 TTL 自动清理（默认 1 小时）
export const UploadAPI = {
  upload: async (files: File[]): Promise<Attachment[]> => {
    if (files.length === 0) return []
    const form = new FormData()
    for (const f of files) {
      form.append('files', f, f.name)
    }
    const res = await axios.post<{ files: Attachment[] }>(
      `${API_BASE}/api/upload`,
      form,
      { headers: { 'Content-Type': 'multipart/form-data' }, timeout: 60000 },
    )
    return res.data.files
  },
}

// ── 定时任务 ──
// 数据存 agents/data/scheduler.db，和 Tool_Agent 的 LLM 工具共享同一张表
export type ScheduledTaskStatus = 'active' | 'paused' | 'deleted'

export interface ScheduledTask {
  task_id: number
  task_name: string
  cron_expression: string
  status: ScheduledTaskStatus
  created_at: string
  last_run_at: string | null
  last_result: string | null
}

export const ScheduledTasksAPI = {
  list: () =>
    http.get<{ tasks: ScheduledTask[] }>('/scheduled-tasks').then((r) => r.data.tasks),

  get: (id: number) =>
    http.get<ScheduledTask>(`/scheduled-tasks/${id}`).then((r) => r.data),

  pause: (id: number) =>
    http.post(`/scheduled-tasks/${id}/pause`).then((r) => r.data),

  resume: (id: number) =>
    http.post(`/scheduled-tasks/${id}/resume`).then((r) => r.data),

  remove: (id: number) =>
    http.delete(`/scheduled-tasks/${id}`).then((r) => r.data),

  run: (id: number) =>
    http.post(`/scheduled-tasks/${id}/run`).then((r) => r.data),
}
