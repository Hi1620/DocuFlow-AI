import { AlertTriangle, Eye, Plus, RefreshCw } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Button } from '../ui/button'
import type {
  DuplicateCandidate,
  ReviewData,
  ValidationIssue,
  ValidationSummary,
} from '../../types/api'

const FIELD_LABELS: Record<string, string> = {
  purchase_order_number: 'Purchase order number',
  purchase_order_date: 'Purchase order date',
  buyer_customer_name: 'Buyer / customer',
  supplier_name: 'Supplier',
  currency: 'Currency',
  delivery_date: 'Delivery date',
  delivery_address: 'Delivery address',
  payment_terms: 'Payment terms',
  subtotal: 'Subtotal',
  discount: 'Discount',
  tax: 'Tax',
  shipping_charges: 'Shipping charges',
  grand_total: 'Grand total',
  line_items: 'Product line items',
  item_number: 'Item number',
  product_description: 'Product description',
  quantity: 'Quantity',
  unit_of_measurement: 'Unit',
  unit_price: 'Unit price',
  line_amount: 'Line amount',
  duplicate: 'Possible duplicate',
  ai_extraction: 'AI extraction',
}

const REQUIRED_FIELDS: Array<keyof ReviewData> = [
  'purchase_order_number',
  'purchase_order_date',
  'buyer_customer_name',
  'supplier_name',
  'currency',
  'grand_total',
]

const FINANCIAL_CONTRIBUTORS: Record<string, string[]> = {
  line_amount: ['Quantity', 'Unit price'],
  subtotal: ['Product line amounts'],
  grand_total: ['Subtotal', 'Discount', 'Tax', 'Shipping charges'],
}

function isBlank(value: unknown): boolean {
  return value == null || (typeof value === 'string' && !value.trim())
}

function fieldLabel(fieldName: string): string {
  return FIELD_LABELS[fieldName] ?? fieldName.replaceAll('_', ' ')
}

function issueIsMissing(issue: ValidationIssue): boolean {
  return /missing|required/i.test(issue.explanation)
}

function valueForIssue(
  data: Partial<ReviewData> | null | undefined,
  issue: ValidationIssue,
): unknown {
  if (!data) return null
  if (issue.line_number && Array.isArray(data.line_items)) {
    const line = data.line_items[issue.line_number - 1]
    return line?.[issue.field_name as keyof NonNullable<typeof line>] ?? null
  }
  return data[issue.field_name as keyof ReviewData]
}

function displayValue(value: unknown): string {
  if (isBlank(value)) return 'Not found'
  if (Array.isArray(value)) return `${value.length} product line(s)`
  return String(value)
}

function amountValue(value: string | null): number | null {
  if (!value) return null
  const text = value.trim()
  const parenthesized = /^\(.*\)$/.test(text)
  const normalized = text.replace(/[^\d.+-]/g, '')
  if (!normalized || normalized === '.' || normalized === '-') return null
  const amount = Number(normalized)
  if (!Number.isFinite(amount)) return null
  return parenthesized ? -Math.abs(amount) : amount
}

function formatAmount(amount: number, currency: string | null | undefined): string {
  if (currency && /^[A-Za-z]{3}$/.test(currency)) {
    try {
      return new Intl.NumberFormat(undefined, {
        style: 'currency',
        currency: currency.toUpperCase(),
      }).format(amount)
    } catch (error) {
      if (!(error instanceof RangeError)) throw error
    }
  }
  return `${amount.toFixed(2)}${currency ? ` ${currency}` : ''}`
}

function statusName(status: string): string {
  if (!status.trim()) return 'Unknown'
  return status.replaceAll('_', ' ')
}

export interface AiDocumentAnalysisProps {
  status: string
  validation?: ValidationSummary | null
  originalData?: Partial<ReviewData> | null
  currentData?: Partial<ReviewData> | null
  processingError?: string | null
  rejectionReason?: string | null
  duplicate?: DuplicateCandidate | null
  duplicateDocumentId?: string | null
  unsupportedReason?: string | null
  onRetryExtraction?: () => void
  retryPending?: boolean
  onAddLineItem?: () => void
  onViewSource?: () => void
  onEditField?: (fieldName: string, lineNumber?: number | null) => void
  onRevalidate?: () => void
  canRevalidate?: boolean
  reuploadHref?: string
}

