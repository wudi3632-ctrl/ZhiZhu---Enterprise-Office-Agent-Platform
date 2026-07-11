<script setup lang="ts">
withDefaults(
  defineProps<{
    size?: number
    showTagline?: boolean
    showText?: boolean
    variant?: 'badge' | 'plain'
  }>(),
  {
    size: 28,
    showTagline: false,
    showText: true,
    variant: 'badge',
  },
)
</script>

<template>
  <div class="flex items-center gap-2.5">
    <!-- Logo 图标 -->
    <div
      v-if="variant === 'badge'"
      class="shrink-0 rounded-xl bg-gradient-to-br from-accent via-teal-500 to-sky-500 flex items-center justify-center shadow-sm"
      :style="{ width: size + 'px', height: size + 'px' }"
    >
      <svg
        :width="size * 0.7"
        :height="size * 0.7"
        viewBox="0 0 48 48"
        fill="none"
        class="text-white"
      >
        <!-- 中心到 4 个子 Agent 的连接线 -->
        <g stroke="currentColor" stroke-opacity="0.45" stroke-width="1.6" stroke-linecap="round">
          <line x1="24" y1="24" x2="12" y2="12" />
          <line x1="24" y1="24" x2="36" y2="12" />
          <line x1="24" y1="24" x2="12" y2="36" />
          <line x1="24" y1="24" x2="36" y2="36" />
        </g>
        <!-- 4 个卫星节点：子 Agent -->
        <circle cx="12" cy="12" r="2.8" fill="currentColor" />
        <circle cx="36" cy="12" r="2.8" fill="currentColor" />
        <circle cx="12" cy="36" r="2.8" fill="currentColor" />
        <circle cx="36" cy="36" r="2.8" fill="currentColor" />
        <!-- 中心枢纽：Supervisor -->
        <circle cx="24" cy="24" r="6" fill="currentColor" />
        <circle cx="24" cy="24" r="3.2" fill="var(--accent)" />
      </svg>
    </div>

    <!-- 文字部分 -->
    <div v-if="showText" class="flex flex-col leading-tight">
      <span class="font-semibold text-sm text-text-primary">智助</span>
      <span v-if="showTagline" class="text-[10px] text-text-tertiary tracking-wider">企业办公</span>
    </div>
  </div>
</template>
