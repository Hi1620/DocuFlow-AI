import { Bot, Eye, RefreshCw, ShieldCheck } from 'lucide-react'
import { useState } from 'react'
import { Button } from '../ui/button'
import { Card } from '../ui/card'
import type { ApprovalAnalysis } from '../../types/api'

const RECOMMENDATION_LABELS: Record<ApprovalAnalysis['recommendation'], string> = {
  recommend_approval: 'Approval recommended · human action required',
  request_correction: 'Correction required',
  recommend_rejection: 'Rejection recommended',
  unable_to_verify: 'Unable to verify',
}

function displayValue(value: unknown): string {
  if (value == null || value === '') return 'Not provided'
  if (typeof value === 'string') return value
  if (typeof value === 'number' || typeof value === 'boolean') return String(value)
  return JSON.stringify(value) ?? String(value)
}

export interface ManagerApprovalAssistantProps {
  analysis?: ApprovalAnalysis
  pending: boolean
  error?: string | null
  disabled?: boolean
  onAnalyze: () => void
  onViewSource: () => void
  onApplyNote: (note: string, action: 'correction' | 'rejection') => void
  onProceedToAuthorization: () => void
  onEditField: (fieldName: string, lineNumber?: number | null) => void
}

export function ManagerApprovalAssistant({
  analysis,
  pending,
  error,
  disabled = false,
  onAnalyze,
  onViewSource,
  onApplyNote,
  onProceedToAuthorization,
  onEditField,
}: ManagerApprovalAssistantProps) {
  const employeeFeedbackNote = analysis?.employee_feedback_note
  const [copyStatus, setCopyStatus] = useState('')

  async function copyNote(note: string) {
    try {
      await navigator.clipboard.writeText(note)
      setCopyStatus('Note copied.')
    } catch {
      setCopyStatus('Clipboard access is unavailable. You can apply the note and edit it below.')
    }
  }

  return (
    <Card className="ai-analysis-card">
      <header className="ai-analysis-card__heading">
        <div className="ai-analysis-card__icon" aria-hidden="true">
          <Bot size={17} />
        </div>
        <div>
          <p className="eyebrow">Human approval support</p>
          <h2>AI Approval Assistant</h2>
        </div>
        {analysis ? (
          <span
            className={`ai-analysis-card__status ai-analysis-card__status--${analysis.recommendation}`}
          >
            {RECOMMENDATION_LABELS[analysis.recommendation]}
          </span>
        ) : null}
      </header>

      {analysis ? (
        <>
          <div className="ai-analysis-card__summary">
            <strong>Evidence-based recommendation</strong>
            <p>{analysis.summary}</p>
          </div>
          <p className="ai-analysis-card__human-note">
            This is advisory only. It does not approve, reject, or change any document values.
            Confirm the source and make the final decision using the separate review controls.
            {analysis.cache_hit ? ' Showing the saved analysis for this revision.' : ''}
          </p>
          {analysis.employee_comment ? (
            <div className="ai-analysis-card__summary">
              <strong>Employee comment considered as context</strong>
              <p>{analysis.employee_comment}</p>
            </div>
          ) : null}

          {analysis.blocking_errors.length ? (
            <div className="ai-analysis-card__section">
              <h3>Blocking findings</h3>
              <ul className="ai-analysis-card__issues">
                {analysis.blocking_errors.map((finding, index) => (
                  <li
                    className="ai-analysis-card__issue"
                    key={`${finding.code}-${finding.field_name ?? 'document'}-${index}`}
                  >
                    <div className="ai-analysis-card__issue-heading">
                      <strong>
                        {finding.field_name?.replaceAll('_', ' ') ?? 'Document'}
                        {finding.line_number
                          ? ` · line ${finding.line_number}`
                          : ''}
                      </strong>
                      <span className="ai-analysis-card__severity ai-analysis-card__severity--error">
                        blocking
                      </span>
                    </div>
                    <p>{finding.message}</p>
                    {finding.original_value != null ||
                    finding.submitted_value != null ||
                    finding.expected_value != null ? (
                      <p className="ai-analysis-card__values">
                        Original: {displayValue(finding.original_value)} · Submitted:{' '}
                        {displayValue(finding.submitted_value)} · Source value:{' '}
                        {displayValue(finding.expected_value)}
                      </p>
                    ) : null}
                    {finding.evidence.map((item, evidenceIndex) => (
                      <p
                        className="ai-analysis-card__values"
                        key={`${item.field_name}-${evidenceIndex}`}
                      >
                        Source{item.page_number ? ` · page ${item.page_number}` : ''}:{' '}
                        {item.excerpt ?? item.value}
                      </p>
                    ))}
                    {finding.recommended_correction ? (
                      <p className="ai-analysis-card__action">
                        {finding.recommended_correction}
                      </p>
                    ) : null}
                    {finding.field_name &&
                    !['document', 'document_type', 'line_items'].includes(
                      finding.field_name,
                    ) ? (
                      <Button
                        size="small"
                        onClick={() => {
                          const fieldName = finding.field_name
                          if (fieldName) {
                            onEditField(fieldName, finding.line_number)
                          }
                        }}
                      >
                        Edit or verify field
                      </Button>
                    ) : null}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {analysis.warnings.length ? (
            <details className="ai-analysis-card__details">
              <summary>Warnings and review notes ({analysis.warnings.length})</summary>
              <ul className="ai-analysis-card__issues">
                {analysis.warnings.map((finding, index) => (
                  <li
                    className="ai-analysis-card__issue"
                    key={`${finding.code}-${finding.field_name ?? 'document'}-${index}`}
                  >
                    <strong>
                      {finding.field_name?.replaceAll('_', ' ') ?? 'Review note'}
                    </strong>
                    <p>{finding.message}</p>
                    {finding.original_value != null ||
                    finding.submitted_value != null ||
                    finding.expected_value != null ? (
                      <p className="ai-analysis-card__values">
                        Original: {displayValue(finding.original_value)} · Submitted:{' '}
                        {displayValue(finding.submitted_value)} · Source value:{' '}
                        {displayValue(finding.expected_value)}
                      </p>
                    ) : null}
                    {finding.recommended_correction ? (
                      <p className="ai-analysis-card__action">
                        {finding.recommended_correction}
                      </p>
                    ) : null}
                  </li>
                ))}
              </ul>
            </details>
          ) : null}

          <details className="ai-analysis-card__details">
            <summary>
              Verification detail ({analysis.verified_fields.length} verified ·{' '}
              {analysis.unverified_fields.length} unverified)
            </summary>
            <dl>
              <div>
                <dt>Processing method</dt>
                <dd>{analysis.processing_method}</dd>
              </div>
              <div>
                <dt>Analysis duration</dt>
                <dd>{analysis.analysis_duration_ms} ms</dd>
              </div>
              <div>
                <dt>Verified source fields</dt>
                <dd>{analysis.verified_fields.join(', ') || 'None'}</dd>
              </div>
              <div>
                <dt>Fields requiring verification</dt>
                <dd>{analysis.unverified_fields.join(', ') || 'None'}</dd>
              </div>
              <div>
                <dt>Source document values</dt>
                <dd>{displayValue(analysis.source_document_values)}</dd>
              </div>
              <div>
                <dt>AI suggestions (unverified)</dt>
                <dd>
                  {Object.keys(analysis.ai_candidate_values).length
                    ? displayValue(analysis.ai_candidate_values)
                    : 'No additional AI suggestions'}
                </dd>
              </div>
              <div>
                <dt>Original AI extraction</dt>
                <dd>{displayValue(analysis.original_ai_extracted_values)}</dd>
              </div>
              <div>
                <dt>Employee-submitted values</dt>
                <dd>{displayValue(analysis.employee_submitted_values)}</dd>
              </div>
              <div>
                <dt>Manual correction history</dt>
                <dd>{displayValue(analysis.manual_corrections)}</dd>
              </div>
              <div>
                <dt>Previous correction requests</dt>
                <dd>{displayValue(analysis.previous_correction_requests)}</dd>
              </div>
            </dl>
          </details>
        </>
      ) : (
        <div className="ai-analysis-card__summary">
          <strong>Review supporting evidence</strong>
          <p>
            Compare the saved human review with source text, deterministic extraction,
            validation results and organization-scoped duplicate records.
          </p>
        </div>
      )}

      {error ? (
        <div className="inline-alert inline-alert--error" role="alert">
          {error}
        </div>
      ) : null}

      <div className="ai-analysis-card__actions">
        <Button
          variant="primary"
          size="small"
          disabled={disabled || pending}
          onClick={onAnalyze}
        >
          <RefreshCw size={14} aria-hidden="true" />
          {pending ? 'Analyzing…' : 'Review with AI'}
        </Button>
        {analysis ? (
          <Button size="small" onClick={onViewSource}>
            <Eye size={14} aria-hidden="true" />
            View source
          </Button>
        ) : null}
        {employeeFeedbackNote ? (
          <Button size="small" onClick={() => void copyNote(employeeFeedbackNote)}>
            Copy Note
          </Button>
        ) : null}
        {employeeFeedbackNote ? (
          <Button
            size="small"
            onClick={() =>
              onApplyNote(
                employeeFeedbackNote,
                analysis?.recommendation === 'recommend_rejection'
                  ? 'rejection'
                  : 'correction',
              )
            }
          >
            <ShieldCheck size={14} aria-hidden="true" />
            Apply AI Note
          </Button>
        ) : null}
        {analysis?.recommendation === 'recommend_approval' ? (
          <Button size="small" onClick={onProceedToAuthorization}>
            Proceed to authorization
          </Button>
        ) : null}
      </div>
      {copyStatus ? (
        <p className="ai-analysis-card__human-note" role="status">
          {copyStatus}
        </p>
      ) : null}
    </Card>
  )
}
