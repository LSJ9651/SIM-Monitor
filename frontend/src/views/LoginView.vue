<template>
  <div class="login-page">
    <div class="login-card">
      <div class="login-brand">
        <div class="brand-mark">SM</div>
        <div>
          <div class="brand-title">SIM-Monitor</div>
          <div class="brand-subtitle">中国电信话费与流量监控</div>
        </div>
      </div>

      <h1>{{ isSetup ? '首次启动设置' : '管理员登录' }}</h1>
      <p class="lead">
        {{
          isSetup
            ? '请设置管理后台密码。密码仅保存为 Argon2 哈希，不会明文落盘。'
            : '请输入管理员密码。管理后台不开放注册，请通过 SSH 隧道访问。'
        }}
      </p>

      <el-alert v-if="errorMessage" :title="errorMessage" type="error" show-icon :closable="false" style="margin-bottom: 16px" />

      <el-form label-position="top" @submit.prevent="submit">
        <el-form-item label="管理员密码">
          <el-input
            v-model="password"
            type="password"
            show-password
            size="large"
            autocomplete="current-password"
            placeholder="请输入密码"
            maxlength="128"
            @keyup.enter="submit"
          />
        </el-form-item>
        <el-form-item v-if="isSetup" label="再次输入密码">
          <el-input
            v-model="confirmPassword"
            type="password"
            show-password
            size="large"
            autocomplete="new-password"
            placeholder="请再次输入密码"
            maxlength="128"
            @keyup.enter="submit"
          />
        </el-form-item>
        <el-button type="primary" size="large" :loading="submitting" style="width: 100%" @click="submit">
          {{ isSetup ? '设置密码并进入' : '登录' }}
        </el-button>
      </el-form>

      <div class="security-note">
        <strong>安全提示：</strong>本服务应只监听服务器回环地址，并通过 SSH 隧道访问；请勿将管理端口直接暴露到公网。
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ApiException, authState, initializeAuth, login, setupAdmin } from '../api/client'

const router = useRouter()
const password = ref('')
const confirmPassword = ref('')
const submitting = ref(false)
const errorMessage = ref('')

const isSetup = computed(() => authState.setupRequired)

onMounted(async () => {
  if (!authState.initialized) {
    await initializeAuth()
  }
  if (authState.authenticated) {
    await router.replace('/dashboard')
  }
})

async function submit() {
  errorMessage.value = ''
  if (!password.value) {
    errorMessage.value = '请输入管理员密码'
    return
  }
  if (isSetup.value) {
    if (password.value !== confirmPassword.value) {
      errorMessage.value = '两次输入的密码不一致'
      return
    }
  }
  submitting.value = true
  try {
    if (isSetup.value) {
      await setupAdmin(password.value)
      ElMessage.success('管理员密码已设置')
    } else {
      await login(password.value)
      ElMessage.success('登录成功')
    }
    password.value = ''
    confirmPassword.value = ''
    await router.replace('/dashboard')
  } catch (error) {
    if (error instanceof ApiException) {
      errorMessage.value = error.message
    } else {
      errorMessage.value = '操作失败，请稍后重试'
    }
  } finally {
    submitting.value = false
  }
}
</script>
