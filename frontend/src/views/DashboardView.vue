<template>
  <div class="page-shell">
    <div class="page-header">
      <div>
        <h1>仪表盘</h1>
        <p class="page-desc">查看所有已启用中国电信账户的真实余额、流量和最近查询状态。</p>
      </div>
      <div class="toolbar">
        <span v-if="lastUpdated" class="muted" style="font-size: 12px">更新于 {{ lastUpdated }}</span>
        <el-button :loading="loading" @click="load">
          <el-icon><Refresh /></el-icon>
          刷新
        </el-button>
        <el-button type="primary" @click="router.push('/accounts')">
          <el-icon><Plus /></el-icon>
          管理账户
        </el-button>
      </div>
    </div>

    <div class="stats-grid">
      <div class="stat-card">
        <div class="stat-label">账户总数</div>
        <div class="stat-value">{{ data?.stats.total_accounts ?? 0 }}</div>
        <div class="stat-hint">已启用 {{ data?.stats.enabled_accounts ?? 0 }} 个</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">异常账户</div>
        <div class="stat-value" :style="{ color: (data?.stats.abnormal_accounts ?? 0) > 0 ? 'var(--sim-danger)' : undefined }">
          {{ data?.stats.abnormal_accounts ?? 0 }}
        </div>
        <div class="stat-hint">授权失效或查询异常</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">余额合计</div>
        <div class="stat-value">{{ formatYuan(data?.stats.total_balance_cents) }}</div>
        <div class="stat-hint">仅统计最近一次成功查询</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">下次定时查询</div>
        <div class="stat-value" style="font-size: 19px">
          {{ data?.schedule.enabled ? (data.schedule.next_run_at_beijing || '计算中') : '未启用' }}
        </div>
        <div class="stat-hint">
          <template v-if="data?.schedule.last_run_at_beijing">
            最近执行 {{ data.schedule.last_run_at_beijing }}
          </template>
          <template v-else>北京时间（Asia/Shanghai）</template>
        </div>
      </div>
    </div>

    <div v-if="data?.schedule.enabled || data?.schedule.last_status || data?.schedule.last_error" class="card">
      <div class="toolbar">
        <strong>全局查询计划</strong>
        <el-tag :type="runStatusType(data?.schedule.last_status || 'idle')" effect="light">
          {{ data?.schedule.last_status === 'success' ? '最近执行成功' : data?.schedule.last_status === 'partial' ? '部分成功' : data?.schedule.last_status === 'failed' ? '最近执行失败' : data?.schedule.busy ? '查询中' : '等待执行' }}
        </el-tag>
        <span class="muted" style="font-size: 13px">
          {{ data?.schedule.enabled ? `下次：${data?.schedule.next_run_at_beijing || '—'}` : '定时任务已关闭，可在“定时任务”页面开启' }}
        </span>
        <span class="toolbar-spacer"></span>
        <el-button text type="primary" @click="router.push('/scheduler')">查看定时任务</el-button>
      </div>
      <div v-if="data?.schedule.last_error" class="warning-strip" style="margin-top: 12px">
        最近错误：{{ data.schedule.last_error }}
      </div>
    </div>

    <div class="card">
      <div class="toolbar" style="margin-bottom: 12px">
        <h2 class="card-title" style="margin: 0">账户概览</h2>
        <span class="toolbar-spacer"></span>
        <el-button text type="primary" @click="router.push('/accounts')">全部账户</el-button>
      </div>
      <el-table v-if="data?.accounts.length" :data="data.accounts" stripe>
        <el-table-column label="手机号" min-width="145">
          <template #default="{ row }">
            <div>
              <strong class="mono">{{ row.phone }}</strong>
              <div v-if="row.note" class="muted" style="font-size: 12px; margin-top: 2px">{{ row.note }}</div>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="105">
          <template #default="{ row }">
            <el-tag :type="statusType(row.status)" effect="light">{{ statusLabel(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="当前余额" width="120">
          <template #default="{ row }">
            <strong>{{ formatYuan(row.latest_balance_cents) }}</strong>
          </template>
        </el-table-column>
        <el-table-column label="流量情况" min-width="220">
          <template #default="{ row }">
            <template v-if="row.latest_flow_total_kb !== null && row.latest_flow_total_kb !== undefined">
              <div class="flow-line">
                <el-progress
                  :percentage="flowPercent(row)"
                  :stroke-width="7"
                  :show-text="false"
                  :color="flowPercent(row) >= 100 ? '#d64545' : '#0f766e'"
                />
                <span class="flow-text">{{ formatFlowKb(row.latest_flow_used_kb) }} / {{ formatFlowKb(row.latest_flow_total_kb) }}</span>
              </div>
              <div class="muted" style="font-size: 12px; margin-top: 3px">
                剩余 {{ formatFlowKb(row.latest_flow_remaining_kb) }} · 流量包 {{ row.latest_package_count ?? 0 }} 个
              </div>
            </template>
            <span v-else class="muted">暂无数据</span>
          </template>
        </el-table-column>
        <el-table-column label="最近成功查询" min-width="165">
          <template #default="{ row }">
            <span class="muted" style="font-size: 12px">{{ formatBeijing(row.last_success_at) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="110" fixed="right">
          <template #default="{ row }">
            <el-button
              size="small"
              :disabled="row.query_status === 'running' || row.status === 'deleted'"
              @click="queryOne(row)"
            >
              立即查询
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-else-if="!loading" class="empty-state">
        <p>还没有添加中国电信手机号。</p>
        <el-button type="primary" @click="router.push('/accounts')">添加第一个账户</el-button>
      </div>
    </div>

    <div v-if="data?.recent_failures.length" class="card">
      <h2 class="card-title">最近查询失败</h2>
      <el-table :data="data.recent_failures" stripe>
        <el-table-column label="时间" min-width="170">
          <template #default="{ row }">{{ formatBeijing(row.started_at) }}</template>
        </el-table-column>
        <el-table-column label="手机号" width="145">
          <template #default="{ row }"><span class="mono">{{ row.phone }}</span></template>
        </el-table-column>
        <el-table-column label="错误" min-width="240">
          <template #default="{ row }">
            <div>{{ row.error_message || '查询失败' }}</div>
            <div v-if="row.error_code" class="muted mono" style="font-size: 11px">{{ row.error_code }}</div>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="110">
          <template #default="{ row }">
            <el-button size="small" text type="primary" @click="router.push({ path: '/history', query: { account_id: String(row.account_id) } })">
              查看历史
            </el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>

<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Plus, Refresh } from '@element-plus/icons-vue'
import { ApiException, api } from '../api/client'
import type { Account, DashboardData } from '../types'
import { formatBeijing, formatFlowKb, formatYuan, runStatusType, statusLabel, statusType } from '../utils/format'

const router = useRouter()
const data = ref<DashboardData | null>(null)
const loading = ref(false)
const lastUpdated = ref('')
let timer: number | undefined

function flowPercent(account: Account): number {
  const total = account.latest_flow_total_kb || 0
  const used = account.latest_flow_used_kb || 0
  if (total <= 0) return 0
  return Math.max(0, Math.min(100, Math.round((used / total) * 100)))
}

async function load() {
  loading.value = true
  try {
    data.value = await api.get<DashboardData>('/dashboard')
    lastUpdated.value = formatBeijing(new Date().toISOString()).slice(-8)
  } catch (error) {
    if (error instanceof ApiException && error.status !== 401) {
      ElMessage.error(error.message)
    }
  } finally {
    loading.value = false
  }
}

async function queryOne(account: Account) {
  try {
    await api.post(`/accounts/${account.id}/query`)
    ElMessage.success('已加入查询队列')
    window.setTimeout(load, 1200)
    window.setTimeout(load, 3500)
  } catch (error) {
    ElMessage.error(error instanceof ApiException ? error.message : '发起查询失败')
  }
}

onMounted(() => {
  load()
  timer = window.setInterval(load, 30000)
})

onBeforeUnmount(() => {
  if (timer) window.clearInterval(timer)
})
</script>
