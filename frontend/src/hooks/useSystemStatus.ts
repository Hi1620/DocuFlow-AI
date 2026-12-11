import { useQuery } from '@tanstack/react-query'
import { ApiError, api } from '../api/client'

function isPermanentHttpError(error: unknown) {
  return (
    error instanceof ApiError &&
    error.status !== undefined &&
    error.status >= 400 &&
    error.status < 500
  )
}

export function useSystemStatus() {
  return useQuery({
    queryKey: ['system-status'],
    queryFn: ({ signal }) => api.systemStatus(signal),
    staleTime: 60_000,
    retry: (failureCount, error) =>
      !isPermanentHttpError(error) && failureCount < 2,
    retryDelay: (attempt) => Math.min(1_000 * 2 ** attempt, 5_000),
    refetchInterval: (query) => {
      if (isPermanentHttpError(query.state.error)) return false
      if (!query.state.error) return 90_000
      return Math.min(
        15_000 * 2 ** Math.max(query.state.fetchFailureCount - 1, 0),
        60_000,
      )
    },
  })
}

export function useBackendHealth() {
  return useQuery({
    queryKey: ['backend-health'],
    queryFn: ({ signal }) => api.backendHealth(signal),
    staleTime: 30_000,
    retry: (failureCount, error) =>
      !isPermanentHttpError(error) && failureCount < 2,
    retryDelay: (attempt) => Math.min(1_000 * 2 ** attempt, 5_000),
    refetchInterval: (query) => {
      if (isPermanentHttpError(query.state.error)) return false
      if (!query.state.error) return 45_000
      return Math.min(
        15_000 * 2 ** Math.max(query.state.fetchFailureCount - 1, 0),
        60_000,
      )
    },
  })
}
