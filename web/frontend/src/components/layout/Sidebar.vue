<script setup lang="ts">
import { computed } from 'vue'
import { useChatStore } from '@/stores/chat'
import { useScheduledTasksStore } from '@/stores/scheduledTasks'
import { relativeTime } from '@/utils/format'
import BrandLogo from '@/components/common/BrandLogo.vue'

const chat = useChatStore()
const tasksStore = useScheduledTasksStore()

const collapsed = computed(() => chat.sidebarCollapsed)
const sessions = computed(() => chat.sessions)

function newChat() {
  // 点新对话时同时切回 chat 视图（避免任务视图挡住对话）
  tasksStore.setView('chat')
  chat.createSession()
}

/** 切到定时任务视图；streaming 中禁止切换（会丢消息流） */
function openTasks() {
  if (chat.isStreaming) return
  tasksStore.setView('tasks')
}

async function selectSession(id: string) {
  // 选会话时也切回 chat 视图
  tasksStore.setView('chat')
  await chat.switchSession(id)
}

async function removeSession(id: string, ev: Event) {
  ev.stopPropagation()
  if (confirm('删除这个会话？')) {
    await chat.deleteSession(id)
  }
}

function toggleTheme() {
  chat.toggleTheme()
}

async function toggleNotifications() {
  if (tasksStore.notificationsEnabled) {
    tasksStore.disableNotifications()
  } else {
    const ok = await tasksStore.enableNotifications()
    if (ok && !collapsed.value) {
      // 给个即时反馈（避免用户怀疑没生效）
      // 不用 alert，直接靠按钮高亮态指示
    }
  }
}

function expand() {
  if (collapsed.value) chat.toggleSidebar()
}
</script>

