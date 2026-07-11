<script setup lang="ts">
import { computed, watch, nextTick } from 'vue'
import { useChatStore } from '@/stores/chat'
import { useAutoScroll } from '@/composables/useAutoScroll'
import MessageBubble from './MessageBubble.vue'
import EmptyState from './EmptyState.vue'

const chat = useChatStore()

// 滚动触发器：消息数 + 流式消息内容长度（每次 token 触发）
const scrollTrigger = computed(
  () =>
    chat.messages.length +
    ':' +
    (chat.streamingMessageId
      ? chat.messages.find((m) => m.id === chat.streamingMessageId)?.content.length ?? 0
      : 0) +
    ':' +
    chat.thoughts.length +
    ':' +
    chat.tasks.length,
)

const { scrollRef, onScroll, stick, forceScrollToBottom } = useAutoScroll(scrollTrigger)

// 用户发送新消息时，无视"粘底"状态强制滚到底（即使之前上滑浏览了历史）
watch(
  () => chat.sendSeq,
  () => {
    nextTick(() => forceScrollToBottom(true))
  },
)
</script>

<template>
  <!-- relative 包裹层：用于绝对定位"回到底部"按钮，让它固定在列表右下角而不随内容滚动 -->
  <div class="relative flex-1 min-h-0">
    <div ref="scrollRef" class="h-full overflow-y-auto" @scroll="onScroll">
      <div class="max-w-4xl mx-auto w-full px-2">
        <!-- 空状态 -->
        <EmptyState v-if="!chat.hasMessages && !chat.isStreaming" />

        <template v-else>
          <!--
            消息列表：思考过程（ThoughtPanel）已合并进 MessageBubble，
            assistant 消息上方会渲染思考过程（流式中用 live state，已完成的用 msg 快照）
          -->
          <MessageBubble
            v-for="(msg, idx) in chat.messages"
            :key="msg.id"
            :message="msg"
            :is-streaming="chat.streamingMessageId === msg.id"
            :is-last="idx === chat.messages.length - 1 && msg.role === 'assistant'"
          />
        </template>
      </div>
    </div>

    <!-- 回到底部按钮：仅当用户不在底部（stick=false）时显示 -->
    <Transition name="scroll-btn">
      <button
        v-if="!stick"
        class="absolute bottom-5 right-6 z-10 flex items-center justify-center w-10 h-10 rounded-full bg-bg-primary border border-border-subtle shadow-lg text-text-secondary hover:text-accent hover:border-accent transition-colors"
        title="回到底部"
        @click="forceScrollToBottom(true)"
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <polyline points="6 9 12 15 18 9" />
        </svg>
      </button>
    </Transition>
  </div>
</template>

<style scoped>
/* 按钮淡入淡出 + 轻微上移 */
.scroll-btn-enter-active,
.scroll-btn-leave-active {
  transition: opacity 0.2s ease, transform 0.2s ease;
}
.scroll-btn-enter-from,
.scroll-btn-leave-to {
  opacity: 0;
  transform: translateY(8px);
}
</style>
