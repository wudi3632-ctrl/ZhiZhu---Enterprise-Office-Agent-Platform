<script setup lang="ts">
import { useChatStore } from '@/stores/chat'
import BrandLogo from '@/components/common/BrandLogo.vue'

const chat = useChatStore()

const suggestions = [
  {
    title: '📧 处理邮件',
    prompt: '帮我检查并分类最近的邮件',
    color: 'hover:border-blue-400 hover:text-blue-500',
  },
  {
    title: '📊 生成本周周报',
    prompt: '请帮我生成本周的工作周报',
    color: 'hover:border-emerald-400 hover:text-emerald-500',
  },
  {
    title: '💡 查询公司制度',
    prompt: '年假制度是什么？',
    color: 'hover:border-amber-400 hover:text-amber-500',
  },
  {
    title: '🔍 联网搜索',
    prompt: '搜索一下最近的 AI 行业新闻',
    color: 'hover:border-pink-400 hover:text-pink-500',
  },
]

function pick(prompt: string) {
  chat.sendMessage(prompt)
}
</script>

<template>
  <div class="h-full flex flex-col items-center justify-center px-6 py-12">
    <div class="mb-6">
      <BrandLogo :size="72" :show-text="false" />
    </div>
    <h1 class="text-3xl font-semibold mb-2">我能帮你做什么？</h1>
    <p class="text-text-secondary text-base mb-8 text-center max-w-md">
      企业级多 Agent 协作平台，可处理邮件、生成周报、查询知识库、调用工具
    </p>

    <div class="grid grid-cols-1 sm:grid-cols-2 gap-3 w-full max-w-2xl">
      <button
        v-for="s in suggestions"
        :key="s.title"
        class="flex flex-col items-start gap-1 p-4 rounded-xl border border-border-subtle bg-bg-primary transition-all text-left hover:shadow-md"
        :class="s.color"
        @click="pick(s.prompt)"
      >
        <span class="text-sm font-medium">{{ s.title }}</span>
        <span class="text-xs text-text-tertiary">{{ s.prompt }}</span>
      </button>
    </div>
  </div>
</template>
