import { ref, nextTick, watch, onMounted, onBeforeUnmount, type Ref } from 'vue'

/**
 * 智能粘底滚动：仅当用户已经在底部附近时才自动滚动；
 * 用户主动上滑浏览时不抢占。
 */
export function useAutoScroll(trigger: Ref<any>) {
  const el = ref<HTMLElement | null>(null)
  const stick = ref(true)
  const threshold = 80 // px

  function onScroll() {
    const node = el.value
    if (!node) return
    const distance = node.scrollHeight - node.scrollTop - node.clientHeight
    stick.value = distance < threshold
  }

  function scrollToBottom(smooth = false) {
    if (!stick.value || !el.value) return
    el.value.scrollTo({
      top: el.value.scrollHeight,
      behavior: smooth ? 'smooth' : 'auto',
    })
  }

  function forceScrollToBottom(smooth = true) {
    if (!el.value) return
    el.value.scrollTo({
      top: el.value.scrollHeight,
      behavior: smooth ? 'smooth' : 'auto',
    })
  }

  watch(
    trigger,
    () => {
      nextTick(() => scrollToBottom(true))
    },
    { deep: true },
  )

  onMounted(() => {
    nextTick(() => scrollToBottom(false))
  })

  onBeforeUnmount(() => {
    el.value = null
  })

  return { scrollRef: el, onScroll, scrollToBottom, forceScrollToBottom, stick }
}
