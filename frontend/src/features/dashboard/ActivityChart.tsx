import { CalendarClock } from 'lucide-react'
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type { ActivityRecord } from '../../types/api'
import { EmptyState } from '../../components/common/EmptyState'

interface ActivityChartProps {
  data: ActivityRecord[] | undefined
  loading: boolean
  error?: string
}

export function ActivityChart({ data, loading, error }: ActivityChartProps) {
  if (loading) {
    return <div className="chart-placeholder" aria-label="Loading activity chart" />
  }
  if (error) {
    return (
      <EmptyState
        title="Activity unavailable"
        description={error}
        icon={<CalendarClock size={18} />}
      />
    )
  }
  if (!data?.length) {
    return (
      <EmptyState
        title="No activity recorded"
        description="Document processing activity will appear here when available."
        icon={<CalendarClock size={18} />}
      />
    )
  }

  const sortedData = [...data].sort((a, b) =>
    a.activity_date.localeCompare(b.activity_date),
  )

  return (
    <div className="activity-chart" role="img" aria-label="Documents processed by date">
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={sortedData} margin={{ top: 8, right: 12, left: -18, bottom: 0 }}>
          <CartesianGrid vertical={false} stroke="#edf1f5" />
          <XAxis
            dataKey="activity_date"
            axisLine={false}
            tickLine={false}
            tick={{ fill: '#77869a', fontSize: 11 }}
            tickFormatter={(value: string) => {
              const date = new Date(`${value}T00:00:00`)
              return Number.isNaN(date.getTime())
                ? value
                : new Intl.DateTimeFormat(undefined, {
                    month: 'short',
                    day: 'numeric',
                  }).format(date)
            }}
          />
          <YAxis
            allowDecimals={false}
            axisLine={false}
            tickLine={false}
            tick={{ fill: '#77869a', fontSize: 11 }}
          />
          <Tooltip
            cursor={{ fill: '#f3f7fa' }}
            contentStyle={{
              border: '1px solid #e2e8f0',
              borderRadius: 6,
              boxShadow: '0 6px 18px rgba(23, 43, 77, 0.08)',
              fontSize: 12,
            }}
          />
          <Area
            dataKey="documents_processed"
            name="Documents"
            type="monotone"
            fill="#A391E9"
            fillOpacity={0.16}
            stroke="#A391E9"
            strokeWidth={2}
            activeDot={{ r: 4, fill: '#3F5141', stroke: '#fff', strokeWidth: 2 }}
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  )
}
