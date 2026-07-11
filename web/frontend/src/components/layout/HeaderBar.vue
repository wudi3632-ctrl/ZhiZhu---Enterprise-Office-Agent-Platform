<script setup lang="ts">
import { computed } from 'vue'
import { useChatStore } from '@/stores/chat'
import BrandLogo from '@/components/common/BrandLogo.vue'

const chat = useChatStore()

const streaming = computed(() => chat.isStreaming)

function stop() {
  chat.stopStreaming()
}
</script>

<template>
  <header class="flex items-center justify-between px-4 h-14 border-b border-border-subtle bg-bg-primary/80 backdrop-blur-md sticky top-0 z-10">
    <div class="flex items-center gap-3 min-w-0">
      <BrandLogo :size="24" :show-text="false" />
      <span class="text-text-tertiary text-xs hidden sm:inline">企业办公</span>
      <span v-if="streaming" class="text-text-tertiary">·</span>
      <div
        v-if="streaming"
        class="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full bg-bg-hover text-xs font-medium text-text-secondary"
      >
        <span class="relative flex">
          <span class="absolute inline-flex h-full w-full rounded-full opacity-75 animate-ping bg-gradient-to-br from-accent to-emerald-600"></span>
          <span class="relative inline-flex w-2 h-2 rounded-full bg-gradient-to-br from-accent to-emerald-600"></span>
        </span>
        <span>处理中</span>
      </div>
    </div>

    <div class="flex items-center gap-2">
      <button
        v-if="streaming"
        class="flex items-center gap-1.5 px-3 py-1.5 rounded-md border border-border-subtle text-sm hover:bg-bg-hover transition-colors"
        @click="stop"
      >
        <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor">
          <rect x="6" y="6" width="12" height="12" rx="1" />
        </svg>
        停止
      </button>
      <a
        href="http://127.0.0.1:8001/docs"
        target="_blank"
        class="text-text-tertiary hover:text-text-primary transition-colors p-1.5"
        title="API 文档"
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <circle cx="12" cy="12" r="10" />
          <path d="M12 16v-4M12 8h.01" />
        </svg>
      </a>
    </div>
  </header>
</template>
