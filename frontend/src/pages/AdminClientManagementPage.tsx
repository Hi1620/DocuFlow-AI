import { useMemo, useState, type FormEvent } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { Search, UserPlus, X } from 'lucide-react'
import { api, ApiError } from '../api/client'
import type { AdminUser, EmployeePerformance } from '../types/api'
import { EmptyState } from '../components/common/EmptyState'
import { PageHeader } from '../components/common/PageHeader'
import { Button } from '../components/ui/button'
import { Card } from '../components/ui/card'
import { useDebouncedValue } from '../hooks/useDebouncedValue'
import { useToast } from '../components/ui/toast'

const PAGE_SIZE = 10

function errorText(error: unknown) {
  return error instanceof ApiError ? error.message : 'The request could not be completed.'
}

function formatLastLogin(value: string | null) {
  if (!value) return 'Never'
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? 'Unknown' : date.toLocaleString()
}

function AccountStatus({ status }: { status: AdminUser['status'] }) {
  return <span className={`status-badge status-badge--${status}`}>{status}</span>
}

export function EmployeeDirectoryPage() {
    const queryClient = useQueryClient()
    const toast = useToast()
    const [search, setSearch] = useState('')
    const [department, setDepartment] = useState('')
    const [role, setRole] = useState('')
    const [dialog, setDialog] = useState<'create' | 'edit' | null>(null)
    const [selected, setSelected] = useState<EmployeePerformance | null>(null)
    const [formError, setFormError] = useState('')
    const employees = useQuery({
      queryKey: ['organization-employees', search, department, role],
      queryFn: () => api.organization.employees({ search, department, role }),
    })
    const activity = useQuery({
      queryKey: ['employee-activity', selected?.user_id],
      queryFn: () => api.organization.employeeActivity(selected!.user_id),
      enabled: Boolean(selected),
    })
    const managers = (employees.data ?? []).filter((employee) => employee.role === 'manager')
    const departments = [...new Set((employees.data ?? []).map((employee) => employee.department).filter(Boolean))]
    const invalidate = async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['organization-employees'] }),
        queryClient.invalidateQueries({ queryKey: ['organization-dashboard'] }),
      ])
    }
    const create = useMutation({
      mutationFn: api.organization.createEmployee,
      onSuccess: async () => {
        await invalidate()
        setDialog(null)
        setFormError('')
        toast.push('Employee account created. The employee must change the temporary password.', 'success')
      },
      onError: (error) => setFormError(errorText(error)),
    })
    const update = useMutation({
      mutationFn: ({ id, body }: {
        id: string
        body: {
          full_name: string
          email: string
          role: 'manager' | 'officer'
          department: string
          designation: string
          manager_user_id: string | null
        }
      }) => api.organization.updateEmployee(id, body),
      onSuccess: async () => {
        await invalidate()
        setDialog(null)
        setSelected(null)
        toast.push('Employee profile updated.', 'success')
      },
      onError: (error) => setFormError(errorText(error)),
    })
    const status = useMutation({
      mutationFn: ({ id, value }: { id: string; value: 'active' | 'disabled' }) =>
        api.organization.employeeStatus(id, value),
      onSuccess: async (_, variables) => {
        await invalidate()
        toast.push(
          variables.value === 'disabled'
            ? 'Employee deactivated and active sessions revoked.'
            : 'Employee account activated.',
          'success',
        )
      },
      onError: (error) => toast.push(errorText(error), 'error'),
    })

    function submit(event: FormEvent<HTMLFormElement>) {
      event.preventDefault()
      const values = new FormData(event.currentTarget)
      const fullName = String(values.get('full_name') ?? '').trim()
      const email = String(values.get('email') ?? '').trim()
      const employeeRole = String(values.get('role') ?? 'officer') as 'manager' | 'officer'
      const departmentName = String(values.get('department') ?? '').trim()
      const designation = String(values.get('designation') ?? '').trim()
      const managerUserId = String(values.get('manager_user_id') ?? '') || null
      setFormError('')
      if (dialog === 'create') {
        create.mutate({
          full_name: fullName,
          email,
          password: String(values.get('password') ?? ''),
          role: employeeRole,
          department: departmentName,
          designation,
          manager_user_id: managerUserId,
        })
      } else if (selected) {
        update.mutate({
          id: selected.user_id,
          body: {
            full_name: fullName,
            email,
            role: employeeRole,
            department: departmentName,
            designation,
            manager_user_id: managerUserId,
          },
        })
      }
    }

    return (
      <div className="page-content admin-page">
        <PageHeader
          title="Employee directory"
          description="Manage organization employees and review their document workflow activity."
          actions={<Button variant="primary" onClick={() => { setSelected(null); setFormError(''); setDialog('create') }}><UserPlus size={15} /> Add employee</Button>}
        />
        <Card className="admin-directory-card">
          <div className="admin-directory-toolbar">
            <label className="field-control admin-directory-search">
              <span>Search employees</span>
              <span className="input-with-icon"><Search size={15} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Name, email or employee ID" /></span>
            </label>
            <label className="field-control"><span>Department</span><select value={department} onChange={(event) => setDepartment(event.target.value)}><option value="">All departments</option>{departments.map((item) => <option key={item}>{item}</option>)}</select></label>
            <label className="field-control"><span>Role</span><select value={role} onChange={(event) => setRole(event.target.value)}><option value="">All roles</option><option value="manager">Manager</option><option value="officer">Officer</option></select></label>
          </div>
          {employees.isPending ? <div className="table-skeleton"><span /><span /><span /></div> : null}
          {employees.isError ? <div className="query-error" role="alert"><p>{errorText(employees.error)}</p><Button size="small" onClick={() => void employees.refetch()}>Retry</Button></div> : null}
          {employees.data?.length === 0 ? <EmptyState title="No employees found" description="Adjust filters or add an employee account." /> : null}
          {employees.data?.length ? (
            <div className="table-wrap">
              <table className="business-table">
                <thead><tr><th>Employee</th><th>Department / designation</th><th>Role</th><th>Uploaded</th><th>Reviewed</th><th>Approved</th><th>Pending</th><th>Avg processing</th><th>Last login</th><th>Actions</th></tr></thead>
                <tbody>{employees.data.map((employee) => (
                  <tr key={employee.user_id}>
                    <td><span className="table-primary">{employee.full_name}</span><span className="table-secondary">{employee.employee_id} · {employee.email}</span></td>
                    <td>{employee.department || '—'}<span className="table-secondary">{employee.designation || '—'}</span></td>
                    <td>{employee.role === 'manager' ? 'Manager' : 'Officer'}</td>
                    <td>{employee.uploaded_document_count}</td><td>{employee.reviewed_document_count}</td><td>{employee.approved_document_count}</td><td>{employee.pending_task_count}</td>
                    <td>{employee.average_processing_duration == null ? '—' : `${employee.average_processing_duration.toFixed(1)}s`}</td>
                    <td>{formatLastLogin(employee.last_login)}</td>
                    <td><div className="admin-row-actions">
                      <button className="table-action" type="button" onClick={() => setSelected(employee)}>Activity</button>
                      <button className="table-action" type="button" onClick={() => { setSelected(employee); setFormError(''); setDialog('edit') }}>Edit</button>
                      <button className={`table-action ${employee.status === 'active' ? 'table-action--danger' : ''}`} type="button" disabled={status.isPending} onClick={() => status.mutate({ id: employee.user_id, value: employee.status === 'active' ? 'disabled' : 'active' })}>{employee.status === 'active' ? 'Deactivate' : 'Activate'}</button>
                    </div></td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          ) : null}
        </Card>
        {dialog ? (
          <div className="admin-modal-backdrop">
            <section className="admin-modal" role="dialog" aria-modal="true" aria-labelledby="employee-dialog-title">
              <div className="admin-modal__heading"><div><h2 id="employee-dialog-title">{dialog === 'create' ? 'Add employee' : 'Edit employee'}</h2><p>{dialog === 'create' ? 'Create a Manager or Officer in your organization.' : `Employee ID ${selected?.employee_id} remains stable.`}</p></div><button className="icon-button" type="button" aria-label="Close dialog" onClick={() => setDialog(null)}><X size={17} /></button></div>
              <form className="admin-form admin-form--stacked" onSubmit={submit}>
                <label>Full name<input name="full_name" required maxLength={160} defaultValue={selected?.full_name ?? ''} /></label>
                <label>Corporate email<input name="email" type="email" required maxLength={254} defaultValue={selected?.email ?? ''} /></label>
                {dialog === 'create' ? <label>Temporary password<input name="password" type="password" required minLength={12} maxLength={128} autoComplete="new-password" /><small>Use the organization’s approved secure channel to share it.</small></label> : null}
                <label>Role<select name="role" defaultValue={selected?.role === 'manager' ? 'manager' : 'officer'}><option value="officer">Officer</option><option value="manager">Manager</option></select></label>
                <label>Department<input name="department" maxLength={120} defaultValue={selected?.department ?? ''} /></label>
                <label>Designation<input name="designation" maxLength={120} defaultValue={selected?.designation ?? ''} /></label>
                <label>Reporting manager<select name="manager_user_id" defaultValue={selected?.manager_user_id ?? ''}><option value="">No manager assigned</option>{managers.filter((manager) => manager.user_id !== selected?.user_id).map((manager) => <option key={manager.user_id} value={manager.user_id}>{manager.full_name} · {manager.employee_id}</option>)}</select></label>
                {formError ? <p className="form-error" role="alert">{formError}</p> : null}
                <div className="admin-modal__actions"><Button type="button" onClick={() => setDialog(null)}>Cancel</Button><Button variant="primary" disabled={create.isPending || update.isPending}>{create.isPending || update.isPending ? 'Saving…' : 'Save employee'}</Button></div>
              </form>
            </section>
          </div>
        ) : null}
        {selected && !dialog ? (
          <div className="admin-drawer-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) setSelected(null) }}>
            <aside className="admin-drawer" role="dialog" aria-modal="true" aria-labelledby="employee-activity-title">
              <div className="admin-modal__heading"><div><span className="eyebrow">{selected.employee_id}</span><h2 id="employee-activity-title">{selected.full_name}</h2><p>{selected.email} · {selected.department || 'No department'}</p></div><button className="icon-button" type="button" aria-label="Close activity" onClick={() => setSelected(null)}><X size={17} /></button></div>
              <div className="admin-detail-list"><div><span>Uploaded</span><strong>{selected.uploaded_document_count}</strong></div><div><span>Reviewed</span><strong>{selected.reviewed_document_count}</strong></div><div><span>Approved</span><strong>{selected.approved_document_count}</strong></div><div><span>Pending tasks</span><strong>{selected.pending_task_count}</strong></div><div><span>Last login</span><strong>{formatLastLogin(selected.last_login)}</strong></div></div>
              <h3 className="admin-drawer__subheading">Document activity</h3>
              {activity.isPending ? <span className="muted-text">Loading activity…</span> : null}
              {activity.isError ? <p className="form-error" role="alert">{errorText(activity.error)}</p> : null}
              <div className="admin-drawer-users">{(activity.data ?? []).map((event) => <div key={event.event_id}><span><strong>{event.event_type.replaceAll('_', ' ')}</strong><small>{event.document_name} · {new Date(event.occurred_at).toLocaleString()}</small></span></div>)}{activity.data?.length === 0 ? <span className="muted-text">No attributable document activity yet.</span> : null}</div>
            </aside>
          </div>
        ) : null}
      </div>
    )
  }
export function AdminUsersPage() {
  const queryClient = useQueryClient()
  const toast = useToast()
  const [search, setSearch] = useState('')
  const [organizationFilter, setOrganizationFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [page, setPage] = useState(1)
  const [dialog, setDialog] = useState<'create' | 'edit' | null>(null)
  const [selected, setSelected] = useState<AdminUser | null>(null)
  const [temporaryPassword, setTemporaryPassword] = useState('')
  const [formError, setFormError] = useState('')
  const debouncedSearch = useDebouncedValue(search.trim().toLocaleLowerCase(), 250)

  const usersQuery = useQuery({
    queryKey: ['admin-users'],
    queryFn: api.admin.users,
    staleTime: 20_000,
  })
  const organizationsQuery = useQuery({
    queryKey: ['admin-organizations'],
    queryFn: api.admin.organizations,
    staleTime: 30_000,
  })

  const invalidateAdminData = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['admin-users'] }),
      queryClient.invalidateQueries({ queryKey: ['admin-organizations'] }),
      queryClient.invalidateQueries({ queryKey: ['admin-overview'] }),
    ])
  }

  const createUser = useMutation({
    mutationFn: api.admin.createUser,
    onSuccess: async () => {
      await invalidateAdminData()
      setDialog(null)
      setFormError('')
      toast.push('Client account created. The client must change the temporary password.', 'success')
    },
    onError: (error) => setFormError(errorText(error)),
  })
  const updateUser = useMutation({
    mutationFn: ({ id, body }: {
      id: string
      body: { full_name: string; email: string; organization_id: string }
    }) => api.admin.updateUser(id, body),
    onSuccess: async () => {
      await invalidateAdminData()
      setDialog(null)
      setFormError('')
      toast.push('Client details updated.', 'success')
    },
    onError: (error) => setFormError(errorText(error)),
  })
  const changeStatus = useMutation({
    mutationFn: ({ id, status }: { id: string; status: 'active' | 'disabled' }) =>
      api.admin.userStatus(id, status),
    onSuccess: async (_, variables) => {
      await invalidateAdminData()
      toast.push(
        variables.status === 'disabled'
          ? 'Client deactivated and active sessions revoked.'
          : 'Client account activated.',
        'success',
      )
    },
    onError: (error) => toast.push(errorText(error), 'error'),
  })
  const resetPassword = useMutation({
    mutationFn: api.admin.resetClientPassword,
    onSuccess: async (result) => {
      setTemporaryPassword(result.temporary_password)
      await invalidateAdminData()
      toast.push('Temporary password generated. Copy it now; it will not be shown again.', 'success')
    },
    onError: (error) => toast.push(errorText(error), 'error'),
  })

  const clientRows = useMemo(() => {
    const clients = (usersQuery.data ?? []).filter(
      (account) => account.organization_id !== null,
    )
    return clients.filter((account) => {
      const matchesSearch =
        !debouncedSearch ||
        account.full_name.toLocaleLowerCase().includes(debouncedSearch) ||
        account.email.toLocaleLowerCase().includes(debouncedSearch) ||
        (account.organization_name ?? '').toLocaleLowerCase().includes(debouncedSearch)
      return (
        matchesSearch &&
        (!organizationFilter || account.organization_id === organizationFilter) &&
        (!statusFilter || account.status === statusFilter)
      )
    })
  }, [usersQuery.data, debouncedSearch, organizationFilter, statusFilter])
  const pageCount = Math.max(1, Math.ceil(clientRows.length / PAGE_SIZE))
  const visibleRows = clientRows.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE)

  function openCreate() {
    setFormError('')
    setDialog('create')
  }

  function openEdit(account: AdminUser) {
    setSelected(account)
    setFormError('')
    setDialog('edit')
  }

  function submitCreate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const values = new FormData(event.currentTarget)
    setFormError('')
    createUser.mutate({
      full_name: String(values.get('full_name') ?? '').trim(),
      email: String(values.get('email') ?? '').trim(),
      password: String(values.get('password') ?? ''),
      role: String(values.get('role') ?? 'officer') as
        | 'organization_admin'
        | 'manager'
        | 'officer',
      organization_id: String(values.get('organization_id') ?? ''),
    })
  }

  function submitEdit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selected) return
    const values = new FormData(event.currentTarget)
    setFormError('')
    updateUser.mutate({
      id: selected.user_id,
      body: {
        full_name: String(values.get('full_name') ?? '').trim(),
        email: String(values.get('email') ?? '').trim(),
        organization_id: String(values.get('organization_id') ?? ''),
      },
    })
  }

  function toggleStatus(account: AdminUser) {
    const nextStatus = account.status === 'active' ? 'disabled' : 'active'
    if (
      nextStatus === 'disabled' &&
      !window.confirm(`Deactivate ${account.full_name}? Their active sessions will be revoked.`)
    ) return
    changeStatus.mutate({ id: account.user_id, status: nextStatus })
  }

  async function copyTemporaryPassword() {
    try {
      await navigator.clipboard.writeText(temporaryPassword)
      toast.push('Temporary password copied.', 'success')
    } catch {
      toast.push('Copy was blocked. Select and copy the password manually.', 'error')
    }
  }

  return (
    <div className="page-content admin-page">
      <PageHeader
        title="Client management"
        description="Manage client access, account details and secure password resets."
        actions={
          <Button variant="primary" onClick={openCreate}>
            <UserPlus size={15} aria-hidden="true" /> Add client
          </Button>
        }
      />

      <Card className="admin-directory-card">
        <div className="admin-directory-toolbar">
          <label className="field-control admin-directory-search">
            <span>Search clients</span>
            <span className="input-with-icon">
              <Search size={15} aria-hidden="true" />
              <input
                type="search"
                placeholder="Name, email or organization"
                value={search}
                onChange={(event) => {
                  setSearch(event.target.value)
                  setPage(1)
                }}
              />
            </span>
          </label>
          <label className="field-control">
            <span>Organization</span>
            <select
              value={organizationFilter}
              onChange={(event) => {
                setOrganizationFilter(event.target.value)
                setPage(1)
              }}
            >
              <option value="">All organizations</option>
              {(organizationsQuery.data ?? [])
                .filter((organization) => organization.organization_id !== 'legacy-org')
                .map((organization) => (
                  <option key={organization.organization_id} value={organization.organization_id}>
                    {organization.company_name}
                  </option>
                ))}
            </select>
          </label>
          <label className="field-control">
            <span>Account status</span>
            <select
              value={statusFilter}
              onChange={(event) => {
                setStatusFilter(event.target.value)
                setPage(1)
              }}
            >
              <option value="">All statuses</option>
              <option value="active">Active</option>
              <option value="disabled">Inactive</option>
            </select>
          </label>
        </div>

        {usersQuery.isPending ? (
          <div className="table-skeleton" aria-label="Loading client accounts"><span /><span /><span /></div>
        ) : usersQuery.isError ? (
          <div className="query-error" role="alert">
            <p>{errorText(usersQuery.error)}</p>
            <Button size="small" onClick={() => void usersQuery.refetch()}>Retry</Button>
          </div>
        ) : clientRows.length === 0 ? (
          <EmptyState
            title="No clients match these filters"
            description="Create a client account or adjust the search and filters."
          />
        ) : (
          <>
            <div className="table-wrap">
              <table className="business-table admin-users-table">
                <thead>
                  <tr>
                    <th>Name / employee ID</th><th>Email</th><th>Role</th><th>Organization</th>
                    <th>Last sign-in</th><th>Status</th><th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {visibleRows.map((account) => (
                    <tr key={account.user_id}>
                      <td><span className="table-primary">{account.full_name}</span><span className="table-secondary">{account.employee_id ?? '—'}</span></td>
                      <td>{account.email}</td>
                      <td>{account.role.replace('_', ' ')}</td>
                      <td>{account.organization_name ?? '—'}</td>
                      <td>{formatLastLogin(account.last_login)}</td>
                      <td><AccountStatus status={account.status} /></td>
                      <td>
                        <div className="admin-row-actions">
                          <button className="table-action" type="button" onClick={() => setSelected(account)}>Details</button>
                          <button className="table-action" type="button" onClick={() => openEdit(account)}>Edit</button>
                          <button
                            className="table-action"
                            type="button"
                            disabled={resetPassword.isPending || account.status !== 'active'}
                            onClick={() => resetPassword.mutate(account.user_id)}
                          >
                            Reset password
                          </button>
                          <button
                            className={`table-action ${account.status === 'active' ? 'table-action--danger' : ''}`}
                            type="button"
                            disabled={changeStatus.isPending}
                            onClick={() => toggleStatus(account)}
                          >
                            {account.status === 'active' ? 'Deactivate' : 'Activate'}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="pagination">
              <span>{clientRows.length} client accounts · Page {page} of {pageCount}</span>
              <div>
                <Button size="small" disabled={page <= 1} onClick={() => setPage((value) => value - 1)}>Previous</Button>
                <Button size="small" disabled={page >= pageCount} onClick={() => setPage((value) => value + 1)}>Next</Button>
              </div>
            </div>
          </>
        )}
      </Card>

      {dialog ? (
        <div className="admin-modal-backdrop" onMouseDown={(event) => {
          if (event.target === event.currentTarget) setDialog(null)
        }}>
          <section className="admin-modal" role="dialog" aria-modal="true" aria-labelledby="client-dialog-title">
            <div className="admin-modal__heading">
              <div>
                <h2 id="client-dialog-title">{dialog === 'create' ? 'Add client' : 'Edit client'}</h2>
                <p>{dialog === 'create' ? 'Create a client account in an active organization.' : 'Update client profile details.'}</p>
              </div>
              <button className="icon-button" type="button" aria-label="Close dialog" onClick={() => setDialog(null)}><X size={17} /></button>
            </div>
            <form className="admin-form admin-form--stacked" onSubmit={dialog === 'create' ? submitCreate : submitEdit}>
              <label>Full name<input name="full_name" required maxLength={160} defaultValue={dialog === 'edit' ? selected?.full_name : ''} /></label>
              <label>Work email<input name="email" type="email" required maxLength={254} defaultValue={dialog === 'edit' ? selected?.email : ''} /></label>
              {dialog === 'create' ? (
                <label>Temporary password<input name="password" type="password" minLength={12} maxLength={128} required autoComplete="new-password" /><small>At least 12 characters with uppercase, lowercase and a number. The client must change it at first sign-in.</small></label>
              ) : null}
              {dialog === 'create' ? (
                <label>Employee role<select name="role" defaultValue="officer"><option value="officer">Officer</option><option value="manager">Manager</option><option value="organization_admin">Organization Admin</option></select></label>
              ) : null}
              <label>Organization
                <select
                  name="organization_id"
                  required
                  defaultValue={dialog === 'edit' ? selected?.organization_id ?? '' : ''}
                >
                  <option value="" disabled>Select an active organization</option>
                  {(organizationsQuery.data ?? [])
                    .filter((organization) => organization.status === 'active' && organization.organization_id !== 'legacy-org')
                    .map((organization) => (
                      <option key={organization.organization_id} value={organization.organization_id}>
                        {organization.company_name}
                      </option>
                    ))}
                </select>
              </label>
              {formError ? <p className="form-error" role="alert">{formError}</p> : null}
              <div className="admin-modal__actions">
                <Button type="button" onClick={() => setDialog(null)}>Cancel</Button>
                <Button variant="primary" disabled={createUser.isPending || updateUser.isPending}>
                  {createUser.isPending || updateUser.isPending ? 'Saving…' : dialog === 'create' ? 'Create client' : 'Save changes'}
                </Button>
              </div>
            </form>
          </section>
        </div>
      ) : null}

      {selected && !dialog ? (
        <div className="admin-drawer-backdrop" onMouseDown={(event) => {
          if (event.target === event.currentTarget) setSelected(null)
        }}>
          <aside className="admin-drawer" role="dialog" aria-modal="true" aria-labelledby="client-detail-title">
            <div className="admin-modal__heading">
              <div><span className="eyebrow">CLIENT ACCOUNT</span><h2 id="client-detail-title">{selected.full_name}</h2></div>
              <button className="icon-button" type="button" aria-label="Close details" onClick={() => setSelected(null)}><X size={17} /></button>
            </div>
            <div className="admin-detail-list">
              <div><span>Email</span><strong>{selected.email}</strong></div>
              <div><span>Organization</span><strong>{selected.organization_name ?? '—'}</strong></div>
              <div><span>Account status</span><AccountStatus status={selected.status} /></div>
              <div><span>Created</span><strong>{new Date(selected.created_at).toLocaleDateString()}</strong></div>
              <div><span>Last sign-in</span><strong>{formatLastLogin(selected.last_login)}</strong></div>
              <div><span>Employee ID</span><strong>{selected.employee_id ?? '—'}</strong></div>
              <div><span>Department / designation</span><strong>{[selected.department, selected.designation].filter(Boolean).join(' · ') || '—'}</strong></div>
              <div><span>Role</span><strong>{selected.role.replace('_', ' ')}</strong></div>
              <div><span>First sign-in password change</span><strong>{selected.must_change_password ? 'Required' : 'Not required'}</strong></div>
            </div>
            {selected.organization_id ? (
              <Link
                className="button button--primary"
                to={`/admin/progress?organization_id=${encodeURIComponent(selected.organization_id)}&user_id=${encodeURIComponent(selected.user_id)}`}
                onClick={() => setSelected(null)}
              >
                View client progress
              </Link>
            ) : null}
          </aside>
        </div>
      ) : null}

      {temporaryPassword ? (
        <div className="admin-modal-backdrop">
          <section className="admin-modal" role="dialog" aria-modal="true" aria-labelledby="temp-password-title">
            <div className="admin-modal__heading">
              <div><h2 id="temp-password-title">Temporary password</h2><p>Share through a secure channel. It will not be shown again.</p></div>
              <button className="icon-button" type="button" aria-label="Close dialog" onClick={() => setTemporaryPassword('')}><X size={17} /></button>
            </div>
            <output className="temporary-password">{temporaryPassword}</output>
            <p className="dashboard-footnote">All existing client sessions were revoked. The client must set a new password after signing in.</p>
            <div className="admin-modal__actions">
              <Button onClick={() => setTemporaryPassword('')}>Done</Button>
              <Button variant="primary" onClick={() => void copyTemporaryPassword()}>Copy password</Button>
            </div>
          </section>
        </div>
      ) : null}
    </div>
  )
}
