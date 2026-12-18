export interface Account {
  id: number
  phone: string
  note: string
  carrier: string
  enabled: boolean
  auth_status: 'normal' | 'pending_auth' | 'auth_invalid'
  query_status: 'never' | 'running' | 'success' | 'failed'
  status: 'normal' | 'pending_auth' | 'auth_invalid' | 'query_error' | 'disabled' | 'deleted'
  last_query_at?: string | null
  last_success_at?: string | null
  last_error?: string | null
  consecutive_failures: number
  latest_balance_cents?: number | null
  latest_balance_yuan?: number | null
  latest_flow_used_kb?: number | null
  latest_flow_total_kb?: number | null
  latest_flow_remaining_kb?: number | null
  latest_flow_used_mb?: number | null
  latest_flow_total_mb?: number | null
  latest_flow_remaining_mb?: number | null
  latest_flow_total_gb?: number | null
  latest_flow_used_gb?: number | null
  latest_flow_remaining_gb?: number | null
  latest_common_used_kb?: number | null
  latest_common_total_kb?: number | null
  latest_special_used_kb?: number | null
  latest_special_total_kb?: number | null
  latest_voice_used?: number | null
  latest_voice_total?: number | null
  latest_package_count?: number | null
  latest_summary?: Record<string, any> | null
  created_at: string
  updated_at: string
  deleted_at?: string | null
}

export interface Challenge {
  background_img: string
  slider_img: string
  background_width?: number | null
  background_height?: number | null
  slider_width?: number | null
  slider_height?: number | null
}

export interface QueryOutcome {
  status: 'success' | 'failed'
  account_id: number
  history_id: number
  started_at?: string
  finished_at?: string
  summary?: Record<string, any>
  packages?: PackageInfo[]
  error_code?: string
  error_message?: string
  relogin_attempted?: boolean
  relogin_succeeded?: boolean
}

export interface PackageProduct {
  title?: string
  infiniteTitle?: string
  infiniteValue?: string | number
  infiniteUnit?: string
  leftTitle?: string
  leftHighlight?: string
  rightCommon?: string
  rightTitle?: string
  rightTitleEnd?: string
  [key: string]: any
}

export interface PackageInfo {
  id?: number
  package_index?: number
  title: string
  product_count: number
  products: PackageProduct[]
}

export interface HistoryItem {
  id: number
  account_id: number
  phone?: string
  note?: string
  trigger_type: 'initial' | 'scheduled' | 'manual' | 'catchup'
  status: 'running' | 'success' | 'failed'
  started_at: string
  finished_at?: string | null
  error_code?: string | null
  error_message?: string | null
  balance_cents?: number | null
  balance_yuan?: number | null
  flow_used_kb?: number | null
  flow_total_kb?: number | null
  flow_remaining_kb?: number | null
  package_count?: number | null
  relogin_attempted?: number
  relogin_succeeded?: number
  summary?: Record<string, any> | null
  packages?: PackageInfo[]
}

export interface SchedulerRun {
  id: number
  slot_key: string
  trigger_type: 'scheduled' | 'manual_all' | 'catchup'
  scheduled_for: string
  started_at: string
  finished_at?: string | null
  status: 'running' | 'success' | 'partial' | 'failed'
  total_accounts: number
  success_accounts: number
  failed_accounts: number
  error_message?: string | null
}

export interface SchedulerSchedule {
  enabled: boolean
  mode: 'interval' | 'daily'
  interval_minutes: number
  daily_times: string[]
}

export interface SchedulerState {
  schedule: SchedulerSchedule
  next_run_at?: string | null
  next_run_at_beijing?: string | null
  last_run_at?: string | null
  last_run_at_beijing?: string | null
  last_status?: string | null
  last_error?: string | null
  timezone: string
  busy: boolean
  runs: SchedulerRun[]
}

export interface NotificationSettings {
  enabled: boolean
  channel: 'none' | 'email' | 'telegram' | 'feishu'
  email_to: string
  telegram_chat_id: string
  notify_on_schedule: boolean
  notify_on_anomaly: boolean
  notify_on_manual: boolean
  low_balance_cents: number
  low_balance_yuan: number
  low_flow_mb: number
  consecutive_failure_threshold: number
  fields: string[]
  available_fields: string[]
  readiness: { email: boolean; telegram: boolean; feishu: boolean }
  updated_at?: string | null
}

export interface NotificationLog {
  id: number
  account_id?: number | null
  phone?: string | null
  channel: string
  event_type: string
  status: 'sent' | 'failed' | 'skipped'
  error_message?: string | null
  created_at: string
  completed_at?: string | null
}

export interface NotificationEvent {
  id: number
  account_id?: number | null
  phone?: string | null
  event_key: string
  event_type: string
  active: number
  last_sent_at?: string | null
  last_error?: string | null
  updated_at: string
}

export interface BackupInfo {
  name: string
  size_bytes: number
  created_at: string
  created_at_beijing: string
  download_url: string
}

export interface SystemStatus {
  version: string
  database_path_display: string
  database_size_bytes: number
  data_dir_display: string
  retention_days: number
  timezone: string
  notification_readiness: { email: boolean; telegram: boolean; feishu: boolean }
  last_backup?: BackupInfo | null
  scheduler: Record<string, any>
  server_time_utc: string
  server_time_beijing: string
}

export interface DashboardData {
  stats: {
    total_accounts: number
    enabled_accounts: number
    abnormal_accounts: number
    total_balance_cents: number
    total_balance_yuan: number
  }
  accounts: Account[]
  recent_failures: HistoryItem[]
  schedule: {
    enabled: boolean
    next_run_at?: string | null
    next_run_at_beijing?: string | null
    last_run_at?: string | null
    last_run_at_beijing?: string | null
    last_status?: string | null
    last_error?: string | null
    busy: boolean
  }
}
