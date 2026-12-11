import { useRef, useState, type FormEvent, type PointerEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useLocation, useNavigate } from 'react-router-dom'
import { ImagePlus, PenTool, Search, Trash2, UserPlus, X } from 'lucide-react'
import { api, ApiError } from '../api/client'
import { useAuth } from '../auth/context'
import { PageHeader } from '../components/common/PageHeader'
import { EmptyState } from '../components/common/EmptyState'
import { useToast } from '../components/ui/toast'
import { Button } from '../components/ui/button'
import { Card } from '../components/ui/card'
import { useSystemStatus } from '../hooks/useSystemStatus'

function message(error: unknown) {
  if (!(error instanceof ApiError)) return 'The request could not be completed.'
  const responseError = error.payload?.error
  if (typeof responseError !== 'object' || responseError === null || !Array.isArray(responseError.details)) {
    return error.message
  }
  const validationDetails = responseError.details.flatMap((item) => {
    if (typeof item !== 'object' || item === null) return []
    const detail = item as Record<string, unknown>
    if (typeof detail.message !== 'string') return []
    const location = Array.isArray(detail.location)
      ? detail.location.filter((part): part is string => typeof part === 'string').slice(1).join('.')
      : ''
    return [location ? `${location}: ${detail.message}` : detail.message]
  })
  return validationDetails.length
    ? `${error.message} ${validationDetails.join(' ')}`
    : error.message
}

