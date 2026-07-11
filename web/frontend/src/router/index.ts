import { createRouter, createWebHistory } from 'vue-router'
import type { RouteRecordRaw } from 'vue-router'
import ChatView from '@/components/chat/ChatView.vue'

const routes: RouteRecordRaw[] = [
  { path: '/', redirect: '/session/new' },
  {
    path: '/session/:id',
    name: 'session',
    component: ChatView,
    props: true,
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

export default router
