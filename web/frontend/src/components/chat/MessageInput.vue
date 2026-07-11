<script setup lang="ts">
import { ref, computed } from 'vue'
import { useChatStore } from '@/stores/chat'
import { useTextareaResize } from '@/composables/useTextareaResize'
import { UploadAPI } from '@/services/api'
import type { Attachment } from '@/types'

const chat = useChatStore()
const { ta, resize, reset } = useTextareaResize(200)

const text = ref('')
const attachments = ref<Attachment[]>([])
const dragOver = ref(false)
const uploading = ref(false)
const fileInput = ref<HTMLInputElement | null>(null)

const canSend = computed(
  () =>
    (text.value.trim().length > 0 || attachments.value.length > 0) &&
    !chat.isStreaming &&
    !uploading.value,
)

async function addFiles(files: FileList | File[]) {
  const arr = Array.from(files)
  if (arr.length === 0) return
  uploading.value = true
  try {
    const uploaded = await UploadAPI.upload(arr)
    attachments.value.push(...uploaded)
  } catch (e) {
    console.error('upload failed:', e)
    alert('文件上传失败')
  } finally {
    uploading.value = false
  }
}

function removeAttachment(idx: number) {
  attachments.value.splice(idx, 1)
}

function onFileChange(e: Event) {
  const target = e.target as HTMLInputElement
  if (target.files && target.files.length > 0) {
    addFiles(target.files)
    target.value = ''  // 允许重复选同一文件
  }
}

function onDrop(e: DragEvent) {
  e.preventDefault()
  e.stopPropagation()
  dragOver.value = false
  if (!e.dataTransfer || e.dataTransfer.files.length === 0) return
  addFiles(e.dataTransfer.files)
}

function onDragOver(e: DragEvent) {
  e.preventDefault()
  dragOver.value = true
}

function onDragLeave(e: DragEvent) {
  // 离开整个组件区域才取消高亮
  if (e.target === e.currentTarget) {
    dragOver.value = false
  }
}

async function onSend() {
  if (!canSend.value) return
  const value = text.value
  const atts = attachments.value.slice()
  text.value = ''        // 清空 v-model 绑定的 ref（关键，否则 Vue 会把旧值写回 DOM）
  attachments.value = []
  reset()                // 清空 DOM textarea
  resize()
  await chat.sendMessage(value, atts)
}

function onKeydown(e: KeyboardEvent) {
  // Enter 发送，Shift+Enter 换行
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
    e.preventDefault()
    onSend()
  }
}

function onStop() {
  chat.stopStreaming()
}

function fmtSize(n?: number) {
  if (!n) return ''
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / 1024 / 1024).toFixed(2)} MB`
}
</script>

<template>
  <div
    class="px-4 pb-4 pt-2 bg-gradient-to-t from-bg-primary to-transparent"
    @drop.prevent.stop="onDrop"
    @dragover.prevent="onDragOver"
    @dragleave="onDragLeave"
  >
    <div class="max-w-4xl mx-auto">
      <!-- 拖拽提示遮罩 -->
      <div
        v-if="dragOver"
        class="mb-2 rounded-2xl border-2 border-dashed border-accent bg-accent/10 px-4 py-3 text-sm text-accent text-center pointer-events-none"
      >
        松开鼠标以上传文件
      </div>

      <!-- 已附上的文件预览 -->
      <div
        v-if="attachments.length > 0"
        class="mb-2 flex flex-wrap gap-2"
      >
        <div
          v-for="(att, i) in attachments"
          :key="i"
          class="group flex items-center gap-2 pl-2.5 pr-1.5 py-1 rounded-lg border border-border-subtle bg-bg-primary text-xs"
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" class="text-text-secondary">
            <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" />
            <polyline points="14 2 14 8 20 8" />
          </svg>
          <span class="truncate max-w-[180px]" :title="att.filename">{{ att.filename }}</span>
          <span v-if="att.size" class="text-text-tertiary text-[10px]">{{ fmtSize(att.size) }}</span>
          <button
            class="p-0.5 rounded hover:bg-bg-hover text-text-tertiary hover:text-red-500 transition-colors"
            title="移除"
            @click="removeAttachment(i)"
          >
            <svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
              <line x1="18" y1="6" x2="6" y2="18" />
              <line x1="6" y1="6" x2="18" y2="18" />
            </svg>
          </button>
        </div>
      </div>

      <div
        class="flex items-end gap-2 px-3 py-2 rounded-2xl border bg-bg-primary shadow-sm focus-within:shadow-md transition-all"
        :class="dragOver ? 'border-accent' : 'border-border-subtle focus-within:border-accent/50'"
      >
        <input
          ref="fileInput"
          type="file"
          multiple
          class="hidden"
          @change="onFileChange"
        />
        <button
          class="shrink-0 p-1.5 rounded-md text-text-tertiary hover:text-text-primary hover:bg-bg-hover transition-colors disabled:opacity-50"
          :title="uploading ? '上传中…' : chat.isStreaming ? '智助回答中…' : '上传附件'"
          :disabled="uploading || chat.isStreaming"
          @click="fileInput?.click()"
        >
          <svg v-if="uploading" class="animate-spin" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M21 12a9 9 0 1 1-6.219-8.56" stroke-linecap="round" />
          </svg>
          <svg v-else width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48" />
          </svg>
        </button>

        <textarea
          ref="ta"
          v-model="text"
          rows="1"
          :disabled="chat.isStreaming || uploading"
          :placeholder="
            uploading ? '上传中…'
            : chat.isStreaming ? '智助正在回答，请稍候…'
            : '发送消息…（Enter 发送，Shift+Enter 换行，可拖拽文件上传）'
          "
          class="flex-1 bg-transparent border-0 outline-none resize-none py-1.5 text-base leading-relaxed placeholder:text-text-tertiary max-h-[200px] disabled:opacity-60 disabled:cursor-not-allowed"
          @input="resize()"
          @keydown="onKeydown"
        ></textarea>

        <!-- 发送 / 停止按钮 -->
        <button
          v-if="!chat.isStreaming"
          class="shrink-0 w-8 h-8 rounded-lg flex items-center justify-center transition-all"
          :class="
            canSend
              ? 'bg-accent hover:bg-accent-hover text-white hover:scale-105'
              : 'bg-bg-hover text-text-tertiary cursor-not-allowed'
          "
          :disabled="!canSend"
          @click="onSend"
          title="发送"
        >
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5">
            <line x1="22" y1="2" x2="11" y2="13" />
            <polygon points="22 2 15 22 11 13 2 9 22 2" />
          </svg>
        </button>

        <button
          v-else
          class="shrink-0 w-8 h-8 rounded-lg bg-red-500 hover:bg-red-600 text-white flex items-center justify-center transition-colors"
          @click="onStop"
          title="停止生成"
        >
          <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor">
            <rect x="6" y="6" width="12" height="12" rx="1.5" />
          </svg>
        </button>
      </div>

      <p class="text-center text-[11px] text-text-tertiary mt-2">
        多 Agent 系统可能产生不准确的信息。请核查重要内容。
      </p>
    </div>
  </div>
</template>
