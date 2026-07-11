<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { ScheduledTask } from '@/services/api'
import { useScheduledTasksStore } from '@/stores/scheduledTasks'
import { renderMarkdown } from '@/utils/markdown'
import { relativeTime } from '@/utils/format'
import { cronToText } from '@/utils/cron'

const props = defineProps<{ task: ScheduledTask }>()

const tasksStore = useScheduledTasksStore()
// 通知点击触发的 focusTaskId 会等于本任务的 id → 自动展开
const expanded = ref(tasksStore.focusTaskId === props.task.task_id)
const showMenu = ref(false)

// 监听 focusTaskId 变化：通知被点击时自动展开 + 滚动到视野
watch(
  () => tasksStore.focusTaskId,
  (id) => {
    if (id === props.task.task_id) {
      expanded.value = true
      // 清掉 focusTaskId，避免下次进入视图又自动展开
      tasksStore.focusTaskId = null
      // 滚动到视野（nextTick 后 DOM 才更新）
      setTimeout(() => {
        const el = document.getElementById(`task-${props.task.task_id}`)
        if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' })
      }, 50)
    }
  },
)

const pending = computed(() => tasksStore.isPending(props.task.task_id))
const lastRunRel = computed(() => relativeTime(props.task.last_run_at || ''))
const createdRel = computed(() => relativeTime(props.task.created_at || ''))
const cronText = computed(() => cronToText(props.task.cron_expression))

const resultPreview = computed(() => {
  const r = props.task.last_result || ''
  return r.length > 200 ? r.slice(0, 200) + '…' : r
})

const renderedFullResult = computed(() => renderMarkdown(props.task.last_result || ''))

const statusBadge = computed(() => {
  switch (props.task.status) {
    case 'active':
      return {
        text: '运行中',
        cls: 'bg-emerald-500/15 text-emerald-500 border-emerald-500/30',
        dot: 'bg-emerald-500',
      }
    case 'paused':
      return {
        text: '已暂停',
        cls: 'bg-amber-500/15 text-amber-500 border-amber-500/30',
        dot: 'bg-amber-500',
      }
    default:
      return {
        text: props.task.status,
        cls: 'bg-bg-hover text-text-tertiary border-border-subtle',
        dot: 'bg-text-tertiary',
      }
  }
})

const isTriggered = computed(
  () => tasksStore.lastTriggeredId === props.task.task_id && pending.value,
)

async function onPause() {
  showMenu.value = false
  await tasksStore.pause(props.task.task_id)
}

async function onResume() {
  showMenu.value = false
  await tasksStore.resume(props.task.task_id)
}

async function onRun() {
  showMenu.value = false
  await tasksStore.runNow(props.task.task_id)
}

async function onDelete() {
  showMenu.value = false
  if (confirm(`删除任务 #${props.task.task_id}「${props.task.task_name}」？`)) {
    await tasksStore.remove(props.task.task_id)
  }
}
</script>

