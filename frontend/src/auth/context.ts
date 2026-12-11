import { createContext, useContext } from 'react'
import type { AuthenticatedUser } from '../api/client'

export interface AuthContextValue {
  user: AuthenticatedUser | null
  isLoading: boolean
  sessionError: string | null
  retrySessionVerification: () => void
  login: (
    email: string,
    password: string,
    selectedRole: 'admin' | 'client' | 'employee',
  ) => Promise<AuthenticatedUser>
  logout: () => Promise<void>
}

export const AuthContext = createContext<AuthContextValue | null>(null)

export function useAuth() {
  const value = useContext(AuthContext)
  if (!value) {
    throw new Error('useAuth must be used within AuthProvider.')
  }
  return value
}
