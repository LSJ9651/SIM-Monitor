<template>
  <div class="page-shell">
    <div class="page-header">
      <div>
        <h1>历史数据</h1>
        <p class="page-desc">按手机号和时间范围查看余额、流量趋势、查询记录以及套餐和流量包明细。</p>
      </div>
      <el-button :loading="loading" @click="refreshAll">
        <el-icon><Refresh /></el-icon>
        刷新
      </el-button>
    </div>

    <div class="card">
      <div class="toolbar">
        <el-select v-model="selectedAccountId" placeholder="选择手机号" clearable style="width: 190px" @change="onFilterChanged">
          <el-option v-for="account in accounts" :key="account.id" :label="`${account.phone}${account.note ? ' · ' + account.note : ''}`" :value="account.id" />
        </el-select>
        <el-date-picker
          v-model="range"
          type="daterange"
          value-format="YYYY-MM-DD"
          range-separator="至"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          style="width: 260px"
          @change="onFilterChanged"
        />
        <el-select v-model="statusFilter" style="width: 120px" @change="onFilterChanged">
          <el-option label="全部状态" value="" />
          <el-option label="成功" value="success" />
          <el-option label="失败" value="failed" />
        </el-select>
        <span class="toolbar-spacer"></span>
        <span class="muted" style="font-size: 12px">时间均按北京时间显示</span>
      </div>
    </div>

    <div v-if="selectedAccountId" class="card">
      <div class="toolbar" style="margin-bottom: 8px">
        <h2 class="card-title" style="margin: 0">余额与流量趋势</h2>
        <span class="muted" style="font-size: 12px">仅统计成功查询记录</span>
      </div>
      <div v-show="hasTrends" ref="chartRef" class="chart-box"></div>
      <div v-if="!hasTrends" class="empty-state">{{ trendsLoading ? '正在加载趋势…' : '当前条件下暂无趋势数据' }}</div>
    </div>
    <div v-else class="notice-strip">选择一个手机号后可查看余额和流量变化趋势图。</div>

    <div class="card">
      <div class="toolbar" style="margin-bottom: 12px">
        <h2 class="card-title" style="margin: 0">查询记录</h2>
        <span class="muted" style="font-size: 12px">共 {{ total }} 条</span>
      </div>
      <el-table v-if="items.length" :data="items" stripe>
        <el-table-column label="查询时间" min-width="165">
          <template #default="{ row }">{{ formatBeijing(row.started_at) }}</template>
        </el-table-column>
        <el-table-column label="手机号" width="135">
          <template #default="{ row }"><span class="mono">{{ row.phone }}</span></template>
        </el-table-column>
        <el-table-column label="触发方式" width="105">
          <template #default="{ row }">{{ triggerLabel(row.trigger_type) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag :type="row.status === 'success' ? 'success' : row.status === 'failed' ? 'danger' : 'info'" effect="light">
              {{ row.status === 'success' ? '成功' : row.status === 'failed' ? '失败' : '查询中' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="余额" width="105">
          <template #default="{ row }">{{ row.balance_cents !== null ? formatYuan(row.balance_cents) : '—' }}</template>
        </el-table-column>
        <el-table-column label="流量（已用 / 总量）" min-width="185">
          <template #default="{ row }">
            <template v-if="row.flow_total_kb !== null">
              {{ formatFlowKb(row.flow_used_kb) }} / {{ formatFlowKb(row.flow_total_kb) }}
            </template>
            <span v-else>—</span>
          </template>
        </el-table-column>
        <el-table-column label="错误/备注" min-width="190">
          <template #default="{ row }">
            <span v-if="row.error_message" class="muted" style="font-size: 12px">{{ row.error_message }}</span>
            <span v-else-if="row.relogin_attempted" class="muted" style="font-size: 12px">
              已自动重新登录{{ row.relogin_succeeded ? '并恢复' : '' }}
            </span>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="95" fixed="right">
          <template #default="{ row }">
            <el-button size="small" text type="primary" @click="openDetail(row.id)">详情</el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-else-if="!loading" class="empty-state">当前条件下没有查询记录。</div>
      <div v-if="total > pageSize" class="pagination-row">
        <el-pagination
          v-model:current-page="page"
          :page-size="pageSize"
          :total="total"
          layout="prev, pager, next, total"
          background
          @current-change="loadHistory"
        />
      </div>
    </div>

    <el-dialog v-model="detailVisible" title="查询详情" width="760px" destroy-on-close>
      <div v-if="detailLoading" class="empty-state">正在加载详情…</div>
      <div v-else-if="detail">
        <el-alert v-if="detail.status === 'failed'" :title="`${detail.error_code || '查询失败'}：${detail.error_message || '未知错误'}`" type="error" show-icon :closable="false" style="margin-bottom: 14px" />
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item label="手机号"><span class="mono">{{ detail.phone }}</span></el-descriptions-item>
          <el-descriptions-item label="查询时间">{{ formatBeijing(detail.started_at) }}</el-descriptions-item>
          <el-descriptions-item label="触发方式">{{ triggerLabel(detail.trigger_type) }}</el-descriptions-item>
          <el-descriptions-item label="结果">
            <el-tag :type="detail.status === 'success' ? 'success' : detail.status === 'failed' ? 'danger' : 'info'">
              {{ detail.status === 'success' ? '成功' : detail.status === 'failed' ? '失败' : '查询中' }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="余额">{{ detail.balance_cents !== null ? formatYuan(detail.balance_cents) : '暂无数据' }}</el-descriptions-item>
          <el-descriptions-item label="流量包数量">{{ detail.package_count ?? 0 }}</el-descriptions-item>
          <el-descriptions-item label="已用 / 总流量">
            {{ detail.flow_total_kb !== null ? `${formatFlowKb(detail.flow_used_kb)} / ${formatFlowKb(detail.flow_total_kb)}` : '暂无数据' }}
          </el-descriptions-item>
          <el-descriptions-item label="剩余流量">{{ formatFlowKb(detail.flow_remaining_kb) }}</el-descriptions-item>
          <el-descriptions-item label="近期通用 / 专用">
            {{ formatFlowKb(detail.summary?.common_total_kb) }} / {{ formatFlowKb(detail.summary?.special_total_kb) }}
          </el-descriptions-item>
          <el-descriptions-item label="自动重登">
            {{ detail.relogin_attempted ? (detail.relogin_succeeded ? '已重登成功' : '已尝试但失败') : '未触发' }}
          </el-descriptions-item>
        </el-descriptions>

        <template v-if="detail.summary?.flow_items?.length">
          <h3 class="card-title" style="margin-top: 18px">流量明细</h3>
          <el-table :data="detail.summary.flow_items" size="small" stripe>
            <el-table-column prop="name" label="类型" min-width="180" />
            <el-table-column label="已用" width="110">
              <template #default="{ row }">{{ formatFlowKb(row.used_kb) }}</template>
            </el-table-column>
            <el-table-column label="剩余" width="110">
              <template #default="{ row }">{{ formatFlowKb(row.balance_kb) }}</template>
            </el-table-column>
            <el-table-column label="总量" width="110">
              <template #default="{ row }">{{ formatFlowKb(row.total_kb) }}</template>
            </el-table-column>
          </el-table>
        </template>

        <div v-if="detail.summary?.warnings?.length" class="warning-strip" style="margin-top: 14px">
          {{ detail.summary.warnings.join('；') }}
        </div>

        <template v-if="detail.packages?.length">
          <h3 class="card-title" style="margin-top: 18px">流量包明细</h3>
          <div class="package-grid">
            <div v-for="pkg in detail.packages" :key="pkg.id || pkg.package_index" class="package-card">
              <h4>{{ pkg.title }}</h4>
              <div v-for="(product, index) in pkg.products" :key="index" class="product-item">
                <div><strong>{{ product.title || '未命名产品' }}</strong></div>
                <div>{{ productDisplay(product) }}</div>
              </div>
            </div>
          </div>
        </template>
      </div>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Refresh } from '@element-plus/icons-vue'
import * as echarts from 'echarts'
import { ApiException, api } from '../api/client'
import type { Account, HistoryItem, PackageProduct } from '../types'
import { formatBeijing, formatFlowKb, formatYuan, triggerLabel } from '../utils/format'

const route = useRoute()
const accounts = ref<Account[]>([])
const selectedAccountId = ref<number | null>(null)
const range = ref<[string, string] | null>(null)
const statusFilter = ref('')
const items = ref<HistoryItem[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = 30
const loading = ref(false)
const trendsLoading = ref(false)
const hasTrends = ref(false)
const chartRef = ref<HTMLDivElement | null>(null)
const detailVisible = ref(false)
const detailLoading = ref(false)
const detail = ref<HistoryItem | null>(null)
let chart: echarts.ECharts | null = null

function queryString(params: Record<string, string | number | undefined | null>): string {
  const search = new URLSearchParams()
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== '') search.set(key, String(value))
  })
  const text = search.toString()
  return text ? `?${text}` : ''
}

