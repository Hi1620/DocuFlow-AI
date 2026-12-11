import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, FileText, FileUp, Replace, ShieldCheck, Trash2, UploadCloud } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { ApiError, api } from '../api/client'
import { useAuth } from '../auth/context'
import { AiDocumentAnalysis } from '../components/common/AiDocumentAnalysis'
import { PageHeader } from '../components/common/PageHeader'
import { Button } from '../components/ui/button'
import { Card } from '../components/ui/card'
import { errorMessage } from '../lib/format'

const MAX_FILE_SIZE = 20 * 1024 * 1024

function existingDocumentId(error: unknown) {
  if (!(error instanceof ApiError) || error.status !== 409) return null
  const detail = error.payload?.detail
  return typeof detail === 'object' ? detail.existing_document_id ?? null : null
}

function uploadErrorCode(error: unknown) {
  if (!(error instanceof ApiError)) return null
  const detail = error.payload?.detail
  return typeof detail === 'object' ? detail.code ?? null : null
}

export function NewDocumentPage() {
  const [file, setFile] = useState<File | null>(null)
  const [userComment, setUserComment] = useState('')
  const [externalProcessingAuthorized, setExternalProcessingAuthorized] = useState(false)
  const [fileError, setFileError] = useState<string | null>(null)
  const [unsupportedReason, setUnsupportedReason] = useState<string | null>(null)
  const [dragging, setDragging] = useState(false)
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { user } = useAuth()
  const externalAI = useQuery({
    queryKey: ['organization-external-ai'],
    queryFn: api.organization.externalAIStatus,
    enabled: Boolean(user?.organization_id),
  })
  const uploadMutation = useMutation({
    mutationFn: ({
      selectedFile,
      comment,
      externalAuthorized,
    }: {
      selectedFile: File
      comment: string
      externalAuthorized: boolean
    }) => api.uploadDocument(selectedFile, comment, undefined, externalAuthorized),
    onSuccess: async (uploaded) => {
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['documents'] }),
        queryClient.invalidateQueries({ queryKey: ['dashboard-summary'] }),
        queryClient.invalidateQueries({ queryKey: ['dashboard-activity'] }),
        queryClient.invalidateQueries({ queryKey: ['recent-documents'] }),
      ])
      navigate(`/documents/${uploaded.document_id}`)
    },
  })

  function selectFile(selectedFile: File | null) {
    setFileError(null)
    setUnsupportedReason(null)
    setExternalProcessingAuthorized(false)
    uploadMutation.reset()
    if (!selectedFile) {
      setFile(null)
      return
    }
    if (!selectedFile.name.toLowerCase().endsWith('.pdf')) {
      setFile(null)
      const message = 'Choose a PDF purchase order.'
      setFileError(message)
      setUnsupportedReason(message)
      return
    }
    if (selectedFile.size > MAX_FILE_SIZE) {
      setFile(null)
      setFileError('PDF files must not exceed 20 MB.')
      return
    }
    if (!selectedFile.size) {
      setFile(null)
      const message = 'The selected PDF is empty.'
      setFileError(message)
      setUnsupportedReason(message)
      return
    }
    setFile(selectedFile)
  }

  const duplicateId = existingDocumentId(uploadMutation.error)
  const uploadCode = uploadErrorCode(uploadMutation.error)
  const apiUnsupportedReason =
    uploadMutation.isError &&
    ['unsupported_file_type', 'invalid_pdf', 'empty_file'].includes(uploadCode ?? '')
      ? errorMessage(uploadMutation.error)
      : null
  const analysisUnsupportedReason = unsupportedReason ?? apiUnsupportedReason
  const currentStep = uploadMutation.isPending ? 2 : file ? 1 : 0

  return (
    <div className="page-content">
      <PageHeader
        title="New document"
        description="Upload a purchase order to your local workspace."
      />

      <Card className="upload-card">
        <ol className="upload-stepper" aria-label="Upload progress">
          <li className={currentStep >= 0 ? 'is-current' : ''}>Select PDF</li>
          <li className={currentStep >= 1 ? 'is-current' : ''}>Upload file</li>
          <li className={currentStep >= 2 ? 'is-current' : ''}>Process document</li>
        </ol>

        <label
          className={`dropzone${dragging ? ' dropzone--active' : ''}`}
          onDragEnter={(event) => { event.preventDefault(); setDragging(true) }}
          onDragOver={(event) => event.preventDefault()}
          onDragLeave={() => setDragging(false)}
          onDrop={(event) => {
            event.preventDefault()
            setDragging(false)
            selectFile(event.dataTransfer.files?.[0] ?? null)
          }}
        >
          <UploadCloud size={24} aria-hidden="true" />
          <strong>{file ? 'Drop a replacement PDF' : 'Drop a purchase order PDF here'}</strong>
          <span>PDF only · maximum 20 MB</span>
          <span className="button button--secondary">
            <FileUp size={15} aria-hidden="true" />
            Browse files
          </span>
          <input
            id="purchase-order-file"
            type="file"
            accept=".pdf,application/pdf"
            aria-describedby="upload-guidance"
            disabled={uploadMutation.isPending}
            onChange={(event) => selectFile(event.currentTarget.files?.[0] ?? null)}
          />
        </label>

        {file ? (
          <div className="upload-selected-file">
            <FileText size={17} aria-hidden="true" />
            <span>{file.name}</span>
            <small>{(file.size / (1024 * 1024)).toFixed(2)} MB</small>
            <label className="icon-button" htmlFor="purchase-order-file" title="Replace file">
              <Replace size={15} aria-hidden="true" />
              <span className="visually-hidden">Replace file</span>
            </label>
            <button
              type="button"
              className="icon-button"
              title="Remove file"
              onClick={() => selectFile(null)}
            >
              <Trash2 size={15} aria-hidden="true" />
              <span className="visually-hidden">Remove file</span>
            </button>
          </div>
        ) : null}

        <p id="upload-guidance" className="upload-guidance">
          Upload starts local processing automatically. You can follow extraction
          progress and review the results on the next screen.
        </p>

        <label className="review-field upload-comment-field" htmlFor="user-comment">
          <span>User comments <small>(optional)</small></span>
          <textarea
            id="user-comment"
            value={userComment}
            maxLength={1000}
            rows={4}
            placeholder="Enter additional information or instructions related to this purchase order..."
            disabled={uploadMutation.isPending}
            onChange={(event) => setUserComment(event.currentTarget.value)}
          />
          <span className="field-hint" aria-live="polite">{userComment.length}/1000 characters</span>
        </label>

        {externalAI.data?.can_authorize_document ? (
          <label className="external-ai-consent">
            <input
              type="checkbox"
              checked={externalProcessingAuthorized}
              disabled={uploadMutation.isPending}
              onChange={(event) =>
                setExternalProcessingAuthorized(event.currentTarget.checked)
              }
            />
            <span>
              Authorize Gemini emergency backup for this document only if local
              extraction fails. Only filtered purchase-order text may be sent.
              Google’s free tier may use submitted content to improve its
              products. Local processing remains the default.
            </span>
          </label>
        ) : null}

        {fileError ? (
          <div className="inline-alert inline-alert--warning" role="alert">
            <AlertTriangle size={15} aria-hidden="true" />
            <span>{fileError}</span>
          </div>
        ) : null}

        {uploadMutation.isError ? (
          duplicateId ? null : analysisUnsupportedReason ? null : (
            <div className="inline-alert inline-alert--error" role="alert">
              <span>{errorMessage(uploadMutation.error)}</span>
            </div>
          )
        ) : null}

        {analysisUnsupportedReason || duplicateId ? (
          <AiDocumentAnalysis
            status={duplicateId ? 'duplicate' : 'unsupported'}
            unsupportedReason={analysisUnsupportedReason}
            duplicateDocumentId={duplicateId}
          />
        ) : null}

        <div className="upload-card__footer">
          <span className="upload-local-note">
            <ShieldCheck size={15} aria-hidden="true" />
            Local API · no external document service
          </span>
          <Button
            variant="primary"
            disabled={!file || uploadMutation.isPending}
            onClick={() => file && uploadMutation.mutate({
              selectedFile: file,
              comment: userComment,
              externalAuthorized: externalProcessingAuthorized,
            })}
          >
            <FileUp size={15} aria-hidden="true" />
            {uploadMutation.isPending ? 'Uploading…' : 'Upload document'}
          </Button>
        </div>
      </Card>
    </div>
  )
}
