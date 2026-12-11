import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  ChevronLeft,
  ChevronRight,
  CircleCheck,
  Download,
  Eye,
  FileText,
  LoaderCircle,
  Plus,
  RefreshCw,
  ShieldCheck,
  Trash2,
  ZoomIn,
  ZoomOut,
} from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useParams } from 'react-router-dom'
import { ApiError, api } from '../api/client'
import { useAuth } from '../auth/context'
import { AiDocumentAnalysis } from '../components/common/AiDocumentAnalysis'
import { EmptyState } from '../components/common/EmptyState'
import { ManagerApprovalAssistant } from '../components/common/ManagerApprovalAssistant'
import { PageHeader } from '../components/common/PageHeader'
import { StatusBadge } from '../components/common/StatusBadge'
import { Button } from '../components/ui/button'
import { Card } from '../components/ui/card'
import { useSystemStatus } from '../hooks/useSystemStatus'
import { errorMessage } from '../lib/format'
import type {
  ApprovalAnalysis,
  DocumentAuthorizationContext,
  DocumentDetails,
  DocumentProcessingStatus,
  ReviewData,
  ReviewLineItem,
  ValidationIssue,
  ValidationSummary,
} from '../types/api'

const PROCESSING_STATES = new Set([
  'queued',
  'reading_document',
  'extracting',
  'validating',
])

type ReviewFieldKey = Exclude<keyof ReviewData, 'line_items'>
type LineFieldKey = keyof ReviewLineItem

const ORDER_FIELDS: Array<{
  key: ReviewFieldKey
  label: string
  type?: 'date'
}> = [
  { key: 'purchase_order_number', label: 'Purchase order number' },
  { key: 'purchase_order_date', label: 'Purchase order date', type: 'date' },
  { key: 'buyer_customer_name', label: 'Buyer / customer' },
  { key: 'supplier_name', label: 'Supplier' },
  { key: 'currency', label: 'Currency' },
  { key: 'delivery_date', label: 'Delivery date', type: 'date' },
  { key: 'delivery_address', label: 'Delivery address' },
  { key: 'payment_terms', label: 'Payment terms' },
]

const TOTAL_FIELDS: Array<{ key: ReviewFieldKey; label: string }> = [
  { key: 'subtotal', label: 'Subtotal' },
  { key: 'discount', label: 'Discount' },
  { key: 'tax', label: 'Tax' },
  { key: 'shipping_charges', label: 'Shipping charges' },
  { key: 'grand_total', label: 'Grand total' },
]

const LINE_FIELDS: Array<{ key: LineFieldKey; label: string }> = [
  { key: 'item_number', label: 'Item' },
  { key: 'product_description', label: 'Description' },
  { key: 'quantity', label: 'Qty' },
  { key: 'unit_of_measurement', label: 'Unit' },
  { key: 'unit_price', label: 'Unit price' },
  { key: 'line_amount', label: 'Line amount' },
]

function approvalAnalysisError(error: unknown) {
  if (
    error instanceof ApiError &&
    error.status === 404 &&
    typeof error.payload?.error === 'object' &&
    error.payload.error?.code === 'request_error'
  ) {
    return 'AI review is unavailable on the running backend. Restart the DocuFlow API and refresh this review; no document or approval status was changed.'
  }
  return errorMessage(error)
}

function stringValue(value: unknown): string | null {
  return value == null ? null : String(value)
}

function normalizeReviewData(
  source:
    | Partial<ReviewData>
    | Record<string, unknown>
    | null
    | undefined,
): ReviewData {
  const values = (source ?? {}) as Record<string, unknown>
  const rawItems = Array.isArray(values.line_items) ? values.line_items : []
  const lineItems = rawItems.map((item): ReviewLineItem => {
    const row =
      typeof item === 'object' && item !== null
        ? (item as Record<string, unknown>)
        : {}
    return {
      item_number: stringValue(row.item_number),
      product_description: stringValue(
        row.product_description ?? row.product_name,
      ),
      quantity: stringValue(row.quantity),
      unit_of_measurement: stringValue(
        row.unit_of_measurement ?? row.unit_of_measure,
      ),
      unit_price: stringValue(row.unit_price),
      line_amount: stringValue(row.line_amount),
    }
  })

  return {
    purchase_order_number: stringValue(values.purchase_order_number),
    purchase_order_date: stringValue(values.purchase_order_date),
    buyer_customer_name: stringValue(values.buyer_customer_name),
    supplier_name: stringValue(values.supplier_name),
    currency: stringValue(values.currency),
    delivery_date: stringValue(values.delivery_date),
    delivery_address: stringValue(values.delivery_address),
    payment_terms: stringValue(values.payment_terms),
    line_items: lineItems,
    subtotal: stringValue(values.subtotal),
    discount: stringValue(values.discount),
    tax: stringValue(values.tax),
    shipping_charges: stringValue(values.shipping_charges),
    grand_total: stringValue(values.grand_total),
  }
}

function isDocumentDetails(
  value: DocumentDetails | DocumentProcessingStatus | undefined,
): value is DocumentDetails {
  return Boolean(value && 'current_revision_id' in value)
}

function statusLabel(status: string) {
  if (status === 'ready_for_review') return 'Needs review'
  if (status === 'awaiting_approval' || status === 'awaiting approval') return 'Awaiting Approval'
  if (status === 'correction_required' || status === 'correction required') return 'Correction Required'
  return status.replaceAll('_', ' ')
}

function validationFrom(
  details: DocumentDetails | null,
  status: DocumentProcessingStatus | undefined,
): ValidationSummary | null {
  return details?.current_revision?.validation_summary ?? status?.validation ?? null
}

function FieldInput({
  id,
  label,
  value,
  type = 'text',
  issue,
  onChange,
}: {
  id: string
  label: string
  value: string | null
  type?: 'text' | 'date'
  issue?: ValidationIssue
  onChange: (value: string) => void
}) {
  return (
    <label
      className={`review-field${issue?.severity === 'error' ? ' review-field--invalid' : ''}`}
      htmlFor={id}
    >
      <span>{label}</span>
      <input
        id={id}
        type={type}
        value={value ?? ''}
        aria-invalid={issue?.severity === 'error' || undefined}
        onChange={(event) => onChange(event.currentTarget.value)}
      />
      {issue ? (
        <small className={issue.severity === 'error' ? 'form-error' : 'field-note'}>
          {issue.explanation}
        </small>
      ) : null}
    </label>
  )
}

