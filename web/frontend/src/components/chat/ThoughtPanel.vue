<script setup lang="ts">
import { ref, computed } from 'vue'
import type { Thought, Task } from '@/types'

const props = defineProps<{
  thoughts: Thought[]
  tasks: Task[]
  /** 是否处于流式状态（用于显示动画与默认文案） */
  streaming?: boolean
  /** 初始是否展开（流式默认展开，历史快照默认折叠） */
  defaultExpanded?: boolean
}>()

const expanded = ref(props.defaultExpanded ?? !!props.streaming)

const hasThoughts = computed(() => props.thoughts.length > 0)
const hasTasks = computed(() => props.tasks.length > 0)
const visible = computed(
  () => hasThoughts.value || hasTasks.value || !!props.streaming,
)
const totalThoughtCount = computed(() => props.thoughts.length + props.tasks.length)

function statusIcon(status: Task['status']) {
  if (status === 'completed') return 'check'
  if (status === 'in_progress') return 'spinner'
  return 'pending'
}

/** 给条目错开淡入用：每个条目 animation-delay */
function itemDelay(idx: number): string {
  // 60ms 错开，最多 600ms 上限
  return `${Math.min(idx * 60, 600)}ms`
}
</script>

<template>
  <div v-if="visible" class="animate-fade-in">
    <div
      class="thought-panel relative rounded-xl border bg-bg-sidebar/40 backdrop-blur-sm overflow-hidden transition-shadow"
      :class="streaming ? 'streaming-border border-transparent shadow-[0_4px_24px_-6px_rgba(16,163,127,0.25)]' : 'border-border-subtle'"
    >
      <!-- 头部按钮 -->
      <button
        class="flex items-center gap-2 w-full px-3 py-2 text-xs font-medium text-text-secondary hover:bg-bg-hover/60 transition-colors group"
        @click="expanded = !expanded"
      >
        <svg
          width="14"
          height="14"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          class="transition-transform duration-200"
          :class="expanded ? 'rotate-90' : ''"
        >
          <polyline points="9 18 15 12 9 6" />
        </svg>
        <svg
          width="14"
          height="14"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          stroke-width="2"
          :class="streaming ? 'text-accent animate-pulse' : 'text-text-tertiary'"
        >
          <path d="M9.66 17a3 3 0 0 0 4.68 0M12 2a7 7 0 0 0-4 12.7V17a2 2 0 0 0 2 2h4a2 2 0 0 0 2-2v-2.3A7 7 0 0 0 12 2z" />
        </svg>
        <span>思考过程</span>
        <span
          v-if="totalThoughtCount > 0 && !streaming"
          class="text-[10px] text-text-tertiary px-1.5 py-0.5 rounded-full bg-bg-hover"
        >
          {{ totalThoughtCount }}
        </span>
        <!-- 流式三点 -->
        <span v-if="streaming" class="flex gap-1 ml-1">
          <span class="w-1 h-1 rounded-full bg-accent animate-bounce" style="animation-delay: 0s; animation-duration: 1s;"></span>
          <span class="w-1 h-1 rounded-full bg-accent animate-bounce" style="animation-delay: 0.15s; animation-duration: 1s;"></span>
          <span class="w-1 h-1 rounded-full bg-accent animate-bounce" style="animation-delay: 0.3s; animation-duration: 1s;"></span>
        </span>
        <span
          v-if="streaming"
          class="ml-auto text-[10px] text-accent/70 uppercase tracking-wider animate-pulse"
        >thinking</span>
      </button>

      <!-- 展开内容 -->
      <transition
        enter-active-class="transition-all duration-200 ease-out"
        leave-active-class="transition-all duration-150 ease-in"
        enter-from-class="opacity-0 max-h-0"
        leave-to-class="opacity-0 max-h-0"
      >
        <div v-if="expanded" class="px-4 pb-3 pt-1 max-h-72 overflow-y-auto text-xs text-text-secondary">
          <!-- 任务区 -->
          <div v-if="hasTasks" class="space-y-1.5 pb-2 mb-2 border-b border-border-subtle/60">
            <div
              v-for="(t, i) in tasks"
              :key="t.id"
              class="thought-item flex items-center gap-2.5 transition-all duration-300"
              :style="{ animationDelay: itemDelay(i) }"
              :class="
                t.status === 'completed'
                  ? 'text-text-tertiary line-through opacity-70'
                  : t.status === 'in_progress'
                  ? 'text-text-primary'
                  : 'text-text-tertiary'
              "
            >
              <!-- 左侧色带：进行中脉冲（占位符布局保证所有项对齐） -->
              <span
                class="shrink-0 w-[3px] rounded-full"
                :class="
                  t.status === 'in_progress'
                    ? 'self-stretch my-0.5 bg-gradient-to-b from-accent to-emerald-400 animate-pulse-slow'
                    : 'h-4 bg-transparent'
                "
              ></span>
              <!-- 状态图标 -->
              <span class="shrink-0 w-3.5 h-3.5 flex items-center justify-center transition-transform duration-300">
                <svg
                  v-if="statusIcon(t.status) === 'check'"
                  width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="#10a37f" stroke-width="3"
                  class="animate-pop"
                >
                  <polyline points="20 6 9 17 4 12" />
                </svg>
                <svg
                  v-else-if="statusIcon(t.status) === 'spinner'"
                  class="animate-spin text-blue-500"
                  width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"
                >
                  <path d="M21 12a9 9 0 1 1-6.219-8.56" stroke-linecap="round" />
                </svg>
                <svg v-else width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                  <circle cx="12" cy="12" r="9" />
                </svg>
              </span>
              <span class="flex-1 truncate">{{ t.label }}</span>
            </div>
          </div>

          <!-- 思考内容 -->
          <div
            v-if="!hasThoughts && streaming"
            class="italic text-text-tertiary relative overflow-hidden"
          >
            <span class="relative inline-block animate-shimmer-text bg-gradient-to-r from-text-tertiary via-accent to-text-tertiary bg-[length:200%_100%] bg-clip-text text-transparent">
              正在分析您的请求…
            </span>
          </div>

          <div
            v-for="(t, i) in thoughts"
            :key="`th-${i}`"
            class="thought-item whitespace-pre-wrap break-words leading-relaxed pl-2 border-l-2 border-border-subtle/60 ml-1 mb-1.5 last:mb-0"
            :style="{ animationDelay: itemDelay(i + tasks.length) }"
          >
            <span class="text-text-secondary">{{ t.content }}</span>
          </div>
        </div>
      </transition>
    </div>
  </div>
