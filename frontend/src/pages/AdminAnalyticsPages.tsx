import { useMemo, useState, useEffect } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useSearchParams } from 'react-router-dom'
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { api, ApiError } from '../api/client'
import type {
  AdminDocumentMetrics,
  AdminOrganization,
  AdminOverview,
  AdminProgress,
  AdminReports,
  AdminUser,
} from '../types/api'
import { EmptyState } from '../components/common/EmptyState'
import { PageHeader } from '../components/common/PageHeader'
import { Button } from '../components/ui/button'
import { Card } from '../components/ui/card'
import { useToast } from '../components/ui/toast'
import { ProcessingComparisonChart, SegmentedEfficiencyGauge } from '../features/dashboard/ReferenceCharts'
import { WeeklyProductivitySection } from '../components/analytics/WeeklyProductivitySection'
import { errorMessage, formatCount } from '../lib/format'

const CHART_COLORS = ['#8CAA89', '#F5CE68', '#F4AD91', '#A391E9', '#D6B8A7', '#84958A']

function displayError(error: unknown) {
  return error instanceof ApiError ? error.message : errorMessage(error)
}

function percentage(value: number | null | undefined) {
  return value == null || !Number.isFinite(value) ? '—' : `${(value * 100).toFixed(1)}%`
}

function duration(value: number | null | undefined) {
  if (value == null || !Number.isFinite(value)) return '—'
  if (value < 60) return `${value.toFixed(1)} sec`
  const minutes = value / 60
  return `${minutes.toFixed(1)} min`
}

function savings(value: number | null | undefined) {
  if (value == null || !Number.isFinite(value)) return 'No measured pairs'
  const absolute = Math.abs(value)
  const magnitude = absolute < 60 ? `${absolute.toFixed(1)} sec` : `${(absolute / 60).toFixed(1)} min`
  if (value < 0) return `${magnitude} longer per paired run`
  return `${magnitude} saved per paired run`
}

function monthLabel(value: string) {
  const date = new Date(`${value}-01T00:00:00`)
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat(undefined, { month: 'short', year: '2-digit' }).format(date)
}

function MetricCard({
  label,
  value,
  detail,
}: {
  label: string
  value: string
  detail?: string
}) {
  return (
    <Card className="admin-metric-card">
      <span>{label}</span>
      <strong>{value}</strong>
      {detail ? <small>{detail}</small> : null}
    </Card>
  )
}

function AdminStatusDonut({
  title,
  activeLabel,
  active,
  inactiveLabel,
  inactive,
}: {
  title: string
  activeLabel: string
  active: number
  inactiveLabel: string
  inactive: number
}) {
  const total = active + inactive
  const data = [
    { name: activeLabel, value: active, color: '#8CAA89' },
    { name: inactiveLabel, value: inactive, color: '#F4AD91' },
  ].filter((item) => item.value > 0)
  return (
    <Card className="admin-chart-card">
      <h2>{title}</h2>
      {!total ? (
        <EmptyState title="No account records" description="Counts appear when accounts are created." />
      ) : (
        <>
          <div className="admin-status-donut" role="img" aria-label={`${active} ${activeLabel}, ${inactive} ${inactiveLabel}`}>
            <ResponsiveContainer width="100%" height="100%">
              <PieChart>
                <Pie data={data} dataKey="value" nameKey="name" innerRadius={45} outerRadius={62} paddingAngle={3} stroke="none">
                  {data.map((item) => <Cell key={item.name} fill={item.color} />)}
                </Pie>
                <Tooltip contentStyle={{ borderRadius: 8, border: '1px solid #E5E7E2', fontSize: 12 }} />
              </PieChart>
            </ResponsiveContainer>
            <div className="status-donut-center"><strong>{total}</strong><span>Total</span></div>
          </div>
          <div className="admin-chart-legend">
            {[{ label: activeLabel, count: active, color: '#8CAA89' }, { label: inactiveLabel, count: inactive, color: '#F4AD91' }].map((item) => (
              <div key={item.label}><i style={{ background: item.color }} /><span>{item.label}</span><strong>{item.count}</strong></div>
            ))}
          </div>
        </>
      )}
    </Card>
  )
}

function AccuracyRingChart({ label, value, denominator }: {
  label: string
  value: number | null | undefined
  denominator: number
}) {
  const valid = value != null && Number.isFinite(value)
  const percent = valid ? Math.max(0, Math.min(1, value)) * 100 : 0
  return (
    <div className="accuracy-ring-item">
      <div
        className="accuracy-ring"
        style={{ background: valid ? `conic-gradient(#A391E9 ${percent}%, #ECEEE9 0)` : '#ECEEE9' }}
        role="img"
        aria-label={valid ? `${label}: ${percent.toFixed(1)} percent from ${denominator} measured fields` : `${label}: no measured data`}
      >
        <div><strong>{valid ? `${percent.toFixed(0)}%` : '—'}</strong></div>
      </div>
      <strong>{label}</strong>
      <span>{denominator ? `${formatCount(denominator)} measured fields` : 'No measured fields'}</span>
    </div>
  )
}

