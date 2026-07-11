import { createApp } from 'vue'
import { createPinia } from 'pinia'
import hljsVuePlugin from '@highlightjs/vue-plugin'
import 'highlight.js/styles/github-dark.css'

import App from './App.vue'
import router from './router'
import { copyText } from './utils/format'
import './assets/styles/main.css'

const app = createApp(App)
app.use(createPinia())
app.use(router)
app.use(hljsVuePlugin)
app.mount('#app')

// ── 全局 delegate：处理 markdown 代码块右上角复制按钮点击 ──
// renderMarkdown 给每个 <pre><code> 包了一层带 .code-copy-btn 的 wrapper，
// 这里用事件委托响应点击，避免在每个 MessageBubble 实例里挂 watcher。
document.addEventListener('click', async (e: Event) => {
  const target = e.target as HTMLElement | null
  if (!target) return
  const btn = target.closest<HTMLElement>('.code-copy-btn')
  if (!btn) return

  // 已是 copied 状态时点击不再重复复制
  if (btn.classList.contains('copied')) return

  const raw = btn.getAttribute('data-code') || ''
  // data-code 经 HTML escape 过，取出来浏览器已自动反转义
  const text = decodeHtmlEntities(raw)
  const ok = await copyText(text)
  if (!ok) return

  btn.classList.add('copied')
  const label = btn.querySelector<HTMLElement>('.code-copy-label')
  const oldText = label?.textContent
  if (label) label.textContent = '已复制'
  setTimeout(() => {
    btn.classList.remove('copied')
    if (label && oldText) label.textContent = oldText
  }, 1500)
})

function decodeHtmlEntities(s: string): string {
  // textarea trick：让浏览器自动反转义 HTML 实体
  const ta = document.createElement('textarea')
  ta.innerHTML = s
  return ta.value
}
