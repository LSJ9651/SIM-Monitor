<template>
  <div class="page-shell">
    <div class="page-header">
      <div>
        <h1>系统设置</h1>
        <p class="page-desc">管理管理员密码、历史保留期限、数据库备份恢复、运行状态和脱敏日志。</p>
      </div>
      <el-button :loading="loading" @click="loadAll">
        <el-icon><Refresh /></el-icon>
        刷新
      </el-button>
    </div>

    <div class="card">
      <h2 class="card-title">系统运行状态</h2>
      <el-descriptions v-if="status" :column="2" border size="small">
        <el-descriptions-item label="版本">{{ status.version }}</el-descriptions-item>
        <el-descriptions-item label="时区">{{ status.timezone }}</el-descriptions-item>
        <el-descriptions-item label="数据库大小">{{ formatBytes(status.database_size_bytes) }}</el-descriptions-item>
        <el-descriptions-item label="服务器时间（北京时间）">{{ status.server_time_beijing }}</el-descriptions-item>
        <el-descriptions-item label="调度状态">
          {{ status.scheduler?.schedule?.enabled ? '已启用' : '已关闭' }}
          <span class="muted"> · 下次 {{ status.scheduler?.next_run_at_beijing || '未安排' }}</span>
        </el-descriptions-item>
        <el-descriptions-item label="最近备份">{{ status.last_backup?.created_at_beijing || '尚未备份' }}</el-descriptions-item>
        <el-descriptions-item label="SMTP 配置">
          <el-tag :type="status.notification_readiness.email ? 'success' : 'info'" effect="light">
            {{ status.notification_readiness.email ? '已配置' : '未配置' }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="Telegram 配置">
          <el-tag :type="status.notification_readiness.telegram ? 'success' : 'info'" effect="light">
            {{ status.notification_readiness.telegram ? '已配置' : '未配置' }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="飞书配置">
          <el-tag :type="status.notification_readiness.feishu ? 'success' : 'info'" effect="light">
            {{ status.notification_readiness.feishu ? '已配置' : '未配置' }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="数据目录" :span="2">
          <span class="mono" style="font-size: 12px">{{ status.data_dir_display }}</span>
        </el-descriptions-item>
      </el-descriptions>
    </div>

    <div class="card">
      <h2 class="card-title">修改管理员密码</h2>
      <el-form label-width="130px" label-position="left" style="max-width: 640px">
        <el-form-item label="当前密码">
          <el-input v-model="passwordForm.current" type="password" show-password autocomplete="current-password" maxlength="128" />
        </el-form-item>
        <el-form-item label="新密码">
          <el-input v-model="passwordForm.next" type="password" show-password autocomplete="new-password" maxlength="128" />
        </el-form-item>
        <el-form-item label="确认新密码">
          <el-input v-model="passwordForm.confirm" type="password" show-password autocomplete="new-password" maxlength="128" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="changingPassword" @click="submitPassword">修改密码</el-button>
          <span class="muted" style="margin-left: 12px; font-size: 12px">修改成功后其他登录会话全部失效</span>
        </el-form-item>
      </el-form>
    </div>

    <div class="card">
      <h2 class="card-title">历史数据保留</h2>
      <div class="toolbar">
        <span>保留最近</span>
        <el-input-number v-model="retentionDays" :min="1" :max="3650" />
        <span>天的查询历史和通知日志</span>
        <el-button type="primary" :loading="savingRetention" @click="saveRetention">保存期限</el-button>
        <el-button :loading="cleaning" @click="cleanupRetention">立即清理过期记录</el-button>
      </div>
      <div class="notice-strip" style="margin-top: 12px">
        清理只删除过期的查询历史、套餐明细和通知日志，不会删除账户、加密凭证或当前设置。
      </div>
    </div>

    <div class="card">
      <div class="toolbar" style="margin-bottom: 12px">
        <h2 class="card-title" style="margin: 0">数据库备份与恢复</h2>
        <span class="toolbar-spacer"></span>
        <el-button type="primary" :loading="creatingBackup" @click="createBackup">立即备份</el-button>
      </div>
      <el-table v-if="backups.length" :data="backups" stripe size="small">
        <el-table-column prop="name" label="备份文件" min-width="260">
          <template #default="{ row }"><span class="mono" style="font-size: 12px">{{ row.name }}</span></template>
        </el-table-column>
        <el-table-column label="创建时间（北京时间）" min-width="175">
          <template #default="{ row }">{{ row.created_at_beijing }}</template>
        </el-table-column>
        <el-table-column label="大小" width="100">
          <template #default="{ row }">{{ formatBytes(row.size_bytes) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="175" fixed="right">
          <template #default="{ row }">
            <el-button size="small" @click="downloadBackup(row)">下载</el-button>
            <el-button size="small" type="danger" plain @click="restoreBackup(row)">恢复</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-else class="empty-state">还没有数据库备份。</div>
      <div class="warning-strip" style="margin-top: 12px">
        恢复备份会覆盖当前数据库并注销所有登录会话。恢复前系统会自动创建一份当前数据库的安全备份。请同时安全保存 <span class="mono">SIM_ENCRYPTION_KEY</span>，没有密钥将无法解密凭证。
      </div>
    </div>

    <div class="card">
      <div class="toolbar" style="margin-bottom: 12px">
        <h2 class="card-title" style="margin: 0">运行日志</h2>
        <span class="toolbar-spacer"></span>
        <el-button size="small" :loading="loadingLogs" @click="loadLogs">刷新日志</el-button>
      </div>
      <pre class="log-viewer">{{ logLines.length ? logLines.join('\n') : '暂无日志记录' }}</pre>
      <div class="muted" style="font-size: 12px; margin-top: 8px">日志已做手机号、Bearer Token、长十六进制凭证等自动脱敏。</div>
    </div>

    <div class="card">
      <h2 class="card-title">SSH 维护命令</h2>
      <div class="muted" style="font-size: 13px; line-height: 1.8">
        忘记管理员密码时，在服务器项目目录执行：
        <div class="mono" style="margin-top: 8px; padding: 10px; background: #f4f7fa; border-radius: 8px">
          docker compose exec sim-monitor python -m app.cli reset-password
        </div>
        <div class="mono" style="margin-top: 6px; padding: 10px; background: #f4f7fa; border-radius: 8px">
          docker compose exec sim-monitor python -m app.cli backup
        </div>
        <div class="mono" style="margin-top: 6px; padding: 10px; background: #f4f7fa; border-radius: 8px">
          docker compose exec sim-monitor python -m app.cli status
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Refresh } from '@element-plus/icons-vue'
import { ApiException, api, changePassword, resetAuthState } from '../api/client'
import type { BackupInfo, SystemStatus } from '../types'
import { formatBytes } from '../utils/format'

const router = useRouter()
const status = ref<SystemStatus | null>(null)
const backups = ref<BackupInfo[]>([])
const logLines = ref<string[]>([])
const retentionDays = ref(365)
const loading = ref(false)
const loadingLogs = ref(false)
const creatingBackup = ref(false)
const savingRetention = ref(false)
const cleaning = ref(false)
const changingPassword = ref(false)
const passwordForm = reactive({ current: '', next: '', confirm: '' })

async function loadAll() {
  loading.value = true
  try {
    const [statusData, backupData, settingsData] = await Promise.all([
      api.get<SystemStatus>('/system/status'),
      api.get<{ items: BackupInfo[] }>('/system/backups'),
      api.get<{ retention_days: number }>('/system/settings'),
    ])
    status.value = statusData
    backups.value = backupData.items
    retentionDays.value = settingsData.retention_days
    await loadLogs()
  } catch (error) {
    if (error instanceof ApiException && error.status !== 401) ElMessage.error(error.message)
  } finally {
    loading.value = false
  }
}

async function loadLogs() {
  loadingLogs.value = true
  try {
    const data = await api.get<{ lines: string[] }>('/system/logs?lines=200')
    logLines.value = data.lines
  } catch (error) {
    if (error instanceof ApiException && error.status !== 401) ElMessage.error(error.message)
  } finally {
    loadingLogs.value = false
  }
}

async function submitPassword() {
  if (!passwordForm.current || !passwordForm.next) {
    ElMessage.error('请填写当前密码和新密码')
    return
  }

  if (passwordForm.next !== passwordForm.confirm) {
    ElMessage.error('两次输入的新密码不一致')
    return
  }
  changingPassword.value = true
  try {
    await changePassword(passwordForm.current, passwordForm.next)
    passwordForm.current = ''
    passwordForm.next = ''
    passwordForm.confirm = ''
    ElMessage.success('管理员密码已修改，其他会话已失效')
  } catch (error) {
    ElMessage.error(error instanceof ApiException ? error.message : '修改密码失败')
  } finally {
    changingPassword.value = false
  }
}

async function saveRetention() {
  savingRetention.value = true
  try {
    const data = await api.put<{ retention_days: number }>('/system/settings', {
      retention_days: retentionDays.value,
    })
    retentionDays.value = data.retention_days
    ElMessage.success(`历史保留期限已设置为 ${data.retention_days} 天`)
  } catch (error) {
    ElMessage.error(error instanceof ApiException ? error.message : '保存保留期限失败')
  } finally {
    savingRetention.value = false
  }
}

async function cleanupRetention() {
  try {
    await ElMessageBox.confirm(`确认清理 ${retentionDays.value} 天以前的查询历史和通知日志？`, '清理过期历史', {
      type: 'warning',
      confirmButtonText: '确认清理',
      cancelButtonText: '取消',
    })
    cleaning.value = true
    const result = await api.post<{ deleted_query_records: number }>('/system/retention/cleanup')
    ElMessage.success(`已清理 ${result.deleted_query_records} 条过期查询记录`)
    await loadAll()
  } catch (error) {
    if (error !== 'cancel' && error !== 'close') {
      ElMessage.error(error instanceof ApiException ? error.message : '清理失败')
    }
  } finally {
    cleaning.value = false
  }
}

async function createBackup() {
  creatingBackup.value = true
  try {
    const data = await api.post<BackupInfo>('/system/backups')
    ElMessage.success(`备份已创建：${data.name}`)
    await loadAll()
  } catch (error) {
    ElMessage.error(error instanceof ApiException ? error.message : '创建备份失败')
  } finally {
    creatingBackup.value = false
  }
}

function downloadBackup(backup: BackupInfo) {
  const link = document.createElement('a')
  link.href = backup.download_url
  link.download = backup.name
  document.body.appendChild(link)
  link.click()
  link.remove()
}

async function restoreBackup(backup: BackupInfo) {
  try {
    await ElMessageBox.confirm(
      `恢复 ${backup.name} 会覆盖当前数据库并注销所有登录会话，确认继续？`,
      '恢复数据库备份',
      { type: 'warning', confirmButtonText: '确认恢复', cancelButtonText: '取消' },
    )
    await api.post(`/system/backups/${backup.name}/restore`, { confirm: true })
    resetAuthState()
    ElMessage.success('备份已恢复，请重新登录')
    await router.replace('/login')
  } catch (error) {
    if (error !== 'cancel' && error !== 'close') {
      ElMessage.error(error instanceof ApiException ? error.message : '恢复备份失败')
    }
  }
}

onMounted(loadAll)
</script>
