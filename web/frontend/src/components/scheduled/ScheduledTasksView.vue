<script setup lang="ts">
import { onMounted, onBeforeUnmount, computed, ref } from 'vue'
import { useScheduledTasksStore } from '@/stores/scheduledTasks'
import { useChatStore } from '@/stores/chat'
import ScheduledTaskItem from './ScheduledTaskItem.vue'

const tasksStore = useScheduledTasksStore()
const chat = useChatStore()

const isEmpty = computed(() => !tasksStore.loading && tasksStore.tasks.length === 0)

// 自动刷新：默认开启，30 秒一次；离开视图或关掉开关时停掉
const autoRefresh = ref(true)
const REFRESH_INTERVAL_MS = 30000
let refreshTimer: number | null = null

function startAutoRefresh() {
  stopAutoRefresh()
  if (!autoRefresh.value) return
  refreshTimer = window.setInterval(() => {
    // 静默刷新：不显示 loading spinner（避免每次都闪一下）
    tasksStore.fetchAll()
  }, REFRESH_INTERVAL_MS)
}

function stopAutoRefresh() {
  if (refreshTimer !== null) {
    clearInterval(refreshTimer)
    refreshTimer = null
  }
}

function toggleAutoRefresh() {
  autoRefresh.value = !autoRefresh.value
  if (autoRefresh.value) startAutoRefresh()
  else stopAutoRefresh()
}

function refresh() {
  tasksStore.fetchAll()
}

function backToChat() {
  tasksStore.setView('chat')
}

onMounted(() => {
  // 进入视图时立即刷新一次 + 启动轮询
  tasksStore.fetchAll()
  startAutoRefresh()
})

onBeforeUnmount(() => {
  // 离开视图时清理定时器
  stopAutoRefresh()
})
</script>

<template>
  <div class="flex flex-col h-full w-full">
    <!-- 顶部 -->
    <header class="flex items-center justify-between px-6 h-14 border-b border-border-subtle bg-bg-primary/80 backdrop-blur-md sticky top-0 z-10">
      <div class="flex items-center gap-3">
        <button
          class="p-1.5 rounded-md text-text-tertiary hover:text-text-primary hover:bg-bg-hover transition-colors"
          title="返回对话"
          @click="backToChat"
        >
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <line x1="19" y1="12" x2="5" y2="12" />
            <polyline points="12 19 5 12 12 5" />
          </svg>
        </button>
        <h1 class="text-lg font-semibold">定时任务</h1>
        <span
          v-if="tasksStore.activeCount > 0"
          class="text-xs text-text-tertiary px-2 py-0.5 rounded-full bg-bg-hover"
        >
          {{ tasksStore.activeCount }} 个运行中
        </span>
      </div>

      <div class="flex items-center gap-2">
        <!-- 自动刷新开关 -->
        <button
          class="flex items-center gap-1.5 px-2.5 py-1.5 rounded-md text-xs transition-colors"
          :class="autoRefresh ? 'text-accent bg-accent/10 hover:bg-accent/15' : 'text-text-tertiary hover:bg-bg-hover'"
          :title="autoRefresh ? `自动刷新中（每 ${REFRESH_INTERVAL_MS / 1000} 秒），点击关闭` : '点击开启自动刷新'"
          @click="toggleAutoRefresh"
        >
          <span
            class="relative inline-flex w-2 h-2 rounded-full"
            :class="autoRefresh ? 'bg-accent' : 'bg-text-tertiary'"
          >
            <span
              v-if="autoRefresh"
              class="absolute inline-flex h-full w-full rounded-full opacity-75 animate-ping bg-accent"
            ></span>
          </span>
          自动刷新
        </button>

        <button
          class="flex items-center gap-1.5 px-3 py-1.5 rounded-md border border-border-subtle text-sm hover:bg-bg-hover transition-colors disabled:opacity-50"
          :disabled="tasksStore.loading"
          @click="refresh"
          title="立即刷新"
        >
          <svg
            :class="tasksStore.loading ? 'animate-spin' : ''"
            width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"
          >
            <polyline points="23 4 23 10 17 10" />
            <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10" />
          </svg>
          刷新
        </button>
      </div>
    </header>

    <!-- 内容 -->
    <div class="flex-1 overflow-y-auto">
      <div class="max-w-4xl mx-auto w-full px-4 py-6">
        <!-- 错误 -->
        <div
          v-if="tasksStore.error"
          class="mb-4 p-3 rounded-lg border border-red-500/30 bg-red-500/10 text-sm text-red-500"
        >
          {{ tasksStore.error }}
        </div>

        <!-- 加载 -->
        <div v-if="tasksStore.loading && tasksStore.tasks.length === 0" class="py-12 text-center text-text-tertiary">
          <svg class="animate-spin mx-auto mb-3" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M21 12a9 9 0 1 1-6.219-8.56" stroke-linecap="round" />
          </svg>
          加载中…
        </div>

        <!-- 空态 -->
        <div v-else-if="isEmpty" class="py-20 flex flex-col items-center max-w-md mx-auto text-center">
          <!-- 图标：呼吸光环 -->
          <div class="relative mb-6">
            <div class="absolute inset-0 rounded-full bg-accent/15 animate-pulse"></div>
            <div class="relative inline-flex items-center justify-center w-20 h-20 rounded-full bg-bg-hover text-accent/70">
              <svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5">
                <circle cx="12" cy="12" r="9" />
                <polyline points="12 7 12 12 15 14" />
              </svg>
            </div>
          </div>

          <h3 class="text-xl font-semibold mb-3 text-text-primary">还没有定时任务</h3>

          <p class="text-sm text-text-tertiary leading-relaxed mb-2">
            可以在对话里告诉智助你想定期执行的任务,
          </p>
          <p class="text-sm text-text-tertiary leading-relaxed mb-6">
            它会自动帮你设置好 cron 调度。
          </p>

          <!-- 示例卡片 -->
          <div class="w-full rounded-xl border border-border-subtle bg-bg-sidebar/50 px-4 py-3 mb-6 text-left">
            <div class="text-[11px] uppercase tracking-wider text-text-tertiary mb-1.5">例如</div>
            <code class="text-sm text-text-secondary break-all leading-relaxed">
              "每天早上 8 点搜索 AI 行业新闻并总结"
            </code>
          </div>

          <button
            class="inline-flex items-center gap-1.5 px-5 py-2.5 rounded-lg bg-accent hover:bg-accent-hover text-white text-sm font-medium transition-colors shadow-sm hover:shadow"
            @click="backToChat"
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
              <line x1="19" y1="12" x2="5" y2="12" />
              <polyline points="12 19 5 12 12 5" />
            </svg>
            回到对话
          </button>
        </div>

        <!-- 任务列表 -->
        <div v-else class="space-y-3">
          <ScheduledTaskItem
            v-for="task in tasksStore.tasks"
            :key="task.task_id"
            :task="task"
          />
        </div>
      </div>
    </div>
  </div>
</template>
