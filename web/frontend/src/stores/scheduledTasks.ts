import { defineStore } from 'pinia'
import { ScheduledTasksAPI } from '@/services/api'
import type { ScheduledTask } from '@/services/api'

/** 全局视图切换：聊天 / 定时任务 */
export type AppView = 'chat' | 'tasks'

interface ScheduledTasksState {
  currentView: AppView
  tasks: ScheduledTask[]
  loading: boolean
  error: string | null
  /** 正在执行操作的 task_id（暂停/恢复/删除/触发），用于按钮 disable + spinner */
  pendingIds: number[]
  /** 最近一次手动触发的 task_id（前端高亮提示"已触发，结果稍后刷新"） */
  lastTriggeredId: number | null

  // ── 通知相关 ──
  /** 是否开启了桌面通知（持久化到 localStorage） */
  notificationsEnabled: boolean
  /** 已知的每个任务的上次执行时间，用于检测变化触发通知
   * key=task_id, value=last_run_at（ISO 字符串） */
  knownLastRunAt: Record<number, string>
  /** 通知点击后要自动展开的 task_id */
  focusTaskId: number | null
}

const NOTIF_KEY = 'scheduled_tasks_notifications_enabled'

export const useScheduledTasksStore = defineStore('scheduledTasks', {
  state: (): ScheduledTasksState => ({
    currentView: 'chat',
    tasks: [],
    loading: false,
    error: null,
    pendingIds: [],
    lastTriggeredId: null,
    notificationsEnabled: false,
    knownLastRunAt: {},
    focusTaskId: null,
  }),

  getters: {
    activeCount: (s) => s.tasks.filter((t) => t.status === 'active').length,
    getById: (s) => (id: number) => s.tasks.find((t) => t.task_id === id) || null,
  },

  actions: {
    setView(v: AppView) {
      this.currentView = v
    },

    async fetchAll() {
      this.loading = true
      this.error = null
      try {
        this.tasks = await ScheduledTasksAPI.list()
      } catch (e: any) {
        console.error('fetchAll scheduled tasks failed:', e)
        this.error = e?.message ?? '加载失败'
      } finally {
        this.loading = false
      }
    },

    /** 拉取单个任务的最新状态（手动触发后刷新） */
    async refreshOne(id: number) {
      try {
        const updated = await ScheduledTasksAPI.get(id)
        const idx = this.tasks.findIndex((t) => t.task_id === id)
        if (idx >= 0) {
          this.tasks[idx] = updated
        } else {
          // 不在列表里（被删除又重新触发？），插到最前
          this.tasks.unshift(updated)
        }
      } catch (e) {
        console.error('refreshOne failed:', e)
      }
    },

    async pause(id: number) {
      this._markPending(id, true)
      try {
        await ScheduledTasksAPI.pause(id)
        await this.refreshOne(id)
      } catch (e: any) {
        this.error = e?.response?.data?.detail ?? '暂停失败'
      } finally {
        this._markPending(id, false)
      }
    },

    async resume(id: number) {
      this._markPending(id, true)
      try {
        await ScheduledTasksAPI.resume(id)
        await this.refreshOne(id)
      } catch (e: any) {
        this.error = e?.response?.data?.detail ?? '恢复失败'
      } finally {
        this._markPending(id, false)
      }
    },

    async remove(id: number) {
      this._markPending(id, true)
      try {
        await ScheduledTasksAPI.remove(id)
        // 软删除：从列表里移除即可（后端 status=deleted 不再返回）
        this.tasks = this.tasks.filter((t) => t.task_id !== id)
      } catch (e: any) {
        this.error = e?.response?.data?.detail ?? '删除失败'
      } finally {
        this._markPending(id, false)
      }
    },

    /** 手动触发：立即返回，前端轮询直到完成（任务可能跑几分钟）。
     *  完成后立即弹通知 + 刷新基线，不必等 30s 全局轮询。 */
    async runNow(id: number) {
      this._markPending(id, true)
      // 记录触发前的 last_run_at，用来判断"本次新完成"
      // （last_result 可能是历史值，不能用它判断）
      const prevLastRun = this.getById(id)?.last_run_at ?? null
      const startedAt = Date.now()
      // 任务（supervisor_graph）可能跑几分钟，轮询上限 5 分钟
      const MAX_MS = 5 * 60 * 1000
      try {
        await ScheduledTasksAPI.run(id)
        this.lastTriggeredId = id
        let delay = 3000
        while (Date.now() - startedAt < MAX_MS) {
          await new Promise((r) => setTimeout(r, delay))
          await this.refreshOne(id)
          const t = this.getById(id)
          // last_run_at 变化 = 后端刚跑完（_execute_tasks 完成时才写 last_run_at）
          if (t && t.last_run_at && t.last_run_at !== prevLastRun) {
            // 立即弹通知（若开启），并更新基线避免全局轮询重复弹
            if (this.notificationsEnabled) {
              this._showNotification(t)
            }
            this.knownLastRunAt[id] = t.last_run_at
            break
          }
          // 指数退避，上限 15s（任务慢，前期密集查没意义）
          delay = Math.min(Math.round(delay * 1.5), 15000)
        }
      } catch (e: any) {
        this.error = e?.response?.data?.detail ?? '触发失败'
      } finally {
        this._markPending(id, false)
      }
    },

    isPending(id: number): boolean {
      return this.pendingIds.includes(id)
    },

    _markPending(id: number, on: boolean) {
      if (on) {
        if (!this.pendingIds.includes(id)) this.pendingIds.push(id)
      } else {
        this.pendingIds = this.pendingIds.filter((x) => x !== id)
      }
    },

    // ── 桌面通知 ──

    /** 从 localStorage 恢复通知开关状态（App.vue onMounted 调一次） */
    initNotificationsFromStorage() {
      try {
        this.notificationsEnabled = localStorage.getItem(NOTIF_KEY) === 'true'
      } catch {
        this.notificationsEnabled = false
      }
      // 浏览器禁用通知时强制关掉（防止 state 显示"开"但实际发不出）
      if (typeof Notification !== 'undefined' && Notification.permission !== 'granted') {
        this.notificationsEnabled = false
      }
    },

    /** 开启桌面通知：调浏览器 API 请求权限，授权成功后持久化开关 */
    async enableNotifications(): Promise<boolean> {
      if (typeof Notification === 'undefined') {
        alert('当前浏览器不支持桌面通知')
        return false
      }
      if (Notification.permission === 'granted') {
        this.notificationsEnabled = true
        this._persistNotifFlag(true)
        return true
      }
      if (Notification.permission === 'denied') {
        alert('通知权限已被浏览器拒绝，请在浏览器设置里手动开启')
        return false
      }
      // permission === 'default'，请求用户授权
      const perm = await Notification.requestPermission()
      if (perm === 'granted') {
        this.notificationsEnabled = true
        this._persistNotifFlag(true)
        return true
      }
      return false
    },

    /** 关闭通知（仅前端停止弹，权限不撤回——浏览器没 API 撤回权限） */
    disableNotifications() {
      this.notificationsEnabled = false
      this._persistNotifFlag(false)
    },

    _persistNotifFlag(on: boolean) {
      try {
        localStorage.setItem(NOTIF_KEY, on ? 'true' : 'false')
      } catch {
        /* quota 超限静默忽略 */
      }
    },

    /**
     * 全局轮询：静默拉一次任务列表，对比 knownLastRunAt 找新执行完的任务，
     * 弹桌面通知。即使人在 chat 视图也会跑（由 App.vue 启动）。
     *
     * 第一次调用时不弹通知（只是初始化 knownLastRunAt），避免应用刚启动时把
     * 历史上所有已执行的任务都弹一遍。
     */
    async pollForCompletedTasks() {
      let freshTasks: ScheduledTask[] = []
      try {
        freshTasks = await ScheduledTasksAPI.list()
      } catch {
        return // 网络错误静默忽略，等下个 tick
      }

      // 第一次跑：只初始化基线，不弹通知
      const isFirstRun = Object.keys(this.knownLastRunAt).length === 0
      const previousTasks = this.tasks
      this.tasks = freshTasks

      if (!this.notificationsEnabled || isFirstRun) {
        // 仅更新基线
        for (const t of freshTasks) {
          if (t.last_run_at) this.knownLastRunAt[t.task_id] = t.last_run_at
        }
        return
      }

      // 找新完成的任务：last_run_at 变化 或 last_result 变化
      const newlyCompleted: ScheduledTask[] = []
      for (const t of freshTasks) {
        if (!t.last_run_at) continue
        const prev = this.knownLastRunAt[t.task_id]
        if (prev !== t.last_run_at) {
          newlyCompleted.push(t)
          this.knownLastRunAt[t.task_id] = t.last_run_at
        }
      }

      if (newlyCompleted.length === 0) return

      // 弹通知（如果有多条，逐条弹；浏览器会自动排队）
      for (const t of newlyCompleted) {
        this._showNotification(t)
      }
    },

    _showNotification(task: ScheduledTask) {
      if (typeof Notification === 'undefined' || Notification.permission !== 'granted') return
      const body = (task.last_result || '(无结果)')
        .replace(/[#*`>\-]/g, '')
        .replace(/\s+/g, ' ')
        .trim()
        .slice(0, 80)
      const n = new Notification(`✅ 定时任务完成: ${task.task_name}`, {
        body: body || '(无结果)',
        tag: `task-${task.task_id}`,
        // renotify: false,  // 同 tag 不重新提示
        // silent: false,
      })
      // 点击通知 → 切到任务视图 + 自动展开该任务
      n.onclick = () => {
        window.focus() // 把浏览器窗口激活
        this.focusTaskId = task.task_id
        this.setView('tasks')
        n.close()
      }
    },
  },
})
