import type { PropsWithChildren } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useLocation } from 'react-router-dom'
import { authApi } from '../api/auth'
import { AuthContext } from './authContext'

export function AuthProvider({ children }: PropsWithChildren) {
  const queryClient = useQueryClient()
  const location = useLocation()
  const userQuery = useQuery({
    queryKey: ['auth', 'me'],
    queryFn: authApi.me,
    retry: false,
    enabled: !location.pathname.startsWith('/public/'),
  })

  const login: typeof authApi.login = async (credentials) => {
    await authApi.login(credentials)
    await queryClient.invalidateQueries({ queryKey: ['auth', 'me'] })
  }
  const register: typeof authApi.register = async (payload) => {
    await authApi.register(payload)
    await queryClient.invalidateQueries({ queryKey: ['auth', 'me'] })
  }
  const logout: typeof authApi.logout = async () => {
    await authApi.logout()
    queryClient.setQueryData(['auth', 'me'], null)
    await queryClient.removeQueries({ predicate: (query) => query.queryKey[0] !== 'auth' })
  }

  return (
    <AuthContext.Provider
      value={{
        user: userQuery.data ?? null,
        isLoading: userQuery.isLoading,
        login,
        register,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}
