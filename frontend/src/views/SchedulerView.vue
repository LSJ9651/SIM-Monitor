<template>
  <div class="page-shell">
    <div class="page-header">
      <div>
        <h1>定时任务</h1>
        <p class="page-desc">所有已启用账户共用一套全局查询计划，按北京时间执行，多个账户逐个串行查询。</p>
      </div>
      <div class="toolbar">
        <el-button :loading="loading" @click="refreshFromServer">
          <el-icon><Refresh /></el-icon>
          刷新
        </el-button>
        <el-button type="primary" :loading="runningAll" @click="runNow">
          <el-icon><VideoPlay /></el-icon>
          立即查询全部
        </el-button>
      </div>
    </div>

    <div class="stats-grid">
      <div class="stat-card">
        <div class="stat-label">调度状态</div>
        <div class="stat-value" style="font-size: 22px">{{ scheduler?.schedule.enabled ? '已启用' : '已关闭' }}</div>
        <div class="stat-hint">{{ scheduler?.schedule.mode === 'daily' ? '每日指定时间' : `每 ${scheduler?.schedule.interval_minutes ?? 0} 分钟` }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">下次执行（北京时间）</div>
        <div class="stat-value" style="font-size: 19px">{{ scheduler?.next_run_at_beijing || '未安排' }}</div>
        <div class="stat-hint">固定时区 Asia/Shanghai</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">最近执行</div>
        <div class="stat-value" style="font-size: 19px">{{ scheduler?.last_run_at_beijing || '尚未执行' }}</div>
        <div class="stat-hint">状态：{{ scheduler?.last_status || '—' }}</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">查询队列</div>
        <div class="stat-value" style="font-size: 22px" :style="{ color: scheduler?.busy ? 'var(--sim-warning)' : undefined }">
          {{ scheduler?.busy ? '执行中' : '空闲' }}
        </div>
        <div class="stat-hint">同一时间仅执行一个查询任务</div>
      </div>
    </div>

    <div class="card">
      <h2 class="card-title">全局查询计划</h2>
      <div
        v-if="draftRestored"
        class="notice-strip"
        style="margin-bottom: 16px; display: flex; align-items: center; justify-content: space-between; gap: 12px"
      >
        <span>已恢复上次未保存的定时设置草稿。保存后会覆盖当前服务器计划。</span>
        <el-button size="small" text type="primary" @click="discardDraft">放弃草稿</el-button>
      </div>
      <el-form label-width="140px" label-position="left">
        <el-form-item label="启用定时查询">
          <el-switch v-model="form.enabled" />
          <span class="muted" style="margin-left: 12px; font-size: 12px">停用后所有账户都不再自动查询，仍可手动查询</span>
        </el-form-item>
        <el-form-item label="调度模式">
          <el-radio-group v-model="form.mode" :disabled="!form.enabled">
            <el-radio-button value="interval">固定间隔</el-radio-button>
            <el-radio-button value="daily">每日指定时间</el-radio-button>
          </el-radio-group>
        </el-form-item>

        <template v-if="form.mode === 'interval'">
          <el-form-item label="查询间隔">
            <el-input-number v-model="form.interval_minutes" :min="1" :max="1440" :disabled="!form.enabled" />
            <span class="muted" style="margin-left: 10px">分钟（约 {{ (form.interval_minutes / 60).toFixed(2) }} 小时）</span>
          </el-form-item>
          <el-form-item label="快捷设置">
            <el-button v-for="minutes in [120, 360, 720, 1440]" :key="minutes" size="small" :disabled="!form.enabled" @click="form.interval_minutes = minutes">
              {{ minutes / 60 }} 小时
            </el-button>
          </el-form-item>
        </template>

        <template v-else>
          <el-form-item label="每日执行时间">
            <div style="width: 100%">
              <div v-for="(_, index) in form.daily_times" :key="index" class="time-row">
                <input v-model="form.daily_times[index]" class="native-time" type="time" :disabled="!form.enabled" />
                <el-button size="small" type="danger" text :disabled="!form.enabled || form.daily_times.length <= 1" @click="removeTime(index)">删除</el-button>
              </div>
              <el-button size="small" :disabled="!form.enabled || form.daily_times.length >= 12" @click="addTime">添加时间</el-button>
              <div class="muted" style="font-size: 12px; margin-top: 6px">最多 12 个时间点，全部按北京时间执行。</div>
            </div>
          </el-form-item>
        </template>

        <el-form-item>
          <el-button type="primary" :loading="saving" @click="save">保存计划</el-button>
          <span class="muted" style="margin-left: 12px; font-size: 12px">保存后立即重新安排下一次执行时间</span>
        </el-form-item>
      </el-form>
    </div>

    <div class="notice-strip">
      服务器重启后会自动恢复计划；若停机期间错过计划时间，恢复后只补跑一次最新计划，不会逐条补跑历史计划。同一计划时间通过数据库唯一约束避免重复执行。
    </div>

    <div class="card">
      <div class="toolbar" style="margin-bottom: 12px">
        <h2 class="card-title" style="margin: 0">最近执行记录</h2>
        <span class="toolbar-spacer"></span>
        <span class="muted" style="font-size: 12px">显示最近 20 次</span>
      </div>
      <el-table v-if="scheduler?.runs.length" :data="scheduler.runs" stripe>
        <el-table-column label="计划时间" min-width="170">
          <template #default="{ row }">{{ formatBeijing(row.scheduled_for) }}</template>
        </el-table-column>
        <el-table-column label="类型" width="120">
          <template #default="{ row }">{{ triggerLabel(row.trigger_type) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="95">
          <template #default="{ row }">
            <el-tag :type="runStatusType(row.status)" effect="light">
              {{ row.status === 'success' ? '成功' : row.status === 'partial' ? '部分成功' : row.status === 'failed' ? '失败' : '执行中' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="账户结果" width="135">
          <template #default="{ row }">
            <span>成功 {{ row.success_accounts }} / 失败 {{ row.failed_accounts }}</span>
          </template>
        </el-table-column>
        <el-table-column label="开始时间" min-width="160">
          <template #default="{ row }">{{ formatBeijing(row.started_at) }}</template>
        </el-table-column>
        <el-table-column label="结束时间" min-width="160">
          <template #default="{ row }">{{ formatBeijing(row.finished_at) }}</template>
        </el-table-column>
        <el-table-column label="错误" min-width="200">
          <template #default="{ row }">
            <span class="muted" style="font-size: 12px">{{ row.error_message || '—' }}</span>
          </template>
        </el-table-column>
      </el-table>
      <div v-else class="empty-state">还没有计划执行记录。</div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Refresh, VideoPlay } from '@element-plus/icons-vue'
import { ApiException, api } from '../api/client'
import type { SchedulerSchedule, SchedulerState } from '../types'
import { formatBeijing, runStatusType, triggerLabel } from '../utils/format'

const SCHEDULER_DRAFT_KEY = 'sim-monitor:scheduler-draft:v1'

const scheduler = ref<SchedulerState | null>(null)
const loading = ref(false)
const saving = ref(false)
const runningAll = ref(false)
const formDirty = ref(false)
const draftRestored = ref(false)
const form = reactive<SchedulerSchedule>({
  enabled: false,
  mode: 'interval',
  interval_minutes: 120,
  daily_times: ['08:00'],
})
let timer: number | undefined
let applyingForm = false

function formSnapshot(): SchedulerSchedule {
  return {
    enabled: form.enabled,
    mode: form.mode,
    interval_minutes: form.interval_minutes,
    daily_times: [...form.daily_times],
  }
}

function setFormFromSchedule(schedule: SchedulerSchedule) {
  applyingForm = true
  form.enabled = schedule.enabled
  form.mode = schedule.mode
  form.interval_minutes = schedule.interval_minutes
  form.daily_times = [...schedule.daily_times]
  applyingForm = false
}

function storeDraft() {
  try {
    window.localStorage.setItem(SCHEDULER_DRAFT_KEY, JSON.stringify(formSnapshot()))
  } catch {
    // localStorage may be unavailable; the in-page dirty guard still protects edits from polling.
  }
}

function clearStoredDraft() {
  try {
    window.localStorage.removeItem(SCHEDULER_DRAFT_KEY)
  } catch {
    // Ignore storage errors.
  }
}

function readStoredDraft(): SchedulerSchedule | null {
  let raw: string | null = null
  try {
    raw = window.localStorage.getItem(SCHEDULER_DRAFT_KEY)
  } catch {
    return null
  }
  if (!raw) return null
  try {
    const data = JSON.parse(raw) as Partial<SchedulerSchedule> | null
    if (!data || typeof data !== 'object') return null
    const interval = Number(data.interval_minutes)
    const times = Array.isArray(data.daily_times)
      ? data.daily_times.slice(0, 12).map((item) => (typeof item === 'string' ? item : ''))
      : ['08:00']
    return {
      enabled: typeof data.enabled === 'boolean' ? data.enabled : false,
      mode: data.mode === 'daily' ? 'daily' : 'interval',
      interval_minutes: Number.isFinite(interval) ? Math.min(1440, Math.max(1, interval)) : 120,
      daily_times: times,
    }
  } catch {
    return null
  }
}

watch(
  form,
  () => {
    if (applyingForm) return
    formDirty.value = true
    storeDraft()
  },
  { deep: true, flush: 'sync' },
)

async function loadInitial() {
  loading.value = true
  const draft = readStoredDraft()
  try {
    const state = await api.get<SchedulerState>('/scheduler')
    scheduler.value = state
    if (draft) {
      setFormFromSchedule(draft)
      formDirty.value = true
      draftRestored.value = true
    } else {
      setFormFromSchedule(state.schedule)
      formDirty.value = false
    }
  } catch (error) {
    if (error instanceof ApiException && error.status !== 401) ElMessage.error(error.message)
  } finally {
    loading.value = false
  }
}

async function refreshQuietly() {
  try {
    const state = await api.get<SchedulerState>('/scheduler')
    scheduler.value = state
    if (!formDirty.value) {
      setFormFromSchedule(state.schedule)
    }
  } catch {
    // Background polling should not interrupt editing with repeated error toasts.
  }
}

async function refreshFromServer() {
  if (formDirty.value) {
    try {
      await ElMessageBox.confirm(
        '当前有未保存的定时设置，刷新会放弃这些修改。',
        '放弃未保存修改',
        { type: 'warning', confirmButtonText: '继续刷新', cancelButtonText: '取消' },
      )
    } catch {
      return
    }
  }
  loading.value = true
  try {
    const state = await api.get<SchedulerState>('/scheduler')
    clearStoredDraft()
    formDirty.value = false
    draftRestored.value = false
    scheduler.value = state
    setFormFromSchedule(state.schedule)
  } catch (error) {
    if (error instanceof ApiException && error.status !== 401) ElMessage.error(error.message)
  } finally {
    loading.value = false
  }
}

function discardDraft() {
  clearStoredDraft()
  formDirty.value = false
  draftRestored.value = false
  if (scheduler.value) setFormFromSchedule(scheduler.value.schedule)
}

function addTime() {
  if (form.daily_times.length >= 12) return
  form.daily_times.push('12:00')
}

function removeTime(index: number) {
  if (form.daily_times.length <= 1) return
  form.daily_times.splice(index, 1)
}

async function save() {
  if (form.mode === 'daily') {
    const times = form.daily_times.map((item) => item.trim()).filter(Boolean)
    if (!times.length) {
      ElMessage.error('至少设置一个每日执行时间')
      return
    }
    if (new Set(times).size !== times.length) {
      ElMessage.error('每日执行时间不能重复')
      return
    }
  }
  saving.value = true
  try {
    const state = await api.put<SchedulerState>('/scheduler', {
      enabled: form.enabled,
      mode: form.mode,
      interval_minutes: form.interval_minutes,
      daily_times: form.daily_times.map((item) => item.trim()).filter(Boolean),
    })
    clearStoredDraft()
    formDirty.value = false
    draftRestored.value = false
    scheduler.value = state
    setFormFromSchedule(state.schedule)
    ElMessage.success('定时计划已保存')
  } catch (error) {
    ElMessage.error(error instanceof ApiException ? error.message : '保存计划失败')
  } finally {
    saving.value = false
  }
}

async function runNow() {
  runningAll.value = true
  try {
    await api.post('/scheduler/run-now')
    ElMessage.success('已开始查询全部启用账户')
    window.setTimeout(refreshQuietly, 1000)
    window.setTimeout(refreshQuietly, 3500)
  } catch (error) {
    ElMessage.error(error instanceof ApiException ? error.message : '启动查询失败')
  } finally {
    runningAll.value = false
  }
}

onMounted(() => {
  loadInitial()
  timer = window.setInterval(refreshQuietly, 5000)
})

onBeforeUnmount(() => {
  if (timer) window.clearInterval(timer)
})
</script>