<template>
  <aside
    class="flex flex-col bg-bg-sidebar border-r border-border-subtle transition-all duration-300 ease-out"
    :class="collapsed ? 'w-[60px]' : 'w-[300px]'"
  >
    <!-- Logo / 折叠按钮 -->
    <div class="flex items-center gap-2 px-3 py-3" :class="collapsed ? 'justify-center' : ''">
      <button
        class="p-1.5 rounded-md hover:bg-bg-hover transition-colors shrink-0"
        @click="chat.toggleSidebar()"
        title="折叠/展开"
      >
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <line x1="3" y1="6" x2="21" y2="6" />
          <line x1="3" y1="12" x2="21" y2="12" />
          <line x1="3" y1="18" x2="21" y2="18" />
        </svg>
      </button>
      <BrandLogo v-if="!collapsed" :size="28" show-tagline />
    </div>

    <!-- 新建对话 -->
    <div class="px-2 pb-2" :class="collapsed ? 'flex justify-center' : ''">
      <button
        class="flex items-center gap-2 w-full px-3 py-2 rounded-md border border-border-subtle hover:bg-bg-hover transition-colors text-sm font-medium"
        :class="collapsed ? 'justify-center px-0' : ''"
        @click="newChat"
        :title="collapsed ? '新对话' : ''"
      >
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <path d="M12 5v14M5 12h14" />
        </svg>
        <span v-if="!collapsed">新对话</span>
      </button>
    </div>

    <!-- 会话列表 -->
    <div class="flex-1 overflow-y-auto px-2 py-1" @click.self="expand">
      <div
        v-for="s in sessions"
        :key="s.session_id"
        class="group relative flex items-center gap-2 px-3 py-2 rounded-md cursor-pointer text-sm transition-colors"
        :class="
          s.session_id === chat.currentSessionId
            ? 'bg-bg-hover text-text-primary'
            : 'text-text-secondary hover:bg-bg-hover hover:text-text-primary'
        "
        @click="selectSession(s.session_id)"
        :title="collapsed ? s.title || s.session_id.slice(0, 8) : ''"
      >
        <svg v-if="collapsed" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" class="shrink-0">
          <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
        </svg>
        <div v-if="!collapsed" class="flex-1 min-w-0">
          <div class="truncate">{{ s.title || s.session_id.slice(0, 8) }}</div>
          <div class="text-[11px] text-text-tertiary">{{ relativeTime(s.created_at) }}</div>
        </div>
        <button
          v-if="!collapsed"
          class="opacity-0 group-hover:opacity-100 transition-opacity p-1 rounded hover:bg-bg-primary"
          @click="removeSession(s.session_id, $event)"
          title="删除"
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <polyline points="3 6 5 6 21 6" />
            <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" />
          </svg>
        </button>
      </div>

      <div v-if="!collapsed && sessions.length === 0" class="px-3 py-6 text-center text-text-tertiary text-xs">
        暂无历史对话
      </div>
    </div>

    <!-- 底部 -->
    <div class="border-t border-border-subtle p-2" :class="collapsed ? 'flex flex-col items-center gap-1' : ''">
      <!-- 定时任务入口（与主题切换并排，streaming 中置灰） -->
      <button
        class="flex items-center gap-2 w-full px-3 py-2 rounded-md transition-colors text-sm"
        :class="[
          collapsed ? 'justify-center px-0' : '',
          tasksStore.currentView === 'tasks'
            ? 'bg-bg-hover text-accent'
            : 'text-text-secondary hover:bg-bg-hover',
          chat.isStreaming ? 'opacity-50 cursor-not-allowed' : '',
        ]"
        :disabled="chat.isStreaming"
        @click="openTasks"
        :title="chat.isStreaming ? '智助回答中，暂不可切换' : (collapsed ? '定时任务' : '')"
      >
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <circle cx="12" cy="12" r="9" />
          <polyline points="12 7 12 12 15 14" />
        </svg>
        <span v-if="!collapsed">定时任务</span>
        <span
          v-if="!collapsed && tasksStore.activeCount > 0"
          class="ml-auto text-[10px] text-text-tertiary px-1.5 py-0.5 rounded-full bg-bg-primary"
        >
          {{ tasksStore.activeCount }}
        </span>
      </button>

      <!-- 桌面通知开关（与定时任务/主题切换并排） -->
      <button
        class="flex items-center gap-2 w-full px-3 py-2 rounded-md transition-colors text-sm"
        :class="[
          collapsed ? 'justify-center px-0' : '',
          tasksStore.notificationsEnabled
            ? 'text-accent bg-accent/10 hover:bg-accent/15'
            : 'text-text-secondary hover:bg-bg-hover',
        ]"
        @click="toggleNotifications"
        :title="tasksStore.notificationsEnabled ? '桌面通知已开启，点击关闭' : (collapsed ? '开启通知' : '')"
      >
        <!-- 开启：带活动指示的铃铛 -->
        <svg v-if="tasksStore.notificationsEnabled" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9" />
          <path d="M13.73 21a2 2 0 0 1-3.46 0" />
          <circle cx="18" cy="5" r="2" fill="currentColor" stroke="none" />
        </svg>
        <!-- 关闭：带斜杠的铃铛 -->
        <svg v-else width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <path d="M13.73 21a2 2 0 0 1-3.46 0" />
          <path d="M18.63 13A17.89 17.89 0 0 1 18 8" />
          <path d="M6.26 6.26A5.86 5.86 0 0 0 6 8c0 7-3 9-3 9h14" />
          <path d="M18 8a6 6 0 0 0-9.33-5" />
          <line x1="1" y1="1" x2="23" y2="23" />
        </svg>
        <span v-if="!collapsed">通知</span>
      </button>

      <button
        class="flex items-center gap-2 w-full px-3 py-2 rounded-md hover:bg-bg-hover transition-colors text-sm text-text-secondary"
        :class="collapsed ? 'justify-center px-0' : ''"
        @click="toggleTheme"
        :title="chat.theme === 'dark' ? '切换到亮色' : '切换到暗色'"
      >
        <svg v-if="chat.theme === 'dark'" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <circle cx="12" cy="12" r="5" />
          <line x1="12" y1="1" x2="12" y2="3" />
          <line x1="12" y1="21" x2="12" y2="23" />
          <line x1="4.22" y1="4.22" x2="5.64" y2="5.64" />
          <line x1="18.36" y1="18.36" x2="19.78" y2="19.78" />
          <line x1="1" y1="12" x2="3" y2="12" />
          <line x1="21" y1="12" x2="23" y2="12" />
          <line x1="4.22" y1="19.78" x2="5.64" y2="18.36" />
          <line x1="18.36" y1="5.64" x2="19.78" y2="4.22" />
        </svg>
        <svg v-else width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" />
        </svg>
        <span v-if="!collapsed">{{ chat.theme === 'dark' ? '亮色' : '暗色' }}</span>
      </button>

      <div v-if="!collapsed" class="flex items-center gap-2 px-3 py-2 mt-1">
        <div class="w-7 h-7 rounded-full bg-gradient-to-br from-blue-500 to-blue-700 flex items-center justify-center text-white text-xs font-semibold">
          U
        </div>
        <div class="text-xs text-text-secondary">
          <div class="font-medium text-text-primary">用户</div>
          <div>本地登录</div>
        </div>
      </div>
      <div v-else class="w-7 h-7 rounded-full bg-gradient-to-br from-blue-500 to-blue-700 flex items-center justify-center text-white text-xs font-semibold mt-1">
        U
      </div>
    </div>
  </aside>
</template>
