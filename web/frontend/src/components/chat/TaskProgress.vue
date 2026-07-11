<script setup lang="ts">
import { computed } from 'vue'
import { useChatStore } from '@/stores/chat'
import type { Task } from '@/types'

const chat = useChatStore()
const tasks = computed(() => chat.tasks)

function statusIcon(status: Task['status']) {
  if (status === 'completed') return 'check'
  if (status === 'in_progress') return 'spinner'
  return 'pending'
}
</script>

<template>
  <div v-if="tasks.length > 0" class="px-4 pb-3 animate-fade-in">
    <div class="rounded-xl border border-border-subtle bg-bg-sidebar/50 p-3">
      <div class="text-xs font-semibold text-text-secondary mb-2 flex items-center gap-1.5">
        <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <path d="M9 11l3 3L22 4" />
          <path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11" />
        </svg>
        任务进度
      </div>

      <div class="space-y-1.5">
        <div
          v-for="t in tasks"
          :key="t.id"
          class="flex items-center gap-2 text-sm transition-colors"
          :class="
            t.status === 'completed'
              ? 'text-text-secondary'
              : t.status === 'in_progress'
              ? 'text-text-primary'
              : 'text-text-tertiary'
          "
        >
          <!-- 状态图标 -->
          <span class="shrink-0 w-4 h-4 flex items-center justify-center">
            <svg v-if="statusIcon(t.status) === 'check'" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#10a37f" stroke-width="3">
              <polyline points="20 6 9 17 4 12" />
            </svg>
            <svg
              v-else-if="statusIcon(t.status) === 'spinner'"
              class="animate-spin text-blue-500"
              width="14"
              height="14"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2.5"
            >
              <path d="M21 12a9 9 0 1 1-6.219-8.56" stroke-linecap="round" />
            </svg>
            <svg v-else width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <circle cx="12" cy="12" r="9" />
            </svg>
          </span>

          <!-- 任务文本 -->
          <span class="flex-1">{{ t.label }}</span>
        </div>
      </div>
    </div>
  </div>
</template>
