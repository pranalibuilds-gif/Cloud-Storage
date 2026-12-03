import axios, {
  type AxiosError,
  type InternalAxiosRequestConfig,
} from 'axios'

const api = axios.create({
  baseURL: '/api/v1',
  withCredentials: true,
})

interface RetriableRequestConfig extends InternalAxiosRequestConfig {
  _retry?: boolean
}

let csrfRequest: Promise<void> | null = null
let refreshRequest: Promise<void> | null = null

function readCookie(name: string): string | null {
  if (typeof document === 'undefined') return null
  const prefix = `${name}=`
  const cookie = document.cookie
    .split('; ')
    .find((entry) => entry.startsWith(prefix))
  return cookie ? decodeURIComponent(cookie.slice(prefix.length)) : null
}

async function ensureCsrfCookie(): Promise<string> {
  const currentToken = readCookie('csrf_token')
  if (currentToken) return currentToken

  if (!csrfRequest) {
    csrfRequest = api
      .get<{ csrf_token: string }>('/auth/csrf')
      .then(() => undefined)
      .finally(() => {
        csrfRequest = null
      })
  }
  await csrfRequest

  const token = readCookie('csrf_token')
  if (!token) throw new Error('The server did not issue a CSRF token.')
  return token
}

api.interceptors.request.use(async (config) => {
  if (['post', 'put', 'patch', 'delete'].includes(config.method?.toLowerCase() ?? '')) {
    const token = await ensureCsrfCookie()
    config.headers.set('X-CSRF-Token', token)
  }
  return config
})

api.interceptors.response.use(
  (response) => response,
  async (error: AxiosError) => {
    const request = error.config as RetriableRequestConfig | undefined
    const url = request?.url ?? ''
    const isPublicRoute = url.startsWith('/public/')
    const isAuthEntryRoute = [
      '/auth/login',
      '/auth/register',
      '/auth/refresh',
      '/auth/logout',
    ].some((path) => url.startsWith(path))

    if (
      error.response?.status !== 401 ||
      !request ||
      request._retry ||
      isPublicRoute ||
      isAuthEntryRoute
    ) {
      return Promise.reject(error)
    }

    request._retry = true
    if (!refreshRequest) {
      refreshRequest = api
        .post('/auth/refresh')
        .then(() => undefined)
        .finally(() => {
          refreshRequest = null
        })
    }

    try {
      await refreshRequest
      return api(request)
    } catch {
      return Promise.reject(error)
    }
  },
)

export function getErrorMessage(error: unknown): string {
  if (axios.isAxiosError(error)) {
    const detail: unknown = error.response?.data?.detail
    if (typeof detail === 'string') return detail
    if (detail && typeof detail === 'object' && 'code' in detail) {
      if (detail.code === 'quota_exceeded') {
        return 'There is not enough storage space in the owner’s quota.'
      }
      if (detail.code === 'file_too_large') {
        return 'This file exceeds the 100 MB per-file limit.'
      }
    }
    if (error.response?.status === 429) {
      return 'Too many attempts. Please wait a moment and try again.'
    }
    return error.message || 'The request could not be completed.'
  }
  return error instanceof Error ? error.message : 'Something went wrong.'
}

export { api, axios }