<template>
  <div
    :id="`task-${task.task_id}`"
    class="group relative rounded-xl border border-border-subtle bg-bg-primary hover:shadow-md transition-all"
    :class="task.status === 'paused' ? 'opacity-75' : ''"
  >
    <!-- 头部：状态徽章 + 标题 + 操作菜单 -->
    <div class="flex items-start gap-3 px-4 pt-4 pb-2">
      <div class="flex-1 min-w-0">
        <div class="flex items-center gap-2 mb-1.5">
          <span class="text-xs text-text-tertiary font-mono">#{{ task.task_id }}</span>
          <span
            class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-medium border"
            :class="statusBadge.cls"
          >
            <span class="w-1.5 h-1.5 rounded-full" :class="statusBadge.dot"></span>
            {{ statusBadge.text }}
          </span>
          <span v-if="isTriggered" class="text-[10px] text-accent animate-pulse">
            ⚡ 触发中…
          </span>
        </div>
        <div class="text-sm font-medium text-text-primary break-words mb-2">{{ task.task_name }}</div>

        <!-- 调度信息：人类可读的 cron + 创建时间，分两行避免混淆 -->
        <div class="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-text-tertiary">
          <!-- 运行计划（人类可读） -->
          <span class="inline-flex items-center gap-1.5 text-text-secondary">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <circle cx="12" cy="12" r="9" />
              <polyline points="12 7 12 12 15 14" />
            </svg>
            <span>{{ cronText }}</span>
            <!-- hover 时显示原始 cron 表达式，方便高级用户/调试 -->
            <code
              class="font-mono text-[10px] text-text-tertiary opacity-50 group-hover:opacity-100 transition-opacity"
              :title="`原始 cron: ${task.cron_expression}`"
            >({{ task.cron_expression }})</code>
          </span>
          <!-- 创建时间 -->
          <span class="inline-flex items-center gap-1">
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <rect x="3" y="4" width="18" height="18" rx="2" />
              <line x1="16" y1="2" x2="16" y2="6" />
              <line x1="8" y1="2" x2="8" y2="6" />
              <line x1="3" y1="10" x2="21" y2="10" />
            </svg>
            <span>创建于 {{ createdRel }}</span>
          </span>
        </div>
      </div>

      <!-- 操作菜单触发器 -->
      <div class="relative shrink-0">
        <button
          class="p-1.5 rounded-md text-text-tertiary hover:text-text-primary hover:bg-bg-hover transition-colors opacity-0 group-hover:opacity-100"
          :class="showMenu ? 'opacity-100 bg-bg-hover' : ''"
          :disabled="pending"
          @click="showMenu = !showMenu"
          title="操作"
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor">
            <circle cx="12" cy="5" r="1.5" />
            <circle cx="12" cy="12" r="1.5" />
            <circle cx="12" cy="19" r="1.5" />
          </svg>
        </button>
        <!-- 下拉菜单 -->
        <div
          v-if="showMenu"
          class="absolute right-0 top-full mt-1 w-40 rounded-lg border border-border-subtle bg-bg-primary shadow-lg z-10 py-1"
          @click.stop
        >
          <button
            v-if="task.status === 'active'"
            class="flex items-center gap-2 w-full px-3 py-2 text-sm hover:bg-bg-hover transition-colors text-left disabled:opacity-50"
            :disabled="pending"
            @click="onPause"
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <rect x="6" y="5" width="4" height="14" rx="1" />
              <rect x="14" y="5" width="4" height="14" rx="1" />
            </svg>
            暂停
          </button>
          <button
            v-else
            class="flex items-center gap-2 w-full px-3 py-2 text-sm hover:bg-bg-hover transition-colors text-left disabled:opacity-50"
            :disabled="pending"
            @click="onResume"
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor">
              <polygon points="6 4 20 12 6 20" />
            </svg>
            恢复
          </button>
          <button
            class="flex items-center gap-2 w-full px-3 py-2 text-sm hover:bg-bg-hover transition-colors text-left disabled:opacity-50"
            :disabled="pending"
            @click="onRun"
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <polyline points="23 4 23 10 17 10" />
              <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10" />
            </svg>
            立即执行
          </button>
          <div class="border-t border-border-subtle my-1"></div>
          <button
            class="flex items-center gap-2 w-full px-3 py-2 text-sm text-red-500 hover:bg-red-500/10 transition-colors text-left disabled:opacity-50"
            :disabled="pending"
            @click="onDelete"
          >
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <polyline points="3 6 5 6 21 6" />
              <path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6" />
            </svg>
            删除
          </button>
        </div>
      </div>
    </div>

    <!-- 上次执行结果 -->
    <div v-if="task.last_result || task.last_run_at" class="px-4 pb-4 pt-2 border-t border-border-subtle/60">
      <div class="flex items-center justify-between mb-2">
        <div class="text-xs text-text-tertiary">
          <span v-if="task.last_run_at">上次执行: {{ lastRunRel }}</span>
          <span v-else>尚未执行</span>
        </div>
        <button
          v-if="task.last_result && task.last_result.length > 200"
          class="text-xs text-accent hover:underline"
          @click="expanded = !expanded"
        >
          {{ expanded ? '收起' : '展开全部' }}
        </button>
      </div>
      <div v-if="task.last_result" class="text-sm">
        <div v-if="expanded" class="markdown-body" v-html="renderedFullResult"></div>
        <div v-else class="text-text-secondary line-clamp-3 whitespace-pre-wrap break-words">
          {{ resultPreview }}
        </div>
      </div>
    </div>

    <!-- pending 遮罩 -->
    <div
      v-if="pending"
      class="absolute inset-0 bg-bg-primary/30 backdrop-blur-[1px] rounded-xl flex items-center justify-center"
    >
      <svg class="animate-spin text-accent" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
        <path d="M21 12a9 9 0 1 1-6.219-8.56" stroke-linecap="round" />
      </svg>
    </div>
  </div>
</template>

<style scoped>
/* line-clamp-3：截断到 3 行（Tailwind 3.3+ 内置，但稳妥起见手动实现） */
.line-clamp-3 {
  display: -webkit-box;
  -webkit-line-clamp: 3;
  -webkit-box-orient: vertical;
  overflow: hidden;
}
</style>
