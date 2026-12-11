import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { ApiError, api, type AuthenticatedUser } from '../api/client'
import { AuthContext } from './context'

const SESSION_RETRY_DELAYS_MS = [500, 1_500] as const

function isRetryableSessionRead(error: unknown) {
  return !(
    error instanceof ApiError &&
    error.status !== undefined &&
    error.status < 500
  )
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<AuthenticatedUser | null>(null)
  const [isLoading, setIsLoading] = useState(true)
  const [sessionError, setSessionError] = useState<string | null>(null)
  const [verificationAttempt, setVerificationAttempt] = useState(0)
  const queryClient = useQueryClient()
  const hasAuthenticatedSession = useRef(false)

  const clearUser = useCallback(() => {
    setUser(null)
    queryClient.clear()
  }, [queryClient])

  const retrySessionVerification = useCallback(() => {
    setSessionError(null)
    setIsLoading(true)
    setVerificationAttempt((attempt) => attempt + 1)
  }, [])

  useEffect(() => {
    let active = true
    let retryTimer: number | undefined
    const controller = new AbortController()
    const verify = async () => {
      for (let attempt = 0; attempt <= SESSION_RETRY_DELAYS_MS.length; attempt += 1) {
        let checkingBackend = verificationAttempt > 0
        try {
          if (checkingBackend) {
            await api.backendHealth(controller.signal)
            checkingBackend = false
          }
          const current = await api.auth.me(controller.signal)
          if (active) {
            hasAuthenticatedSession.current = true
            setUser(current)
            setSessionError(null)
          }
          break
        } catch (error) {
          if (!active) return
          if (
            attempt < SESSION_RETRY_DELAYS_MS.length &&
            isRetryableSessionRead(error)
          ) {
            await new Promise<void>((resolve) => {
              retryTimer = window.setTimeout(
                resolve,
                SESSION_RETRY_DELAYS_MS[attempt],
              )
            })
            retryTimer = undefined
            if (!active) return
            continue
          }
          if (
            !checkingBackend &&
            error instanceof ApiError &&
            error.status === 401
          ) {
            const sessionExpired = hasAuthenticatedSession.current
            hasAuthenticatedSession.current = false
            clearUser()
            setSessionError(
              sessionExpired ? 'Your session expired. Sign in again.' : null,
            )
          } else if (
            error instanceof ApiError &&
            [404, 405, 501].includes(error.status ?? 0)
          ) {
            setSessionError(
              'The running API is outdated or missing a required route. Run start_react.bat to repair it.',
            )
          } else {
            setSessionError('Could not verify your session. Check the API connection and retry.')
          }
          break
        }
      }
      if (active) setIsLoading(false)
    }

    const onExpired = () => {
      hasAuthenticatedSession.current = false
      clearUser()
      setSessionError('Your session expired. Sign in again.')
    }
    window.addEventListener('docuflow:session-expired', onExpired)
    void verify()
    const timer = window.setInterval(() => {
      if (hasAuthenticatedSession.current) void verify()
    }, 120_000)
    return () => {
      active = false
      controller.abort()
      window.clearInterval(timer)
      if (retryTimer !== undefined) window.clearTimeout(retryTimer)
      window.removeEventListener('docuflow:session-expired', onExpired)
    }
  }, [clearUser, verificationAttempt])

  const login = useCallback(
    async (
      email: string,
      password: string,
      selectedRole: 'admin' | 'client' | 'employee',
    ) => {
      await api.auth.csrf()
      const response = await api.auth.login(email, password, selectedRole)
      queryClient.clear()
      hasAuthenticatedSession.current = true
      setUser(response.user)
      setSessionError(null)
      return response.user
    },
    [queryClient],
  )

  const logout = useCallback(async () => {
    try {
      await api.auth.logout()
    } finally {
      hasAuthenticatedSession.current = false
      clearUser()
      setSessionError(null)
    }
  }, [clearUser])

  const value = useMemo(
    () => ({
      user,
      isLoading,
      sessionError,
      retrySessionVerification,
      login,
      logout,
    }),
    [user, isLoading, sessionError, retrySessionVerification, login, logout],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}
