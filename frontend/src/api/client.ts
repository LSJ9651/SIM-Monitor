import { reactive } from 'vue'

export class ApiException extends Error {
  status: number
  code: string
  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

export const authState = reactive({
  initialized: false,
  authenticated: false,
  setupRequired: false,
  csrfToken: '',
})

let csrfToken = ''

function setCsrfToken(token: string) {
  csrfToken = token
  authState.csrfToken = token
}

function clearAuth() {
  authState.authenticated = false
  setCsrfToken('')
}

export function resetAuthState() {
  authState.initialized = false
  authState.authenticated = false
  authState.setupRequired = false
  setCsrfToken('')
}

async function request<T>(path: string, options: RequestInit = {}, announceAuth = true): Promise<T> {
  const method = (options.method || 'GET').toUpperCase()
  const headers = new Headers(options.headers)
  if (options.body && !headers.has('Content-Type')) {
    headers.set('Content-Type', 'application/json')
  }
  if (csrfToken && !['GET', 'HEAD', 'OPTIONS'].includes(method)) {
    headers.set('X-CSRF-Token', csrfToken)
  }
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      credentials: 'same-origin',
      cache: 'no-store',
      redirect: 'error',
      ...options,
      method,
      headers,
    })
  } catch {
    throw new ApiException(0, 'NETWORK_ERROR', '无法连接 SIM-Monitor 服务')
  }
  let payload: any = null
  try {
    payload = await response.json()
  } catch {
    payload = null
  }
  if (!response.ok) {
    const code = payload?.error?.code || 'HTTP_ERROR'
    const message = payload?.error?.message || `请求失败（HTTP ${response.status}）`
    if (response.status === 401 && announceAuth) {
      clearAuth()
      window.dispatchEvent(new CustomEvent('sim-auth-required'))
    }
    throw new ApiException(response.status, code, message)
  }
  return payload as T
}

export async function initializeAuth(): Promise<void> {
  try {
    const status = await request<{ setup_required: boolean }>('/auth/status', {}, false)
    authState.setupRequired = status.setup_required
    if (status.setup_required) {
      authState.authenticated = false
      setCsrfToken('')
    } else {
      try {
        const session = await request<{ authenticated: boolean; csrf_token: string }>('/auth/session', {}, false)
        authState.authenticated = true
        setCsrfToken(session.csrf_token)
      } catch {
        clearAuth()
      }
    }
  } finally {
    authState.initialized = true
  }
}

export async function setupAdmin(password: string): Promise<void> {
  const response = await request<{ authenticated: boolean; csrf_token: string }>(
    '/auth/setup',
    { method: 'POST', body: JSON.stringify({ password }) },
    false,
  )
  authState.authenticated = true
  authState.setupRequired = false
  setCsrfToken(response.csrf_token)
}

export async function login(password: string): Promise<void> {
  const response = await request<{ authenticated: boolean; csrf_token: string }>(
    '/auth/login',
    { method: 'POST', body: JSON.stringify({ password }) },
    false,
  )
  authState.authenticated = true
  authState.setupRequired = false
  setCsrfToken(response.csrf_token)
}

export async function logout(): Promise<void> {
  try {
    await request('/auth/logout', { method: 'POST' })
  } finally {
    clearAuth()
  }
}

export async function changePassword(currentPassword: string, newPassword: string): Promise<void> {
  const response = await request<{ authenticated: boolean; csrf_token: string }>('/auth/change-password', {
    method: 'POST',
    body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
  })
  authState.authenticated = true
  setCsrfToken(response.csrf_token)
}

export const api = {
  get<T>(path: string) {
    return request<T>(path)
  },
  post<T>(path: string, body?: unknown) {
    return request<T>(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) })
  },
  put<T>(path: string, body: unknown) {
    return request<T>(path, { method: 'PUT', body: JSON.stringify(body) })
  },
  patch<T>(path: string, body: unknown) {
    return request<T>(path, { method: 'PATCH', body: JSON.stringify(body) })
  },
  delete<T>(path: string) {
    return request<T>(path, { method: 'DELETE' })
  },
}