export function AdminOverviewPage() {
  const overview = useQuery({
    queryKey: ['admin-overview'],
    queryFn: api.admin.overview,
    staleTime: 30_000,
  })

  if (overview.isPending) return <div className="page-content"><div className="table-skeleton"><span /><span /><span /></div></div>
  if (overview.isError || !overview.data) {
    return (
      <div className="page-content admin-page">
        <PageHeader title="Platform overview" description="Actual client, document and benchmark activity." />
        <Card><div className="query-error" role="alert"><p>{displayError(overview.error)}</p><Button size="small" onClick={() => void overview.refetch()}>Retry</Button></div></Card>
      </div>
    )
  }
  const data: AdminOverview = overview.data
  const benchmark = data.benchmark
  const approvalRate = data.documents.documents_processed
    ? data.documents.approved_documents / data.documents.documents_processed
    : null
  const clientProgressRows = data.organization_comparison

  return (
    <div className="page-content admin-page">
      <PageHeader
        title="Platform overview"
        description="Live operational totals and measured benchmark performance."
        actions={<Link className="button button--secondary button--small" to="/admin/analytics">Business analytics</Link>}
      />
      <div className="admin-metric-grid">
        <MetricCard label="Organizations" value={formatCount(data.organizations.total)} detail={`${data.organizations.active} active · ${data.organizations.disabled} inactive`} />
        <MetricCard label="Client accounts" value={formatCount(data.clients.total)} detail={`${data.clients.active} active · ${data.clients.disabled} inactive`} />
        <MetricCard label="Documents processed" value={formatCount(data.documents.documents_processed)} detail={`${formatCount(data.documents.pending_reviews)} awaiting review`} />
        <MetricCard label="Approval completion" value={percentage(approvalRate)} detail={`${formatCount(data.documents.approved_documents)} approved`} />
      </div>

      <div className="admin-overview-chart-grid">
        <AdminStatusDonut
          title="Client status"
          activeLabel="Active"
          active={data.clients.active}
          inactiveLabel="Inactive"
          inactive={data.clients.disabled}
        />
        <Card className="admin-chart-card">
          <h2>Document status</h2>
          <div className="admin-document-status-layout">
            <div className="admin-status-donut">
              <StatusDonutMini
                approved={data.documents.approved_documents}
                pending={data.documents.pending_reviews}
                rejected={data.documents.rejected_documents}
                total={data.documents.documents_processed}
              />
            </div>
            <div className="admin-chart-legend">
              <div><i style={{ background: '#8CAA89' }} /><span>Approved</span><strong>{data.documents.approved_documents}</strong></div>
              <div><i style={{ background: '#F5CE68' }} /><span>Pending review</span><strong>{data.documents.pending_reviews}</strong></div>
              <div><i style={{ background: '#F4AD91' }} /><span>Rejected</span><strong>{data.documents.rejected_documents}</strong></div>
            </div>
          </div>
        </Card>
        <Card className="admin-chart-card admin-approval-panel">
          <h2>Approval completion</h2>
          <SegmentedEfficiencyGauge
            percentage={approvalRate == null ? null : approvalRate * 100}
            pairedCount={data.documents.documents_processed}
            label="approved documents"
            supportingText={data.documents.documents_processed
              ? `from ${data.documents.documents_processed} recorded documents`
              : 'No documents recorded'}
          />
          <p className="dashboard-footnote">Calculated from all recorded documents; pending and rejected remain in the denominator.</p>
        </Card>
        <Card className="admin-chart-card admin-processing-panel">
          <h2>Measured processing performance</h2>
          <ProcessingComparisonChart
            manualSeconds={benchmark.average_manual_seconds}
            aiSeconds={benchmark.average_ai_end_to_end_seconds}
          />
          <p className="admin-chart-caption">
            {savings(benchmark.average_time_saved_seconds)}
            {benchmark.paired_run_count ? ` · ${benchmark.paired_run_count} valid benchmark pairs` : ''}
          </p>
        </Card>
      </div>

      <div className="admin-overview-secondary">
        <Card className="admin-chart-card">
          <div className="section-heading"><div><h2>Measured time savings</h2><p>Benchmark pairing results, not a projection.</p></div></div>
          <div className="admin-savings-callout">
            <strong>{savings(benchmark.average_time_saved_seconds)}</strong>
            <span>{benchmark.paired_run_count ? `Average from ${benchmark.paired_run_count} paired runs.` : 'No valid paired benchmark runs are available.'}</span>
          </div>
        </Card>
        <Card className="admin-chart-card">
          <div className="section-heading"><div><h2>Processing activity</h2><p>In-memory jobs retained for the short staging window.</p></div></div>
          <div className="admin-processing-counts">
            <div><span>Active jobs</span><strong>{formatCount(Object.entries(data.processing_activity).filter(([status]) => ['queued', 'reading_document', 'extracting', 'validating'].includes(status)).reduce((count, [, value]) => count + value, 0))}</strong></div>
            <div><span>Failed jobs</span><strong>{data.processing_failures_available ? formatCount(data.processing_failures ?? 0) : '—'}</strong></div>
            <div><span>Scope</span><strong>{data.processing_failure_scope}</strong></div>
          </div>
          <p className="dashboard-footnote">Historical processing failures are not persisted by the current backend.</p>
        </Card>
        <Card className="admin-chart-card">
          <div className="section-heading"><div><h2>Quality &amp; corrections</h2><p>Recorded document review history.</p></div></div>
          <div className="admin-inline-stats">
            <div><span>Corrections</span><strong>{formatCount(data.documents.correction_count)}</strong></div>
            <div><span>Documents corrected</span><strong>{formatCount(data.documents.documents_corrected)}</strong></div>
          </div>
          <Link className="text-link" to="/admin/documents">Monitor all documents</Link>
        </Card>
      </div>

      <div className="admin-overview-secondary">
        <Card className="admin-chart-card">
          <div className="section-heading"><div><h2>Monthly document activity</h2><p>Persisted document records by processing month.</p></div></div>
          {!data.monthly_activity.length ? <EmptyState title="No activity recorded" description="Monthly counts appear after documents are processed." /> : (
            <div className="admin-area-chart" role="img" aria-label="Monthly document processing activity">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={data.monthly_activity} margin={{ top: 8, right: 12, left: -18, bottom: 0 }}>
                  <CartesianGrid vertical={false} stroke="#ECEEE9" />
                  <XAxis dataKey="activity_month" tickFormatter={monthLabel} axisLine={false} tickLine={false} tick={{ fill: '#6B706B', fontSize: 11 }} />
                  <YAxis allowDecimals={false} axisLine={false} tickLine={false} tick={{ fill: '#6B706B', fontSize: 11 }} />
                  <Tooltip labelFormatter={(value) => monthLabel(String(value))} contentStyle={{ borderRadius: 8, border: '1px solid #E5E7E2', fontSize: 12 }} />
                  <Area type="monotone" dataKey="documents_processed" name="Documents" stroke="#A391E9" fill="#A391E9" fillOpacity={0.16} strokeWidth={2} />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}
        </Card>
        <Card className="admin-table-card">
          <div className="section-heading"><div><h2>Recent client activity</h2><p>Actions attributable to client accounts in the audit log.</p></div><Link className="text-link" to="/admin/audit-logs">Audit logs</Link></div>
          {!data.recent_client_activity.length ? <EmptyState title="No client activity recorded" description="Client actions appear here after they are recorded in the audit log." /> : (
            <ol className="admin-activity-list">{data.recent_client_activity.map((activity) => (
              <li key={activity.audit_id}><span className="admin-activity-dot" /><div><strong>{activity.user_name ?? 'Client'}</strong><span>{activity.action.replaceAll('_', ' ')} · {activity.organization_name ?? 'Organization'}</span><time>{new Date(activity.occurred_at).toLocaleString()}</time></div></li>
            ))}</ol>
          )}
        </Card>
      </div>
      {clientProgressRows.length ? (
        <Card className="admin-table-card">
          <div className="section-heading"><div><h2>Organization document volume</h2><p>Persistent document counts by organization.</p></div><Link className="text-link" to="/admin/organizations">Manage organizations</Link></div>
          <OrganizationTable rows={clientProgressRows.slice(0, 6)} />
        </Card>
      ) : null}
    </div>
  )
}

function StatusDonutMini({ approved, pending, rejected, total }: {
  approved: number
  pending: number
  rejected: number
  total: number
}) {
  const data = [
    { name: 'Approved', value: approved, color: '#8CAA89' },
    { name: 'Pending', value: pending, color: '#F5CE68' },
    { name: 'Rejected', value: rejected, color: '#F4AD91' },
  ].filter((item) => item.value > 0)
  return (
    <>
      <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Pie data={data} dataKey="value" nameKey="name" innerRadius={42} outerRadius={58} paddingAngle={3} stroke="none">
            {data.map((item) => <Cell key={item.name} fill={item.color} />)}
          </Pie>
          <Tooltip contentStyle={{ borderRadius: 8, border: '1px solid #E5E7E2', fontSize: 12 }} />
        </PieChart>
      </ResponsiveContainer>
      <div className="status-donut-center"><strong>{total}</strong><span>Total</span></div>
    </>
  )
}

function OrganizationTable({ rows }: { rows: AdminReports['organization_comparison'] }) {
  return (
    <div className="table-wrap">
      <table className="business-table">
        <thead><tr><th>Organization</th><th>Documents</th><th>Approved</th><th>Pending</th><th>Rejected</th><th /></tr></thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.organization_id}>
              <td><span className="table-primary">{row.company_name}</span><span className="table-secondary">{row.organization_status}</span></td>
              <td>{formatCount(row.documents_processed)}</td>
              <td>{formatCount(row.approved_documents)}</td>
              <td>{formatCount(row.pending_reviews)}</td>
              <td>{formatCount(row.rejected_documents)}</td>
              <td><Link className="table-action" to={`/admin/progress?organization_id=${encodeURIComponent(row.organization_id)}`}>Progress</Link></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function AdminProgressPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const initialOrganization = searchParams.get('organization_id') ?? ''
  const initialUser = searchParams.get('user_id') ?? ''
  const [organizationId, setOrganizationId] = useState(initialOrganization)
  const [userId, setUserId] = useState(initialUser)
  const [period, setPeriod] = useState<'daily' | 'weekly' | 'monthly'>('monthly')
  const organizations = useQuery({ queryKey: ['admin-organizations'], queryFn: api.admin.organizations })
  const users = useQuery({ queryKey: ['admin-users'], queryFn: api.admin.users })
  useEffect(() => {
    setOrganizationId(searchParams.get('organization_id') ?? '')
    setUserId(searchParams.get('user_id') ?? '')
  }, [searchParams])

  const progress = useQuery({
    queryKey: ['admin-progress', organizationId, userId, period],
    queryFn: () => api.admin.progress({
      organizationId,
      userId: userId || undefined,
      period,
    }),
    enabled: Boolean(organizationId),
  })
  const clientAccounts = (users.data ?? []).filter(
    (account) =>
      ['client', 'officer', 'manager', 'organization_admin'].includes(account.role) &&
      account.organization_id === organizationId,
  )

  function chooseOrganization(value: string) {
    setOrganizationId(value)
    setUserId('')
    setSearchParams(value ? { organization_id: value } : {})
  }

  function chooseUser(value: string) {
    setUserId(value)
    setSearchParams({
      ...(organizationId ? { organization_id: organizationId } : {}),
      ...(value ? { user_id: value } : {}),
    })
  }

  return (
    <div className="page-content admin-page">
      <PageHeader title="Client progress" description="Organization performance with user activity only where the audit trail identifies an actor." />
      <Card className="admin-progress-filters">
        <label className="field-control"><span>Organization</span>
          <select value={organizationId} onChange={(event) => chooseOrganization(event.target.value)}>
            <option value="">Select an organization</option>
            {(organizations.data ?? []).map((item) => <option key={item.organization_id} value={item.organization_id}>{item.company_name}</option>)}
          </select>
        </label>
        <label className="field-control"><span>Client account (optional)</span>
          <select value={userId} disabled={!organizationId} onChange={(event) => chooseUser(event.target.value)}>
            <option value="">Organization-wide activity</option>
            {clientAccounts.map((item) => <option key={item.user_id} value={item.user_id}>{item.full_name} · {item.email}</option>)}
          </select>
        </label>
        <label className="field-control"><span>Date range</span>
          <select value={period} onChange={(event) => setPeriod(event.target.value as typeof period)}>
            <option value="daily">Today</option><option value="weekly">Last 7 days</option><option value="monthly">Last 30 days</option>
          </select>
        </label>
      </Card>

      {!organizationId ? (
        <EmptyState title="Select a client organization" description="Choose an organization to review its document progress and attributable user activity." />
      ) : progress.isPending ? (
        <div className="table-skeleton"><span /><span /><span /></div>
      ) : progress.isError || !progress.data ? (
        <Card><div className="query-error" role="alert"><p>{displayError(progress.error)}</p><Button size="small" onClick={() => void progress.refetch()}>Retry</Button></div></Card>
      ) : (
        <ProgressContent data={progress.data} />
      )}
    </div>
  )
}

function ProgressContent({ data }: { data: AdminProgress }) {
  const organization: AdminOrganization = data.organization
  const docs: AdminDocumentMetrics = data.documents
  const user: AdminUser | null = data.selected_user
  const recentProcessingFailures = data.processing_activity.failed ?? 0
  const titleDetail = user ? `Individual audit activity for ${user.full_name}` : 'Organization-wide document processing and review progress.'
  return (
    <>
      <Card className="admin-progress-summary">
        <div><span className="eyebrow">{user ? 'CLIENT ACCOUNT' : 'ORGANIZATION'}</span><h2>{user?.full_name ?? organization.company_name}</h2><p>{user?.email ?? organization.contact_email}</p></div>
        <span className={`status-badge status-badge--${user?.status ?? organization.status}`}>{user?.status ?? organization.status}</span>
        <div className="admin-progress-summary__meta"><span>Organization: <strong>{organization.company_name}</strong></span><span>Period from <strong>{data.date_from}</strong></span><span>Last document activity <strong>{docs.last_document_activity ? new Date(docs.last_document_activity).toLocaleString() : 'No recorded activity'}</strong></span></div>
      </Card>
      <div className="admin-metric-grid admin-metric-grid--six">
        <MetricCard label="Documents processed" value={formatCount(docs.documents_processed)} />
        <MetricCard label="Approved" value={formatCount(docs.approved_documents)} detail={percentage(docs.approval_completion_rate)} />
        <MetricCard label="Pending review" value={formatCount(docs.pending_reviews)} />
        <MetricCard label="Corrections" value={formatCount(docs.correction_count)} detail={`${formatCount(docs.documents_corrected)} documents`} />
        <MetricCard label="Average AI duration" value={duration(docs.average_ai_extraction_duration)} />
        <MetricCard label="Measured time saved" value={savings(data.benchmark.average_time_saved_seconds)} detail={`${data.benchmark.paired_run_count} benchmark pairs`} />
      </div>
      <div className="admin-progress-grid">
        <Card className="admin-table-card">
          <div className="section-heading"><div><h2>Assigned users</h2><p>{titleDetail}</p></div></div>
          {!data.assigned_users.length ? <EmptyState title="No assigned users" description="Client accounts for this organization will appear here." /> : (
            <div className="table-wrap"><table className="business-table"><thead><tr><th>Client</th><th>Status</th><th>Last sign-in</th></tr></thead><tbody>
              {data.assigned_users.map((account) => <tr key={account.user_id}><td><span className="table-primary">{account.full_name}</span><span className="table-secondary">{account.email}</span></td><td><span className={`status-badge status-badge--${account.status}`}>{account.status}</span></td><td>{account.last_login ? new Date(account.last_login).toLocaleString() : 'Never'}</td></tr>)}
            </tbody></table></div>
          )}
        </Card>
        <Card className="admin-table-card">
          <div className="section-heading"><div><h2>Recent attributable activity</h2><p>Audit events {user ? `for ${user.full_name}` : 'across the organization'}.</p></div></div>
          {!data.recent_activity.length ? <EmptyState title="No activity in this period" description="Administrative and client actions appear when recorded." /> : (
            <ol className="admin-activity-list">{data.recent_activity.slice(0, 12).map((activity) => (
              <li key={activity.audit_id}>
                <span className="admin-activity-dot" />
                <div><strong>{activity.user_name ?? 'System'}</strong><span>{activity.action.replaceAll('_', ' ')} · {activity.resource_type}</span><time>{new Date(activity.occurred_at).toLocaleString()}</time></div>
              </li>
            ))}</ol>
          )}
        </Card>
      </div>
      <Card className="admin-processing-notice">
        <strong>Current failed processing jobs: {formatCount(recentProcessingFailures)}</strong>
        <span>In-memory jobs only; historical processing failures are not persisted by the current backend.</span>
      </Card>
      <p className="dashboard-footnote">{data.attribution_note}</p>
    </>
  )
}

export function AdminReportsPage() {
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const invalidDateRange = Boolean(dateFrom && dateTo && dateFrom > dateTo)
  const reports = useQuery({
    queryKey: ['admin-reports', dateFrom, dateTo],
    queryFn: () => api.admin.reports(dateFrom || undefined, dateTo || undefined),
    enabled: !invalidDateRange,
  })
  const benchmark = reports.data?.benchmark
  const saved = benchmark?.average_time_saved_seconds
  const failureRate = benchmark && benchmark.ai_run_count
    ? (benchmark.failed_ai_attempt_count ?? 0) / benchmark.ai_run_count
    : null
  const organizations = useMemo(
    () => reports.data?.organization_comparison.slice(0, 12) ?? [],
    [reports.data?.organization_comparison],
  )

  return (
    <div className="page-content admin-page">
      <PageHeader title="Business analytics" description="Platform-wide operations, measured benchmarks and explicit limits on projections." />
      <Card className="admin-progress-filters admin-report-filters">
        <label className="field-control"><span>From date</span><input type="date" value={dateFrom} onChange={(event) => setDateFrom(event.target.value)} /></label>
        <label className="field-control"><span>To date</span><input type="date" value={dateTo} onChange={(event) => setDateTo(event.target.value)} /></label>
        <Button onClick={() => { setDateFrom(''); setDateTo('') }}>Clear dates</Button>
      </Card>
      {invalidDateRange ? <p className="inline-alert inline-alert--warning" role="alert">Start date must be on or before end date.</p> : null}
      {reports.isPending && !invalidDateRange ? <div className="table-skeleton"><span /><span /><span /></div> : null}
      {reports.isError ? <Card><div className="query-error" role="alert"><p>{displayError(reports.error)}</p><Button size="small" onClick={() => void reports.refetch()}>Retry</Button></div></Card> : null}
      {reports.data ? <ReportsContent
        data={reports.data}
        failureRate={failureRate}
        organizations={organizations}
        saved={saved}
      /> : null}
      <WeeklyProductivitySection scope="platform" />
    </div>
  )
}

export function OrganizationAdminDashboardPage() {
  const dashboard = useQuery({
    queryKey: ['organization-dashboard'],
    queryFn: api.organization.dashboard,
    staleTime: 30_000,
  })

  return (
    <div className="page-content admin-page">
      <PageHeader
        title="Organization dashboard"
        description="Monitor employee activity and document operations within your organization."
        actions={<Link className="button button--primary" to="/organization/employees">Manage employees</Link>}
      />
      {dashboard.isPending ? <div className="table-skeleton"><span /><span /><span /></div> : null}
      {dashboard.isError ? <Card><div className="query-error" role="alert"><p>{displayError(dashboard.error)}</p><Button size="small" onClick={() => void dashboard.refetch()}>Retry</Button></div></Card> : null}
      {dashboard.data ? (
        <>
          <OrganizationExternalAISettings />
          <OrganizationSealSettings />
          <div className="admin-metric-grid">
            <MetricCard label="Employees" value={formatCount(dashboard.data.employees.length)} detail={`${dashboard.data.employees.filter((employee) => employee.status === 'active').length} active accounts`} />
            <MetricCard label="Documents uploaded" value={formatCount(dashboard.data.documents.documents_processed)} detail="Organization-wide records" />
            <MetricCard label="Pending reviews" value={formatCount(dashboard.data.documents.pending_reviews)} detail="Awaiting manager review" />
            <MetricCard label="Approved documents" value={formatCount(dashboard.data.documents.approved_documents)} detail="Organization-wide records" />
          </div>
          <div className="admin-overview-secondary">
            <Card className="admin-table-card">
              <div className="section-heading"><div><h2>Employee performance</h2><p>Document counts and processing duration by employee.</p></div><Link className="text-link" to="/organization/employees">Full directory</Link></div>
              <div className="table-wrap">
                <table className="business-table">
                  <thead><tr><th>Employee</th><th>Department</th><th>Role</th><th>Uploaded</th><th>Reviewed</th><th>Approved</th><th>Pending</th><th>Avg duration</th><th>Last login</th></tr></thead>
                  <tbody>{dashboard.data.employees.slice(0, 10).map((employee) => (
                    <tr key={employee.user_id}>
                      <td><span className="table-primary">{employee.full_name}</span><span className="table-secondary">{employee.employee_id} · {employee.email}</span></td>
                      <td>{employee.department || '—'}</td><td>{employee.role.replace('_', ' ')}</td>
                      <td>{employee.uploaded_document_count}</td><td>{employee.reviewed_document_count}</td><td>{employee.approved_document_count}</td><td>{employee.pending_task_count}</td>
                      <td>{duration(employee.average_processing_duration)}</td><td>{employee.last_login ? new Date(employee.last_login).toLocaleString() : 'Never'}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            </Card>
            <Card className="admin-chart-card">
              <div className="section-heading"><div><h2>Recent activity</h2><p>Attributed employee document actions.</p></div></div>
              <div className="admin-drawer-users">{dashboard.data.activity.map((event) => (
                <div key={event.event_id}><span><strong>{event.event_type.replaceAll('_', ' ')}</strong><small>{event.user_name ?? 'Employee'} · {event.document_name} · {new Date(event.occurred_at).toLocaleString()}</small></span></div>
              ))}{dashboard.data.activity.length === 0 ? <EmptyState title="No activity recorded" description="New document actions will appear here. Legacy document history is not attributed to employees." /> : null}</div>
            </Card>
          </div>
        </>
      ) : null}
    </div>
  )
}

function OrganizationExternalAISettings() {
  const queryClient = useQueryClient()
  const toast = useToast()
  const permission = useQuery({
    queryKey: ['organization-external-ai'],
    queryFn: api.organization.externalAIStatus,
  })
  const updatePermission = useMutation({
    mutationFn: api.organization.setExternalAIPermission,
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ['organization-external-ai'] })
      toast.push('Organization Gemini permission updated.', 'success')
    },
    onError: (error) => toast.push(displayError(error), 'error'),
  })

  return (
    <Card className="admin-form-panel">
      <h2>Emergency AI backup permission</h2>
      {permission.isPending ? <p>Loading organization permission…</p> : null}
      {permission.isError ? <p className="form-error" role="alert">Could not load external processing permission.</p> : null}
      {permission.data ? (
        <>
          <label className="external-ai-consent">
            <input
              type="checkbox"
              checked={permission.data.organization_enabled}
              disabled={updatePermission.isPending}
              onChange={(event) => updatePermission.mutate(event.currentTarget.checked)}
            />
            <span>
              Permit Gemini emergency backup for this organization. Local Qwen
              remains primary, and each document still requires separate
              authorization. Google’s free tier may use submitted content to
              improve its products.
            </span>
          </label>
          <p className="dashboard-footnote">
            Backend backup configuration: {permission.data.backup_enabled ? 'enabled' : 'disabled'}.
            {!permission.data.backup_enabled ? ' A Super Admin must enable the backend configuration before document authorization is available.' : ''}
          </p>
        </>
      ) : null}
    </Card>
  )
}

function OrganizationSealSettings() {
  const queryClient = useQueryClient()
  const toast = useToast()
  const [draftImage, setDraftImage] = useState<string | null>(null)
  const [error, setError] = useState('')
  const sealQuery = useQuery({
    queryKey: ['organization-seal'],
    queryFn: api.organization.seal,
  })
  const saveMutation = useMutation({
    mutationFn: (imageData: string) => api.organization.saveSeal(imageData),
    onSuccess: async () => {
      setDraftImage(null)
      await queryClient.invalidateQueries({ queryKey: ['organization-seal'] })
      toast.push('Company seal saved.', 'success')
    },
    onError: (reason) => setError(displayError(reason)),
  })
  const removeMutation = useMutation({
    mutationFn: api.organization.removeSeal,
    onSuccess: async () => {
      setDraftImage(null)
      await queryClient.invalidateQueries({ queryKey: ['organization-seal'] })
      toast.push('Company seal removed.', 'success')
    },
    onError: (reason) => setError(displayError(reason)),
  })

  function chooseSeal(file: File | undefined) {
    setError('')
    if (!file) return
    if (!['image/png', 'image/jpeg'].includes(file.type) || file.size > 512 * 1024) {
      setError('Choose a PNG or JPG image up to 512 KB.')
      return
    }
    const reader = new FileReader()
    reader.onload = () => {
      if (typeof reader.result === 'string') setDraftImage(reader.result)
    }
    reader.onerror = () => setError('The selected image could not be read.')
    reader.readAsDataURL(file)
  }

  const image = draftImage ?? sealQuery.data?.image_data
  return (
    <Card className="organization-seal-card">
      <div className="section-heading">
        <div>
          <h2>Registered company seal</h2>
          <p>New authorizations save a private image snapshot, so replacing this seal does not change prior records.</p>
        </div>
      </div>
      {sealQuery.isError ? <p className="form-error" role="alert">{displayError(sealQuery.error)}</p> : null}
      {image ? <img className="signature-preview" src={image} alt="Registered company seal preview" /> : <p>No seal is registered.</p>}
      <label className="field-control signature-upload">
        <span>Upload PNG or JPG (512 KB maximum)</span>
        <input type="file" accept="image/png,image/jpeg" onChange={(event) => chooseSeal(event.currentTarget.files?.[0])} />
      </label>
      {error ? <p className="form-error" role="alert">{error}</p> : null}
      <div className="signature-actions">
        <Button size="small" variant="danger" disabled={!sealQuery.data || removeMutation.isPending} onClick={() => removeMutation.mutate()}>
          Remove seal
        </Button>
        <Button size="small" variant="primary" disabled={!draftImage || saveMutation.isPending} onClick={() => draftImage && saveMutation.mutate(draftImage)}>
          {saveMutation.isPending ? 'Saving…' : 'Save company seal'}
        </Button>
      </div>
    </Card>
  )
}

function ReportsContent({
  data,
  failureRate,
  organizations,
  saved,
}: {
  data: AdminReports
  failureRate: number | null
  organizations: AdminReports['organization_comparison']
  saved: number | null | undefined
}) {
  const metrics = data.documents
  const benchmark = data.benchmark
  return (
    <>
      <div className="admin-metric-grid">
        <MetricCard label="Platform documents" value={formatCount(metrics.documents_processed)} detail="Persisted purchase orders" />
        <MetricCard label="Approval completion" value={percentage(metrics.approval_completion_rate)} detail={`${formatCount(metrics.approved_documents)} approved`} />
        <MetricCard label="Pending reviews" value={formatCount(metrics.pending_reviews)} detail={`${formatCount(metrics.rejected_documents)} rejected`} />
        <MetricCard label="Processing time saved" value={savings(saved)} detail={`${benchmark.paired_run_count} valid benchmark pairs`} />
      </div>
      <div className="admin-overview-secondary">
        <Card className="admin-chart-card">
          <div className="section-heading"><div><h2>Document activity by month</h2><p>Persistent records, independent of date-filtered summary totals.</p></div></div>
          {!data.monthly_activity.length ? <EmptyState title="No activity recorded" description="Monthly counts will appear when documents are processed." /> : (
            <div className="admin-area-chart" role="img" aria-label="Monthly document processing activity">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={data.monthly_activity} margin={{ top: 8, right: 12, left: -18, bottom: 0 }}>
                  <CartesianGrid vertical={false} stroke="#ECEEE9" />
                  <XAxis dataKey="activity_month" tickFormatter={monthLabel} axisLine={false} tickLine={false} tick={{ fill: '#6B706B', fontSize: 11 }} />
                  <YAxis allowDecimals={false} axisLine={false} tickLine={false} tick={{ fill: '#6B706B', fontSize: 11 }} />
                  <Tooltip labelFormatter={(value) => monthLabel(String(value))} contentStyle={{ borderRadius: 8, border: '1px solid #E5E7E2', fontSize: 12 }} />
                  <Area type="monotone" dataKey="documents_processed" name="Documents" stroke="#A391E9" fill="#A391E9" fillOpacity={0.16} strokeWidth={2} />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}
        </Card>
        <Card className="admin-chart-card">
          <div className="section-heading"><div><h2>Manual vs AI-assisted</h2><p>Measured end-to-end benchmark durations.</p></div></div>
          <ProcessingComparisonChart manualSeconds={benchmark.average_manual_seconds} aiSeconds={benchmark.average_ai_end_to_end_seconds} />
          <p className="admin-chart-caption">{savings(saved)}</p>
          <p className="dashboard-footnote">Paired results are calculated using the existing benchmark methodology.</p>
        </Card>
      </div>
      <div className="admin-overview-secondary admin-report-lower">
        <Card className="admin-chart-card">
          <div className="section-heading"><div><h2>Organization comparison</h2><p>Document counts only; financial amounts are not combined across currencies.</p></div></div>
          {!organizations.length ? <EmptyState title="No organizations" description="Comparison data will appear when organizations are added." /> : (
            <div className="admin-comparison-chart" role="img" aria-label="Documents processed by organization">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={organizations} layout="vertical" margin={{ top: 3, right: 15, left: 0, bottom: 0 }}>
                  <CartesianGrid horizontal={false} stroke="#ECEEE9" />
                  <XAxis type="number" allowDecimals={false} axisLine={false} tickLine={false} tick={{ fill: '#6B706B', fontSize: 10 }} />
                  <YAxis type="category" dataKey="company_name" width={125} axisLine={false} tickLine={false} tick={{ fill: '#6B706B', fontSize: 10 }} />
                  <Tooltip contentStyle={{ borderRadius: 8, border: '1px solid #E5E7E2', fontSize: 12 }} />
                  <Bar dataKey="documents_processed" name="Documents" radius={[0, 6, 6, 0]} maxBarSize={16}>
                    {organizations.map((item, index) => <Cell key={item.organization_id} fill={CHART_COLORS[index % CHART_COLORS.length]} />)}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </Card>
        <Card className="admin-chart-card">
          <div className="section-heading"><div><h2>Benchmark accuracy</h2><p>Measured field-level accuracy.</p></div></div>
          <div className="accuracy-rings">
            <AccuracyRingChart label="Raw extraction" value={benchmark.raw_accuracy} denominator={benchmark.raw_accuracy_denominator} />
            <AccuracyRingChart label="After review" value={benchmark.final_accuracy} denominator={benchmark.final_accuracy_denominator} />
          </div>
          <div className="admin-report-failure">
            <strong>Benchmark AI failure rate</strong>
            <span>{percentage(failureRate)} · {benchmark.failed_ai_attempt_count ?? 0} failed of {benchmark.ai_run_count} AI benchmark attempts</span>
            <small>This is a benchmark failure rate, not the platform document-processing failure rate.</small>
          </div>
        </Card>
      </div>
      <Card className="admin-processing-notice">
        <strong>Current processing activity</strong>
        <span>{formatCount(Object.entries(data.processing_activity).filter(([state]) => ['queued', 'reading_document', 'extracting', 'validating'].includes(state)).reduce((count, [, value]) => count + value, 0))} active jobs · {formatCount(data.processing_activity.failed ?? 0)} recent failures in memory.</span>
        <small>Historical processing failures are not persisted. Benchmark AI failure rate above measures benchmark attempts only.</small>
      </Card>
      <Card className="admin-impact-notice">
        <div><span className="eyebrow">BUSINESS IMPACT</span><h2>Projection not configured</h2><p>{data.business_impact.reason ?? 'Platform-level business assumptions are not available.'} Measured time savings above remain separate from any estimated value.</p></div>
      </Card>
      <Card className="admin-table-card">
        <div className="section-heading"><div><h2>Organization document detail</h2><p>Real records grouped by approval status.</p></div></div>
        <OrganizationTable rows={organizations} />
      </Card>
    </>
  )
}
