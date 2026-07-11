import { ref, nextTick } from 'vue'

/**
 * textarea 自适应高度（最大 200px，超出后滚动）。
 * 调用方需在 @input 事件中调 resize()。
 */
export function useTextareaResize(maxHeight = 200) {
  const ta = ref<HTMLTextAreaElement | null>(null)

  async function resize() {
    const node = ta.value
    if (!node) return
    node.style.height = 'auto'
    await nextTick()
    node.style.height = `${Math.min(node.scrollHeight, maxHeight)}px`
  }

  function reset() {
    const node = ta.value
    if (!node) return
    node.style.height = 'auto'
    node.value = ''
  }

  return { ta, resize, reset }
}
