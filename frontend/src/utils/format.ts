export function formatBeijing(value?: string | null): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString('zh-CN', {
    timeZone: 'Asia/Shanghai',
    hour12: false,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
}

export function formatYuan(cents?: number | null): string {
  if (cents === null || cents === undefined) return '暂无数据'
  return `¥${(cents / 100).toFixed(2)}`
}

export function formatFlowKb(kb?: number | null): string {
  if (kb === null || kb === undefined) return '暂无数据'
  const mb = kb / 1024
  if (Math.abs(mb) >= 1024) return `${(mb / 1024).toFixed(2)} GB`
  return `${mb.toFixed(0)} MB`
}

export function formatBytes(bytes?: number | null): string {
  if (bytes === null || bytes === undefined) return '—'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`
}

export function statusLabel(status: string): string {
  const map: Record<string, string> = {
    normal: '正常',
    pending_auth: '待授权',
    auth_invalid: '授权失效',
    query_error: '查询异常',
    disabled: '已停用',
    deleted: '已删除',
    force_delete: '永久删除',
  }
  return map[status] || status
}

export function statusType(status: string): 'success' | 'warning' | 'danger' | 'info' | 'primary' {
  if (status === 'normal') return 'success'
  if (status === 'pending_auth') return 'warning'
  if (status === 'auth_invalid' || status === 'query_error') return 'danger'
  if (status === 'disabled' || status === 'deleted') return 'info'
  return 'primary'
}

export function queryStatusLabel(status?: string): string {
  const map: Record<string, string> = {
    never: '尚未查询',
    running: '查询中',
    success: '成功',
    failed: '失败',
  }
  return map[status || 'never'] || status || '—'
}

export function triggerLabel(trigger?: string): string {
  const map: Record<string, string> = {
    initial: '首次授权',
    scheduled: '定时查询',
    manual: '手动查询',
    catchup: '错过后补跑',
    manual_all: '手动全部查询',
  }
  return map[trigger || ''] || trigger || '—'
}

export function runStatusType(status: string): 'success' | 'warning' | 'danger' | 'info' {
  if (status === 'success') return 'success'
  if (status === 'partial') return 'warning'
  if (status === 'failed') return 'danger'
  return 'info'
}