async function loadAccounts() {
  const data = await api.get<{ items: Account[] }>('/accounts?include_deleted=true')
  accounts.value = data.items
  const queryAccount = Number(route.query.account_id)
  if (queryAccount && accounts.value.some((item) => item.id === queryAccount)) {
    selectedAccountId.value = queryAccount
  } else if (selectedAccountId.value === null && accounts.value.length > 0) {
    selectedAccountId.value = accounts.value[0].id
  }
}

function dateParams() {
  return {
    start: range.value?.[0],
    end: range.value?.[1],
  }
}

async function loadHistory() {
  loading.value = true
  try {
    const data = await api.get<{ items: HistoryItem[]; total: number }>(
      `/history${queryString({
        account_id: selectedAccountId.value,
        ...dateParams(),
        status: statusFilter.value,
        limit: pageSize,
        offset: (page.value - 1) * pageSize,
      })}`,
    )
    items.value = data.items
    total.value = data.total
  } catch (error) {
    if (error instanceof ApiException && error.status !== 401) ElMessage.error(error.message)
  } finally {
    loading.value = false
  }
}

async function loadTrends() {
  if (!selectedAccountId.value) {
    hasTrends.value = false
    chart?.clear()
    return
  }
  trendsLoading.value = true
  try {
    const data = await api.get<{ items: HistoryItem[] }>(
      `/history/trends${queryString({ account_id: selectedAccountId.value, ...dateParams(), limit: 1000 })}`,
    )
    hasTrends.value = data.items.length > 0
    await nextTick()
    if (!hasTrends.value) {
      chart?.clear()
      return
    }
    if (!chart && chartRef.value) chart = echarts.init(chartRef.value)
    if (!chart) return
    const labels = data.items.map((item) => {
      const date = new Date(item.started_at)
      return date.toLocaleString('zh-CN', {
        timeZone: 'Asia/Shanghai',
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        hour12: false,
      })
    })
    chart.setOption({
      animationDuration: 300,
      tooltip: { trigger: 'axis' },
      legend: { top: 0, data: ['余额（元）', '已用流量（GB）', '剩余流量（GB）'] },
      grid: { left: 48, right: 54, top: 40, bottom: 38 },
      xAxis: { type: 'category', data: labels, axisLabel: { color: '#697586', fontSize: 11 } },
      yAxis: [
        { type: 'value', name: '余额（元）', axisLabel: { color: '#697586' }, splitLine: { lineStyle: { color: '#edf1f6' } } },
        { type: 'value', name: '流量（GB）', axisLabel: { color: '#697586' }, splitLine: { show: false } },
      ],
      series: [
        {
          name: '余额（元）',
          type: 'line',
          smooth: true,
          symbolSize: 5,
          data: data.items.map((item) => (item.balance_cents ?? 0) / 100),
          lineStyle: { color: '#0f766e', width: 2.5 },
          itemStyle: { color: '#0f766e' },
        },
        {
          name: '已用流量（GB）',
          type: 'line',
          smooth: true,
          yAxisIndex: 1,
          symbolSize: 4,
          data: data.items.map((item) => Number(((item.flow_used_kb ?? 0) / 1024 / 1024).toFixed(4))),
          lineStyle: { color: '#d97706', width: 2 },
          itemStyle: { color: '#d97706' },
        },
        {
          name: '剩余流量（GB）',
          type: 'line',
          smooth: true,
          yAxisIndex: 1,
          symbolSize: 4,
          data: data.items.map((item) => Number(((item.flow_remaining_kb ?? 0) / 1024 / 1024).toFixed(4))),
          lineStyle: { color: '#277da1', width: 2, type: 'dashed' },
          itemStyle: { color: '#277da1' },
        },
      ],
    })
    chart.resize()
  } catch (error) {
    if (error instanceof ApiException && error.status !== 401) ElMessage.error(error.message)
  } finally {
    trendsLoading.value = false
  }
}

