import type {
  ActivityRecord,
  AdminOverview,
  AdminProgress,
  AdminReports,
  AdminUser,
  AdminOrganization,
  AdminDocumentMetrics,
  BackendHealth,
  EmployeePerformance,
  AuditRecord,
  BenchmarkSummary,
  DocumentDetails,
  DocumentAuthorizationContext,
  DashboardSummary,
  ProcessDocumentResponse,
  DocumentProcessingStatus,
  DocumentPage,
  BenchmarkRun,
  BenchmarkSample,
  CorrectionRecord,
  DocumentRecord,
  ProjectionResult,
  ApprovalAnalysis,
  ReviewData,
  SystemStatus,
  UploadedDocument,
  ValidationSummary,
  CopilotStatus,
  CopilotResponse,
  GeminiBackupStatus,
  OrganizationExternalAIStatus,
  ProductivityPeriod,
  ProductivityReport,
} from '../types/api'

const REQUEST_TIMEOUT_MS = 20_000
const UPLOAD_TIMEOUT_MS = 30_000

interface ApiEnvelope<T> {
  data: T
}

interface ApiErrorDetail {
  code?: string
  message?: string
  existing_document_id?: string
  details?: unknown
}

interface ApiErrorPayload {
  detail?: string | ApiErrorDetail
  message?: string
  error?: string | ApiErrorDetail
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status?: number,
    readonly payload?: ApiErrorPayload,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

export interface AuthenticatedUser {
  user_id: string
  full_name: string
  email: string
  role: 'admin' | 'super_admin' | 'organization_admin' | 'manager' | 'officer' | 'client'
  organization_id: string | null
  organization_name: string | null
  organization_code: string | null
  employee_id: string | null
  department: string
  designation: string
  manager_user_id: string | null
  profile_image: string | null
  organization_logo: string | null
  email_domains: string[]
  last_login: string | null
  must_change_password: boolean
}

function csrfCookie() {
  const cookie = document.cookie
    .split('; ')
    .find((value) => value.startsWith('docuflow_csrf='))
  return cookie ? decodeURIComponent(cookie.slice('docuflow_csrf='.length)) : ''
}

function asErrorPayload(payload: unknown): ApiErrorPayload | undefined {
  return typeof payload === 'object' && payload !== null
    ? (payload as ApiErrorPayload)
    : undefined
}

function createApiError(payload: unknown, status: number) {
  const errorPayload = asErrorPayload(payload)
  const errorValue =
    errorPayload?.detail ?? errorPayload?.error ?? errorPayload?.message
  const message =
    typeof errorValue === 'string'
      ? errorValue
      : errorValue?.message ?? `Request failed (HTTP ${status}).`
  return new ApiError(message, status, errorPayload)
}

async function request<T>(
  path: string,
  init: RequestInit,
  decode: (response: Response) => Promise<T>,
  signal?: AbortSignal,
  timeoutMs = REQUEST_TIMEOUT_MS,
): Promise<T> {
  const controller = new AbortController()
  const abortFromQuery = () => controller.abort(signal?.reason)

  if (signal?.aborted) {
    abortFromQuery()
  } else {
    signal?.addEventListener('abort', abortFromQuery, { once: true })
  }

  const timeoutId = window.setTimeout(
    () => controller.abort(new Error('Request timed out.')),
    timeoutMs,
  )

  try {
    const headers = new Headers(init.headers)
    if (!headers.has('Accept')) headers.set('Accept', 'application/json')
    const method = (init.method ?? 'GET').toUpperCase()
    if (!['GET', 'HEAD', 'OPTIONS'].includes(method)) {
      const csrf = csrfCookie()
      if (csrf && !headers.has('X-CSRF-Token')) {
        headers.set('X-CSRF-Token', csrf)
      }
    }
    const response = await fetch(path, {
      ...init,
      credentials: 'include',
      headers,
      signal: controller.signal,
    })
    if (!response.ok) {
      let payload: unknown
      try {
        payload = await response.json()
      } catch {
        payload = undefined
      }
      if (
        response.status === 401 &&
        !path.startsWith('/api/v1/auth/')
      ) {
        window.dispatchEvent(new Event('docuflow:session-expired'))
      }
      throw createApiError(payload, response.status)
    }

    return await decode(response)
  } catch (error) {
    if (error instanceof ApiError || signal?.aborted) {
      throw error
    }
    if (controller.signal.aborted) {
      throw new ApiError(
        `The API request timed out after ${timeoutMs / 1_000} seconds.`,
      )
    }
    throw new ApiError(
      error instanceof Error ? error.message : 'Unable to reach the local API.',
    )
  } finally {
    window.clearTimeout(timeoutId)
    signal?.removeEventListener('abort', abortFromQuery)
  }
}

async function get<T>(path: string, signal?: AbortSignal): Promise<T> {
  return request(
    path,
    { method: 'GET' },
    async (response) => {
      let payload: ApiEnvelope<T>
      try {
        payload = (await response.json()) as ApiEnvelope<T>
      } catch {
        throw new ApiError('The API returned an unreadable response.')
      }
      if (!payload || !('data' in payload)) {
        throw new ApiError('The API response did not contain data.')
      }
      return payload.data
    },
    signal,
  )
}

async function sendJson<T>(
  path: string,
  method: 'POST' | 'PATCH' | 'PUT' | 'DELETE',
  body: unknown,
): Promise<T> {
  return request(
    path,
    {
      method,
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    },
    async (response) => {
      let payload: ApiEnvelope<T>
      try {
        payload = (await response.json()) as ApiEnvelope<T>
      } catch {
        throw new ApiError('The API returned an unreadable response.')
      }
      if (!payload || !('data' in payload)) {
        throw new ApiError('The API response did not contain data.')
      }
      return payload.data
    },
  )
}

async function requestBlob(path: string, timeoutMs = REQUEST_TIMEOUT_MS) {
  return request(
    path,
    { method: 'GET', headers: { Accept: '*/*' } },
    (response) => response.blob(),
    undefined,
    timeoutMs,
  )
}

function documentPath(documentId: string) {
  return `/api/v1/documents/${encodeURIComponent(documentId)}`
}

export interface DocumentListParams {
  search?: string
  status?: string
  dateFrom?: string
  dateTo?: string
  sortBy?: 'processed_at' | 'purchase_order_number' | 'customer' | 'supplier_name' | 'status'
  order?: 'asc' | 'desc'
  page?: number
  pageSize?: number
  organizationId?: string
}

export interface AuditFilterParams {
  limit?: number
  userId?: string
  organizationId?: string
  action?: string
  dateFrom?: string
  dateTo?: string
}

export const api = {
  auth: {
    csrf: () => get<{ csrf_token: string }>('/api/v1/auth/csrf'),
    login: (email: string, password: string, selectedRole: 'admin' | 'client' | 'employee') =>
      sendJson<{ user: AuthenticatedUser }>('/api/v1/auth/login', 'POST', {
        email,
        password,
        selected_role: selectedRole,
      }),
    me: async (signal?: AbortSignal) =>
      (await get<{ user: AuthenticatedUser }>('/api/v1/auth/me', signal)).user,
    logout: () =>
      sendJson<{ logged_out: boolean }>('/api/v1/auth/logout', 'POST', {}),
    changePassword: (currentPassword: string, newPassword: string) =>
      sendJson<{ password_changed: boolean; reauthentication_required: boolean }>(
        '/api/v1/auth/change-password',
        'POST',
        { current_password: currentPassword, new_password: newPassword },
      ),
    signature: (signal?: AbortSignal) =>
      get<{ image_data: string; mime_type: string; updated_at: string } | null>(
        '/api/v1/auth/signature',
        signal,
      ),
    saveSignature: (imageData: string) =>
      sendJson<{ image_data: string; mime_type: string; updated_at: string }>(
        '/api/v1/auth/signature',
        'PUT',
        { image_data: imageData },
      ),
    removeSignature: () =>
      sendJson<{ removed: boolean }>('/api/v1/auth/signature', 'DELETE', {}),
  },
  admin: {
    overview: () => get<AdminOverview>('/api/v1/admin/overview'),
    copilotStatus: () => get<CopilotStatus>('/api/v1/admin/copilot/status'),
    copilotChat: (question: string) =>
      sendJson<CopilotResponse>('/api/v1/admin/copilot/chat', 'POST', { question }),
    geminiBackupStatus: () =>
      get<GeminiBackupStatus>('/api/v1/admin/gemini-backup/status'),
    testGeminiBackup: () =>
      sendJson<{ connected: boolean }>('/api/v1/admin/gemini-backup/test', 'POST', {}),
    reports: (dateFrom?: string, dateTo?: string) => {
      const query = new URLSearchParams()
      if (dateFrom) query.set('date_from', dateFrom)
      if (dateTo) query.set('date_to', dateTo)
      const suffix = query.toString() ? `?${query.toString()}` : ''
      return get<AdminReports>(`/api/v1/admin/reports${suffix}`)
    },
    productivity: (params: {
      period: ProductivityPeriod
      dateFrom?: string
      dateTo?: string
      organizationId?: string
    }) => {
      const query = new URLSearchParams({ period: params.period })
      if (params.dateFrom) query.set('date_from', params.dateFrom)
      if (params.dateTo) query.set('date_to', params.dateTo)
      if (params.organizationId) query.set('organization_id', params.organizationId)
      return get<ProductivityReport>(`/api/v1/admin/reports/productivity?${query.toString()}`)
    },
    progress: (params: {
      organizationId?: string
      userId?: string
      period: 'daily' | 'weekly' | 'monthly'
    }) => {
      const query = new URLSearchParams({ period: params.period })
      if (params.organizationId) query.set('organization_id', params.organizationId)
      if (params.userId) query.set('user_id', params.userId)
      return get<AdminProgress>(`/api/v1/admin/progress?${query.toString()}`)
    },
    organizations: () => get<AdminOrganization[]>('/api/v1/admin/organizations'),
    createOrganization: (
      companyName: string,
      contactEmail: string,
      organizationCode: string,
      emailDomains: string[],
    ) =>
      sendJson<AdminOrganization>('/api/v1/admin/organizations', 'POST', {
        company_name: companyName,
        contact_email: contactEmail,
        organization_code: organizationCode,
        allowed_email_domains: emailDomains,
      }),
    updateOrganization: (id: string, body: {
      company_name: string
      contact_email: string
      allowed_email_domains?: string[]
    }) =>
      sendJson<AdminOrganization>(
        `/api/v1/admin/organizations/${encodeURIComponent(id)}`,
        'PATCH',
        body,
      ),
    organizationStatus: (id: string, status: 'active' | 'disabled') =>
      sendJson<{ organization_id: string; status: 'active' | 'disabled' }>(
        `/api/v1/admin/organizations/${encodeURIComponent(id)}/status`,
        'PATCH',
        { status },
      ),
    users: () => get<AdminUser[]>('/api/v1/admin/users'),
    createUser: (body: {
      full_name: string
      email: string
      password: string
      role: 'client' | 'organization_admin' | 'manager' | 'officer' | 'super_admin'
      organization_id?: string | null
      employee_id?: string | null
      department?: string
      designation?: string
      status?: 'active' | 'disabled'
    }) => sendJson<AdminUser>('/api/v1/admin/users', 'POST', body),
    updateUser: (id: string, body: {
      full_name: string
      email: string
      organization_id: string
    }) =>
      sendJson<AdminUser>(
        `/api/v1/admin/users/${encodeURIComponent(id)}`,
        'PATCH',
        body,
      ),
    resetClientPassword: (id: string) =>
      sendJson<{ user_id: string; temporary_password: string }>(
        `/api/v1/admin/users/${encodeURIComponent(id)}/reset-password`,
        'POST',
        {},
      ),
    userStatus: (id: string, status: 'active' | 'disabled') =>
      sendJson<{ user_id: string; status: 'active' | 'disabled' }>(
        `/api/v1/admin/users/${encodeURIComponent(id)}/status`,
        'PATCH',
        { status },
      ),
    auditLogs: (params: AuditFilterParams = {}) => {
      const query = new URLSearchParams({ limit: String(params.limit ?? 250) })
      if (params.userId) query.set('user_id', params.userId)
      if (params.organizationId) query.set('organization_id', params.organizationId)
      if (params.action) query.set('action', params.action)
      if (params.dateFrom) query.set('date_from', params.dateFrom)
      if (params.dateTo) query.set('date_to', params.dateTo)
      return get<AuditRecord[]>(`/api/v1/admin/audit-logs?${query.toString()}`)
    },
  },
  organization: {
    productivity: (params: {
      period: ProductivityPeriod
      dateFrom?: string
      dateTo?: string
    }) => {
      const query = new URLSearchParams({ period: params.period })
      if (params.dateFrom) query.set('date_from', params.dateFrom)
      if (params.dateTo) query.set('date_to', params.dateTo)
      return get<ProductivityReport>(
        `/api/v1/organization/reports/productivity?${query.toString()}`,
      )
    },
    externalAIStatus: () =>
      get<OrganizationExternalAIStatus>('/api/v1/organization/external-ai'),
    setExternalAIPermission: (enabled: boolean) =>
      sendJson<{ organization_enabled: boolean }>(
        '/api/v1/organization/external-ai',
        'PUT',
        { enabled },
      ),
    dashboard: () =>
      get<{
        employees: EmployeePerformance[]
        documents: AdminDocumentMetrics
        activity: Array<{
          event_id: string
          event_type: string
          document_name: string
          user_name: string | null
          occurred_at: string
        }>
      }>('/api/v1/dashboard/organization'),
    employees: (filters: { department?: string; role?: string; search?: string } = {}) => {
      const query = new URLSearchParams()
      if (filters.department) query.set('department', filters.department)
      if (filters.role) query.set('role', filters.role)
      if (filters.search) query.set('search', filters.search)
      const suffix = query.toString() ? `?${query.toString()}` : ''
      return get<EmployeePerformance[]>(`/api/v1/admin/employees${suffix}`)
    },
    employeeActivity: (id: string) =>
      get<Array<{
        event_id: string
        document_id: string
        document_name: string
        event_type: string
        user_name: string | null
        occurred_at: string
      }>>(`/api/v1/admin/employees/${encodeURIComponent(id)}/activity`),
    createEmployee: (body: {
      full_name: string
      email: string
      password: string
      role: 'manager' | 'officer'
      department: string
      designation: string
      manager_user_id?: string | null
      profile_image?: string | null
    }) => sendJson<AdminUser>('/api/v1/admin/employees', 'POST', body),
    updateEmployee: (id: string, body: {
      full_name: string
      email: string
      role: 'manager' | 'officer'
      department: string
      designation: string
      manager_user_id?: string | null
      profile_image?: string | null
    }) => sendJson<AdminUser>(`/api/v1/admin/employees/${encodeURIComponent(id)}`, 'PATCH', body),
    employeeStatus: (id: string, status: 'active' | 'disabled') =>
      sendJson<{ user_id: string; status: 'active' | 'disabled' }>(
        `/api/v1/admin/employees/${encodeURIComponent(id)}/status`,
        'PATCH',
        { status },
      ),
    seal: () =>
      get<{ image_data: string; mime_type: string; updated_at: string } | null>(
        '/api/v1/admin/organization/seal',
      ),
    saveSeal: (imageData: string) =>
      sendJson<{ image_data: string; mime_type: string; updated_at: string }>(
        '/api/v1/admin/organization/seal',
        'PUT',
        { image_data: imageData },
      ),
    removeSeal: () =>
      sendJson<{ removed: boolean }>('/api/v1/admin/organization/seal', 'DELETE', {}),
  },
  manager: {
      team: () =>
        get<EmployeePerformance[]>('/api/v1/dashboard/team'),
  },
  dashboardSummary: (signal?: AbortSignal) =>
    get<DashboardSummary>('/api/v1/dashboard/summary', signal),
  dashboardActivity: (signal?: AbortSignal) =>
    get<ActivityRecord[]>('/api/v1/dashboard/activity', signal),
  recentDocuments: (signal?: AbortSignal) =>
    get<DocumentRecord[]>('/api/v1/dashboard/recent-documents', signal),
  pendingTasks: (signal?: AbortSignal) =>
    get<DocumentRecord[]>('/api/v1/dashboard/pending-tasks', signal),
  activityHistory: (signal?: AbortSignal) =>
    get<Array<{
      event_id: string
      document_id: string
      document_name: string
      event_type: string
      user_name: string | null
      occurred_at: string
    }>>('/api/v1/dashboard/activity-history', signal),
  benchmarkSummary: (signal?: AbortSignal) =>
    get<BenchmarkSummary>('/api/v1/benchmarks/summary', signal),
  systemStatus: (signal?: AbortSignal) =>
    get<SystemStatus>('/api/v1/system/status', signal),
  backendHealth: (signal?: AbortSignal) =>
    get<BackendHealth>('/api/v1/health', signal),
  uploadDocument: (
    file: File,
    userComment = '',
    benchmarkRunId?: string | null,
    externalProcessingAuthorized = false,
  ) => {
    const body = new FormData()
    body.append('file', file)
    body.append('user_comment', userComment)
    if (benchmarkRunId) body.append('benchmark_run_id', benchmarkRunId)
    if (externalProcessingAuthorized) {
      body.append('external_processing_authorized', 'true')
    }
    return request<UploadedDocument>(
      '/api/v1/documents/upload',
      { method: 'POST', body },
      async (response) => {
        let payload: ApiEnvelope<UploadedDocument>
        try {
          payload = (await response.json()) as ApiEnvelope<UploadedDocument>
        } catch {
          throw new ApiError('The API returned an unreadable response.')
        }
        if (!payload || !('data' in payload)) {
          throw new ApiError('The API response did not contain data.')
        }
        return payload.data
      },
      undefined,
      UPLOAD_TIMEOUT_MS,
    )
  },
  processDocument: (documentId: string, parentDocumentId?: string | null) =>
    sendJson<ProcessDocumentResponse>(
      `${documentPath(documentId)}/process`,
      'POST',
      { parent_document_id: parentDocumentId ?? null },
    ),
  documentStatus: (documentId: string, signal?: AbortSignal) =>
    get<DocumentProcessingStatus>(
      `${documentPath(documentId)}/status`,
      signal,
    ),
  documentDetails: (documentId: string, signal?: AbortSignal) =>
    get<DocumentDetails | DocumentProcessingStatus>(
      documentPath(documentId),
      signal,
    ),
  documentAuthorization: (documentId: string, signal?: AbortSignal) =>
    get<DocumentAuthorizationContext>(
      `${documentPath(documentId)}/authorization`,
      signal,
    ),
  analyzeApproval: (documentId: string, expectedRevisionId: string) =>
    sendJson<ApprovalAnalysis>(
      `${documentPath(documentId)}/approval-analysis`,
      'POST',
      { expected_revision_id: expectedRevisionId },
    ),
  saveReview: (
    documentId: string,
    reviewedData: ReviewData,
    expectedRevisionId?: string | null,
    parentDocumentId?: string | null,
  ) =>
    sendJson<DocumentDetails>(
      `${documentPath(documentId)}/review`,
      'PATCH',
      {
        expected_revision_id: expectedRevisionId ?? null,
        reviewed_data: reviewedData,
        parent_document_id: parentDocumentId ?? null,
      },
    ),
  validateDocument: (
    documentId: string,
    reviewedData?: ReviewData,
    expectedRevisionId?: string | null,
  ) =>
    sendJson<ValidationSummary>(
      `${documentPath(documentId)}/validate`,
      'POST',
      reviewedData
        ? {
            reviewed_data: reviewedData,
            expected_revision_id: expectedRevisionId ?? null,
          }
        : {},
    ),
  approveDocument: (
    documentId: string,
    expectedRevisionId: string,
    warningsAcknowledged: boolean,
    authorizationMethod: 'employee_signature' | 'company_seal' | 'signature_and_seal',
    password: string,
    signatureConsent: boolean,
  ) =>
    sendJson<DocumentDetails>(
      `${documentPath(documentId)}/approve`,
      'POST',
      {
        employee_confirmed: true,
        warnings_acknowledged: warningsAcknowledged,
        expected_revision_id: expectedRevisionId,
        authorization_method: authorizationMethod,
        password,
        signature_consent: signatureConsent,
      },
    ),
  revokeDocumentAuthorization: (documentId: string, expectedRevisionId: string, reason: string) =>
    sendJson<DocumentDetails>(
      `${documentPath(documentId)}/authorization/revoke`,
      'POST',
      { expected_revision_id: expectedRevisionId, reason },
    ),
  rejectDocument: (
    documentId: string,
    employeeName: string,
    reason: string,
    expectedRevisionId: string,
  ) =>
    sendJson<DocumentDetails>(
      `${documentPath(documentId)}/reject`,
      'POST',
      {
        employee_name: employeeName,
        reason,
        expected_revision_id: expectedRevisionId,
      },
    ),
  requestDocumentCorrection: (
    documentId: string,
    reason: string,
    expectedRevisionId: string,
  ) =>
    sendJson<DocumentDetails>(
      `${documentPath(documentId)}/request-correction`,
      'POST',
      { reason, expected_revision_id: expectedRevisionId },
    ),
  documentPreview: (documentId: string, page = 1) =>
    request(
      `${documentPath(documentId)}/preview?page=${page}`,
      { method: 'GET', headers: { Accept: 'image/png' } },
      async (response) => ({
        blob: await response.blob(),
        pageCount: Number(response.headers.get('X-Page-Count') || 1) || 1,
      }),
      undefined,
      30_000,
    ),
  documentCorrections: (documentId: string, signal?: AbortSignal) =>
    get<CorrectionRecord[]>(`${documentPath(documentId)}/corrections`, signal),
  benchmarkSamples: (signal?: AbortSignal) =>
    get<BenchmarkSample[]>('/api/v1/benchmarks/samples', signal),
  benchmarkRuns: (signal?: AbortSignal) =>
    get<BenchmarkRun[]>('/api/v1/benchmarks/runs', signal),
  recordManualBenchmark: (body: {
    action: 'start' | 'record' | 'complete'
    sample_document_reference: string
    run_id?: string | null
    duration_seconds?: number | null
    time_basis?: 'active_work' | 'elapsed_wall_clock'
  }) => sendJson<BenchmarkRun>('/api/v1/benchmarks/manual', 'POST', body),
  recordAiBenchmark: (body: {
    action: 'start' | 'complete'
    sample_document_reference?: string | null
    run_id?: string | null
    document_id?: string | null
    paired_manual_run_id?: string | null
  }) => sendJson<BenchmarkRun & { next_step?: string }>('/api/v1/benchmarks/ai', 'POST', body),
  pairBenchmarks: (body: {
    manual_run_id: string
    ai_run_id: string
    output_requirements_confirmed: boolean
  }) => sendJson<Record<string, unknown>>('/api/v1/benchmarks/pair', 'POST', body),
  projectImpact: (body: {
    documents_per_day: number
    working_days_per_month: number
    employee_hourly_cost_inr: number
  }) => sendJson<ProjectionResult>('/api/v1/benchmarks/projection', 'POST', body),
  benchmarkReport: () => requestBlob('/api/v1/benchmarks/report', 30_000),
  exportDocument: async (documentId: string, includeComment = false) => {
    const response = await request(
      `${documentPath(documentId)}/export?include_comment=${includeComment}`,
      { method: 'GET', headers: { Accept: '*/*' } },
      async (result) => ({
        blob: await result.blob(),
        filename:
          result.headers
            .get('Content-Disposition')
            ?.match(/filename="?([^";]+)"?/i)?.[1] ??
          `purchase-order-${documentId}.xlsx`,
      }),
      undefined,
      30_000,
    )
    return response
  },
  documents: (params: DocumentListParams, signal?: AbortSignal) => {
    const query = new URLSearchParams()
    if (params.search) query.set('search', params.search)
    if (params.status) query.set('status', params.status)
    if (params.dateFrom) query.set('date_from', params.dateFrom)
    if (params.dateTo) query.set('date_to', params.dateTo)
    if (params.sortBy) query.set('sort_by', params.sortBy)
    if (params.order) query.set('order', params.order)
    query.set('page', String(params.page ?? 1))
    query.set('page_size', String(params.pageSize ?? 25))
    if (params.organizationId) query.set('organization_id', params.organizationId)
    return get<DocumentPage>(`/api/v1/documents?${query.toString()}`, signal)
  },
}
