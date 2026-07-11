<script setup lang="ts">
defineProps<{
  agent: string
  streaming?: boolean
}>()

// 不同 agent 配不同色系
const colorMap: Record<string, string> = {
  调度中心: 'from-violet-500 to-purple-600',
  邮件处理专家: 'from-blue-500 to-cyan-600',
  周报助手: 'from-emerald-500 to-green-600',
  知识库顾问: 'from-amber-500 to-orange-600',
  工具操作员: 'from-pink-500 to-rose-600',
}

function classes(agent: string): string {
  return colorMap[agent] ?? 'from-accent to-emerald-600'
}
</script>

<template>
  <div class="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full bg-bg-hover text-xs font-medium">
    <span class="relative flex">
      <span
        v-if="streaming"
        class="absolute inline-flex h-full w-full rounded-full opacity-75 animate-ping"
        :class="['bg-gradient-to-br', classes(agent)]"
      ></span>
      <span
        class="relative inline-flex w-2 h-2 rounded-full bg-gradient-to-br"
        :class="classes(agent)"
      ></span>
    </span>
    <span>{{ agent }}</span>
  </div>
</template>