function onFilterChanged() {
  page.value = 1
  loadHistory()
  loadTrends()
}

async function refreshAll() {
  await Promise.all([loadHistory(), loadTrends()])
}

async function openDetail(id: number) {
  detailVisible.value = true
  detailLoading.value = true
  detail.value = null
  try {
    detail.value = await api.get<HistoryItem>(`/history/${id}`)
  } catch (error) {
    ElMessage.error(error instanceof ApiException ? error.message : '加载详情失败')
    detailVisible.value = false
  } finally {
    detailLoading.value = false
  }
}

function productDisplay(product: PackageProduct): string {
  const parts: string[] = []
  if (product.infiniteTitle) {
    parts.push(`${product.infiniteTitle}${product.infiniteValue ?? ''}${product.infiniteUnit ?? ''}/无限`)
  }
  if (product.leftTitle) parts.push(`${product.leftTitle}${product.leftHighlight ?? ''}`)
  if (product.rightTitle) parts.push(`${product.rightTitle}${product.rightCommon ?? ''}`)
  if (!parts.length && product.rightCommon) parts.push(String(product.rightCommon))
  return parts.join(' · ') || '暂无明细'
}

function onResize() {
  chart?.resize()
}

onMounted(async () => {
  try {
    await loadAccounts()
  } catch (error) {
    ElMessage.error(error instanceof ApiException ? error.message : '加载账户失败')
  }
  await Promise.all([loadHistory(), loadTrends()])
  window.addEventListener('resize', onResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize)
  chart?.dispose()
  chart = null
})
</script>
