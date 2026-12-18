import { createRouter, createWebHistory } from 'vue-router'
import { authState, initializeAuth } from '../api/client'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('../views/LoginView.vue'),
      meta: { public: true, title: '登录' },
    },
    {
      path: '/',
      component: () => import('../layout/AdminLayout.vue'),
      children: [
        { path: '', redirect: '/dashboard' },
        {
          path: 'dashboard',
          name: 'dashboard',
          component: () => import('../views/DashboardView.vue'),
          meta: { title: '仪表盘' },
        },
        {
          path: 'accounts',
          name: 'accounts',
          component: () => import('../views/AccountsView.vue'),
          meta: { title: '账户管理' },
        },
        {
          path: 'history',
          name: 'history',
          component: () => import('../views/HistoryView.vue'),
          meta: { title: '历史数据' },
        },
        {
          path: 'scheduler',
          name: 'scheduler',
          component: () => import('../views/SchedulerView.vue'),
          meta: { title: '定时任务' },
        },
        {
          path: 'notifications',
          name: 'notifications',
          component: () => import('../views/NotificationsView.vue'),
          meta: { title: '通知设置' },
        },
        {
          path: 'settings',
          name: 'settings',
          component: () => import('../views/SettingsView.vue'),
          meta: { title: '系统设置' },
        },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: '/dashboard' },
  ],
})

router.beforeEach(async (to) => {
  if (!authState.initialized) {
    await initializeAuth()
  }
  if (to.meta.public) {
    if (authState.authenticated && to.path === '/login') {
      return '/dashboard'
    }
    return true
  }
  if (!authState.authenticated) {
    return { path: '/login', query: authState.setupRequired ? { setup: '1' } : {} }
  }
  return true
})

export default router