export function DocumentReviewPage() {
  const { documentId = '' } = useParams()
  const location = useLocation()
  const { user } = useAuth()
  const queryClient = useQueryClient()
  const systemQuery = useSystemStatus()
  const initializedKey = useRef<string | null>(null)
  const [draft, setDraft] = useState<ReviewData | null>(null)
  const [savedDraft, setSavedDraft] = useState<string | null>(null)
  const reviewerName = user?.full_name ?? ''
  const [employeeConfirmed, setEmployeeConfirmed] = useState(false)
  const [reviewConfirmed, setReviewConfirmed] = useState(false)
  const [signatureConsent, setSignatureConsent] = useState(false)
  const [authorizationMethod, setAuthorizationMethod] = useState<
    'employee_signature' | 'company_seal' | 'signature_and_seal'
  >('employee_signature')
  const [authorizationPassword, setAuthorizationPassword] = useState('')
  const [includeComment, setIncludeComment] = useState(false)
  const [revokeReason, setRevokeReason] = useState('')
  const [warningsAcknowledged, setWarningsAcknowledged] = useState(false)
  const [rejectReason, setRejectReason] = useState('')
  const [correctionReason, setCorrectionReason] = useState('')
  const [parentConfirmed, setParentConfirmed] = useState(false)
  const [previewOpen, setPreviewOpen] = useState(false)
  const [previewUrl, setPreviewUrl] = useState<string | null>(null)
  const [previewPage, setPreviewPage] = useState(1)
  const [previewZoom, setPreviewZoom] = useState(1)

  const detailsQuery = useQuery({
    queryKey: ['document-details', documentId],
    queryFn: ({ signal }) => api.documentDetails(documentId, signal),
    enabled: Boolean(documentId),
    staleTime: 0,
  })
  const statusQuery = useQuery({
    queryKey: ['document-status', documentId],
    queryFn: ({ signal }) => api.documentStatus(documentId, signal),
    enabled: Boolean(documentId),
    staleTime: 0,
    refetchInterval: (query) =>
      PROCESSING_STATES.has(query.state.data?.status.toLowerCase() ?? '')
        ? 1_500
        : false,
  })
  const statusData = statusQuery.data
  const detailsFromQuery = isDocumentDetails(detailsQuery.data)
    ? detailsQuery.data
    : null
  const details = detailsFromQuery ?? statusData?.document ?? null
  const authorizationContextQuery = useQuery<DocumentAuthorizationContext>({
    queryKey: ['document-authorization', documentId],
    queryFn: ({ signal }) => api.documentAuthorization(documentId, signal),
    enabled: Boolean(documentId && details?.current_revision_id),
    staleTime: 0,
  })
  const jobStatus = statusData?.status.toLowerCase() ?? ''
  const currentStatus =
    (statusData && (PROCESSING_STATES.has(jobStatus) || ['uploaded', 'failed'].includes(jobStatus))
      ? statusData.status
      : details?.status ?? statusData?.status) ?? ''
  const normalizedStatus = currentStatus.toLowerCase()
  const isProcessing = PROCESSING_STATES.has(normalizedStatus)
  const isUploaded = normalizedStatus === 'uploaded'
  const isFailed = normalizedStatus === 'failed'
  const isRejected = normalizedStatus === 'rejected'
  const sourceData =
    details?.current_revision?.reviewed_data ??
    statusData?.reviewed_data ??
    statusData?.extraction_data ??
    details?.latest_reviewed_data ??
    details?.original_ai_extraction
  const sourceKey =
    sourceData && !isProcessing
      ? `${documentId}:${details?.current_revision_id ?? normalizedStatus}`
      : null

  useEffect(() => {
    if (!sourceData || !sourceKey || initializedKey.current === sourceKey) return
    const initialData = normalizeReviewData(sourceData)
    initializedKey.current = sourceKey
    setDraft(initialData)
    setSavedDraft(JSON.stringify(initialData))
    setEmployeeConfirmed(false)
    setReviewConfirmed(false)
    setSignatureConsent(false)
    setAuthorizationPassword('')
    setWarningsAcknowledged(false)
  }, [sourceData, sourceKey])

  const previewQuery = useQuery({
    queryKey: ['document-preview', documentId, previewPage],
    queryFn: () => api.documentPreview(documentId, previewPage),
    enabled: previewOpen && Boolean(documentId),
    staleTime: Infinity,
    retry: false,
  })

  useEffect(() => {
    if (!previewQuery.data) {
      setPreviewUrl(null)
      return
    }
    const url = URL.createObjectURL(previewQuery.data.blob)
    setPreviewUrl(url)
    return () => URL.revokeObjectURL(url)
  }, [previewQuery.data])

  async function refreshDocument() {
    initializedKey.current = null
    await Promise.all([
      detailsQuery.refetch(),
      statusQuery.refetch(),
    ])
  }

  const processMutation = useMutation({
    mutationFn: () => api.processDocument(documentId, details?.parent_document_id),
    onSuccess: async () => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['document-details', documentId] }),
        queryClient.invalidateQueries({ queryKey: ['document-status', documentId] }),
        queryClient.invalidateQueries({ queryKey: ['document-authorization', documentId] }),
      ])
    },
  })

  const saveMutation = useMutation({
    mutationFn: (reviewedData: ReviewData) =>
      api.saveReview(
        documentId,
        reviewedData,
        details?.current_revision_id,
        details?.parent_document_id ??
          (parentConfirmed ? statusData?.duplicate_candidate?.document_id : null),
      ),
    onSuccess: async (saved) => {
      queryClient.setQueryData(['document-details', documentId], saved)
      const savedData = normalizeReviewData(saved.current_revision?.reviewed_data)
      setDraft(savedData)
      setSavedDraft(JSON.stringify(savedData))
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['document-status', documentId] }),
        queryClient.invalidateQueries({ queryKey: ['documents'] }),
        queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] }),
        queryClient.invalidateQueries({ queryKey: ['dashboard-activity'] }),
        queryClient.invalidateQueries({ queryKey: ['recent-documents'] }),
        queryClient.invalidateQueries({ queryKey: ['dashboard-pending-tasks'] }),
        queryClient.invalidateQueries({ queryKey: ['dashboard-activity-history'] }),
      ])
    },
  })

  const decisionSucceeded = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ['document-details', documentId] }),
      queryClient.invalidateQueries({ queryKey: ['document-status', documentId] }),
      queryClient.invalidateQueries({ queryKey: ['documents'] }),
      queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] }),
      queryClient.invalidateQueries({ queryKey: ['dashboard-activity'] }),
      queryClient.invalidateQueries({ queryKey: ['recent-documents'] }),
      queryClient.invalidateQueries({ queryKey: ['dashboard-pending-tasks'] }),
      queryClient.invalidateQueries({ queryKey: ['dashboard-activity-history'] }),
    ])
  }

  const approveMutation = useMutation({
    mutationFn: () =>
      api.approveDocument(
        documentId,
        details?.current_revision_id ?? '',
        warningsAcknowledged,
        authorizationMethod,
        authorizationPassword,
        signatureConsent,
      ),
    onSuccess: async () => {
      setAuthorizationPassword('')
      setSignatureConsent(false)
      setEmployeeConfirmed(false)
      await decisionSucceeded()
    },
  })
  const rejectMutation = useMutation({
    mutationFn: () =>
      api.rejectDocument(
        documentId,
        reviewerName.trim(),
        rejectReason.trim(),
        details?.current_revision_id ?? '',
      ),
    onSuccess: decisionSucceeded,
  })
  const correctionMutation = useMutation({
    mutationFn: () =>
      api.requestDocumentCorrection(
        documentId,
        correctionReason.trim(),
        details?.current_revision_id ?? '',
      ),
    onSuccess: async () => {
      setCorrectionReason('')
        setReviewConfirmed(false)
        saveMutation.reset()
      await decisionSucceeded()
    },
  })
  const analysisMutation = useMutation<ApprovalAnalysis>({
    mutationFn: () =>
      api.analyzeApproval(documentId, details?.current_revision_id ?? ''),
  })
  const revokeMutation = useMutation({
    mutationFn: () =>
      api.revokeDocumentAuthorization(
        documentId,
        details?.current_revision_id ?? '',
        revokeReason.trim(),
      ),
    onSuccess: async () => {
      setRevokeReason('')
      await decisionSucceeded()
    },
  })
  const exportMutation = useMutation({
    mutationFn: () => api.exportDocument(documentId, includeComment),
    onSuccess: ({ blob, filename }) => {
      const url = URL.createObjectURL(blob)
      const anchor = window.document.createElement('a')
      anchor.href = url
      anchor.download = filename
      anchor.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 0)
    },
  })

  const validation = validationFrom(details, statusData)
  const hasUnsavedChanges =
    draft !== null && savedDraft !== null && JSON.stringify(draft) !== savedDraft

  useEffect(() => {
    if (!hasUnsavedChanges) return
    const beforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = ''
    }
    window.addEventListener('beforeunload', beforeUnload)
    return () => window.removeEventListener('beforeunload', beforeUnload)
  }, [hasUnsavedChanges])
  useEffect(() => {
    setSignatureConsent(false)
  }, [authorizationMethod])
  const warningCount = validation?.warning_count ?? 0
  const canEdit =
    user !== null &&
    ['client', 'officer', 'manager', 'admin', 'super_admin'].includes(user.role)
  const canProcess = user?.role === 'client' || user?.role === 'officer'
  const canMakeDecision =
    user !== null &&
    ['client', 'manager', 'admin', 'super_admin'].includes(user.role)
  const isAwaitingApproval =
    normalizedStatus === 'awaiting_approval' ||
    normalizedStatus === 'awaiting approval' ||
    (normalizedStatus === 'needs review' && Boolean(details?.reviewed_by_user_id))
  const canDecide =
    Boolean(details?.current_revision_id) &&
    canMakeDecision &&
    isAwaitingApproval
  const canApprove =
    canDecide &&
    !hasUnsavedChanges &&
    Boolean(validation && validation.status !== 'blocked') &&
    reviewerName.trim().length > 0 &&
    employeeConfirmed &&
    authorizationPassword.length > 0 &&
    Boolean(details?.reviewed_by_user_id) &&
    Boolean(authorizationContextQuery.data) &&
    signatureConsent &&
    (authorizationMethod === 'company_seal'
      ? Boolean(authorizationContextQuery.data?.company_seal)
      : authorizationMethod === 'signature_and_seal'
        ? Boolean(
            authorizationContextQuery.data?.company_seal &&
              authorizationContextQuery.data.current_signature,
          )
        : Boolean(authorizationContextQuery.data?.current_signature)) &&
    (warningCount === 0 || warningsAcknowledged)
  const duplicate = statusData?.duplicate_candidate
  const canRequestAnalysis =
    canDecide &&
    user !== null &&
    ['manager', 'admin', 'super_admin'].includes(user.role)
  const matchingAnalysis =
    analysisMutation.data?.revision_id === details?.current_revision_id
      ? analysisMutation.data
      : undefined
  const latestCorrectionRequest = details?.activities
    ?.slice()
    .reverse()
    .find((activity) => activity.event_type === 'correction_requested')
  const correctionNote =
    typeof latestCorrectionRequest?.details.reason === 'string'
      ? latestCorrectionRequest.details.reason
      : null
  const needsParentConfirmation =
    duplicate?.match_type === 'purchase_order' &&
    Boolean(duplicate.document_id) &&
    !details?.parent_document_id
  const parentConfirmedForSave =
    !needsParentConfirmation || parentConfirmed
  const canConfirmWithoutChanges =
    Boolean(details?.current_revision_id) &&
    (normalizedStatus === 'ready_for_review' ||
      normalizedStatus === 'needs review' ||
      normalizedStatus === 'correction_required' ||
      normalizedStatus === 'correction required') &&
    !saveMutation.isSuccess
  const canSaveReview =
    Boolean(draft) &&
    canEdit &&
    reviewConfirmed &&
    (hasUnsavedChanges || canConfirmWithoutChanges) &&
    parentConfirmedForSave
  
  const awaitingAuthorizedApproval =
    Boolean(details?.reviewed_by_user_id) &&
    canEdit &&
    !canMakeDecision &&
    isAwaitingApproval
  const fieldIssue = (fieldName: string) =>
    validation?.issues.find(
      (issue) => issue.field_name === fieldName && issue.severity !== 'info',
    )
  const missingSignature =
    authorizationMethod !== 'company_seal' &&
    !authorizationContextQuery.data?.current_signature
  const missingSeal =
    authorizationMethod !== 'employee_signature' &&
    !authorizationContextQuery.data?.company_seal
  const queryError = detailsQuery.error ?? statusQuery.error
  const isLoading = detailsQuery.isPending && statusQuery.isPending
  const title =
    details?.purchase_order_number ||
    statusData?.document_name ||
    (isDocumentDetails(detailsQuery.data)
      ? detailsQuery.data.document_name
      : 'Document review')

  function updateDraft(update: (current: ReviewData) => ReviewData) {
    setReviewConfirmed(false)
    setDraft((current) => (current ? update(current) : current))
  }

  function updateField(key: ReviewFieldKey, value: string) {
    updateDraft((current) => ({ ...current, [key]: value }))
  }

  function updateLineItem(index: number, key: LineFieldKey, value: string) {
    updateDraft((current) => {
      const lineItems = [...current.line_items]
      lineItems[index] = { ...lineItems[index], [key]: value }
      return { ...current, line_items: lineItems }
    })
  }

  function focusReviewField(fieldName: string, lineNumber?: number | null) {
    const lineField = LINE_FIELDS.some((field) => field.key === fieldName)
    const targetId =
      lineNumber && lineField
        ? `review-line-${lineNumber - 1}-${fieldName}`
        : fieldName === 'line_items'
          ? 'review-line-items'
          : `review-${fieldName}`
    const target =
      window.document.getElementById(targetId) ??
      window.document.querySelector<HTMLElement>('.review-editor')
    target?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    if (target instanceof HTMLElement && target.tagName !== 'SECTION') {
      target.focus({ preventScroll: true })
    }
  }

  function applyAssistantNote(
    note: string,
    action: 'correction' | 'rejection',
  ) {
    if (action === 'rejection') {
      setRejectReason(note)
    } else {
      setCorrectionReason(note)
    }
    const correctionDetails = window.document.getElementById(
      action === 'rejection'
        ? 'manager-rejection-request'
        : 'manager-correction-request',
    )
    if (correctionDetails instanceof HTMLDetailsElement) {
      correctionDetails.open = true
      correctionDetails.scrollIntoView({ behavior: 'smooth', block: 'center' })
    }
  }

  function addBlankLineItem() {
    updateDraft((current) => ({
      ...current,
      line_items: [
        ...current.line_items,
        {
          item_number: '',
          product_description: '',
          quantity: '',
          unit_of_measurement: '',
          unit_price: '',
          line_amount: '',
        },
      ],
    }))
    window.document
      .getElementById('review-line-items')
      ?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  }

  function openSourcePreview() {
    setPreviewOpen(true)
    window.requestAnimationFrame(() =>
      window.document
        .getElementById('review-source-document')
        ?.scrollIntoView({ behavior: 'smooth', block: 'center' }),
    )
  }

  if (!documentId) {
    return (
      <div className="page-content">
        <EmptyState title="Document unavailable" description="No document ID was provided." />
      </div>
    )
  }

  if (isLoading) {
    return (
      <div className="page-content">
        <PageHeader title="Document review" description="Loading document details…" />
        <div className="table-skeleton" aria-label="Loading document">
          <span />
          <span />
          <span />
        </div>
      </div>
    )
  }

  if (!details && !statusData) {
    return (
      <div className="page-content">
        <PageHeader title="Document review" description="Document details and processing status." />
        <div className="inline-alert inline-alert--error" role="alert">
          <span>{queryError ? errorMessage(queryError) : 'The document could not be loaded.'}</span>
          <Button size="small" onClick={() => void refreshDocument()}>
            <RefreshCw size={14} aria-hidden="true" />
            Retry
          </Button>
        </div>
      </div>
    )
  }

  return (
    <div className="page-content">
      <PageHeader
        title={title}
        description={details?.document_name ?? statusData?.document_name ?? 'Purchase order review'}
        actions={
          <Link className="button button--secondary" to="/documents">
            <ArrowLeft size={15} aria-hidden="true" />
            All documents
          </Link>
        }
      />

      <div className="document-review-status">
        <div className="document-review-status__summary">
          <FileText size={17} aria-hidden="true" />
          <span>{statusData?.stage ?? statusLabel(currentStatus)}</span>
          <StatusBadge status={statusLabel(currentStatus || 'uploaded')} />
        </div>
        {details?.current_revision ? (
          <span className="document-review-status__revision">
            Revision {details.current_revision.revision_number}
          </span>
        ) : null}
      </div>

      {queryError ? (
        <div className="inline-alert inline-alert--warning" role="alert">
          <span>{errorMessage(queryError)}</span>
          <Button size="small" onClick={() => void refreshDocument()}>
            <RefreshCw size={14} aria-hidden="true" />
            Retry
          </Button>
        </div>
      ) : null}

      {canProcess && (isProcessing || isUploaded || isFailed) ? (
        <Card className="processing-card">
          <div className="section-heading">
            <div>
              <h2>{isProcessing ? 'Processing purchase order' : isFailed ? 'Processing needs attention' : 'Ready to process'}</h2>
              <p>
                {isProcessing
                  ? statusData?.stage ?? 'The local worker is processing this file.'
                  : isFailed
                    ? 'The worker stopped before review was ready. Your original PDF remains staged for a retry.'
                    : 'Processing is user-triggered. No AI inference starts when a file is uploaded.'}
              </p>
            </div>
            {isProcessing ? (
              <LoaderCircle className="processing-spinner" size={18} aria-label="Processing" />
            ) : null}
          </div>
          {isFailed && statusData?.error ? (
            <div className="inline-alert inline-alert--error" role="alert">
              <AlertTriangle size={15} aria-hidden="true" />
              <span>{statusData.error}</span>
            </div>
          ) : null}
          {systemQuery.data && !systemQuery.data.memory.sufficient_for_inference ? (
            <div className="inline-alert inline-alert--warning" role="status">
              <AlertTriangle size={15} aria-hidden="true" />
              <span>
                Available memory is below the inference recommendation. Local parsing
                may still complete; AI fallback may fail safely if required.
              </span>
            </div>
          ) : null}
          {statusData?.completed_stages?.length ? (
            <p className="processing-completed">
              Completed:{' '}
              {statusData.completed_stages
                .map((stage) =>
                  typeof stage === 'string'
                    ? stage.replaceAll('_', ' ')
                    : stage.stage.replaceAll('_', ' '),
                )
                .join(' · ')}
            </p>
          ) : null}
          {!isProcessing ? (
            <Button
              variant="primary"
              disabled={processMutation.isPending}
              onClick={() => processMutation.mutate()}
            >
              <RefreshCw size={15} aria-hidden="true" />
              {processMutation.isPending
                ? 'Starting…'
                : isFailed
                  ? 'Retry processing'
                  : 'Start processing'}
            </Button>
          ) : null}
          {processMutation.isError ? (
            <div className="inline-alert inline-alert--error" role="alert">
              {errorMessage(processMutation.error)}
            </div>
          ) : null}
        </Card>
      ) : null}

      {normalizedStatus === 'correction_required' && correctionNote ? (
        <Card className="ai-analysis-card">
          <div className="ai-analysis-card__reason">
            <strong>Manager correction request</strong>
            <p>{correctionNote}</p>
          </div>
        </Card>
      ) : null}

      <AiDocumentAnalysis
        status={currentStatus}
        validation={validation}
        originalData={
          sourceData
            ? normalizeReviewData(
                details?.original_ai_extraction ??
                  statusData?.extraction_data ??
                  sourceData,
              )
            : null
        }
        currentData={draft}
        processingError={statusData?.error}
        rejectionReason={details?.rejection_reason}
        duplicate={duplicate}
        unsupportedReason={
          statusData?.is_scanned
            ? 'This PDF appears to contain scanned images rather than selectable text. OCR is not available; use a text-based PDF or enter fields manually after comparing the source.'
            : null
        }
        onRetryExtraction={
          canProcess && isFailed && !statusData?.is_scanned
            ? () => processMutation.mutate()
            : undefined
        }
        retryPending={processMutation.isPending}
        onAddLineItem={
          draft &&
          canEdit &&
          (draft.line_items.length === 0 ||
            validation?.issues.some(
              (issue) => issue.field_name === 'line_items',
            ))
            ? addBlankLineItem
            : undefined
        }
        onViewSource={openSourcePreview}
        onEditField={focusReviewField}
        onRevalidate={
          draft && canEdit ? () => saveMutation.mutate(draft) : undefined
        }
        canRevalidate={canSaveReview}
        reuploadHref={
          isFailed || isRejected || statusData?.is_scanned
            ? '/documents/new'
            : undefined
        }
      />

      <div className="document-review-grid">
        <div className="document-review-main">
          {sourceData && draft && canEdit ? (
            <Card className="review-editor">
              <div className="section-heading">
                <div>
                  <h2>Review extracted fields</h2>
                  <p>Check each value against the original purchase order.</p>
                </div>
                <Button size="small" onClick={() => void refreshDocument()}>
                  <RefreshCw size={13} aria-hidden="true" />
                  Reload latest
                </Button>
              </div>

              <div className="review-form-section" id="review-line-items">
                <h3>Purchase order details</h3>
                <div className="review-fields-grid">
                  {ORDER_FIELDS.map(({ key, label, type }) => (
                    <FieldInput
                      key={key}
                      id={`review-${key}`}
                      label={label}
                      type={type}
                      value={draft[key]}
                      issue={fieldIssue(key)}
                      onChange={(value) => updateField(key, value)}
                    />
                  ))}
                </div>
              </div>

              <div className="review-form-section">
                <div className="review-section-heading">
                  <div>
                    <h3>Line items</h3>
                    <p>{draft.line_items.length} item{draft.line_items.length === 1 ? '' : 's'}</p>
                  </div>
                  <Button
                    size="small"
                    onClick={() =>
                      updateDraft((current) => ({
                        ...current,
                        line_items: [
                          ...current.line_items,
                          {
                            item_number: '',
                            product_description: '',
                            quantity: '',
                            unit_of_measurement: '',
                            unit_price: '',
                            line_amount: '',
                          },
                        ],
                      }))
                    }
                  >
                    <Plus size={14} aria-hidden="true" />
                    Add line
                  </Button>
                </div>
                {draft.line_items.length ? (
                  <div className="review-table-wrap">
                    <table className="review-line-table">
                      <thead>
                        <tr>
                          {LINE_FIELDS.map((field) => (
                            <th key={field.key} scope="col">{field.label}</th>
                          ))}
                          <th scope="col"><span className="visually-hidden">Remove</span></th>
                        </tr>
                      </thead>
                      <tbody>
                        {draft.line_items.map((line, index) => (
                          <tr key={`${index}-${line.item_number ?? ''}`}>
                            {LINE_FIELDS.map(({ key, label }) => (
                              <td key={key}>
                                <input
                                  id={`review-line-${index}-${key}`}
                                  aria-label={`${label}, line ${index + 1}`}
                                  className={
                                    validation?.issues.some(
                                      (issue) =>
                                        issue.severity === 'error' &&
                                        issue.line_number === index + 1 &&
                                        issue.field_name.includes(key),
                                    )
                                      ? 'is-invalid'
                                      : undefined
                                  }
                                  aria-invalid={
                                    validation?.issues.some(
                                      (issue) =>
                                        issue.severity === 'error' &&
                                        issue.line_number === index + 1 &&
                                        issue.field_name.includes(key),
                                    ) || undefined
                                  }
                                  inputMode={
                                    key === 'quantity' ||
                                    key === 'unit_price' ||
                                    key === 'line_amount'
                                      ? 'decimal'
                                      : undefined
                                  }
                                  value={line[key] ?? ''}
                                  onChange={(event) =>
                                    updateLineItem(index, key, event.currentTarget.value)
                                  }
                                />
                              </td>
                            ))}
                            <td>
                              <button
                                type="button"
                                className="icon-button review-remove-line"
                                aria-label={`Remove line ${index + 1}`}
                                onClick={() =>
                                  updateDraft((current) => ({
                                    ...current,
                                    line_items: current.line_items.filter(
                                      (_, rowIndex) => rowIndex !== index,
                                    ),
                                  }))
                                }
                              >
                                <Trash2 size={14} />
                              </button>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <EmptyState
                    title="No line items extracted"
                    description="Add a line if the purchase order contains itemized products."
                  />
                )}
              </div>

              <div className="review-form-section">
                <h3>Financial totals</h3>
                <div className="review-fields-grid review-fields-grid--totals">
                  {TOTAL_FIELDS.map(({ key, label }) => (
                    <FieldInput
                      key={key}
                      id={`review-${key}`}
                      label={label}
                      value={draft[key]}
                      issue={fieldIssue(key)}
                      onChange={(value) => updateField(key, value)}
                    />
                  ))}
                </div>
              </div>

              {needsParentConfirmation && duplicate?.document_id ? (
                <label className="duplicate-confirmation">
                  <input
                    type="checkbox"
                    checked={parentConfirmed}
                    onChange={(event) => setParentConfirmed(event.currentTarget.checked)}
                  />
                  <span>
                    Link this purchase order as a revision of the matching saved order
                    {duplicate.purchase_order_number
                      ? ` ${duplicate.purchase_order_number}`
                      : ''}
                    .
                  </span>
                  <Link to={`/documents/${duplicate.document_id}`}>View match</Link>
                </label>
              ) : null}

              {saveMutation.isError ? (
                <div className="inline-alert inline-alert--error" role="alert">
                  {errorMessage(saveMutation.error)}
                </div>
              ) : null}
              {saveMutation.isSuccess && validation ? (
                <ValidationPanel validation={validation} />
              ) : validation ? (
                <ValidationPanel validation={validation} />
              ) : null}

              <label className="decision-confirmation review-confirmation">
                <input
                  type="checkbox"
                  checked={reviewConfirmed}
                  onChange={(event) => setReviewConfirmed(event.currentTarget.checked)}
                />
                <span>I have verified the extracted information against the original purchase order.</span>
              </label>

              <div className="review-save-footer">
                <span>
                  {hasUnsavedChanges
                    ? 'Unsaved changes'
                    : saveMutation.isSuccess
                      ? 'Review saved and validated'
                      : 'Verify the purchase order to save this review'}
                </span>
                <Button
                  variant="primary"
                  disabled={
                    saveMutation.isPending ||
                    !canSaveReview
                  }
                  onClick={() => draft && saveMutation.mutate(draft)}
                >
                  <Check size={15} aria-hidden="true" />
                  {saveMutation.isPending ? 'Saving…' : 'Save review'}
                </Button>
              </div>
            </Card>
          ) : null}

          {awaitingAuthorizedApproval ? (
            <div className="inline-alert inline-alert--warning" role="status">
              Your review is saved. This document is awaiting approval from a Manager or other authorized employee.
            </div>
          ) : null}

          {canRequestAnalysis ? (
            <ManagerApprovalAssistant
              analysis={matchingAnalysis}
              pending={analysisMutation.isPending}
              error={
                analysisMutation.isError
                  ? approvalAnalysisError(analysisMutation.error)
                  : null
              }
              disabled={!details?.current_revision_id || isProcessing}
              onAnalyze={() => analysisMutation.mutate()}
              onViewSource={openSourcePreview}
              onApplyNote={applyAssistantNote}
              onEditField={focusReviewField}
              onProceedToAuthorization={() => {
                window.document
                  .getElementById('document-authorization')
                  ?.scrollIntoView({ behavior: 'smooth', block: 'center' })
              }}
            />
          ) : null}

          {canDecide && details?.current_revision_id ? (
            <Card className="decision-card" id="document-authorization">
              <div className="section-heading">
                <div>
                  <h2>Document Authorization</h2>
                  <p>Financial validation and a saved human review are required before final approval.</p>
                </div>
                <ShieldCheck size={18} className="muted-icon" aria-hidden="true" />
              </div>
              {authorizationContextQuery.isError ? (
                <div className="inline-alert inline-alert--error" role="alert">
                  {errorMessage(authorizationContextQuery.error)}
                </div>
              ) : null}
              {authorizationContextQuery.data ? (
                <div className="authorization-details-grid">
                  <div><span>Purchase order ID</span><strong>{authorizationContextQuery.data.purchase_order_number || '—'}</strong></div>
                  <div><span>Organization</span><strong>{authorizationContextQuery.data.organization_name || '—'} ({authorizationContextQuery.data.organization_code || '—'})</strong></div>
                  <div><span>Uploaded by</span><strong>{authorizationContextQuery.data.uploaded_by_name || '—'}</strong></div>
                  <div><span>Employee ID</span><strong>{authorizationContextQuery.data.uploaded_by_employee_id || '—'}</strong></div>
                  <div><span>Employee role</span><strong>{authorizationContextQuery.data.uploaded_by_role || '—'}</strong></div>
                  <div><span>Authorizing employee</span><strong>{user?.full_name} · {user?.employee_id || '—'} · {user?.role.replaceAll('_', ' ')}</strong></div>
                  <div><span>Submitted</span><strong>{authorizationContextQuery.data.submitted_at ? new Date(authorizationContextQuery.data.submitted_at).toLocaleString() : '—'}</strong></div>
                  <div><span>Authorization date and time</span><strong>{authorizationContextQuery.data.authorization?.authorized_at ? new Date(authorizationContextQuery.data.authorization.authorized_at).toLocaleString() : 'Set when authorized'}</strong></div>
                  <div className="authorization-details-grid__comment"><span>User comments</span><p>{authorizationContextQuery.data.user_comment || 'No comments provided.'}</p></div>
                </div>
              ) : null}
              <label className="review-field">
                <span>Authorization method</span>
                <select
                  value={authorizationMethod}
                  onChange={(event) => {
                    setAuthorizationMethod(event.target.value as typeof authorizationMethod)
                    setSignatureConsent(false)
                  }}
                >
                  <option value="employee_signature">Employee Signature</option>
                  <option value="company_seal">Registered Company Seal</option>
                  <option value="signature_and_seal">Employee Signature and Company Seal</option>
                </select>
              </label>
              <div className="authorization-preview-row">
                {authorizationMethod !== 'company_seal' ? (
                  <div>
                    <span>Employee signature preview</span>
                    {authorizationContextQuery.data?.current_signature ? (
                      <img src={authorizationContextQuery.data.current_signature} alt="Your saved employee signature" />
                    ) : (
                      <p>No employee signature saved.</p>
                    )}
                  </div>
                ) : null}
                {authorizationMethod !== 'employee_signature' ? (
                  <div>
                    <span>Company seal preview</span>
                    {authorizationContextQuery.data?.company_seal ? (
                      <img src={authorizationContextQuery.data.company_seal} alt="Registered company seal" />
                    ) : <p>No company seal is registered for this organization.</p>}
                  </div>
                ) : null}
              </div>
              {missingSignature && authorizationContextQuery.data ? (
                <div className="inline-alert inline-alert--warning" role="status">
                  Set up your signature before approving with an employee signature.
                  <Link
                    className="button button--secondary button--small"
                    to="/profile"
                    state={{ returnTo: location.pathname }}
                  >
                    Set up signature
                  </Link>
                </div>
              ) : null}
              {missingSeal && authorizationContextQuery.data ? (
                <div className="inline-alert inline-alert--warning" role="status">
                  This organization has no registered company seal. Choose an available
                  authorization method or contact an Organization Admin.
                </div>
              ) : null}
              <label className="decision-confirmation">
                <input
                  type="checkbox"
                  checked={signatureConsent}
                  onChange={(event) => setSignatureConsent(event.currentTarget.checked)}
                />
                <span>
                  I explicitly consent to apply the selected saved employee signature
                  and/or company seal to this document.
                </span>
              </label>
              <label className="decision-confirmation">
                <input
                  type="checkbox"
                  checked={employeeConfirmed}
                  onChange={(event) => setEmployeeConfirmed(event.currentTarget.checked)}
                />
                <span>I confirm that I have reviewed this purchase order and authorize the verified information.</span>
              </label>
              {warningCount > 0 ? (
                <label className="decision-confirmation">
                  <input
                    type="checkbox"
                    checked={warningsAcknowledged}
                    onChange={(event) =>
                      setWarningsAcknowledged(event.currentTarget.checked)
                    }
                  />
                  <span>I acknowledge the {warningCount} validation warning{warningCount === 1 ? '' : 's'}.</span>
                </label>
              ) : null}
              {validation?.status === 'blocked' ? (
                <div className="inline-alert inline-alert--error" role="alert">
                  Resolve blocking validation issues before approval.
                </div>
              ) : null}
              {hasUnsavedChanges ? (
                <div className="inline-alert inline-alert--warning" role="status">
                  Save the changed fields and validate them before recording a decision.
                </div>
              ) : null}
              {!details?.reviewed_by_user_id ? (
                <div className="inline-alert inline-alert--warning" role="status">
                  Save a human review before authorization.
                </div>
              ) : null}
              {validation?.status === 'blocked' ? (
                <div className="inline-alert inline-alert--error" role="alert">
                  Financial validation must pass before authorization.
                </div>
              ) : null}
              <label className="review-field">
                <span>Re-enter your password to authorize</span>
                <input
                  type="password"
                  autoComplete="current-password"
                  value={authorizationPassword}
                  onChange={(event) => setAuthorizationPassword(event.currentTarget.value)}
                />
              </label>
              {approveMutation.isError ? (
                <div className="inline-alert inline-alert--error" role="alert">
                  {errorMessage(approveMutation.error)}
                </div>
              ) : null}
              {rejectMutation.isError ? (
                <div className="inline-alert inline-alert--error" role="alert">
                  {errorMessage(rejectMutation.error)}
                </div>
              ) : null}
              {correctionMutation.isError ? (
                <div className="inline-alert inline-alert--error" role="alert">
                  {errorMessage(correctionMutation.error)}
                </div>
              ) : null}
              <div className="decision-actions">
                <Button
                  variant="primary"
                  disabled={!canApprove || approveMutation.isPending || hasUnsavedChanges}
                  onClick={() => approveMutation.mutate()}
                >
                  <CircleCheck size={15} aria-hidden="true" />
                  {approveMutation.isPending ? 'Authorizing…' : 'Authorize & Approve'}
                </Button>
              </div>
              <details className="reject-details" id="manager-correction-request">
                <summary>Request correction</summary>
                <label className="review-field">
                  <span>Correction request reason</span>
                  <textarea
                    value={correctionReason}
                    maxLength={2000}
                    rows={3}
                    onChange={(event) => setCorrectionReason(event.currentTarget.value)}
                  />
                </label>
                <Button
                  variant="secondary"
                  disabled={
                    !correctionReason.trim() ||
                    hasUnsavedChanges ||
                    correctionMutation.isPending
                  }
                  onClick={() => correctionMutation.mutate()}
                >
                  {correctionMutation.isPending
                    ? 'Sending…'
                    : 'Send back to employee'}
                </Button>
              </details>
              <details className="reject-details" id="manager-rejection-request">
                <summary>Reject purchase order</summary>
                <label className="review-field">
                  <span>Reason for rejection</span>
                  <textarea
                    value={rejectReason}
                    maxLength={2000}
                    rows={3}
                    onChange={(event) => setRejectReason(event.currentTarget.value)}
                  />
                </label>
                <Button
                  variant="secondary"
                  disabled={
                    !reviewerName.trim() ||
                    !rejectReason.trim() ||
                    hasUnsavedChanges ||
                    rejectMutation.isPending
                  }
                  onClick={() => rejectMutation.mutate()}
                >
                  {rejectMutation.isPending ? 'Rejecting…' : 'Confirm rejection'}
                </Button>
              </details>
            </Card>
          ) : null}

          {normalizedStatus === 'approved' ? (
            <Card className="approved-card">
              <CircleCheck size={18} aria-hidden="true" />
              <div>
                <h2>Purchase order approved</h2>
                <p>Authorization status: {details?.authorization_status ?? 'Authorized'}.</p>
                {authorizationContextQuery.data?.authorization?.authorized_at ? (
                  <p>Authorized {new Date(authorizationContextQuery.data.authorization.authorized_at).toLocaleString()} by {authorizationContextQuery.data.authorization.authorized_by_name}.</p>
                ) : null}
              </div>
              {exportMutation.isError ? (
                <span role="alert">{errorMessage(exportMutation.error)}</span>
              ) : null}
              <label className="decision-confirmation">
                <input
                  type="checkbox"
                  checked={includeComment}
                  onChange={(event) => setIncludeComment(event.currentTarget.checked)}
                />
                <span>Include the user comment in this Excel export (optional).</span>
              </label>
              <Button
                variant="primary"
                disabled={exportMutation.isPending}
                onClick={() => exportMutation.mutate()}
              >
                <Download size={15} aria-hidden="true" />
                {exportMutation.isPending ? 'Preparing…' : 'Export Excel'}
              </Button>
              {canMakeDecision && details?.current_revision_id ? (
                <div className="authorization-revoke">
                  <label className="review-field">
                    <span>Reason for revocation</span>
                    <input
                      value={revokeReason}
                      maxLength={1000}
                      onChange={(event) => setRevokeReason(event.currentTarget.value)}
                    />
                  </label>
                  {revokeMutation.isError ? <p className="form-error" role="alert">{errorMessage(revokeMutation.error)}</p> : null}
                  <Button
                    variant="danger"
                    disabled={!revokeReason.trim() || revokeMutation.isPending}
                    onClick={() => revokeMutation.mutate()}
                  >
                    {revokeMutation.isPending ? 'Revoking…' : 'Revoke authorization'}
                  </Button>
                </div>
              ) : null}
            </Card>
          ) : null}
        </div>

        <aside className="document-review-aside">
          <Card className="document-record-card">
            <div className="section-heading">
              <div>
                <h2>Document record</h2>
                <p>Submission details and authorization history.</p>
              </div>
              <ShieldCheck size={17} className="muted-icon" aria-hidden="true" />
            </div>
            <dl className="document-record-list">
              <div><dt>Organization</dt><dd>{details?.organization_name || '—'}{details?.organization_code ? ` (${details.organization_code})` : ''}</dd></div>
              <div><dt>Uploaded by</dt><dd>{details?.uploaded_by_name || '—'}</dd></div>
              <div><dt>Employee ID</dt><dd>{details?.uploaded_by_employee_id || '—'}</dd></div>
              <div><dt>Employee role</dt><dd>{details?.uploaded_by_role?.replaceAll('_', ' ') || '—'}</dd></div>
              <div><dt>Upload date</dt><dd>{details?.uploaded_at ? new Date(details.uploaded_at).toLocaleString() : '—'}</dd></div>
              <div><dt>User comments</dt><dd className="document-comment">{details?.user_comment || 'No comments provided.'}</dd></div>
            </dl>
            <div className="authorization-history">
              <strong>Authorization history</strong>
              {details?.authorization_history?.length ? details.authorization_history.map((record) => (
                <div key={record.authorization_id} className="authorization-history__item">
                  <span>
                    <strong>{record.status === 'authorized' ? 'Authorized' : 'Revoked'}</strong>
                    <small>{record.authorized_by_name} · {record.authorized_by_employee_id || '—'} · {record.authorized_by_role.replaceAll('_', ' ')}</small>
                    <small>{record.authorization_method.replaceAll('_', ' ')} · {new Date(record.authorized_at).toLocaleString()}</small>
                    {record.revoked_at ? <small>Revoked {new Date(record.revoked_at).toLocaleString()}{record.revocation_reason ? `: ${record.revocation_reason}` : ''}</small> : null}
                  </span>
                  <div className="authorization-history__images">
                    {record.signature_image ? <img src={record.signature_image} alt="Applied employee signature" /> : null}
                    {record.company_seal_image ? <img src={record.company_seal_image} alt="Applied company seal" /> : null}
                  </div>
                </div>
              )) : <p>No authorization actions have been recorded.</p>}
            </div>
          </Card>

          <Card
            className="source-document-card"
            id="review-source-document"
          >
            <div className="section-heading">
              <div>
                <h2>Source document</h2>
                <p>Preview is loaded only when requested.</p>
              </div>
              <FileText size={17} className="muted-icon" aria-hidden="true" />
            </div>
            <Button
              size="small"
              onClick={() => setPreviewOpen((open) => !open)}
            >
              <Eye size={14} aria-hidden="true" />
              {previewOpen ? 'Hide preview' : 'Show page preview'}
            </Button>
            {previewOpen ? (
              <div className="source-preview">
                {previewQuery.isPending ? (
                  <div className="chart-placeholder" aria-label="Loading PDF preview" />
                ) : previewQuery.isError ? (
                  <div className="inline-alert inline-alert--error" role="alert">
                    <span>{errorMessage(previewQuery.error)}</span>
                    <Button size="small" onClick={() => void previewQuery.refetch()}>
                      Retry
                    </Button>
                  </div>
                ) : previewUrl ? (
                  <>
                    <div className="preview-controls">
                      <button type="button" className="icon-button" aria-label="Previous page" disabled={previewPage <= 1} onClick={() => setPreviewPage((page) => Math.max(1, page - 1))}>
                        <ChevronLeft size={14} />
                      </button>
                      <span>Page {previewPage} of {previewQuery.data.pageCount}</span>
                      <button type="button" className="icon-button" aria-label="Next page" disabled={previewPage >= previewQuery.data.pageCount} onClick={() => setPreviewPage((page) => Math.min(previewQuery.data.pageCount, page + 1))}>
                        <ChevronRight size={14} />
                      </button>
                      <button type="button" className="icon-button" aria-label="Zoom out" onClick={() => setPreviewZoom((zoom) => Math.max(0.5, zoom - 0.1))}>
                        <ZoomOut size={14} />
                      </button>
                      <button type="button" className="icon-button" aria-label="Zoom in" onClick={() => setPreviewZoom((zoom) => Math.min(2, zoom + 0.1))}>
                        <ZoomIn size={14} />
                      </button>
                    </div>
                    <div className="preview-stage">
                      <img style={{ width: `${previewZoom * 100}%` }} src={previewUrl} alt={`Page ${previewPage} of the original purchase order`} />
                    </div>
                  </>
                ) : null}
              </div>
            ) : null}
          </Card>

          <Card className="review-guidance-card">
            <div className="section-heading">
              <h2>Review checklist</h2>
              <ShieldCheck size={17} className="muted-icon" aria-hidden="true" />
            </div>
            <ul>
              <li>Compare buyer, supplier and PO details with the source.</li>
              <li>Check each line quantity, unit price and amount.</li>
              <li>Resolve blocking totals and acknowledge warnings.</li>
            </ul>
            {statusData?.stage_timings ? (
              <p className="review-timings">
                Processing durations are measured by the local API and are not estimates.
              </p>
            ) : null}
          </Card>
        </aside>
      </div>
    </div>
  )
}

function ValidationPanel({ validation }: { validation: ValidationSummary }) {
  const tone =
    validation.status === 'blocked'
      ? 'error'
      : validation.status === 'needs_attention'
        ? 'warning'
        : 'success'
  return (
    <section className={`validation-panel validation-panel--${tone}`} aria-live="polite">
      <div className="validation-panel__heading">
        <strong>
          {validation.status === 'checks_passed'
            ? 'Validation passed'
            : validation.status === 'needs_attention'
              ? 'Review warnings'
              : 'Validation blocked'}
        </strong>
        <span>
          {validation.error_count} errors · {validation.warning_count} warnings · {validation.checks_passed} checks passed
        </span>
      </div>
      {validation.issues.length ? (
        <ul className="validation-issues">
          {validation.issues.map((issue, index) => (
            <li key={`${issue.field_name}-${issue.severity}-${index}`}>
              <span className={`validation-issue__severity validation-issue__severity--${issue.severity}`}>
                {issue.severity}
              </span>
              <span>
                <strong>{issue.field_name.replaceAll('_', ' ')}</strong>
                {' — '}
                {issue.explanation} {issue.suggested_action}
              </span>
            </li>
          ))}
        </ul>
      ) : null}
    </section>
  )
}
