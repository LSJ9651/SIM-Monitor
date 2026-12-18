<template>
  <div class="page-shell">
    <div class="page-header">
      <div>
        <h1>账户管理</h1>
        <p class="page-desc">每个手机号独立保存 DeviceId、Token 和服务密码（均加密存储）。删除采用软删除，历史数据会保留。</p>
      </div>
      <div class="toolbar">
        <el-button :loading="loading" @click="load">
          <el-icon><Refresh /></el-icon>
          刷新
        </el-button>
        <el-button type="primary" @click="openCreate">
          <el-icon><Plus /></el-icon>
          添加手机号
        </el-button>
      </div>
    </div>

    <div class="card">
      <div class="toolbar" style="margin-bottom: 14px">
        <el-radio-group v-model="filterStatus" size="small">
          <el-radio-button value="all">全部</el-radio-button>
          <el-radio-button value="normal">正常</el-radio-button>
          <el-radio-button value="abnormal">异常</el-radio-button>
          <el-radio-button value="disabled">已停用</el-radio-button>
          <el-radio-button value="deleted">已删除</el-radio-button>
        </el-radio-group>
        <span class="toolbar-spacer"></span>
        <el-switch v-model="includeDeleted" active-text="显示已删除" @change="load" />
      </div>

      <el-table v-if="filteredAccounts.length" :data="filteredAccounts" stripe>
        <el-table-column label="手机号 / 备注" min-width="170">
          <template #default="{ row }">
            <strong class="mono">{{ row.phone }}</strong>
            <div v-if="row.note" class="muted" style="font-size: 12px; margin-top: 3px">{{ row.note }}</div>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="115">
          <template #default="{ row }">
            <el-tag :type="statusType(row.status)" effect="light">{{ statusLabel(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="余额" width="105">
          <template #default="{ row }">
            <strong>{{ formatYuan(row.latest_balance_cents) }}</strong>
          </template>
        </el-table-column>
        <el-table-column label="流量" min-width="190">
          <template #default="{ row }">
            <template v-if="row.latest_flow_total_kb !== null && row.latest_flow_total_kb !== undefined">
              <div>已用 {{ formatFlowKb(row.latest_flow_used_kb) }}</div>
              <div class="muted" style="font-size: 12px">
                剩余 {{ formatFlowKb(row.latest_flow_remaining_kb) }} / 总量 {{ formatFlowKb(row.latest_flow_total_kb) }}
              </div>
            </template>
            <span v-else class="muted">暂无数据</span>
          </template>
        </el-table-column>
        <el-table-column label="最近查询" min-width="160">
          <template #default="{ row }">
            <div>{{ queryStatusLabel(row.query_status) }}</div>
            <div class="muted" style="font-size: 12px">{{ formatBeijing(row.last_query_at) }}</div>
          </template>
        </el-table-column>
        <el-table-column label="错误信息" min-width="180">
          <template #default="{ row }">
            <span v-if="row.last_error" class="muted" style="font-size: 12px">{{ row.last_error }}</span>
            <span v-else class="muted">—</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="225" fixed="right">
          <template #default="{ row }">
            <template v-if="row.status !== 'deleted'">
              <el-button
                size="small"
                type="primary"
                plain
                :disabled="row.query_status === 'running'"
                @click="queryOne(row)"
              >
                查询
              </el-button>
              <el-button size="small" :disabled="row.status === 'deleted'" @click="openReauth(row)">重新授权</el-button>
              <el-dropdown trigger="click" @command="(cmd: string) => handleCommand(cmd, row)">
                <el-button size="small" style="margin-left: 8px">更多</el-button>
                <template #dropdown>
                  <el-dropdown-menu>
                    <el-dropdown-item command="detail">查看详情</el-dropdown-item>
                    <el-dropdown-item command="note">修改备注</el-dropdown-item>
                    <el-dropdown-item :command="row.enabled ? 'disable' : 'enable'">
                      {{ row.enabled ? '停用自动查询' : '启用账户' }}
                    </el-dropdown-item>
                    <el-dropdown-item command="delete" divided>软删除</el-dropdown-item>
                  </el-dropdown-menu>
                </template>
              </el-dropdown>
            </template>
            <template v-else>
              <el-button size="small" type="primary" plain @click="restoreOne(row)">恢复</el-button>
              <el-button size="small" type="danger" plain @click="permanentDelete(row)">永久删除</el-button>
            </template>
          </template>
        </el-table-column>
      </el-table>
      <div v-else-if="!loading" class="empty-state">
        <p>{{ filterStatus === 'all' && !includeDeleted ? '还没有账户，点击右上角添加手机号。' : '当前筛选条件下没有账户。' }}</p>
      </div>
    </div>

    <div class="notice-strip">
      DeviceId 和 Token 只保存在服务器内存中的授权流程与加密数据库内，前端不会展示完整凭证。日志会自动脱敏手机号和长十六进制凭证。
    </div>

    <AuthorizationWizard
      v-model="wizardVisible"
      :mode="wizardMode"
      :account="wizardAccount"
      @completed="onWizardCompleted"
    />

    <el-drawer v-model="detailVisible" title="账户详情" size="min(92vw, 620px)" destroy-on-close>
      <div v-if="detailLoading" class="empty-state">正在加载账户详情…</div>
      <div v-else-if="detailAccount" class="page-shell">
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item label="手机号"><span class="mono">{{ detailAccount.phone }}</span></el-descriptions-item>
          <el-descriptions-item label="备注">{{ detailAccount.note || '—' }}</el-descriptions-item>
          <el-descriptions-item label="运营商">中国电信</el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="statusType(detailAccount.status)" effect="light">{{ statusLabel(detailAccount.status) }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="授权状态">{{ detailAccount.auth_status }}</el-descriptions-item>
          <el-descriptions-item label="查询状态">{{ queryStatusLabel(detailAccount.query_status) }}</el-descriptions-item>
          <el-descriptions-item label="连续失败">{{ detailAccount.consecutive_failures }} 次</el-descriptions-item>
          <el-descriptions-item label="流量包数量">{{ detailAccount.latest_package_count ?? '暂无数据' }}</el-descriptions-item>
          <el-descriptions-item label="最近查询">{{ formatBeijing(detailAccount.last_query_at) }}</el-descriptions-item>
          <el-descriptions-item label="最近成功">{{ formatBeijing(detailAccount.last_success_at) }}</el-descriptions-item>
          <el-descriptions-item label="余额">{{ formatYuan(detailAccount.latest_balance_cents) }}</el-descriptions-item>
          <el-descriptions-item label="流量">
            {{ detailAccount.latest_flow_total_kb !== null && detailAccount.latest_flow_total_kb !== undefined
              ? `${formatFlowKb(detailAccount.latest_flow_used_kb)} / ${formatFlowKb(detailAccount.latest_flow_total_kb)}`
              : '暂无数据' }}
          </el-descriptions-item>
          <el-descriptions-item label="最近错误" :span="2">{{ detailAccount.last_error || '—' }}</el-descriptions-item>
        </el-descriptions>

        <template v-if="detailAccount.latest_summary?.flow_items?.length">
          <h3 class="card-title" style="margin: 4px 0 0">最近成功查询的流量明细</h3>
          <el-table :data="detailAccount.latest_summary.flow_items" size="small" stripe>
            <el-table-column prop="name" label="类型" min-width="180" />
            <el-table-column label="已用" width="105"><template #default="{ row }">{{ formatFlowKb(row.used_kb) }}</template></el-table-column>
            <el-table-column label="剩余" width="105"><template #default="{ row }">{{ formatFlowKb(row.balance_kb) }}</template></el-table-column>
            <el-table-column label="总量" width="105"><template #default="{ row }">{{ formatFlowKb(row.total_kb) }}</template></el-table-column>
          </el-table>
        </template>
        <div v-if="detailAccount.latest_summary?.warnings?.length" class="warning-strip">
          {{ detailAccount.latest_summary.warnings.join('；') }}
        </div>

        <div class="toolbar">
          <el-button type="primary" :disabled="detailAccount.query_status === 'running'" @click="queryOne(detailAccount)">立即查询</el-button>
          <el-button @click="openReauth(detailAccount); detailVisible = false">重新授权</el-button>
          <el-button @click="detailVisible = false">关闭</el-button>
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Refresh } from '@element-plus/icons-vue'
import { ApiException, api } from '../api/client'
import AuthorizationWizard from '../components/AuthorizationWizard.vue'
import type { Account, QueryOutcome } from '../types'
import { formatBeijing, formatFlowKb, formatYuan, queryStatusLabel, statusLabel, statusType } from '../utils/format'

const accounts = ref<Account[]>([])
const includeDeleted = ref(false)
const filterStatus = ref('all')
const loading = ref(false)
const wizardVisible = ref(false)
const wizardMode = ref<'create' | 'reauth'>('create')
const wizardAccount = ref<Account | null>(null)
const detailVisible = ref(false)
const detailLoading = ref(false)
const detailAccount = ref<Account | null>(null)

const filteredAccounts = computed(() => {
  const list = accounts.value
  if (filterStatus.value === 'all') return list
  if (filterStatus.value === 'abnormal') {
    return list.filter((item) => ['pending_auth', 'auth_invalid', 'query_error'].includes(item.status))
  }
  return list.filter((item) => item.status === filterStatus.value)
})

async function load() {
  loading.value = true
  try {
    const data = await api.get<{ items: Account[] }>(`/accounts?include_deleted=${includeDeleted.value ? 'true' : 'false'}`)
    accounts.value = data.items
  } catch (error) {
    if (error instanceof ApiException && error.status !== 401) ElMessage.error(error.message)
  } finally {
    loading.value = false
  }
}

function openCreate() {
  wizardMode.value = 'create'
  wizardAccount.value = null
  wizardVisible.value = true
}

function openReauth(account: Account) {
  wizardMode.value = 'reauth'
  wizardAccount.value = account
  wizardVisible.value = true
}

function onWizardCompleted(_result: { account: Account; initial_query: QueryOutcome }) {
  load()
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

async function openDetail(account: Account) {
  detailVisible.value = true
  detailLoading.value = true
  detailAccount.value = null
  try {
    detailAccount.value = await api.get<Account>(`/accounts/${account.id}`)
  } catch (error) {
    ElMessage.error(error instanceof ApiException ? error.message : '加载账户详情失败')
    detailVisible.value = false
  } finally {
    detailLoading.value = false
  }
}

async function handleCommand(command: string, account: Account) {
  if (command === 'detail') {
    await openDetail(account)
  } else if (command === 'note') {
    await editNote(account)
  } else if (command === 'enable') {
    await toggleEnabled(account, true)
  } else if (command === 'disable') {
    await toggleEnabled(account, false)
  } else if (command === 'delete') {
    await softDelete(account)
  }
}

async function editNote(account: Account) {
  try {
    const result = await ElMessageBox.prompt('请输入新的账户备注', '修改备注', {
      inputValue: account.note || '',
      confirmButtonText: '保存',
      cancelButtonText: '取消',
      inputValidator: (value) => !value || value.length <= 100 || '备注不能超过 100 个字符',
    })
    await api.patch(`/accounts/${account.id}`, { note: result.value || '' })
    ElMessage.success('备注已更新')
    await load()
  } catch (error) {
    if (error !== 'cancel' && error !== 'close') {
      ElMessage.error(error instanceof ApiException ? error.message : '修改备注失败')
    }
  }
}

async function toggleEnabled(account: Account, enabled: boolean) {
  try {
    await api.post(`/accounts/${account.id}/${enabled ? 'enable' : 'disable'}`)
    ElMessage.success(enabled ? '账户已启用' : '账户已停用，不再参与定时查询')
    await load()
  } catch (error) {
    ElMessage.error(error instanceof ApiException ? error.message : '操作失败')
  }
}

async function softDelete(account: Account) {
  try {
    await ElMessageBox.confirm(
      `确认删除 ${account.phone}？账户会从默认列表隐藏并停止自动查询，历史数据和恢复能力会保留。`,
      '软删除账户',
      { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' },
    )
    await api.post(`/accounts/${account.id}/delete`)
    ElMessage.success('账户已软删除')
    await load()
  } catch (error) {
    if (error !== 'cancel' && error !== 'close') {
      ElMessage.error(error instanceof ApiException ? error.message : '删除失败')
    }
  }
}

async function restoreOne(account: Account) {
  try {
    await ElMessageBox.confirm(`确认恢复 ${account.phone}？恢复后会重新参与全局查询计划。`, '恢复账户', {
      type: 'info',
      confirmButtonText: '恢复',
      cancelButtonText: '取消',
    })
    await api.post(`/accounts/${account.id}/restore`)
    ElMessage.success('账户已恢复')
    await load()
  } catch (error) {
    if (error !== 'cancel' && error !== 'close') {
      ElMessage.error(error instanceof ApiException ? error.message : '恢复失败')
    }
  }
}

async function permanentDelete(account: Account) {
  try {
    const result = await ElMessageBox.prompt(
      `永久删除会清除该账户及全部历史数据，无法恢复。请输入完整手机号 ${account.phone} 进行确认。`,
      '永久删除账户',
      {
        type: 'error',
        confirmButtonText: '永久删除',
        cancelButtonText: '取消',
        inputPlaceholder: account.phone,
        inputValidator: (value) => value === account.phone || '输入的手机号不一致',
      },
    )
    await api.post(`/accounts/${account.id}/permanent-delete`, { confirm_phone: result.value })
    ElMessage.success('账户及关联历史已永久删除')
    await load()
  } catch (error) {
    if (error !== 'cancel' && error !== 'close') {
      ElMessage.error(error instanceof ApiException ? error.message : '永久删除失败')
    }
  }
}

onMounted(load)
</script>
