import { useQuery } from '@tanstack/react-query'
import {
  ArrowRight,
  Clock3,
  FilePlus2,
  Files,
  RotateCcw,
  ShieldAlert,
} from 'lucide-react'
import { Link } from 'react-router-dom'
import { api } from '../../api/client'
import { useAuth } from '../../auth/context'
import { EmptyState } from '../../components/common/EmptyState'
import { PageHeader } from '../../components/common/PageHeader'
import { StatusBadge } from '../../components/common/StatusBadge'
import { Button } from '../../components/ui/button'
import { Card } from '../../components/ui/card'
import { errorMessage, formatCount, formatCurrency, formatDate, formatSeconds } from '../../lib/format'
import { ActivityChart } from './ActivityChart'
import { BenchmarkPanel } from './BenchmarkPanel'
import { ProcessingComparisonChart, SegmentedEfficiencyGauge, StatusDonutChart } from './ReferenceCharts'

function RecentDocuments() {
  const query = useQuery({
    queryKey: ['recent-documents'],
    queryFn: ({ signal }) => api.recentDocuments(signal),
    staleTime: 30_000,
  })

  return (
    <Card className="recent-card">
      <div className="section-heading">
        <div>
          <h2>Recent purchase orders</h2>
          <p>Latest operational documents</p>
        </div>
        <Link className="text-link" to="/documents">
          View all <ArrowRight size={14} aria-hidden="true" />
        </Link>
      </div>
      {query.isPending ? (
        <div className="table-skeleton" aria-label="Loading recent documents">
          <span />
          <span />
          <span />
        </div>
      ) : query.isError ? (
        <EmptyState
          title="Recent documents unavailable"
          description={errorMessage(query.error)}
          icon={<Files size={18} />}
        />
      ) : !query.data.length ? (
        <EmptyState
          title="No purchase orders yet"
          description="Processed documents will appear here."
          icon={<Files size={18} />}
        />
      ) : (
        <div className="table-wrap">
          <table className="business-table">
            <thead>
              <tr>
                <th scope="col">Purchase order</th>
                <th scope="col">Buyer</th>
                <th scope="col">Supplier</th>
                <th scope="col">Processed</th>
                <th scope="col" className="business-table__numeric">
                  Amount
                </th>
                <th scope="col">Status</th>
              </tr>
            </thead>
            <tbody>
              {query.data.map((document) => (
                <tr key={document.document_id}>
                  <td>
                    <Link
                      className="table-primary table-primary--link"
                      to={`/documents/${document.document_id}`}
                    >
                      {document.purchase_order_number || document.document_name}
                    </Link>
                    <span className="table-secondary">{document.document_name}</span>
                  </td>
                  <td>{document.customer || '—'}</td>
                  <td>{document.supplier_name || '—'}</td>
                  <td>{formatDate(document.processed_at)}</td>
                  <td className="business-table__numeric">
                    {formatCurrency(document.grand_total, document.currency)}
                  </td>
                  <td>
                    <StatusBadge status={document.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  )
}

export function DashboardPage() {
  const { user } = useAuth()
  const summaryQuery = useQuery({
    queryKey: ['dashboard-summary'],
    queryFn: ({ signal }) => api.dashboardSummary(signal),
    staleTime: 30_000,
  })
  const activityQuery = useQuery({
    queryKey: ['dashboard-activity'],
    queryFn: ({ signal }) => api.dashboardActivity(signal),
    staleTime: 60_000,
  })
  const benchmarkQuery = useQuery({
    queryKey: ['benchmark-summary'],
    queryFn: ({ signal }) => api.benchmarkSummary(signal),
    staleTime: 60_000,
  })
  const pendingTasksQuery = useQuery({
    queryKey: ['dashboard-pending-tasks'],
    queryFn: ({ signal }) => api.pendingTasks(signal),
    staleTime: 30_000,
  })
  const activityHistoryQuery = useQuery({
    queryKey: ['dashboard-activity-history'],
    queryFn: ({ signal }) => api.activityHistory(signal),
    staleTime: 30_000,
  })
  const teamQuery = useQuery({
    queryKey: ['manager-team'],
    queryFn: api.manager.team,
    enabled: user?.role === 'manager',
    staleTime: 30_000,
  })

  const summary = summaryQuery.data
  const isSummaryLoading = summaryQuery.isPending

  return (
    <div className="page-content">
      <PageHeader
        title={user?.role === 'admin' || user?.role === 'super_admin' ? 'Overview' : `Welcome, ${user?.full_name}`}
        description="A clear view of your purchase order operations."
        actions={user?.role === 'client' || user?.role === 'officer' ? (
          <Link className="button button--primary" to="/new-document">
            <FilePlus2 size={16} aria-hidden="true" />
            New purchase order
          </Link>
        ) : undefined}
      />

      {user && !['admin', 'super_admin', 'organization_admin'].includes(user.role) ? (
        <Card className="employee-welcome-card">
          <div className="employee-avatar" aria-hidden="true">
            {user.profile_image ? <img src={user.profile_image} alt="" /> : user.full_name.split(/\s+/).map((part) => part[0]).join('').slice(0, 2).toUpperCase()}
          </div>
          <div className="employee-welcome-card__identity">
            <span className="eyebrow">{user.organization_name ?? 'Workspace'}{user.employee_id ? ` · ${user.employee_id}` : ''}</span>
            <strong>{user.full_name}</strong>
            <span>{user.email}</span>
            <small>{user.designation || (user.role === 'manager' ? 'Manager' : 'Officer')}{user.department ? ` · ${user.department}` : ''}</small>
          </div>
          {user.organization_logo ? <img className="employee-welcome-card__logo" src={user.organization_logo} alt={`${user.organization_name ?? 'Organization'} logo`} /> : null}
        </Card>
      ) : null}

      {summaryQuery.isError ? (
        <div className="inline-alert inline-alert--error" role="alert">
          <span>{errorMessage(summaryQuery.error)}</span>
          <Button size="small" onClick={() => void summaryQuery.refetch()}>
            <RotateCcw size={14} aria-hidden="true" /> Retry
          </Button>
        </div>
      ) : null}

      <section className="dashboard-reference-grid" aria-label="Purchase order analytics">
        <Card className="reference-panel status-panel">
          <div className="section-heading">
            <div><h2>Document Status</h2><p>Current operational breakdown</p></div>
          </div>
          {isSummaryLoading ? (
            <div className="chart-placeholder chart-placeholder--compact" />
          ) : (
            <div className="status-panel__body">
              <StatusDonutChart
                approved={summary?.approved_documents ?? 0}
                pending={summary?.needs_review ?? 0}
                rejected={summary?.rejected_documents ?? 0}
              />
              <div className="status-panel__legend">
                <div><span className="legend-dot legend-dot--sage" /><span>Approved</span><strong>{formatCount(summary?.approved_documents)}</strong></div>
                <div><span className="legend-dot legend-dot--amber" /><span>Pending</span><strong>{formatCount(summary?.needs_review)}</strong></div>
                <div><span className="legend-dot legend-dot--peach" /><span>Rejected</span><strong>{formatCount(summary?.rejected_documents)}</strong></div>
              </div>
            </div>
          )}
        </Card>

        <Card className="reference-panel comparison-panel">
          <div className="section-heading">
            <div><h2>Processing Performance</h2><p>Measured manual versus AI-assisted runs</p></div>
          </div>
          {benchmarkQuery.isPending ? (
            <div className="chart-placeholder chart-placeholder--compact" />
          ) : benchmarkQuery.isError ? (
            <EmptyState title="Benchmark unavailable" description={errorMessage(benchmarkQuery.error)} icon={<Clock3 size={18} />} />
          ) : (
            <>
              <div className="comparison-summary">
                <div><span>Manual</span><strong>{formatSeconds(benchmarkQuery.data?.average_manual_seconds)}</strong></div>
                <div><span>AI-assisted</span><strong>{formatSeconds(benchmarkQuery.data?.average_ai_end_to_end_seconds)}</strong></div>
              </div>
              <ProcessingComparisonChart
                manualSeconds={benchmarkQuery.data?.average_manual_seconds ?? null}
                aiSeconds={benchmarkQuery.data?.average_ai_end_to_end_seconds ?? null}
              />
              <p className="panel-note">
                {benchmarkQuery.data?.average_time_saved_seconds == null
                  ? 'No valid paired benchmark'
                  : `${formatSeconds(benchmarkQuery.data.average_time_saved_seconds)} saved per paired document`}
              </p>
            </>
          )}
        </Card>

        <Card className="reference-panel efficiency-panel">
          <div className="section-heading">
            <div><h2>Processing Efficiency</h2><p>Measured time reduction</p></div>
          </div>
          <SegmentedEfficiencyGauge
            percentage={benchmarkQuery.data?.average_time_saved_percent ?? null}
            pairedCount={benchmarkQuery.data?.paired_run_count ?? 0}
          />
        </Card>
      </section>

      <Card className="reference-panel activity-panel">
        <div className="section-heading">
          <div><h2>Document Activity</h2><p>Daily processed purchase orders</p></div>
        </div>
        <ActivityChart
          data={activityQuery.data}
          loading={activityQuery.isPending}
          error={activityQuery.isError ? errorMessage(activityQuery.error) : undefined}
        />
      </Card>

      <RecentDocuments />

      {user?.role === 'manager' ? (
        <Card className="admin-table-card">
          <div className="section-heading"><div><h2>Direct reports</h2><p>Performance and pending review workload for employees assigned to you.</p></div></div>
          {teamQuery.isPending ? <div className="table-skeleton"><span /><span /></div> : null}
          {teamQuery.isError ? <p className="form-error" role="alert">{errorMessage(teamQuery.error)}</p> : null}
          {teamQuery.data?.length ? (
            <div className="table-wrap">
              <table className="business-table">
                <thead><tr><th>Employee</th><th>Department</th><th>Uploaded</th><th>Reviewed</th><th>Approved</th><th>Pending</th><th>Avg processing</th><th>Last login</th></tr></thead>
                <tbody>{teamQuery.data.map((employee) => (
                  <tr key={employee.user_id}>
                    <td><span className="table-primary">{employee.full_name}</span><span className="table-secondary">{employee.employee_id} · {employee.email}</span></td>
                    <td>{employee.department || '—'}</td><td>{employee.uploaded_document_count}</td><td>{employee.reviewed_document_count}</td><td>{employee.approved_document_count}</td><td>{employee.pending_task_count}</td><td>{formatSeconds(employee.average_processing_duration)}</td><td>{formatDate(employee.last_login)}</td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
          ) : !teamQuery.isPending && !teamQuery.isError ? <EmptyState title="No direct reports assigned" description="Your organization administrator can assign employees to your manager account." /> : null}
        </Card>
      ) : null}

      {user && !['admin', 'super_admin', 'organization_admin'].includes(user.role) ? (
        <section className="dashboard-grid dashboard-grid--bottom">
          <Card className="quick-actions-card">
            <div className="section-heading"><div><h2>Pending tasks</h2><p>Documents awaiting your next action</p></div></div>
            {pendingTasksQuery.isPending ? <div className="table-skeleton"><span /><span /></div> : null}
            {pendingTasksQuery.isError ? <p className="form-error" role="alert">{errorMessage(pendingTasksQuery.error)}</p> : null}
            {pendingTasksQuery.data?.length ? (
              <div className="admin-drawer-users">{pendingTasksQuery.data.map((document) => <Link key={document.document_id} to={`/documents/${document.document_id}`}><span><strong>{document.purchase_order_number || document.document_name}</strong><small>{document.document_name} · {document.status}</small></span><ArrowRight size={14} /></Link>)}</div>
            ) : !pendingTasksQuery.isPending && !pendingTasksQuery.isError ? <EmptyState title="You're all caught up" description="New tasks will appear when documents need attention." icon={<Clock3 size={18} />} /> : null}
          </Card>
          <Card className="quick-actions-card">
            <div className="section-heading"><div><h2>Personal processing history</h2><p>Recent document workflow events</p></div></div>
            {activityHistoryQuery.isPending ? <div className="table-skeleton"><span /><span /></div> : null}
            {activityHistoryQuery.isError ? <p className="form-error" role="alert">{errorMessage(activityHistoryQuery.error)}</p> : null}
            {activityHistoryQuery.data?.length ? <div className="admin-drawer-users">{activityHistoryQuery.data.slice(0, 8).map((event) => <div key={event.event_id}><span><strong>{event.event_type.replaceAll('_', ' ')}</strong><small>{event.document_name} · {formatDate(event.occurred_at)}</small></span></div>)}</div> : !activityHistoryQuery.isPending && !activityHistoryQuery.isError ? <EmptyState title="No activity recorded yet" description="Your document actions will appear here." icon={<Files size={18} />} /> : null}
          </Card>
        </section>
      ) : null}

      <section className="dashboard-grid dashboard-grid--bottom">
        {user?.role === 'client' ? (
          <BenchmarkPanel
            data={benchmarkQuery.data}
            loading={benchmarkQuery.isPending}
            error={benchmarkQuery.isError ? benchmarkQuery.error : undefined}
          />
        ) : (
          <Card className="quick-actions-card">
            <div className="section-heading">
              <div><h2>Administration</h2><p>Manage secure client access</p></div>
            </div>
            <div className="quick-actions">
              <Link to="/admin/users" className="quick-action">
                <span className="quick-action__icon"><Files size={17} /></span>
                <span><strong>Manage client accounts</strong><small>Create and deactivate client access</small></span>
                <ArrowRight size={15} aria-hidden="true" />
              </Link>
              <Link to="/admin/organizations" className="quick-action">
                <span className="quick-action__icon quick-action__icon--teal"><Files size={17} /></span>
                <span><strong>Manage organizations</strong><small>Review tenant status and contacts</small></span>
                <ArrowRight size={15} aria-hidden="true" />
              </Link>
            </div>
          </Card>
        )}
        {user?.role === 'client' ? <Card className="quick-actions-card">
          <div className="section-heading">
            <div>
              <h2>Quick actions</h2>
              <p>Common workspace tasks</p>
            </div>
          </div>
          <div className="quick-actions">
            <Link to="/new-document" className="quick-action">
              <span className="quick-action__icon">
                <FilePlus2 size={17} />
              </span>
              <span>
                <strong>Start a new document</strong>
                <small>Upload and review a purchase order</small>
              </span>
              <ArrowRight size={15} aria-hidden="true" />
            </Link>
            <Link to="/documents" className="quick-action">
              <span className="quick-action__icon quick-action__icon--teal">
                <Files size={17} />
              </span>
              <span>
                <strong>Browse document history</strong>
                <small>Search saved operational records</small>
              </span>
              <ArrowRight size={15} aria-hidden="true" />
            </Link>
          </div>
        </Card> : null}
      </section>

      <div className="dashboard-footnote">
        <ShieldAlert size={14} aria-hidden="true" />
        <span>
          Average extraction time: {formatSeconds(summary?.average_ai_extraction_duration)}.
          Operational metrics are separate from benchmark measurements.
        </span>
      </div>
    </div>
  )
}
