import { marked } from 'marked'
import hljs from 'highlight.js'
import DOMPurify from 'dompurify'

// 钉在 marked v4，使用内置 highlight 选项（v5+ 移除了，需要 marked-highlight 扩展）
marked.setOptions({
  breaks: true, // 单换行转 <br>
  gfm: true, // GitHub Flavored Markdown
  headerIds: false,
  mangle: false,
  highlight(code: string, lang: string): string {
    try {
      if (lang && hljs.getLanguage(lang)) {
        return hljs.highlight(code, { language: lang }).value
      }
      return hljs.highlightAuto(code).value
    } catch {
      return code
    }
  },
})

const PURIFY_CONFIG = {
  // 允许 copy 按钮的 data-code 属性（用于复制代码内容）
  ADD_ATTR: ['target', 'data-code'],
  FORBID_TAGS: ['style', 'script', 'iframe', 'object', 'embed'],
  FORBID_ATTR: ['onerror', 'onload', 'onclick'],
}

/** 转义 attr 中的引号，让 data-code="..." 安全 */
function escapeAttr(s: string): string {
  return s
    .replace(/&/g, '&amp;')
    .replace(/"/g, '&quot;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
}

/**
 * 给每个 <pre><code>...</code></pre> 包一层带复制按钮的 wrapper。
 * 用 data-code 存原始代码（HTML 转义后），按钮点击时由全局 delegate 还原并复制。
 */
function addCodeCopyButtons(html: string): string {
  // 匹配 marked 输出的 <pre><code class="language-xxx">...</code></pre> 或裸 <pre><code>...</code></pre>
  // 用 [sS]+? 非贪婪跨行匹配
  return html.replace(
    /<pre><code(?:\s+class="([^"]*)")?>([\s\S]*?)<\/code><\/pre>/g,
    (_full, langClass: string | undefined, innerHtml: string) => {
      // 从高亮后的 HTML 中还原纯文本：去掉标签即可
      // （内容已被 marked HTML-escape，这里只去 tag）
      const text = innerHtml.replace(/<[^>]+>/g, '')
      const encoded = escapeAttr(text)
      const lang = (langClass || '').replace('language-', '') || ''
      const langLabel = lang ? `<span class="code-lang">${escapeAttr(lang)}</span>` : ''
      return (
        `<div class="code-block-wrapper">` +
        `<div class="code-block-header">` +
        langLabel +
        `<button type="button" class="code-copy-btn" data-code="${encoded}" title="复制代码">` +
        `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">` +
        `<rect x="9" y="9" width="13" height="13" rx="2" />` +
        `<path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" />` +
        `</svg>` +
        `<span class="code-copy-label">复制</span>` +
        `</button>` +
        `</div>` +
        `<pre><code${langClass ? ` class="${langClass}"` : ''}>${innerHtml}</code></pre>` +
        `</div>`
      )
    },
  )
}

/**
 * 安全渲染 Markdown 为 HTML（防 XSS）。
 * 永远不要直接 v-html 未经此函数处理的 LLM 输出。
 */
export function renderMarkdown(md: string): string {
  if (!md) return ''
  const dirty = marked.parse(md, { async: false }) as string
  const withCopy = addCodeCopyButtons(dirty)
  return DOMPurify.sanitize(withCopy, PURIFY_CONFIG)
}
