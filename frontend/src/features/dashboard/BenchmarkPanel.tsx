import { ArrowDownRight, ChartNoAxesCombined } from 'lucide-react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import { Card } from '../../components/ui/card'
import { EmptyState } from '../../components/common/EmptyState'
import { errorMessage, formatCount, formatSeconds } from '../../lib/format'
import type { BenchmarkSummary } from '../../types/api'

interface BenchmarkPanelProps {
  data?: BenchmarkSummary
  loading: boolean
  error?: unknown
}

export function BenchmarkPanel({ data, loading, error }: BenchmarkPanelProps) {
  const hasPair =
    !!data &&
    data.paired_run_count > 0 &&
    data.average_manual_seconds != null &&
    data.average_ai_end_to_end_seconds != null

  return (
    <Card className="benchmark-card">
      <div className="section-heading">
        <div>
          <h2>Measured benchmark</h2>
          <p>Paired manual and AI-assisted runs</p>
        </div>
        <span className="section-heading__icon" aria-hidden="true">
          <ChartNoAxesCombined size={17} />
        </span>
      </div>

      {loading ? (
        <div className="chart-placeholder chart-placeholder--compact" />
      ) : error ? (
        <EmptyState
          title="Benchmark unavailable"
          description={errorMessage(error)}
          icon={<ChartNoAxesCombined size={18} />}
        />
      ) : !hasPair ? (
        <EmptyState
          title="No valid benchmark pair"
          description="A manual-versus-AI comparison will appear after a benchmark pair is recorded."
          icon={<ChartNoAxesCombined size={18} />}
        />
      ) : (
        <>
          <div className="benchmark-values">
            <div>
              <span className="benchmark-values__label">Manual</span>
              <strong>{formatSeconds(data.average_manual_seconds)}</strong>
            </div>
            <div>
              <span className="benchmark-values__label">AI-assisted</span>
              <strong>{formatSeconds(data.average_ai_end_to_end_seconds)}</strong>
            </div>
            <div className="benchmark-saved">
              <ArrowDownRight size={15} aria-hidden="true" />
              <span>
                {formatSeconds(data.average_time_saved_seconds)} saved
                {data.average_time_saved_percent == null
                  ? ''
                  : ` · ${data.average_time_saved_percent.toFixed(1)}%`}
              </span>
            </div>
          </div>
          <div
            className="benchmark-chart"
            role="img"
            aria-label={`Measured benchmark: manual ${formatSeconds(data.average_manual_seconds)}, AI-assisted ${formatSeconds(data.average_ai_end_to_end_seconds)}`}
          >
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={[
                  { name: 'Manual', seconds: data.average_manual_seconds },
                  { name: 'AI-assisted', seconds: data.average_ai_end_to_end_seconds },
                ]}
                layout="vertical"
                margin={{ top: 5, right: 22, left: 3, bottom: 0 }}
              >
                <CartesianGrid horizontal={false} stroke="#edf1f5" />
                <XAxis
                  type="number"
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: '#77869a', fontSize: 10 }}
                  unit=" s"
                />
                <YAxis
                  type="category"
                  dataKey="name"
                  axisLine={false}
                  tickLine={false}
                  tick={{ fill: '#64748b', fontSize: 11 }}
                  width={76}
                />
                <Tooltip
                  formatter={(value) => [`${Number(value).toFixed(1)} s`, 'Elapsed']}
                  contentStyle={{
                    border: '1px solid #e2e8f0',
                    borderRadius: 6,
                    fontSize: 12,
                  }}
                />
                <Bar
                  dataKey="seconds"
                  name="Elapsed"
                  fill="#A391E9"
                  maxBarSize={18}
                  radius={[0, 3, 3, 0]}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
          <p className="benchmark-footnote">
            {formatCount(data.paired_run_count)} valid paired run
            {data.paired_run_count === 1 ? '' : 's'} · benchmark records, not live
            operational timings
          </p>
        </>
      )}
    </Card>
  )
}
