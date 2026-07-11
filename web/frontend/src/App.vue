<script setup lang="ts">
import { onMounted, onBeforeUnmount } from 'vue'
import { useChatStore } from '@/stores/chat'
import { useScheduledTasksStore } from '@/stores/scheduledTasks'
import Sidebar from '@/components/layout/Sidebar.vue'
import ChatView from '@/components/chat/ChatView.vue'
import ScheduledTasksView from '@/components/scheduled/ScheduledTasksView.vue'

const chat = useChatStore()
const tasksStore = useScheduledTasksStore()

/**
 * 全局拦截文件拖拽：浏览器默认会把拖进窗口的文件当作"用浏览器打开"，
 * 这里在 document 层把所有 file 类型的 dragover / drop 都 preventDefault，
 * 让 drop 只能落在 MessageInput 的处理函数里被消费。
 * 没有 files 的拖拽（比如内部元素拖动）不动它。
 */
function isFileDrag(e: DragEvent): boolean {
  return !!e.dataTransfer && Array.from(e.dataTransfer.types || []).includes('Files')
}
function preventFileDefault(e: DragEvent) {
  if (isFileDrag(e)) {
    e.preventDefault()
  }
}

onMounted(() => {
  chat.initThemeFromStorage()
  chat.fetchSessions()
  tasksStore.initNotificationsFromStorage()
  ;['dragenter', 'dragover', 'dragleave', 'drop'].forEach((ev) =>
    document.addEventListener(ev, preventFileDefault as EventListener),
  )

  // 全局定时任务轮询：独立于 currentView，即使人在 chat 视图也会跑
  // 第一次只是初始化基线，从第二次开始才会对比变化弹通知
  tasksStore.pollForCompletedTasks()
  notifTimer = window.setInterval(() => {
    tasksStore.pollForCompletedTasks()
  }, 30000)
})

let notifTimer: number | null = null

onBeforeUnmount(() => {
  ;['dragenter', 'dragover', 'dragleave', 'drop'].forEach((ev) =>
    document.removeEventListener(ev, preventFileDefault as EventListener),
  )
  if (notifTimer !== null) clearInterval(notifTimer)
})
</script>

<template>
  <div class="flex h-screen w-screen overflow-hidden bg-bg-primary text-text-primary">
    <!-- 侧栏 -->
    <Sidebar />

    <!-- 主区域：chat / tasks 两套视图 -->
    <main class="flex-1 flex flex-col min-w-0 relative overflow-hidden">
      <!--
        transition + KeepAlive 组合：
        · transition：view 切换时的缓入缓出（透明度 + translateY）
        · KeepAlive：缓存组件实例，切回来时不丢滚动位置/状态
        · mode="out-in"：先离开再进入，避免两个 view 同时占位撑高容器
      -->
      <transition name="view-slide" mode="out-in">
        <KeepAlive>
          <ScheduledTasksView
            v-if="tasksStore.currentView === 'tasks'"
            key="tasks"
            class="view-anim"
          />
          <ChatView v-else key="chat" class="view-anim" />
        </KeepAlive>
      </transition>
    </main>
  </div>
</template>

<style>
/* view 切换动画：从下到上缓入 + 透明度
 * 配合 main 的 overflow-hidden，防止动画过程中出现滚动条 */
.view-slide-enter-active,
.view-slide-leave-active {
  transition: opacity 0.28s cubic-bezier(0.4, 0, 0.2, 1),
              transform 0.32s cubic-bezier(0.34, 1.2, 0.64, 1);
}
.view-slide-enter-from {
  opacity: 0;
  transform: translateY(12px);
}
.view-slide-leave-to {
  opacity: 0;
  transform: translateY(-8px);
}

/* 让每个 view 占满 main 容器 */
.view-anim {
  flex: 1;
  min-height: 0;
  display: flex;
  flex-direction: column;
}
</style>