export function AdminOrganizationsPage() {
  const organizationForm = useRef<HTMLFormElement>(null)
  const [formError, setFormError] = useState('')
  const [search, setSearch] = useState('')
  const [editing, setEditing] = useState<{
    organization_id: string
    company_name: string
    contact_email: string
    email_domains: string[]
  } | null>(null)
  const [detailsId, setDetailsId] = useState<string | null>(null)
  const [addingEmployee, setAddingEmployee] = useState(false)
  const [employeeFormError, setEmployeeFormError] = useState('')
  const queryClient = useQueryClient()
  const toast = useToast()
  const organizations = useQuery({
    queryKey: ['admin-organizations'],
    queryFn: api.admin.organizations,
  })
  const createOrganization = useMutation({
    mutationFn: ({ name, email, code, domains }: {
      name: string
      email: string
      code: string
      domains: string[]
    }) => api.admin.createOrganization(name, email, code, domains),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['admin-organizations'] })
      organizationForm.current?.reset()
      setFormError('')
      toast.push('Organization created.', 'success')
    },
    onError: (error) => {
      const errorMessage = message(error)
      setFormError(errorMessage)
      toast.push(errorMessage, 'error')
    },
  })
  const changeStatus = useMutation({
    mutationFn: ({ id, status }: { id: string; status: 'active' | 'disabled' }) =>
      api.admin.organizationStatus(id, status),
    onSuccess: async () => {
      await queryClient.invalidateQueries()
      toast.push('Organization status updated.', 'success')
    },
    onError: (error) => toast.push(message(error), 'error'),
  })
  const editOrganization = useMutation({
    mutationFn: ({ id, body }: {
      id: string
      body: {
        company_name: string
        contact_email: string
        allowed_email_domains: string[]
      }
    }) => api.admin.updateOrganization(id, body),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['admin-organizations'] })
      setEditing(null)
      toast.push('Organization details updated.', 'success')
    },
    onError: (error) => setFormError(message(error)),
  })
  const users = useQuery({
    queryKey: ['admin-users'],
    queryFn: api.admin.users,
    staleTime: 30_000,
  })
  const createEmployee = useMutation({
    mutationFn: api.admin.createUser,
    onSuccess: async (employee) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['admin-users'] }),
        queryClient.invalidateQueries({ queryKey: ['admin-organizations'] }),
        queryClient.invalidateQueries({ queryKey: ['admin-overview'] }),
      ])
      setAddingEmployee(false)
      setEmployeeFormError('')
      toast.push(
        `Employee ${employee.employee_id} created. Share the temporary password securely.`,
        'success',
      )
    },
    onError: (error) => {
      const errorMessage = message(error)
      setEmployeeFormError(errorMessage)
      toast.push(errorMessage, 'error')
    },
  })

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    setFormError('')
    createOrganization.mutate({
      name: String(form.get('company_name') || ''),
      email: String(form.get('contact_email') || ''),
      code: String(form.get('organization_code') || '').trim().toUpperCase(),
      domains: String(form.get('allowed_email_domains') || '')
        .split(',')
        .map((domain) => domain.trim())
        .filter(Boolean),
    })
  }

  function submitEmployee(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!detailsOrganization) return
    const form = new FormData(event.currentTarget)
    const roleValue = form.get('role')
    const role = roleValue === 'organization_admin' || roleValue === 'manager' || roleValue === 'officer'
      ? roleValue
      : null
    if (!role) {
      setEmployeeFormError('Choose a supported organization role.')
      return
    }
    setEmployeeFormError('')
    createEmployee.mutate({
      full_name: String(form.get('full_name') ?? '').trim(),
      email: String(form.get('email') ?? '').trim(),
      password: String(form.get('password') ?? ''),
      role,
      organization_id: detailsOrganization.organization_id,
      status: form.get('status') === 'disabled' ? 'disabled' : 'active',
    })
  }

  const visibleOrganizations = (organizations.data ?? []).filter((organization) =>
    `${organization.company_name} ${organization.contact_email}`
      .toLocaleLowerCase()
      .includes(search.trim().toLocaleLowerCase()),
  )
  const detailsOrganization = visibleOrganizations.find(
    (organization) => organization.organization_id === detailsId,
  )

  return (
    <div className="page-content admin-page">
      <PageHeader title="Organizations" description="Manage client companies, account access and organization-level document volume." />
      <Card className="admin-form-panel">
        <h2>Add organization</h2>
        <form ref={organizationForm} className="admin-form admin-form--organization" onSubmit={submit}>
          <label>Company name<input name="company_name" required maxLength={160} /></label>
          <label>Organization code<input name="organization_code" required maxLength={16} placeholder="FEDX" /></label>
          <label>Corporate email domains<input name="allowed_email_domains" required placeholder="fedx.test, subsidiary.fedx.test" /><small>Exact domains only; separate multiple domains with commas. Use fictional or reserved domains for local demos.</small></label>
          <label>Contact email<input name="contact_email" type="email" maxLength={254} /></label>
          <button className="button button--primary" disabled={createOrganization.isPending}>
            {createOrganization.isPending ? 'Saving…' : 'Add organization'}
          </button>
        </form>
        {formError ? <p className="form-error" role="alert">{formError}</p> : null}
      </Card>
      <Card className="admin-directory-card">
        <div className="section-heading admin-directory-heading">
          <div><h2>Organization directory</h2><p>{visibleOrganizations.length} organizations, including the protected legacy account.</p></div>
          <label className="field-control admin-directory-search">
            <span>Search organizations</span>
            <span className="input-with-icon"><Search size={15} aria-hidden="true" /><input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Company or contact email" /></span>
          </label>
        </div>
        {organizations.isPending ? <p className="table-state">Loading organizations…</p> : null}
        {organizations.isError ? <p className="form-error" role="alert">{message(organizations.error)}</p> : null}
        {organizations.data?.length === 0 ? <EmptyState title="No organizations" description="Create an organization before adding a client account." /> : null}
        {visibleOrganizations.length ? (
          <div className="table-wrap">
            <table className="business-table">
              <thead><tr><th>Company</th><th>Contact</th><th>Employees</th><th>Documents</th><th>Created</th><th>Status</th><th>Actions</th></tr></thead>
              <tbody>
                {visibleOrganizations.map((organization) => (
                  <tr key={organization.organization_id}>
                    <td><span className="table-primary">{organization.company_name}</span><span className="table-secondary">{organization.organization_code}</span>{organization.organization_id === 'legacy-org' ? <span className="table-secondary">Protected legacy data</span> : null}</td>
                    <td>{organization.contact_email || '—'}</td>
                    <td>{organization.user_count ?? '—'}</td>
                    <td>{organization.document_count ?? '—'}</td>
                    <td>{new Date(organization.created_at).toLocaleDateString()}</td>
                    <td><span className={`status-badge status-badge--${organization.status}`}>{organization.status}</span></td>
                    <td><div className="admin-row-actions">
                      <button className="table-action" type="button" onClick={() => setDetailsId(organization.organization_id)}>Employees</button>
                      {organization.organization_id !== 'legacy-org' ? <>
                        <button className="table-action" type="button" onClick={() => { setFormError(''); setEditing(organization) }}>Edit</button>
                        <button
                          className={`table-action ${organization.status === 'active' ? 'table-action--danger' : ''}`}
                          type="button"
                          disabled={changeStatus.isPending}
                          onClick={() => {
                            const nextStatus = organization.status === 'active' ? 'disabled' : 'active'
                            if (nextStatus === 'disabled' && !window.confirm(`Disable ${organization.company_name}? Client sessions will be revoked.`)) return
                            changeStatus.mutate({ id: organization.organization_id, status: nextStatus })
                          }}
                        >{organization.status === 'active' ? 'Deactivate' : 'Activate'}</button>
                      </> : <span className="muted-text">Protected</span>}
                    </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </Card>

      {editing ? (
        <div className="admin-modal-backdrop">
          <section className="admin-modal" role="dialog" aria-modal="true" aria-labelledby="edit-organization-title">
            <div className="admin-modal__heading">
              <div><h2 id="edit-organization-title">Edit organization</h2><p>Update company details without removing historical records.</p></div>
              <button className="icon-button" type="button" aria-label="Close dialog" onClick={() => setEditing(null)}><X size={17} /></button>
            </div>
            <form className="admin-form admin-form--stacked" onSubmit={(event) => {
              event.preventDefault()
              const values = new FormData(event.currentTarget)
              editOrganization.mutate({
                id: editing.organization_id,
                body: {
                  company_name: String(values.get('company_name') ?? '').trim(),
                  contact_email: String(values.get('contact_email') ?? '').trim(),
                  allowed_email_domains: String(values.get('allowed_email_domains') ?? '')
                    .split(',')
                    .map((domain) => domain.trim())
                    .filter(Boolean),
                },
              })
            }}>
              <label>Company name<input name="company_name" required maxLength={160} defaultValue={editing.company_name} /></label>
              <label>Contact email<input name="contact_email" type="email" maxLength={254} defaultValue={editing.contact_email} /></label>
              <label>Corporate email domains<input name="allowed_email_domains" required defaultValue={editing.email_domains.join(', ')} /><small>Exact authorized domains; any change revokes existing organization sessions.</small></label>
              {formError ? <p className="form-error" role="alert">{formError}</p> : null}
              <div className="admin-modal__actions"><Button type="button" onClick={() => setEditing(null)}>Cancel</Button><Button variant="primary" disabled={editOrganization.isPending}>{editOrganization.isPending ? 'Saving…' : 'Save changes'}</Button></div>
            </form>
          </section>
        </div>
      ) : null}

      {detailsOrganization ? (
        <div className="admin-drawer-backdrop" onMouseDown={(event) => {
          if (event.target === event.currentTarget) setDetailsId(null)
        }}>
          <aside className="admin-drawer" role="dialog" aria-modal="true" aria-labelledby="organization-detail-title">
            <div className="admin-modal__heading"><div><span className="eyebrow">ORGANIZATION</span><h2 id="organization-detail-title">{detailsOrganization.company_name}</h2></div><button className="icon-button" type="button" aria-label="Close details" onClick={() => setDetailsId(null)}><X size={17} /></button></div>
            <div className="admin-detail-list">
              <div><span>Contact</span><strong>{detailsOrganization.contact_email || '—'}</strong></div>
              <div><span>Organization code</span><strong>{detailsOrganization.organization_code}</strong></div>
              <div><span>Corporate domains</span><strong>{detailsOrganization.email_domains.join(', ') || 'Not configured'}</strong></div>
              <div><span>Status</span><strong>{detailsOrganization.status}</strong></div>
              <div><span>Employees</span><strong>{detailsOrganization.user_count ?? 0}</strong></div>
              <div><span>Documents</span><strong>{detailsOrganization.document_count ?? 0}</strong></div>
            </div>
            <div className="section-heading">
              <h3 className="admin-drawer__subheading">Employees</h3>
              {detailsOrganization.organization_id !== 'legacy-org' && detailsOrganization.status === 'active' ? (
                <Button
                  variant="primary"
                  onClick={() => { setEmployeeFormError(''); setAddingEmployee(true) }}
                >
                  <UserPlus size={15} aria-hidden="true" /> + Add Employee
                </Button>
              ) : null}
            </div>
            <div className="admin-drawer-users">
              {(users.data ?? []).filter((account) => account.organization_id === detailsOrganization.organization_id && account.role !== 'admin' && account.role !== 'super_admin').map((account) => (
                <div key={account.user_id}><span><strong>{account.full_name}</strong><small>{account.email}</small></span><span className={`status-badge status-badge--${account.status}`}>{account.status}</span></div>
              ))}
              {users.isLoading ? <span className="muted-text">Loading employees…</span> : null}
              {users.data?.filter((account) => account.organization_id === detailsOrganization.organization_id && account.role !== 'admin' && account.role !== 'super_admin').length === 0 ? <span className="muted-text">No employee accounts assigned.</span> : null}
            </div>
          </aside>
        </div>
      ) : null}
      {detailsOrganization && addingEmployee ? (
        <div className="admin-modal-backdrop">
          <section className="admin-modal" role="dialog" aria-modal="true" aria-labelledby="create-employee-title">
            <div className="admin-modal__heading">
              <div><h2 id="create-employee-title">Add Employee</h2><p>Create an account under {detailsOrganization.company_name}.</p></div>
              <button className="icon-button" type="button" aria-label="Close dialog" onClick={() => setAddingEmployee(false)}><X size={17} /></button>
            </div>
            <form className="admin-form admin-form--stacked" onSubmit={submitEmployee}>
              <label>Full name<input name="full_name" required maxLength={160} /></label>
              <label>Employee email<input name="email" type="email" required maxLength={254} /><small>Must match an allowed organization domain: {detailsOrganization.email_domains.join(', ')}.</small></label>
              <label>Assigned organization<input value={`${detailsOrganization.company_name} (${detailsOrganization.organization_code})`} readOnly /></label>
              <label>Employee ID<input value="Generated automatically when created" readOnly /></label>
              <label>Role<select name="role" defaultValue="officer"><option value="officer">Officer</option><option value="manager">Manager</option><option value="organization_admin">Organization Admin</option></select></label>
              <label>Temporary password<input name="password" type="password" required minLength={12} maxLength={128} autoComplete="new-password" /><small>Use uppercase, lowercase and a number; share it securely.</small></label>
              <label>Account status<select name="status" defaultValue="active"><option value="active">Active</option><option value="disabled">Disabled</option></select></label>
              {employeeFormError ? <p className="form-error" role="alert">{employeeFormError}</p> : null}
              <div className="admin-modal__actions">
                <Button type="button" onClick={() => setAddingEmployee(false)}>Cancel</Button>
                <Button variant="primary" disabled={createEmployee.isPending}>{createEmployee.isPending ? 'Creating…' : 'Create Employee'}</Button>
              </div>
            </form>
          </section>
        </div>
      ) : null}
    </div>
  )
}

export function AdminAuditPage() {
  const [userId, setUserId] = useState('')
  const [organizationId, setOrganizationId] = useState('')
  const [action, setAction] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [search, setSearch] = useState('')
  const users = useQuery({ queryKey: ['admin-users'], queryFn: api.admin.users })
  const organizations = useQuery({ queryKey: ['admin-organizations'], queryFn: api.admin.organizations })
  const logs = useQuery({
    queryKey: ['admin-audit-logs', userId, organizationId, action, dateFrom, dateTo],
    queryFn: () => api.admin.auditLogs({
      limit: 500,
      userId: userId || undefined,
      organizationId: organizationId || undefined,
      action: action || undefined,
      dateFrom: dateFrom || undefined,
      dateTo: dateTo || undefined,
    }),
    enabled: !(dateFrom && dateTo && dateFrom > dateTo),
  })
  const visibleLogs = (logs.data ?? []).filter((record) =>
    `${record.user_name ?? ''} ${record.user_email ?? ''} ${record.action} ${record.resource_type} ${record.resource_id ?? ''} ${record.organization_name ?? ''}`
      .toLocaleLowerCase()
      .includes(search.trim().toLocaleLowerCase()),
  )
  const actionOptions = Array.from(new Set(logs.data?.map((record) => record.action) ?? [])).sort()
  return (
    <div className="page-content admin-page">
      <PageHeader title="Audit logs" description="Searchable, read-only record of administrative and sensitive data access." />
      <Card className="admin-directory-card">
        <div className="admin-directory-toolbar admin-audit-filters">
          <label className="field-control"><span>User</span><select value={userId} onChange={(event) => setUserId(event.target.value)}><option value="">All users</option>{(users.data ?? []).map((account) => <option key={account.user_id} value={account.user_id}>{account.full_name}</option>)}</select></label>
          <label className="field-control"><span>Organization</span><select value={organizationId} onChange={(event) => setOrganizationId(event.target.value)}><option value="">All organizations</option>{(organizations.data ?? []).map((item) => <option key={item.organization_id} value={item.organization_id}>{item.company_name}</option>)}</select></label>
          <label className="field-control"><span>Action</span><select value={action} onChange={(event) => setAction(event.target.value)}><option value="">All actions</option>{actionOptions.map((item) => <option key={item} value={item}>{item.replaceAll('_', ' ')}</option>)}</select></label>
          <label className="field-control"><span>From date</span><input type="date" value={dateFrom} onChange={(event) => setDateFrom(event.target.value)} /></label>
          <label className="field-control"><span>To date</span><input type="date" value={dateTo} onChange={(event) => setDateTo(event.target.value)} /></label>
          <label className="field-control"><span>Search records</span><input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="User, action or resource" /></label>
        </div>
        {dateFrom && dateTo && dateFrom > dateTo ? <p className="inline-alert inline-alert--warning" role="alert">Start date must be on or before end date.</p> : null}
        {logs.isPending ? <p className="table-state">Loading audit records…</p> : null}
        {logs.isError ? <p className="form-error" role="alert">{message(logs.error)}</p> : null}
        {logs.data && !visibleLogs.length ? <EmptyState title="No audit events match" description="Adjust the filters or date range." /> : null}
        {visibleLogs.length ? (
          <div className="table-wrap">
            <table className="business-table">
              <thead><tr><th>Time</th><th>User</th><th>Action</th><th>Resource</th><th>Organization</th><th>Result</th></tr></thead>
              <tbody>
                {visibleLogs.map((record) => (
                  <tr key={record.audit_id}>
                    <td>{new Date(record.occurred_at).toLocaleString()}</td>
                    <td>{record.user_name ?? 'System'}{record.user_email ? <span className="table-secondary">{record.user_email}</span> : null}</td>
                    <td>{record.action.replaceAll('_', ' ')}</td>
                    <td>{record.resource_type}{record.resource_id ? <span className="table-secondary">{record.resource_id}</span> : null}</td>
                    <td>{record.organization_name ?? (record.organization_id ? 'Organization record' : 'All organizations')}</td>
                    <td>{record.result}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </Card>
    </div>
  )
}

export function AdminSystemPage() {
  const status = useSystemStatus()
  const { user } = useAuth()
  const jobCounts = status.data?.processing.job_status_counts ?? {}
  const activeJobs = Object.entries(jobCounts)
    .filter(([state]) => ['queued', 'reading_document', 'extracting', 'validating'].includes(state))
    .reduce((sum, [, count]) => sum + count, 0)
  const availableMemory = status.data?.memory.available_bytes
  const formatMemory = (bytes: number | undefined) => {
    if (bytes == null || !Number.isFinite(bytes)) return 'Unavailable'
    return `${(bytes / (1024 ** 3)).toFixed(1)} GB available`
  }
  return (
    <div className="page-content admin-page">
      <PageHeader title="System health" description="Live status reported by this DocuFlow installation." />
      {status.isPending ? <section className="panel">Checking local services…</section> : null}
      {status.isError ? <section className="panel"><p className="form-error">System status is unavailable.</p></section> : null}
      {status.data ? (
        <section className="panel system-health-list">
          <div><span>Application</span><strong>{status.data.application.available ? 'Available' : 'Unavailable'}</strong></div>
          <div><span>Database</span><strong>{status.data.database.available ? 'Available' : 'Unavailable'}</strong></div>
          <div><span>Local inference</span><strong>{status.data.ollama.connected ? 'Connected' : 'Unavailable'}</strong></div>
          <div><span>Configured model</span><strong>{status.data.ollama.model_available ? status.data.ollama.model_name : 'Not available'}</strong></div>
          <div><span>Memory check</span><strong>{status.data.memory.sufficient_for_inference ? 'Sufficient' : 'Below threshold'}</strong></div>
          <div><span>Available system memory</span><strong>{formatMemory(availableMemory)}</strong></div>
          <div><span>Active processing jobs</span><strong>{activeJobs}</strong></div>
          <div><span>Recent failed jobs</span><strong>{jobCounts.failed ?? 0} in-memory jobs</strong></div>
          <p className="dashboard-footnote">Processing job counts are held in memory and disappear after the short job-retention window or an API restart.</p>
        </section>
      ) : null}
      {user?.role === 'super_admin' || user?.role === 'admin' ? (
        <GeminiBackupSettings />
      ) : null}
    </div>
  )
}

function GeminiBackupSettings() {
  const settings = useQuery({
    queryKey: ['admin-gemini-backup'],
    queryFn: api.admin.geminiBackupStatus,
  })
  const test = useMutation({
    mutationFn: api.admin.testGeminiBackup,
  })

  return (
    <Card className="admin-form-panel">
      <h2>Emergency AI backup</h2>
      <div className="system-health-list">
        <div><span>Primary provider</span><strong>Local Qwen · qwen2.5:1.5b</strong></div>
        <div><span>Backup provider</span><strong>Gemini</strong></div>
        <div><span>Backup enabled</span><strong>{settings.data?.enabled ? 'Enabled' : 'Disabled'}</strong></div>
        <div><span>Connection status</span><strong>
          {test.isSuccess
            ? 'Connected (fictional test)'
            : test.isError
              ? 'Unavailable'
              : settings.data?.connection_status === 'not_configured'
                ? 'Not configured'
                : 'Not tested'}
        </strong></div>
      </div>
      {settings.data?.model ? <p className="dashboard-footnote">Approved free-tier model: {settings.data.model}. API key configured: {settings.data.configured ? 'yes' : 'no'}.</p> : null}
      {!settings.data?.configured ? <p className="dashboard-footnote">Set GEMINI_API_KEY and the approved GEMINI_MODEL on the backend, then restart the API. The key is never returned to the browser.</p> : null}
      {settings.data?.enabled ? null : <p className="dashboard-footnote">Set GEMINI_BACKUP_ENABLED=true on the backend to enable the optional backup. Local Qwen remains the primary provider.</p>}
      {test.isError ? <p className="form-error" role="alert">{message(test.error)}</p> : null}
      <Button
        disabled={test.isPending || !settings.data?.configured}
        onClick={() => test.mutate()}
      >
        {test.isPending ? 'Testing with fictional data…' : 'Test backup connection'}
      </Button>
    </Card>
  )
}

export function ClientProfilePage() {
  const [error, setError] = useState('')
  const [complete, setComplete] = useState(false)
  const toast = useToast()
  const { user } = useAuth()
  const location = useLocation()
  const navigate = useNavigate()
  const requestedReturnTo = (location.state as { returnTo?: unknown } | null)?.returnTo
  const returnTo =
    typeof requestedReturnTo === 'string' &&
    /^\/(?:documents|(?:client|manager|admin)\/documents)\/[^/]+$/.test(requestedReturnTo)
      ? requestedReturnTo
      : null
  const mutation = useMutation({
    mutationFn: ({ current, next }: { current: string; next: string }) =>
      api.auth.changePassword(current, next),
    onSuccess: () => {
      setComplete(true)
      toast.push('Password changed. Sign in with your new password.', 'success')
      window.dispatchEvent(new Event('docuflow:session-expired'))
    },
    onError: (reason) => setError(message(reason)),
  })
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    const form = new FormData(event.currentTarget)
    const current = String(form.get('current_password') || '')
    const next = String(form.get('new_password') || '')
    if (next !== String(form.get('confirm_password') || '')) {
      setError('The new passwords do not match.')
      return
    }
    mutation.mutate({ current, next })
  }
  return (
    <div className="page-content admin-page">
      <PageHeader title="My profile" description="Update your sign-in password." />
      <section className="panel admin-form-panel profile-panel">
        <h2>Change password</h2>
        <p>Use at least 12 characters with uppercase, lowercase and a number.</p>
        <form className="admin-form profile-form" onSubmit={submit}>
          <label>Current password<input name="current_password" type="password" required autoComplete="current-password" /></label>
          <label>New password<input name="new_password" type="password" minLength={12} maxLength={128} required autoComplete="new-password" /></label>
          <label>Confirm new password<input name="confirm_password" type="password" minLength={12} maxLength={128} required autoComplete="new-password" /></label>
          <button className="button button--primary" disabled={mutation.isPending || complete}>
            {mutation.isPending ? 'Updating…' : 'Change password'}
          </button>
        </form>
        {error ? <p className="form-error" role="alert">{error}</p> : null}
        {complete ? <p className="success-message">Your password is changed. Please sign in again.</p> : null}
      </section>
      {user ? (
        <EmployeeSignatureSettings
          onSaved={() => {
            if (returnTo) navigate(returnTo, { replace: true })
          }}
        />
      ) : null}
    </div>
  )
}

function EmployeeSignatureSettings({ onSaved }: { onSaved: () => void }) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const drawingRef = useRef(false)
  const [hasDrawing, setHasDrawing] = useState(false)
  const [draftImage, setDraftImage] = useState<string | null>(null)
  const [imageError, setImageError] = useState('')
  const [previewVisible, setPreviewVisible] = useState(false)
  const queryClient = useQueryClient()
  const toast = useToast()
  const signatureQuery = useQuery({
    queryKey: ['employee-signature'],
    queryFn: () => api.auth.signature(),
  })
  const saveMutation = useMutation({
    mutationFn: (imageData: string) => api.auth.saveSignature(imageData),
    onSuccess: async () => {
      setDraftImage(null)
      setHasDrawing(false)
      await queryClient.invalidateQueries({ queryKey: ['employee-signature'] })
      toast.push('Employee signature saved.', 'success')
      onSaved()
    },
    onError: (reason) => setImageError(message(reason)),
  })
  const removeMutation = useMutation({
    mutationFn: api.auth.removeSignature,
    onSuccess: async () => {
      setDraftImage(null)
      setHasDrawing(false)
      await queryClient.invalidateQueries({ queryKey: ['employee-signature'] })
      toast.push('Saved signature removed.', 'success')
    },
    onError: (reason) => setImageError(message(reason)),
  })

  function point(event: PointerEvent<HTMLCanvasElement>) {
    const canvas = canvasRef.current
    if (!canvas) return null
    const bounds = canvas.getBoundingClientRect()
    return {
      x: (event.clientX - bounds.left) * (canvas.width / bounds.width),
      y: (event.clientY - bounds.top) * (canvas.height / bounds.height),
    }
  }

  function startDrawing(event: PointerEvent<HTMLCanvasElement>) {
    const canvas = canvasRef.current
    const location = point(event)
    if (!canvas || !location) return
    canvas.setPointerCapture(event.pointerId)
    const context = canvas.getContext('2d')
    if (!context) return
    context.strokeStyle = '#16233F'
    context.lineWidth = 3
    context.lineCap = 'round'
    context.beginPath()
    context.moveTo(location.x, location.y)
    drawingRef.current = true
  }

  function draw(event: PointerEvent<HTMLCanvasElement>) {
    if (!drawingRef.current) return
    const location = point(event)
    const context = canvasRef.current?.getContext('2d')
    if (!location || !context) return
    context.lineTo(location.x, location.y)
    context.stroke()
    setHasDrawing(true)
  }

  function stopDrawing() {
    drawingRef.current = false
  }

  function clearDrawing() {
    const canvas = canvasRef.current
    canvas?.getContext('2d')?.clearRect(0, 0, canvas.width, canvas.height)
    setHasDrawing(false)
    setDraftImage(null)
  }

  function selectSignatureFile(file: File | undefined) {
    setImageError('')
    if (!file) return
    if (!['image/png', 'image/jpeg'].includes(file.type) || file.size > 512 * 1024) {
      setImageError('Choose a PNG or JPG image up to 512 KB.')
      return
    }
    const reader = new FileReader()
    reader.onload = () => {
      if (typeof reader.result === 'string') {
        setDraftImage(reader.result)
        setPreviewVisible(true)
      }
    }
    reader.onerror = () => setImageError('The selected image could not be read.')
    reader.readAsDataURL(file)
  }

  function saveSignature() {
    const canvasImage = hasDrawing ? canvasRef.current?.toDataURL('image/png') : null
    const imageData = draftImage ?? canvasImage
    if (!imageData) {
      setImageError('Draw or upload a signature before saving.')
      return
    }
    setImageError('')
    saveMutation.mutate(imageData)
  }

  const savedImage = signatureQuery.data?.image_data
  const preview = draftImage ?? (hasDrawing ? canvasRef.current?.toDataURL('image/png') : savedImage)

  return (
    <Card className="admin-form-panel profile-panel signature-settings">
      <div className="section-heading">
        <div>
          <h2>Employee signature</h2>
          <p>Save your own signature image. It is applied only after you explicitly consent during authorization.</p>
        </div>
        <PenTool size={18} className="muted-icon" aria-hidden="true" />
      </div>
      {signatureQuery.isError ? <p className="form-error" role="alert">{message(signatureQuery.error)}</p> : null}
      {previewVisible && preview ? (
        <div className="signature-preview-wrap">
          <span>Preview</span>
          <img className="signature-preview" src={preview} alt="Signature preview" />
        </div>
      ) : null}
      <label className="field-control signature-upload">
        <span><ImagePlus size={14} aria-hidden="true" /> Upload PNG or JPG</span>
        <input
          type="file"
          accept="image/png,image/jpeg"
          onChange={(event) => selectSignatureFile(event.currentTarget.files?.[0])}
        />
      </label>
      <div className="signature-pad-wrap">
        <span>Or draw your signature</span>
        <canvas
          ref={canvasRef}
          className="signature-pad"
          width={600}
          height={160}
          aria-label="Draw signature"
          onPointerDown={startDrawing}
          onPointerMove={draw}
          onPointerUp={stopDrawing}
          onPointerCancel={stopDrawing}
          onPointerLeave={stopDrawing}
        />
      </div>
      {imageError ? <p className="form-error" role="alert">{imageError}</p> : null}
      <div className="signature-actions">
        <Button
          size="small"
          disabled={!preview}
          onClick={() => setPreviewVisible((visible) => !visible)}
        >
          {previewVisible ? 'Hide preview' : 'Preview'}
        </Button>
        <Button size="small" onClick={clearDrawing}>
          <Trash2 size={14} aria-hidden="true" /> Clear
        </Button>
        <Button
          size="small"
          variant="danger"
          disabled={!savedImage || removeMutation.isPending}
          onClick={() => removeMutation.mutate()}
        >
          Remove saved signature
        </Button>
        <Button
          size="small"
          variant="primary"
          disabled={saveMutation.isPending}
          onClick={saveSignature}
        >
          {saveMutation.isPending
            ? 'Saving…'
            : savedImage
              ? 'Update signature'
              : 'Save signature'}
        </Button>
      </div>
    </Card>
  )
}

export function ForcePasswordChangePage() {
  const [error, setError] = useState('')
  const toast = useToast()
  const mutation = useMutation({
    mutationFn: ({ current, next }: { current: string; next: string }) =>
      api.auth.changePassword(current, next),
    onSuccess: () => {
      toast.push('Password updated. Sign in with your new password.', 'success')
      window.dispatchEvent(new Event('docuflow:session-expired'))
    },
    onError: (reason) => setError(message(reason)),
  })

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError('')
    const form = new FormData(event.currentTarget)
    const current = String(form.get('current_password') || '')
    const next = String(form.get('new_password') || '')
    if (next !== String(form.get('confirm_password') || '')) {
      setError('The new passwords do not match.')
      return
    }
    mutation.mutate({ current, next })
  }

  return (
    <div className="page-content admin-page">
      <PageHeader title="Set a new password" description="Your administrator issued a temporary password. Replace it before continuing." />
      <Card className="admin-form-panel profile-panel">
        <h2>Password update required</h2>
        <p>Use at least 12 characters with uppercase, lowercase and a number. Your temporary password will stop working after this change.</p>
        <form className="admin-form admin-form--stacked profile-form" onSubmit={submit}>
          <label>Temporary password<input name="current_password" type="password" required autoComplete="current-password" /></label>
          <label>New password<input name="new_password" type="password" minLength={12} maxLength={128} required autoComplete="new-password" /></label>
          <label>Confirm new password<input name="confirm_password" type="password" minLength={12} maxLength={128} required autoComplete="new-password" /></label>
          <Button variant="primary" disabled={mutation.isPending}>{mutation.isPending ? 'Updating…' : 'Set new password'}</Button>
        </form>
        {error ? <p className="form-error" role="alert">{error}</p> : null}
      </Card>
    </div>
  )
}
