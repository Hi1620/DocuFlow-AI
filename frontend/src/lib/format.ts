export function formatCount(value: number | null | undefined) {
  return value == null
    ? '—'
    : new Intl.NumberFormat(undefined, { maximumFractionDigits: 0 }).format(value)
}

export function formatSeconds(value: number | null | undefined) {
  return value == null
    ? '—'
    : `${new Intl.NumberFormat(undefined, {
        minimumFractionDigits: value > 0 && value < 1 ? 2 : 0,
        maximumFractionDigits: value > 0 && value < 1 ? 2 : 1,
      }).format(value)} s`
}

export function formatCurrency(
  amount: string | number | null | undefined,
  currency: string | null | undefined,
) {
  if (amount == null || !currency) return '—'
  const numericAmount = Number(amount)
  if (!Number.isFinite(numericAmount)) return '—'
  try {
    return new Intl.NumberFormat(undefined, {
      style: 'currency',
      currency,
      maximumFractionDigits: 2,
    }).format(numericAmount)
  } catch {
    return `${currency} ${new Intl.NumberFormat().format(numericAmount)}`
  }
}

export function formatDate(value: string | null | undefined) {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return '—'
  return new Intl.DateTimeFormat(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
  }).format(date)
}

export function errorMessage(error: unknown) {
  return error instanceof Error ? error.message : 'An unexpected error occurred.'
}

export function stageName(stage: unknown) {
  if (typeof stage === 'string') return stage
  if (stage && typeof stage === 'object' && 'stage' in stage) {
    const name = (stage as { stage?: unknown }).stage
    return name == null ? 'Stage' : String(name)
  }
  return 'Stage'
}

export function formatBytes(value: number) {
  if (value < 1024 * 1024) return `${Math.max(1, Math.round(value / 1024))} KB`
  return `${(value / (1024 * 1024)).toFixed(2)} MB`
}

export function downloadBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = filename
  anchor.click()
  window.setTimeout(() => URL.revokeObjectURL(url), 0)
}
