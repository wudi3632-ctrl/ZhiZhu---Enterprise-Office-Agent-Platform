<script setup lang="ts">
import { computed, ref } from 'vue'
import type { Message, Thought, Task } from '@/types'
import { renderMarkdown } from '@/utils/markdown'
import { copyText, relativeTime } from '@/utils/format'
import { useChatStore } from '@/stores/chat'
import ThoughtPanel from './ThoughtPanel.vue'

const props = defineProps<{
  message: Message
  isStreaming?: boolean
  isLast?: boolean
}>()

const chat = useChatStore()
const copied = ref(false)

const isUser = computed(() => props.message.role === 'user')
const rendered = computed(() =>
  isUser.value ? '' : renderMarkdown(props.message.content || ''),
)

// 流式中的思考过程用 live state，已完成的用消息上的快照
const liveThoughts = computed<Thought[]>(() => chat.thoughts)
const liveTasks = computed<Task[]>(() => chat.tasks)
const snapshotThoughts = computed<Thought[]>(() => props.message.thoughts || [])
const snapshotTasks = computed<Task[]>(() => props.message.tasks || [])

const hasSnapshotProgress = computed(
  () => snapshotThoughts.value.length > 0 || snapshotTasks.value.length > 0,
)

async function onCopy() {
  const ok = await copyText(props.message.content)
  if (ok) {
    copied.value = true
    setTimeout(() => (copied.value = false), 1500)
  }
}

async function onRegenerate() {
  await chat.regenerateLast()
}
</script>

<template>
  <div
    class="flex gap-3 sm:gap-4 px-4 py-5 animate-slide-up"
    :class="isUser ? 'flex-row-reverse' : 'flex-row'"
  >
    <!-- 头像 -->
    <div
      class="shrink-0 w-8 h-8 rounded-full flex items-center justify-center text-white text-xs font-semibold shadow-sm"
      :class="
        isUser
          ? 'bg-gradient-to-br from-blue-500 to-blue-700'
          : 'bg-gradient-to-br from-accent to-emerald-500'
      "
    >
      {{ isUser ? 'U' : 'AI' }}
    </div>

    <!-- 内容 -->
    <div class="flex-1 min-w-0 flex flex-col" :class="isUser ? 'items-end' : 'items-start'">
      <div class="flex items-center gap-2 mb-1 text-sm text-text-tertiary">
        <span class="font-medium text-text-secondary">{{ isUser ? '你' : message.agent || '智助' }}</span>
        <span>·</span>
        <span>{{ relativeTime(message.created_at) }}</span>
      </div>

      <!-- 用户附件预览 -->
      <div
        v-if="isUser && message.attachments && message.attachments.length > 0"
        class="mb-2 flex flex-wrap gap-2 max-w-[85%] justify-end"
      >
        <div
          v-for="(att, i) in message.attachments"
          :key="i"
          class="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-border-subtle bg-bg-primary text-xs"
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" class="text-text-secondary">
            <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
            <polyline points="14 2 14 8 20 8" />
          </svg>
          <span class="truncate max-w-[180px]">{{ att.filename }}</span>
        </div>
      </div>

      <!-- 用户消息：直接文本气泡 -->
      <div
        v-if="isUser"
        class="rounded-2xl rounded-tr-sm px-4 py-2.5 bg-bg-user max-w-[85%] whitespace-pre-wrap break-words text-base leading-relaxed"
      >
        {{ message.content }}
      </div>

      <!-- 助手消息 -->
      <template v-else>
        <!-- 思考过程面板：位于头像/署名下方、AI 回复内容上方 -->
        <ThoughtPanel
          v-if="isStreaming"
          :thoughts="liveThoughts"
          :tasks="liveTasks"
          :streaming="true"
          class="w-full mb-2"
        />
        <ThoughtPanel
          v-else-if="hasSnapshotProgress"
          :thoughts="snapshotThoughts"
          :tasks="snapshotTasks"
          :streaming="false"
          :default-expanded="false"
          class="w-full mb-2"
        />

        <!-- Markdown 卡片 -->
        <div
          class="w-full max-w-full"
          :class="message.error ? 'text-red-500' : ''"
        >
          <div
            v-if="message.content"
            class="markdown-body"
            :class="isStreaming ? 'streaming-cursor' : ''"
            v-html="rendered"
          ></div>
          <div v-else-if="!isStreaming" class="flex items-center gap-2 text-text-tertiary text-base py-2">
            <span class="flex gap-1">
              <span class="w-1.5 h-1.5 rounded-full bg-current animate-bounce" style="animation-delay: 0s"></span>
              <span class="w-1.5 h-1.5 rounded-full bg-current animate-bounce" style="animation-delay: 0.15s"></span>
              <span class="w-1.5 h-1.5 rounded-full bg-current animate-bounce" style="animation-delay: 0.3s"></span>
            </span>
            <span>正在生成…</span>
          </div>
        </div>
      </template>

      <!-- 操作栏：用户和 AI 消息都有复制按钮；只有最后一条 AI 消息有重新生成 -->
      <div
        v-if="!isStreaming && message.content"
        class="flex items-center gap-1 mt-1.5"
        :class="isUser ? '-mr-1.5' : '-ml-1.5'"
      >
        <button
          class="p-1.5 rounded-md text-text-tertiary hover:text-text-primary hover:bg-bg-hover transition-colors"
          :title="copied ? '已复制' : '复制'"
          @click="onCopy"
        >
          <svg v-if="copied" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
            <polyline points="20 6 9 17 4 12" />
          </svg>
          <svg v-else width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <rect x="9" y="9" width="13" height="13" rx="2" />
            <path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />
          </svg>
        </button>
        <button
          v-if="!isUser && isLast"
          class="p-1.5 rounded-md text-text-tertiary hover:text-text-primary hover:bg-bg-hover transition-colors"
          title="重新生成"
          @click="onRegenerate"
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <polyline points="23 4 23 10 17 10" />
            <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10" />
          </svg>
        </button>
      </div>
    </div>
  </div>
</template>
