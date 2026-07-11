<script setup lang="ts">
import { onMounted, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useChatStore } from '@/stores/chat'
import HeaderBar from '@/components/layout/HeaderBar.vue'
import MessageList from './MessageList.vue'
import MessageInput from './MessageInput.vue'

const chat = useChatStore()
const route = useRoute()

async function syncFromRoute() {
  const id = route.params.id as string
  if (id && id !== 'new' && id !== chat.currentSessionId) {
    await chat.switchSession(id)
  } else if (id === 'new') {
    chat.currentSessionId = null
    chat.messages = []
  }
}

onMounted(syncFromRoute)
watch(() => route.params.id, syncFromRoute)
</script>

<template>
  <div class="flex flex-col h-full w-full">
    <HeaderBar />

    <MessageList />

    <MessageInput />
  </div>
</template>
