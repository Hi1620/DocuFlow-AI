import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { api } from '../../api/client'
import type { ProductivityPeriod, ProductivityReport } from '../../types/api'
import { Card } from '../ui/card'
import { EmptyState } from '../common/EmptyState'
import { errorMessage } from '../../lib/format'

function hours(value: number | null | undefined) {
  return value == null || !Number.isFinite(value)
    ? 'Insufficient measured data'
    : `${value.toFixed(2)} hours`
}

function dateLabel(value: string) {
  const date = new Date(`${value}T12:00:00+05:30`)
  return Number.isNaN(date.getTime())
    ? value
    : new Intl.DateTimeFormat(undefined, {
        day: 'numeric',
        month: 'short',
        timeZone: 'Asia/Kolkata',
      }).format(date)
}

function productivityPercent(value: number | null) {
  return value == null || !Number.isFinite(value)
    ? 'Insufficient measured data'
    : `${value.toFixed(1)}%`
}

function Metric({
  label,
  value,
  detail,
}: {
  label: string
  value: string
  detail?: string
}) {
  return (
    <div className="admin-metric-card">
      <span>{label}</span>
      <strong>{value}</strong>
      {detail ? <small>{detail}</small> : null}
    </div>
  )
}

export function WeeklyProductivitySection({
  scope,
}: {
  scope: 'organization' | 'platform'
}) {
  const [period, setPeriod] = useState<ProductivityPeriod>('current_week')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [organizationId, setOrganizationId] = useState('')
  const organizations = useQuery({
    queryKey: ['productivity-organizations'],
    queryFn: api.admin.organizations,
    enabled: scope === 'platform',
    staleTime: 60_000,
  })
  const invalidCustomRange =
    period === 'custom' && (!dateFrom || !dateTo || dateFrom > dateTo)
  const report = useQuery({
    queryKey: [
      'weekly-productivity',
      scope,
      period,
      dateFrom,
      dateTo,
      organizationId,
    ],
    queryFn: () =>
      scope === 'platform'
        ? api.admin.productivity({
            period,
            dateFrom: period === 'custom' ? dateFrom : undefined,
            dateTo: period === 'custom' ? dateTo : undefined,
            organizationId: organizationId || undefined,
          })
        : api.organization.productivity({
            period,
            dateFrom: period === 'custom' ? dateFrom : undefined,
            dateTo: period === 'custom' ? dateTo : undefined,
          }),
    enabled: !invalidCustomRange,
    staleTime: 30_000,
  })
  const data: ProductivityReport | undefined = report.data

  return (
    <section className="weekly-productivity" aria-labelledby="weekly-productivity-title">
      <div className="section-heading">
        <div>
          <h2 id="weekly-productivity-title">Weekly Productivity</h2>
          <p>Measured results and separately labeled operational estimates · {data?.timezone ?? 'IST'}</p>
        </div>
      </div>
      <Card className="admin-progress-filters">
        <label className="field-control">
          <span>Reporting period</span>
          <select
            value={period}
            onChange={(event) => setPeriod(event.currentTarget.value as ProductivityPeriod)}
          >
            <option value="current_week">Current week (Monday–Sunday)</option>
            <option value="previous_week">Previous week (Monday–Sunday)</option>
            <option value="custom">Custom date range</option>
          </select>
        </label>
        {period === 'custom' ? (
          <>
            <label className="field-control">
              <span>From date</span>
              <input
                type="date"
                value={dateFrom}
                onChange={(event) => setDateFrom(event.currentTarget.value)}
              />
            </label>
            <label className="field-control">
              <span>To date</span>
              <input
                type="date"
                value={dateTo}
                onChange={(event) => setDateTo(event.currentTarget.value)}
              />
            </label>
          </>
        ) : null}
        {scope === 'platform' ? (
          <label className="field-control">
            <span>Organization</span>
            <select
              value={organizationId}
              onChange={(event) => setOrganizationId(event.currentTarget.value)}
              disabled={organizations.isPending || organizations.isError}
            >
              <option value="">All organizations</option>
              {(organizations.data ?? []).map((organization) => (
                <option key={organization.organization_id} value={organization.organization_id}>
                  {organization.company_name}
                </option>
              ))}
            </select>
          </label>
        ) : null}
      </Card>
      {invalidCustomRange ? (
        <p className="inline-alert inline-alert--warning" role="alert">
          Choose a valid custom date range with both dates and a start date no later than the end date.
        </p>
      ) : null}
      {organizations.isError ? (
        <p className="inline-alert inline-alert--error" role="alert">
          Unable to load the organization filter: {errorMessage(organizations.error)}
        </p>
      ) : null}
      {report.isError ? (
        <p className="inline-alert inline-alert--error" role="alert">
          Unable to load productivity data: {errorMessage(report.error)}
        </p>
      ) : null}
      {report.isPending && !invalidCustomRange ? (
        <div className="table-skeleton"><span /><span /><span /></div>
      ) : null}
      {data ? (
        <>
          <p className="dashboard-footnote">
            {dateLabel(data.date_from)} – {dateLabel(data.date_to)} · {data.measured_pair_count} completed comparable pair(s)
          </p>
          <div className="admin-metric-grid">
            <Metric label="Documents processed" value={String(data.documents_processed)} />
            <Metric label="Documents approved" value={String(data.documents_approved)} />
            <Metric label="Pending approval" value={String(data.pending_approval)} />
            <Metric
              label="Measured manual processing"
              value={hours(
                data.measured_manual_seconds == null
                  ? null
                  : data.measured_manual_seconds / 3600,
              )}
            />
            <Metric
              label="Measured AI-assisted processing"
              value={hours(
                data.measured_ai_assisted_seconds == null
                  ? null
                  : data.measured_ai_assisted_seconds / 3600,
              )}
            />
            <Metric label="Total measured hours saved" value={hours(data.measured_hours_saved)} />
            <Metric
              label="Estimated operational hours saved"
              value={hours(data.estimated_operational_hours_saved)}
              detail={`Estimate based on ${data.eligible_approved_documents} currently export-eligible approved document(s) and ${data.estimate_baseline_pair_count} benchmark pair(s).`}
            />
            <Metric
              label="Measured time reduction"
              value={productivityPercent(data.time_reduction_percentage)}
            />
          </div>
          <div className="admin-overview-secondary">
            <Card className="admin-chart-card">
              <h2>Daily measured hours saved</h2>
              {data.daily_hours_saved.some((day) => day.pair_count > 0) ? (
                <div className="admin-area-chart" role="img" aria-label="Daily measured hours saved">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={data.daily_hours_saved} margin={{ top: 8, right: 12, left: -18, bottom: 0 }}>
                      <CartesianGrid vertical={false} stroke="#ECEEE9" />
                      <XAxis dataKey="date" tickFormatter={dateLabel} axisLine={false} tickLine={false} tick={{ fill: '#6B706B', fontSize: 11 }} />
                      <YAxis unit=" h" axisLine={false} tickLine={false} tick={{ fill: '#6B706B', fontSize: 11 }} />
                      <Tooltip labelFormatter={(value) => dateLabel(String(value))} contentStyle={{ borderRadius: 8, border: '1px solid #E5E7E2', fontSize: 12 }} />
                      <Bar dataKey="hours_saved" name="Measured hours saved" fill="#8CAA89" />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              ) : (
                <EmptyState title="Insufficient measured data" description="No completed comparable benchmark pairs fall in this period." />
              )}
            </Card>
            <Card className="admin-chart-card">
              <h2>Weekly measured savings trend</h2>
              {data.weekly_historical_trend.some((week) => week.pair_count > 0) ? (
                <div className="admin-area-chart" role="img" aria-label="Weekly measured hours saved trend">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={data.weekly_historical_trend} margin={{ top: 8, right: 12, left: -18, bottom: 0 }}>
                      <CartesianGrid vertical={false} stroke="#ECEEE9" />
                      <XAxis dataKey="week_start" tickFormatter={dateLabel} axisLine={false} tickLine={false} tick={{ fill: '#6B706B', fontSize: 11 }} />
                      <YAxis unit=" h" axisLine={false} tickLine={false} tick={{ fill: '#6B706B', fontSize: 11 }} />
                      <Tooltip labelFormatter={(value) => `Week of ${dateLabel(String(value))}`} contentStyle={{ borderRadius: 8, border: '1px solid #E5E7E2', fontSize: 12 }} />
                      <Bar dataKey="hours_saved" name="Measured hours saved" fill="#A391E9" />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              ) : (
                <EmptyState title="Insufficient measured data" description="No completed comparable pairs are available in the recent 12-week trend." />
              )}
            </Card>
          </div>
          <Card className="analytics-note">
            <h2>Measurement and estimate notes</h2>
            <p>{data.assumptions.measured_formula}. AI-assisted time includes review, corrections, approval, and Excel generation. Estimated operational hours are separate and assume the average paired purchase-order benchmark is comparable to each current approved purchase order. Pending, rejected, and otherwise ineligible records are excluded; negative savings remain visible.</p>
          </Card>
        </>
      ) : null}
    </section>
  )
}
