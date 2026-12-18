<template>
  <div class="page-shell">
    <div class="page-header">
      <div>
        <h1>通知设置</h1>
        <p class="page-desc">配置查询完成通知和异常提醒。SMTP 账号密码、Telegram Bot Token 和飞书 Webhook 只通过服务器环境变量提供，不会保存到数据库。</p>
      </div>
      <div class="toolbar">
        <el-button :loading="loading" @click="loadAll">
          <el-icon><Refresh /></el-icon>
          刷新
        </el-button>
        <el-button :loading="saving" @click="save">保存设置</el-button>
        <el-button type="primary" :loading="testing" @click="testNotification">发送测试通知</el-button>
      </div>
    </div>

    <div class="card">
      <h2 class="card-title">通知渠道与规则</h2>
      <el-form label-width="150px" label-position="left">
        <el-form-item label="启用通知">
          <el-switch v-model="form.enabled" />
          <span class="muted" style="margin-left: 12px; font-size: 12px">关闭后仍会记录异常状态，但不会发送消息</span>
        </el-form-item>
        <el-form-item label="通知渠道">
          <el-radio-group v-model="form.channel">
            <el-radio-button value="none">不配置</el-radio-button>
            <el-radio-button value="email">邮件</el-radio-button>
            <el-radio-button value="telegram">Telegram</el-radio-button>
            <el-radio-button value="feishu">飞书</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="form.channel === 'email'" label="接收邮箱">
          <el-input v-model="form.email_to" placeholder="owner@example.com" style="max-width: 360px" />
          <el-tag v-if="!settings?.readiness.email" type="warning" effect="light" style="margin-left: 10px">
            服务器尚未配置 SMTP_HOST 等环境变量
          </el-tag>
        </el-form-item>
        <el-form-item v-if="form.channel === 'telegram'" label="Telegram Chat ID">
          <el-input v-model="form.telegram_chat_id" placeholder="例如：123456789" style="max-width: 360px" />
          <el-tag v-if="!settings?.readiness.telegram" type="warning" effect="light" style="margin-left: 10px">
            服务器尚未配置 TELEGRAM_BOT_TOKEN
          </el-tag>
        </el-form-item>

        <el-form-item v-if="form.channel === 'feishu'" label="飞书群机器人">
          <div>
            <el-tag :type="settings?.readiness.feishu ? 'success' : 'warning'" effect="light">
              {{ settings?.readiness.feishu ? '服务器已配置 FEISHU_WEBHOOK_URL' : '服务器尚未配置 FEISHU_WEBHOOK_URL' }}
            </el-tag>
            <div class="muted" style="font-size: 12px; margin-top: 6px">
              在服务器 .env 中设置 FEISHU_WEBHOOK_URL（飞书自定义机器人 V2 Webhook），可选设置 FEISHU_WEBHOOK_SECRET 开启签名校验；重启服务后生效。
            </div>
          </div>
        </el-form-item>
        <el-form-item label="通知触发">
          <el-checkbox v-model="form.notify_on_schedule">定时查询完成后推送结果</el-checkbox>
          <el-checkbox v-model="form.notify_on_manual">手动查询完成后推送结果</el-checkbox>
          <el-checkbox v-model="form.notify_on_anomaly">出现异常时推送提醒</el-checkbox>
        </el-form-item>

        <el-form-item label="异常阈值">
          <div class="toolbar" style="row-gap: 10px">
            <span>余额低于</span>
            <el-input-number v-model="form.low_balance_yuan" :min="0" :max="1000000" :precision="2" :step="1" style="width: 130px" />
            <span>元</span>
            <span style="margin-left: 16px">剩余流量低于</span>
            <el-input-number v-model="form.low_flow_mb" :min="0" :max="100000000" :step="100" style="width: 150px" />
            <span>MB</span>
            <span style="margin-left: 16px">连续失败</span>
            <el-input-number v-model="form.consecutive_failure_threshold" :min="1" :max="100" style="width: 110px" />
            <span>次</span>
          </div>
        </el-form-item>

        <el-form-item label="推送字段" class="push-fields-form-item">
          <div class="field-preview-layout">
            <div class="field-switch-panel">
              <div v-for="field in fieldOptions" :key="field.key" class="field-switch-row">
                <div class="field-switch-copy">
                  <span class="field-switch-label">{{ field.label }}</span>
                  <span class="field-switch-desc">{{ field.description }}</span>
                </div>
                <el-switch
                  :model-value="form.fields.includes(field.key)"
                  :aria-label="field.label"
                  @change="toggleField(field.key, Boolean($event))"
                />
              </div>
            </div>

            <div class="message-preview-panel">
              <div class="message-preview-head">
                <div>
                  <div class="message-preview-title">消息预览</div>
                  <div class="message-preview-subtitle">使用固定示例数据，字段开关会实时更新预览</div>
                </div>
                <el-tag size="small" type="info" effect="plain">示例预览</el-tag>
              </div>
              <div class="message-preview-canvas">
                <div class="message-preview-bubble">
                  <div class="message-preview-subject">{{ previewSubject }}</div>
                  <div v-if="previewLines.length" class="message-preview-body">
                    <div v-for="line in previewLines" :key="line.key" class="message-preview-field">
                      {{ line.text }}
                    </div>
                  </div>
                  <div v-else class="message-preview-empty">请至少选择一个推送字段</div>
                </div>
              </div>
              <div class="message-preview-foot">实际发送时使用真实查询结果；流量保留一位小数，超出以负数显示，预览为固定示例。</div>
            </div>
          </div>
        </el-form-item>

        <el-form-item>
          <el-button type="primary" :loading="saving" @click="save">保存通知设置</el-button>
          <span class="muted" style="margin-left: 12px; font-size: 12px">发送测试通知前会自动保存当前设置</span>
        </el-form-item>
      </el-form>
    </div>

    <div class="notice-strip">
      同一个异常持续存在时只通知一次；异常恢复后再次发生才会重新通知。通知发送失败不会影响查询结果保存，失败原因会记录在通知日志中。
    </div>

    <div class="card">
      <div class="toolbar" style="margin-bottom: 12px">
        <h2 class="card-title" style="margin: 0">当前异常事件</h2>
        <span class="toolbar-spacer"></span>
        <el-button size="small" text @click="loadAll">刷新</el-button>
      </div>
      <el-table v-if="events.length" :data="events" stripe size="small">
        <el-table-column label="事件类型" min-width="150">
          <template #default="{ row }">{{ eventLabel(row.event_type) }}</template>
        </el-table-column>
        <el-table-column label="手机号" width="145">
          <template #default="{ row }"><span class="mono">{{ row.phone || '—' }}</span></template>
        </el-table-column>
        <el-table-column label="状态" width="95">
          <template #default="{ row }">
            <el-tag :type="row.active ? 'danger' : 'success'" effect="light">{{ row.active ? '持续中' : '已恢复' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="最近发送" min-width="165">
          <template #default="{ row }">{{ formatBeijing(row.last_sent_at) }}</template>
        </el-table-column>
        <el-table-column label="最近错误" min-width="190">
          <template #default="{ row }">{{ row.last_error || '—' }}</template>
        </el-table-column>
      </el-table>
      <div v-else class="empty-state">暂无异常事件记录。</div>
    </div>

    <div class="card">
      <div class="toolbar" style="margin-bottom: 12px">
        <h2 class="card-title" style="margin: 0">通知发送记录</h2>
        <span class="toolbar-spacer"></span>
        <span class="muted" style="font-size: 12px">最近 50 条</span>
      </div>
      <el-table v-if="logs.length" :data="logs" stripe size="small">
        <el-table-column label="时间" min-width="165">
          <template #default="{ row }">{{ formatBeijing(row.created_at) }}</template>
        </el-table-column>
        <el-table-column label="渠道" width="95">
          <template #default="{ row }">{{ channelLabel(row.channel) }}</template>
        </el-table-column>
        <el-table-column label="事件" min-width="140">
          <template #default="{ row }">{{ eventLabel(row.event_type) }}</template>
        </el-table-column>
        <el-table-column label="结果" width="85">
          <template #default="{ row }">
            <el-tag :type="row.status === 'sent' ? 'success' : row.status === 'failed' ? 'danger' : 'info'" effect="light">
              {{ row.status === 'sent' ? '成功' : row.status === 'failed' ? '失败' : '跳过' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="手机号" width="135">
          <template #default="{ row }"><span class="mono">{{ row.phone || '—' }}</span></template>
        </el-table-column>
        <el-table-column label="错误" min-width="230">
          <template #default="{ row }">{{ row.error_message || '—' }}</template>
        </el-table-column>
      </el-table>
      <div v-else class="empty-state">还没有通知发送记录。</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Refresh } from '@element-plus/icons-vue'
import { ApiException, api } from '../api/client'
import type { NotificationEvent, NotificationLog, NotificationSettings } from '../types'
import { formatBeijing } from '../utils/format'

const fieldOptions = [
  { key: 'phone', label: '手机号', description: '显示查询账户手机号' },
  { key: 'balance', label: '余额', description: '当前可用话费余额' },
  { key: 'flow_used_total', label: '已用/总流量', description: '通用+专用已用流量 / 通用+专用总流量' },
  { key: 'common_remaining_total', label: '剩余通用流量', description: '通用剩余或 -超出 / 通用总额' },
  { key: 'special_remaining_total', label: '剩余专用流量', description: '专用剩余或 -超出 / 专用总额' },
  { key: 'voice_remaining_total', label: '剩余语音通话', description: '语音剩余时长 / 语音总时长' },
  { key: 'packages_products', label: '流量包/产品名', description: '按流量包列出产品名称' },
  { key: 'query_status', label: '状态', description: '查询成功或失败状态' },
  { key: 'query_time', label: '查询时间', description: '查询结果时间（北京时间）' },
]

const previewRenderOrder = [
  { key: 'phone', label: '手机' },
  { key: 'balance', label: '余额' },
  { key: 'flow_used_total', label: '已用/总流量' },
  { key: 'common_remaining_total', label: '剩余通用流量' },
  { key: 'special_remaining_total', label: '剩余专用流量' },
  { key: 'voice_remaining_total', label: '剩余语音通话' },
  { key: 'packages_products', label: '流量包/产品名' },
  { key: 'query_status', label: '状态' },
  { key: 'query_time', label: '查询时间' },
]

const previewSampleValues: Record<string, string> = {
  phone: '13800000000',
  balance: '24.90 元',
  flow_used_total: '110.0 GB / 230.0 GB',
  common_remaining_total: '100.0 GB / 200.0 GB',
  special_remaining_total: '10.0 GB / 30.0 GB',
  voice_remaining_total: '90 分钟 / 100 分钟',
  packages_products: '国内通用流量（20GB流量体验包（24个月）_B、星卡升级计划（2024年二季度））；专用流量（星卡29元（2022版）-星卡29元（2022版）定向流量）',
  query_status: '成功',
  query_time: '2026-12-18 15:12:05',
}

const settings = ref<NotificationSettings | null>(null)
const logs = ref<NotificationLog[]>([])
const events = ref<NotificationEvent[]>([])
const loading = ref(false)
const saving = ref(false)
const testing = ref(false)
const form = reactive({
  enabled: false,
  channel: 'none' as 'none' | 'email' | 'telegram' | 'feishu',
  email_to: '',
  telegram_chat_id: '',
  notify_on_schedule: true,
  notify_on_anomaly: true,
  notify_on_manual: false,
  low_balance_yuan: 10,
  low_flow_mb: 1024,
  consecutive_failure_threshold: 3,
  fields: ['phone', 'balance', 'flow_used_total', 'common_remaining_total', 'special_remaining_total', 'voice_remaining_total', 'query_time'],
})

const previewSubject = computed(() => {
  if (form.notify_on_schedule) return '[SIM-Monitor] 定时查询完成'
  if (form.notify_on_manual) return '[SIM-Monitor] 手动查询完成'
  return '[SIM-Monitor] 查询完成通知'
})

const previewLines = computed(() =>
  previewRenderOrder
    .filter((item) => form.fields.includes(item.key))
    .map((item) => ({
      key: item.key,
      text: `${item.label}：${previewSampleValues[item.key]}`,
    })),
)

function toggleField(key: string, enabled: boolean) {
  const active = new Set(form.fields)
  if (enabled) active.add(key)
  else active.delete(key)
  form.fields = fieldOptions.map((field) => field.key).filter((fieldKey) => active.has(fieldKey))
}

function applySettings(data: NotificationSettings) {
  settings.value = data
  form.enabled = data.enabled
  form.channel = data.channel
  form.email_to = data.email_to
  form.telegram_chat_id = data.telegram_chat_id
  form.notify_on_schedule = data.notify_on_schedule
  form.notify_on_anomaly = data.notify_on_anomaly
  form.notify_on_manual = data.notify_on_manual
  form.low_balance_yuan = data.low_balance_cents / 100
  form.low_flow_mb = data.low_flow_mb
  form.consecutive_failure_threshold = data.consecutive_failure_threshold
  form.fields = [...data.fields]
}

async function loadAll() {
  loading.value = true
  try {
    const [settingsData, logData, eventData] = await Promise.all([
      api.get<NotificationSettings>('/notifications/settings'),
      api.get<{ items: NotificationLog[] }>('/notifications/logs?limit=50'),
      api.get<{ items: NotificationEvent[] }>('/notifications/events?limit=50'),
    ])
    applySettings(settingsData)
    logs.value = logData.items
    events.value = eventData.items
  } catch (error) {
    if (error instanceof ApiException && error.status !== 401) ElMessage.error(error.message)
  } finally {
    loading.value = false
  }
}

async function persistSettings() {
  if (!form.fields.length) {
    throw new ApiException(400, 'INVALID_FIELDS', '至少选择一个推送字段')
  }
  const data = await api.put<NotificationSettings>('/notifications/settings', {
    enabled: form.enabled,
    channel: form.channel,
    email_to: form.email_to,
    telegram_chat_id: form.telegram_chat_id,
    notify_on_schedule: form.notify_on_schedule,
    notify_on_anomaly: form.notify_on_anomaly,
    notify_on_manual: form.notify_on_manual,
    low_balance_yuan: form.low_balance_yuan,
    low_flow_mb: form.low_flow_mb,
    consecutive_failure_threshold: form.consecutive_failure_threshold,
    fields: form.fields,
  })
  applySettings(data)
}

async function save() {
  saving.value = true
  try {
    await persistSettings()
    ElMessage.success('通知设置已保存')
  } catch (error) {
    ElMessage.error(error instanceof ApiException ? error.message : '保存通知设置失败')
  } finally {
    saving.value = false
  }
}

async function testNotification() {
  testing.value = true
  try {
    await persistSettings()
    const result = await api.post<{ sent: boolean; channel: string }>('/notifications/test')
    ElMessage.success(`测试通知已通过 ${channelLabel(result.channel)} 发送`)
    await loadAll()
  } catch (error) {
    ElMessage.error(error instanceof ApiException ? error.message : '测试通知发送失败')
    await loadAll()
  } finally {
    testing.value = false
  }
}

function channelLabel(channel: string): string {
  if (channel === 'email') return '邮件'
  if (channel === 'telegram') return 'Telegram'
  if (channel === 'feishu') return '飞书'
  if (channel === 'none') return '未配置'
  return channel
}

function eventLabel(event: string): string {
  const map: Record<string, string> = {
    low_balance: '余额不足',
    low_flow: '剩余流量不足',
    auth_invalid: '授权失效',
    consecutive_failure: '连续查询失败',
    scheduled_summary: '定时查询汇总',
    manual_summary: '手动查询结果',
    test: '测试通知',
  }
  return map[event] || event
}

onMounted(loadAll)
</script>
