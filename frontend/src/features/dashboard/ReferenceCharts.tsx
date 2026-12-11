import { Pie, PieChart, ResponsiveContainer, Tooltip, Bar, BarChart, XAxis, YAxis, CartesianGrid, Cell } from 'recharts'

export function StatusDonutChart({
  approved,
  pending,
  rejected,
}: {
  approved: number
  pending: number
  rejected: number
}) {
  const total = approved + pending + rejected
  const data = [
    { name: 'Approved', value: approved, color: '#8CAA89' },
    { name: 'Pending', value: pending, color: '#F5CE68' },
    { name: 'Rejected', value: rejected, color: '#F4AD91' },
  ].filter((item) => item.value > 0)

  if (!total) {
    return (
      <div className="chart-empty-inline" role="status">
        <div className="status-donut-empty" />
        <div><strong>0</strong><span>Total</span></div>
      </div>
    )
  }

  return (
    <div className="status-donut-wrap">
      <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Pie data={data} dataKey="value" nameKey="name" innerRadius={48} outerRadius={66} stroke="none" paddingAngle={2}>
            {data.map((item) => <Cell key={item.name} fill={item.color} />)}
          </Pie>
          <Tooltip contentStyle={{ borderRadius: 8, border: '1px solid #E5E7E2', fontSize: 12 }} />
        </PieChart>
      </ResponsiveContainer>
      <div className="status-donut-center"><strong>{total}</strong><span>Total</span></div>
    </div>
  )
}

export function ProcessingComparisonChart({
  manualSeconds,
  aiSeconds,
}: {
  manualSeconds: number | null
  aiSeconds: number | null
}) {
  if (manualSeconds == null || aiSeconds == null) {
    return <div className="chart-empty-inline"><strong>No measured pair</strong></div>
  }
  const data = [
    { name: 'Manual', seconds: manualSeconds, fill: '#A391E9' },
    { name: 'AI-assisted', seconds: aiSeconds, fill: '#F4AD91' },
  ]
  return (
    <div className="comparison-chart" role="img" aria-label={`Manual ${manualSeconds.toFixed(1)} seconds, AI-assisted ${aiSeconds.toFixed(1)} seconds`}>
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} layout="vertical" margin={{ top: 4, right: 18, left: 0, bottom: 0 }}>
          <CartesianGrid horizontal={false} stroke="#ECEEE9" />
          <XAxis type="number" hide />
          <YAxis type="category" dataKey="name" axisLine={false} tickLine={false} tick={{ fill: '#6B706B', fontSize: 11 }} width={72} />
          <Tooltip formatter={(value) => [`${Number(value).toFixed(1)} s`, 'Elapsed']} contentStyle={{ borderRadius: 8, border: '1px solid #E5E7E2', fontSize: 12 }} />
          <Bar dataKey="seconds" name="Elapsed" fill="#A391E9" maxBarSize={14} radius={[7, 7, 7, 7]} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  )
}

export function SegmentedEfficiencyGauge({
  percentage,
  pairedCount,
  label = 'time reduction',
  supportingText,
}: {
  percentage: number | null
  pairedCount: number
  label?: string
  supportingText?: string
}) {
  const valid = percentage != null && Number.isFinite(percentage)
  const clamped = valid ? Math.max(0, Math.min(100, percentage)) : 0
  const segments = 18
  const cx = 82
  const cy = 78
  const radius = 58

  return (
    <div className="efficiency-gauge" role="img" aria-label={valid ? `${clamped.toFixed(1)} percent ${label}` : `No measured ${label}`}>
      <svg viewBox="0 0 164 104" aria-hidden="true">
        {Array.from({ length: segments }, (_, index) => {
          const angle = Math.PI - (index / (segments - 1)) * Math.PI
          const x1 = cx + radius * Math.cos(angle)
          const y1 = cy - radius * Math.sin(angle)
          const inner = radius - 9
          const x2 = cx + inner * Math.cos(angle)
          const y2 = cy - inner * Math.sin(angle)
          const active = valid && clamped > 0 && index / (segments - 1) <= clamped / 100
          return <line key={index} x1={x1} y1={y1} x2={x2} y2={y2} stroke={active ? '#8CAA89' : '#ECEEE9'} strokeWidth="7" strokeLinecap="round" />
        })}
      </svg>
      <div className="efficiency-gauge__value">
        <strong>{valid ? `${clamped.toFixed(0)}%` : '—'}</strong>
        <span>{label}</span>
      </div>
      <p>{supportingText ?? (pairedCount > 0 ? `from ${pairedCount} benchmark pair${pairedCount === 1 ? '' : 's'}` : 'No benchmark pairs')}</p>
    </div>
  )
}
