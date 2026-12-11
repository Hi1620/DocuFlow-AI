interface StatusBadgeProps {
  status: string
}

function statusTone(status: string) {
  const normalized = status.toLowerCase().replaceAll('_', ' ')
  if (normalized.includes('approved')) return 'success'
  if (normalized.includes('reject') || normalized.includes('fail')) return 'error'
  if (normalized.includes('review') || normalized.includes('process')) return 'warning'
  return 'neutral'
}

export function StatusBadge({ status }: StatusBadgeProps) {
  return (
    <span className={`status-badge status-badge--${statusTone(status)}`}>
      <span className="status-badge__dot" aria-hidden="true" />
      {status.replaceAll('_', ' ')}
    </span>
  )
}
