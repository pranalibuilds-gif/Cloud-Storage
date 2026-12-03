import { api } from './client'
import type { UserProfile } from '../types/api'

export interface Credentials {
  email: string
  password: string
}

export interface Registration extends Credentials {
  full_name: string
}

export const authApi = {
  async me(): Promise<UserProfile> {
    const { data } = await api.get<UserProfile>('/auth/me')
    return data
  },
  async login(credentials: Credentials): Promise<void> {
    await api.post('/auth/login', credentials)
  },
  async register(payload: Registration): Promise<void> {
    await api.post('/auth/register', payload)
  },
  async logout(): Promise<void> {
    await api.post('/auth/logout')
  },
  googleLogin(): void {
    window.location.assign('/api/v1/auth/google/login')
  },
}
