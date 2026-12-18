<template>
  <el-container class="admin-shell">
    <el-aside v-if="!isMobile" width="226px" class="admin-aside">
      <div class="brand-block">
        <div class="brand-mark">SM</div>
        <div>
          <div class="brand-title">SIM-Monitor</div>
          <div class="brand-subtitle">电信账户监控中心</div>
        </div>
      </div>
      <el-menu class="sidebar-menu" :default-active="activePath" router>
        <el-menu-item v-for="item in menuItems" :key="item.path" :index="item.path">
          <el-icon><component :is="item.icon" /></el-icon>
          <span>{{ item.label }}</span>
        </el-menu-item>
      </el-menu>
    </el-aside>

    <el-container>
      <el-header class="admin-header">
        <div class="header-title">
          <el-button v-if="isMobile" text circle class="mobile-only" @click="drawerVisible = true">
            <el-icon size="20"><Menu /></el-icon>
          </el-button>
          <span>{{ pageTitle }}</span>
        </div>
        <div class="toolbar">
          <el-tag type="success" effect="plain" round>SSH 受保护访问</el-tag>
          <el-button text @click="handleLogout">
            <el-icon><SwitchButton /></el-icon>
            <span style="margin-left: 5px">退出</span>
          </el-button>
        </div>
      </el-header>

      <el-main class="admin-main">
        <router-view />
      </el-main>
    </el-container>

    <el-drawer v-model="drawerVisible" direction="ltr" size="250px" :with-header="false">
      <div style="background: var(--sim-sidebar); min-height: 100%; margin: -20px; padding: 0">
        <div class="brand-block">
          <div class="brand-mark">SM</div>
          <div>
            <div class="brand-title">SIM-Monitor</div>
            <div class="brand-subtitle">电信账户监控中心</div>
          </div>
        </div>
        <el-menu class="sidebar-menu" :default-active="activePath" router @select="drawerVisible = false">
          <el-menu-item v-for="item in menuItems" :key="item.path" :index="item.path">
            <el-icon><component :is="item.icon" /></el-icon>
            <span>{{ item.label }}</span>
          </el-menu-item>
        </el-menu>
      </div>
    </el-drawer>
  </el-container>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  Bell,
  Clock,
  CreditCard,
  DataBoard,
  Menu,
  Setting,
  SwitchButton,
  Timer,
} from '@element-plus/icons-vue'
import { authState, logout } from '../api/client'

const route = useRoute()
const router = useRouter()
const drawerVisible = ref(false)
const isMobile = ref(window.innerWidth < 900)

const menuItems = [
  { path: '/dashboard', label: '仪表盘', icon: DataBoard },
  { path: '/accounts', label: '账户管理', icon: CreditCard },
  { path: '/history', label: '历史数据', icon: Clock },
  { path: '/scheduler', label: '定时任务', icon: Timer },
  { path: '/notifications', label: '通知设置', icon: Bell },
  { path: '/settings', label: '系统设置', icon: Setting },
]

const activePath = computed(() => route.path)
const pageTitle = computed(() => (route.meta.title as string) || 'SIM-Monitor')

function onResize() {
  isMobile.value = window.innerWidth < 900
}

function onAuthRequired() {
  router.replace('/login')
}

onMounted(() => {
  window.addEventListener('resize', onResize)
  window.addEventListener('sim-auth-required', onAuthRequired)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  window.removeEventListener('sim-auth-required', onAuthRequired)
})

async function handleLogout() {
  try {
    await logout()
  } catch {
    // Local auth state is cleared even if the request fails.
  }
  if (!authState.authenticated) {
    ElMessage.success('已退出登录')
    await router.replace('/login')
  }
}
</script>