export function AiDocumentAnalysis({
  status,
  validation,
  originalData,
  currentData,
  processingError,
  rejectionReason,
  duplicate,
  duplicateDocumentId,
  unsupportedReason,
  onRetryExtraction,
  retryPending = false,
  onAddLineItem,
  onViewSource,
  onEditField,
  onRevalidate,
  canRevalidate = false,
  reuploadHref,
}: AiDocumentAnalysisProps) {
  const normalizedStatus = status.toLowerCase().replaceAll(' ', '_')
  const isFailed = normalizedStatus === 'failed'
  const isRejected = normalizedStatus === 'rejected'
  const issues = validation?.issues ?? []
  const errors = issues.filter((issue) => issue.severity === 'error')
  const warnings = issues.filter((issue) => issue.severity === 'warning')
  const informational = issues.filter((issue) => issue.severity === 'info')
  const financialIssues = errors.filter((issue) =>
    ['line_amount', 'subtotal', 'grand_total'].includes(issue.field_name),
  )
  const missingRequired = REQUIRED_FIELDS.filter((field) =>
    isBlank(currentData?.[field]),
  )
  const hasMissingLines =
    currentData !== null &&
    currentData !== undefined &&
    (currentData.line_items?.length ?? 0) === 0
  const hasDuplicate = Boolean(duplicate || duplicateDocumentId)
  const isBlocked =
    validation?.status === 'blocked' || errors.length > 0 || hasMissingLines
  const hasIssues =
    Boolean(unsupportedReason) ||
    isFailed ||
    isRejected ||
    hasDuplicate ||
    isBlocked ||
    warnings.length > 0 ||
    informational.length > 0 ||
    missingRequired.length > 0

  if (!hasIssues) return null

  let category = 'Validation issue'
  let summary =
    'Some purchase-order information needs attention. Check each highlighted field against the original before saving a review.'
  if (unsupportedReason) {
    category = 'Unsupported or unreadable document'
    summary =
      'This file could not be accepted as a readable purchase-order PDF. This does not mean the purchase order itself is incorrect.'
  } else if (isFailed) {
    category = 'Extraction failure'
    summary =
      'Processing stopped before extraction was completed. This is an extraction or service failure, not evidence that the source document is wrong.'
  } else if (isRejected) {
    category = 'Manager rejection'
    summary = rejectionReason
      ? `A Manager rejected this document: “${rejectionReason}”. It is not approved and cannot be exported.`
      : 'A Manager rejected this document, but no rejection reason is available in the record. It is not approved and cannot be exported.'
  } else if (hasDuplicate) {
    category = 'Possible duplicate'
    summary =
      'A matching purchase order may already exist. Check the existing record before continuing; do not treat a duplicate as a new approved order.'
  } else if (financialIssues.length > 0) {
    category = 'Financial calculation mismatch'
    summary =
      'The amounts currently entered do not reconcile. Compare the source document and each contributing amount; no value has been changed automatically.'
  } else if (isBlocked || missingRequired.length > 0) {
    category = 'Validation blocked'
    summary =
      'Approval is blocked because required information is missing or one or more checks failed. Correct only what the source document supports, then save and revalidate.'
  } else if (warnings.length > 0) {
    category = 'Review warning'
    summary =
      'The document has warnings that need a human check against the source before approval.'
  } else if (informational.length > 0) {
    category = 'Incomplete validation check'
    summary =
      'Some checks could not be completed with the available values. Verify the source and fill in any applicable amounts before approval.'
  }

  const extractedFields = Object.entries(FIELD_LABELS)
    .filter(([key]) => key in (originalData ?? {}))
    .map(([key, label]) => ({
      label,
      value: displayValue(originalData?.[key as keyof ReviewData]),
    }))
    .filter((field) => field.value !== 'Not found')
  const listedIssues = issues
  const missingIssueFields = new Set(
    listedIssues.filter(issueIsMissing).map((issue) => issue.field_name),
  )
  for (const field of missingRequired) {
    missingIssueFields.add(field)
  }
  if (hasMissingLines) missingIssueFields.add('line_items')

  return (
    <section
      className={`ai-analysis-card${isBlocked ? ' ai-analysis-card--blocked' : ''}`}
      aria-live="polite"
      aria-labelledby="ai-document-analysis-heading"
    >
      <header className="ai-analysis-card__heading">
        <div className="ai-analysis-card__icon" aria-hidden="true">
          <AlertTriangle size={17} />
        </div>
        <div>
          <p className="eyebrow">Document review assistance</p>
          <h2 id="ai-document-analysis-heading">AI Document Analysis</h2>
        </div>
        <span className="ai-analysis-card__status">{statusName(status)}</span>
      </header>

      <div className="ai-analysis-card__summary">
        <strong>{category}</strong>
        <p>{summary}</p>
      </div>

      {rejectionReason && isRejected ? (
        <div className="ai-analysis-card__reason">
          <strong>Manager’s recorded reason</strong>
          <p>{rejectionReason}</p>
        </div>
      ) : null}

      {duplicate ? (
        <div className="ai-analysis-card__reason">
          <strong>Possible match</strong>
          <p>
            {duplicate.purchase_order_number
              ? `PO ${duplicate.purchase_order_number}`
              : 'Matching purchase order'}
            {duplicate.buyer_customer_name
              ? ` for ${duplicate.buyer_customer_name}`
              : ''}
            {' · '}
            {duplicate.match_type === 'file'
              ? 'same PDF'
              : 'same buyer and purchase order number'}
          </p>
        </div>
      ) : null}

      {isBlocked ? (
        <p className="ai-analysis-card__blocking">
          Approval is blocked until blocking issues are resolved and a human saves a verified review.
        </p>
      ) : warnings.length > 0 ? (
        <p className="ai-analysis-card__blocking">
          Review and acknowledge these warnings before approval.
        </p>
      ) : null}

      {missingIssueFields.size > 0 ? (
        <div className="ai-analysis-card__section">
          <h3>Missing information</h3>
          <ul>
            {[...missingIssueFields].map((field) => (
              <li key={field}>{fieldLabel(field)}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {listedIssues.length > 0 ? (
        <div className="ai-analysis-card__section">
          <h3>Incorrect values, checks and warnings</h3>
          <ul className="ai-analysis-card__issues">
            {listedIssues.map((issue, index) => {
              const originalValue =
                originalData != null
                  ? valueForIssue(originalData, issue)
                  : issue.extracted_value
              const currentAmount = amountValue(issue.extracted_value)
              const calculatedAmount = amountValue(issue.expected_value)
              const difference =
                currentAmount !== null && calculatedAmount !== null
                  ? currentAmount - calculatedAmount
                  : null
              const contributors =
                FINANCIAL_CONTRIBUTORS[issue.field_name] ?? []
              return (
                <li
                  className="ai-analysis-card__issue"
                  key={`${issue.field_name}-${issue.line_number ?? ''}-${index}`}
                >
                  <div className="ai-analysis-card__issue-heading">
                    <strong>
                      {fieldLabel(issue.field_name)}
                      {issue.line_number ? ` · line ${issue.line_number}` : ''}
                    </strong>
                    <span
                      className={`ai-analysis-card__severity ai-analysis-card__severity--${issue.severity}`}
                    >
                      {issue.severity}
                    </span>
                  </div>
                  <p>{issue.explanation}</p>
                  <p className="ai-analysis-card__action">{issue.suggested_action}</p>
                  {contributors.length > 0 ? (
                    <dl className="ai-analysis-card__amounts">
                      <div>
                        <dt>Original extracted value</dt>
                        <dd>{displayValue(originalValue)}</dd>
                      </div>
                      <div>
                        <dt>Value being checked</dt>
                        <dd>{displayValue(issue.extracted_value)}</dd>
                      </div>
                      <div>
                        <dt>Calculated value</dt>
                        <dd>{displayValue(issue.expected_value)}</dd>
                      </div>
                      <div>
                        <dt>Difference (checked − calculated)</dt>
                        <dd>
                          {difference === null
                            ? 'Cannot calculate from the available values'
                            : `${difference > 0 ? '+' : difference < 0 ? '−' : ''}${formatAmount(Math.abs(difference), currentData?.currency)}`}
                        </dd>
                      </div>
                      <div>
                        <dt>Fields contributing to calculation</dt>
                        <dd>{contributors.join(' · ')}</dd>
                      </div>
                    </dl>
                  ) : issue.extracted_value || issue.expected_value ? (
                    <p className="ai-analysis-card__values">
                      Current value: {displayValue(issue.extracted_value)}
                      {issue.expected_value
                        ? ` · Expected/check value: ${issue.expected_value}`
                        : ''}
                    </p>
                  ) : null}
                  {onEditField ? (
                    <Button
                      size="small"
                      onClick={() =>
                        onEditField(issue.field_name, issue.line_number)
                      }
                    >
                      Edit or verify field
                    </Button>
                  ) : null}
                </li>
              )
            })}
          </ul>
        </div>
      ) : null}

      <details className="ai-analysis-card__details">
        <summary>
          Successfully extracted information ({extractedFields.length} fields)
        </summary>
        {extractedFields.length ? (
          <dl>
            {extractedFields.map((field) => (
              <div key={field.label}>
                <dt>{field.label}</dt>
                <dd>{field.value}</dd>
              </div>
            ))}
            {originalData?.line_items?.length ? (
              <div>
                <dt>Product lines</dt>
                <dd>
                  {originalData.line_items.map((line, index) => (
                    <span key={`${line.item_number ?? ''}-${index}`}>
                      {index > 0 ? '; ' : ''}
                      {line.product_description || `Line ${index + 1}`}
                      {line.quantity ? ` · ${line.quantity}` : ''}
                      {line.unit_of_measurement
                        ? ` ${line.unit_of_measurement}`
                        : ''}
                      {line.unit_price ? ` · ${line.unit_price} each` : ''}
                    </span>
                  ))}
                </dd>
              </div>
            ) : null}
          </dl>
        ) : (
          <p>No extracted values are available to show.</p>
        )}
      </details>

      <p className="ai-analysis-card__human-note">
        No values are corrected automatically. Compare every suggestion with the source document; revalidation occurs when you save your verified review.
      </p>

      {processingError ? (
        <details className="ai-analysis-card__details">
          <summary>Processing details</summary>
          <p>{processingError}</p>
        </details>
      ) : null}

      <div className="ai-analysis-card__actions">
        {onViewSource ? (
          <Button size="small" onClick={onViewSource}>
            <Eye size={14} aria-hidden="true" />
            View source document
          </Button>
        ) : null}
        {onAddLineItem ? (
          <Button size="small" onClick={onAddLineItem}>
            <Plus size={14} aria-hidden="true" />
            Add missing product line
          </Button>
        ) : null}
        {onRetryExtraction ? (
          <Button
            size="small"
            disabled={retryPending}
            onClick={onRetryExtraction}
          >
            <RefreshCw size={14} aria-hidden="true" />
            {retryPending ? 'Retrying…' : 'Retry extraction'}
          </Button>
        ) : null}
        {onRevalidate ? (
          <Button
            size="small"
            variant="primary"
            disabled={!canRevalidate}
            onClick={onRevalidate}
          >
            {isRejected
              ? 'Save verified corrections & resubmit'
              : 'Save review & revalidate'}
          </Button>
        ) : null}
        {hasDuplicate && (duplicateDocumentId || duplicate?.document_id) ? (
          <Link
            className="button button--secondary button--small"
            to={`/documents/${duplicateDocumentId ?? duplicate?.document_id}`}
          >
            Open matching document
          </Link>
        ) : null}
        {reuploadHref ? (
          <Link
            className="button button--secondary button--small"
            to={reuploadHref}
          >
            Upload corrected PDF
          </Link>
        ) : null}
      </div>
    </section>
  )
}
