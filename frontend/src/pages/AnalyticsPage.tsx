import { useQuery } from '@tanstack/react-query'
import { CheckCircle2, Clock3, Files, RotateCcw, Wrench } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import { PageHeader } from '../components/common/PageHeader'
import { Button } from '../components/ui/button'
import { Card } from '../components/ui/card'
import { errorMessage, formatCount, formatSeconds } from '../lib/format'
import { ActivityChart } from '../features/dashboard/ActivityChart'
import { BenchmarkPanel } from '../features/dashboard/BenchmarkPanel'
import { useAuth } from '../auth/context'
import { WeeklyProductivitySection } from '../components/analytics/WeeklyProductivitySection'

function AnalyticsMetric({
  icon,
  label,
  value,
  detail,
}: {
  icon: React.ReactNode
  label: string
  value: string
  detail: string
}) {
  return (
    <Card className="analytics-metric">
      <span className="analytics-metric__icon" aria-hidden="true">
        {icon}
      </span>
      <span className="analytics-metric__label">{label}</span>
      <strong>{value}</strong>
      <small>{detail}</small>
    </Card>
  )
}

export function AnalyticsPage() {
  const { user } = useAuth()
  const [searchParams, setSearchParams] = useSearchParams()
  const initialTab = searchParams.get('tab') === 'benchmark' ? 'benchmark' : 'operations'
  const [tab, setTab] = useState<'operations' | 'benchmark' | 'impact'>(initialTab)

  useEffect(() => {
    const routeTab = searchParams.get('tab')
    setTab(routeTab === 'benchmark' ? 'benchmark' : routeTab === 'impact' ? 'impact' : 'operations')
  }, [searchParams])

  function selectTab(nextTab: 'operations' | 'benchmark' | 'impact') {
    setTab(nextTab)
    if (nextTab === 'operations') {
      setSearchParams({})
    } else {
      setSearchParams({ tab: nextTab })
    }
  }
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
  const summary = summaryQuery.data

  return (
    <div className="page-content">
      <PageHeader
        title="Business analytics"
        description="Operational performance and measured benchmark results."
      />

      {summaryQuery.isError ? (
        <div className="inline-alert inline-alert--error" role="alert">
          <span>{errorMessage(summaryQuery.error)}</span>
          <Button size="small" onClick={() => void summaryQuery.refetch()}>
            <RotateCcw size={14} aria-hidden="true" /> Retry
          </Button>
        </div>
      ) : null}

      <section className="analytics-metrics" aria-label="Operational metrics">
        <AnalyticsMetric
          icon={<Files size={17} />}
          label="Processed documents"
          value={summaryQuery.isPending ? '—' : formatCount(summary?.documents_processed)}
          detail="Operational records"
        />
        <AnalyticsMetric
          icon={<CheckCircle2 size={17} />}
          label="Approved"
          value={summaryQuery.isPending ? '—' : formatCount(summary?.approved_documents)}
          detail="Human-approved revisions"
        />
        <AnalyticsMetric
          icon={<Wrench size={17} />}
          label="Corrections"
          value={summaryQuery.isPending ? '—' : formatCount(summary?.correction_count)}
          detail={`${formatCount(summary?.documents_corrected)} documents corrected`}
        />
        <AnalyticsMetric
          icon={<Clock3 size={17} />}
          label="Average extraction"
          value={
            summaryQuery.isPending
              ? '—'
              : formatSeconds(summary?.average_ai_extraction_duration)
          }
          detail="Operational extraction stage"
        />
      </section>

      <div className="tabs" role="tablist" aria-label="Analytics views">
        <button type="button" role="tab" aria-selected={tab === 'operations'} onClick={() => selectTab('operations')}>Operations</button>
        <button type="button" role="tab" aria-selected={tab === 'benchmark'} onClick={() => selectTab('benchmark')}>Benchmark Lab</button>
        <button type="button" role="tab" aria-selected={tab === 'impact'} onClick={() => selectTab('impact')}>Business Impact</button>
      </div>

      {tab === 'operations' ? (
        <>

      {user?.role === 'organization_admin' ? (
        <WeeklyProductivitySection scope="organization" />
      ) : null}

      <section className="dashboard-grid dashboard-grid--analytics">
        <Card className="activity-card">
          <div className="section-heading">
            <div>
              <h2>Operational activity</h2>
              <p>Documents processed per recorded date</p>
            </div>
          </div>
          <ActivityChart
            data={activityQuery.data}
            loading={activityQuery.isPending}
            error={activityQuery.isError ? errorMessage(activityQuery.error) : undefined}
          />
        </Card>
        <BenchmarkPanel
          data={benchmarkQuery.data}
          loading={benchmarkQuery.isPending}
          error={benchmarkQuery.isError ? benchmarkQuery.error : undefined}
        />
      </section>

      <Card className="analytics-note">
        <div className="analytics-note__icon" aria-hidden="true">
          <Clock3 size={17} />
        </div>
        <div>
          <h2>How to read these results</h2>
          <p>
            Operational processing metrics come from saved documents. Manual-versus-AI
            savings are displayed only when the benchmark API reports a valid paired
            run; they are not extrapolated to all operational documents.
          </p>
        </div>
      </Card>
        </>
      ) : tab === 'benchmark' ? (
        <Card>
          <div className="section-heading">
            <div><h2>Manual versus AI benchmark</h2><p>Measured runs from the local benchmark workspace</p></div>
          </div>
          <BenchmarkPanel data={benchmarkQuery.data} loading={benchmarkQuery.isPending} error={benchmarkQuery.isError ? benchmarkQuery.error : undefined} />
        </Card>
      ) : (
        <Card className="analytics-note">
          <div className="analytics-note__icon" aria-hidden="true"><Clock3 size={17} /></div>
          <div>
            <h2>Business impact projection</h2>
            <p>
              {benchmarkQuery.data?.paired_run_count
                ? `${benchmarkQuery.data.paired_run_count} valid benchmark pair${benchmarkQuery.data.paired_run_count === 1 ? '' : 's'} are available for measured comparisons. Use the Streamlit workspace for projections and preserve paired-run integrity.`
                : 'No valid paired benchmark runs are available yet. Projections cannot be estimated without measured manual and AI runs.'}
            </p>
          </div>
        </Card>
      )}
    </div>
  )
}
