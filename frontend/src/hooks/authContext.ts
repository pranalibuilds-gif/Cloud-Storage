import { createContext } from 'react'
import type { UserProfile } from '../types/api'
import type { authApi } from '../api/auth'

export interface AuthContextValue {
  user: UserProfile | null
  isLoading: boolean
  login: typeof authApi.login
  register: typeof authApi.register
  logout: typeof authApi.logout
}

export const AuthContext = createContext<AuthContextValue | null>(null)