</template>

<style scoped>
/* 错开淡入：每个 thought-item 出现时滑入 + 淡入 */
.thought-item {
  animation: thoughtIn 0.35s cubic-bezier(0.34, 1.56, 0.64, 1) both;
  position: relative;
}

@keyframes thoughtIn {
  0% {
    opacity: 0;
    transform: translateX(-4px);
  }
  100% {
    opacity: 1;
    transform: translateX(0);
  }
}

/* 完成勾选弹动 */
:global(.animate-pop) {
  animation: pop 0.4s cubic-bezier(0.34, 1.7, 0.64, 1);
}
@keyframes pop {
  0% { transform: scale(0); opacity: 0; }
  60% { transform: scale(1.2); opacity: 1; }
  100% { transform: scale(1); }
}

/* 文字 shimmer：渐变文字横向流动 */
:global(.animate-shimmer-text) {
  animation: shimmerText 2.4s linear infinite;
}
@keyframes shimmerText {
  0% { background-position: 200% 0; }
  100% { background-position: -200% 0; }
}

/* ── 流式时四边流光（用 @property + conic-gradient + mask 技巧）──
 * ::before 是绝对定位铺满整个面板的伪元素，padding 留出 1.5px 给"边框"，
 * conic-gradient 从 var(--angle) 起转，颜色集中在一个 25% 弧段，
 * 配合 mask 的 xor/exclude 合成模式，只显示 padding 区域（即"边框"）。
 * @property 让 --angle 可被动画驱动，conic 起始角从 0 转到 360，
 * 视觉效果就是高亮弧沿着四边顺时针绕一圈。
 */
@property --angle {
  syntax: '<angle>';
  initial-value: 0deg;
  inherits: false;
}

.streaming-border::before {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: inherit;
  padding: 1.5px;
  background: conic-gradient(
    from var(--angle),
    transparent 0%,
    rgba(16, 163, 127, 0.15) 10%,
    rgba(16, 163, 127, 0.9) 22%,
    rgba(110, 231, 183, 1) 25%,
    rgba(16, 163, 127, 0.9) 28%,
    rgba(16, 163, 127, 0.15) 40%,
    transparent 50%,
    transparent 100%
  );
  -webkit-mask:
    linear-gradient(#000 0 0) content-box,
    linear-gradient(#000 0 0);
  -webkit-mask-composite: xor;
  mask:
    linear-gradient(#000 0 0) content-box,
    linear-gradient(#000 0 0);
  mask-composite: exclude;
  pointer-events: none;
  animation: border-rotate 4s linear infinite;
  z-index: 1;
}

@keyframes border-rotate {
  to { --angle: 360deg; }
}

/* 不支持 @property 的浏览器（旧 Safari/Firefox）：fallback 静态渐变边 */
@supports not (background: paint(foo)) {
  /* 简易兜底由流式 shadow 提供视觉，不额外加样式 */
}
</style>
