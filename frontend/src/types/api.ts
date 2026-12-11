export interface DashboardSummary {
  documents_processed: number
  needs_review: number
  approved_documents: number
  rejected_documents: number
  average_ai_extraction_duration: number | null
  total_ai_extraction_duration: number | null
  correction_count: number
  documents_corrected: number
  time_saved_seconds: number | null
}

export interface AdminOrganization {
  organization_id: string
  company_name: string
  contact_email: string
  organization_code: string
  email_domains: string[]
  logo_url: string | null
  status: 'active' | 'disabled'
  created_at: string
  updated_at?: string
  user_count?: number
  document_count?: number
}

export interface AdminUser {
  user_id: string
  full_name: string
  email: string
  role: 'admin' | 'super_admin' | 'organization_admin' | 'manager' | 'officer' | 'client'
  organization_id: string | null
  organization_name?: string | null
  organization_code?: string | null
  employee_id: string | null
  department: string
  designation: string
  manager_user_id: string | null
  profile_image: string | null
  status: 'active' | 'disabled'
  must_change_password: boolean | number
  created_at: string
  last_login: string | null
  updated_at: string
}

export interface EmployeePerformance extends AdminUser {
  uploaded_document_count: number
  reviewed_document_count: number
  approved_document_count: number
  pending_task_count: number
  average_processing_duration: number | null
}

export interface AdminDocumentMetrics {
  documents_processed: number
  approved_documents: number
  pending_reviews: number
  rejected_documents: number
  average_ai_extraction_duration: number | null
  average_workflow_duration: number | null
  last_document_activity: string | null
  correction_count: number
  documents_corrected: number
  approval_completion_rate: number | null
}

export interface AdminBenchmarkMetrics extends BenchmarkSummary {
  failed_ai_attempt_count?: number
}

export interface AdminOverview {
  organizations: { total: number; active: number; disabled: number }
  clients: { total: number; active: number; disabled: number }
  documents: AdminDocumentMetrics
  benchmark: AdminBenchmarkMetrics
  processing_failures: number | null
  processing_failures_available: boolean
  processing_failure_scope: string
  processing_activity: Record<string, number>
  monthly_activity: Array<{ activity_month: string; documents_processed: number }>
  organization_comparison: OrganizationComparison[]
  recent_client_activity: AuditRecord[]
}

export interface OrganizationComparison {
  organization_id: string
  company_name: string
  organization_status: 'active' | 'disabled'
  documents_processed: number
  approved_documents: number
  pending_reviews: number
  rejected_documents: number
}

export interface AdminReports {
  documents: AdminDocumentMetrics
  monthly_activity: Array<{
    activity_month: string
    documents_processed: number
  }>
  organization_comparison: OrganizationComparison[]
  benchmark: AdminBenchmarkMetrics
  processing_activity: Record<string, number>
  business_impact: { available: boolean; reason?: string }
}

export type ProductivityPeriod = 'current_week' | 'previous_week' | 'custom'

export interface ProductivityReport {
  date_from: string
  date_to: string
  timezone: string
  documents_processed: number
  documents_approved: number
  pending_approval: number
  eligible_approved_documents: number
  measured_pair_count: number
  measured_data_available: boolean
  measured_manual_seconds: number | null
  measured_ai_assisted_seconds: number | null
  measured_hours_saved: number | null
  estimated_operational_hours_saved: number | null
  estimate_baseline_pair_count: number
  average_benchmark_saved_seconds: number | null
  time_reduction_percentage: number | null
  daily_hours_saved: Array<{
    date: string
    pair_count: number
    hours_saved: number | null
  }>
  weekly_historical_trend: Array<{
    week_start: string
    pair_count: number
    hours_saved: number | null
  }>
  assumptions: {
    measured_formula: string
    measured_pair_scope: string
    ai_assisted_duration: string
    estimate_formula: string
    estimate_limitation: string
    negative_savings: string
    approval_count: string
  }
}

export interface AuditRecord {
  audit_id: string
  user_id: string | null
  user_name: string | null
  user_role?: 'admin' | 'client' | null
  user_email: string | null
  organization_id: string | null
  organization_name: string | null
  action: string
  resource_type: string
  resource_id: string | null
  occurred_at: string
  result: string
}

export interface AdminProgress {
  organization: AdminOrganization
  selected_user: AdminUser | null
  assigned_users: AdminUser[]
  period: 'daily' | 'weekly' | 'monthly'
  date_from: string
  documents: AdminDocumentMetrics
  benchmark: AdminBenchmarkMetrics
  recent_activity: AuditRecord[]
  processing_activity: Record<string, number>
  document_attribution_available: boolean
  attribution_note: string
}

export interface ActivityRecord {
  activity_date: string
  documents_processed: number
}

export interface DocumentRecord {
  document_id: string
  organization_id?: string
  document_name: string
  purchase_order_number: string | null
  customer: string | null
  supplier_name: string | null
  currency: string | null
  processed_at: string | null
  status: string
  organization_name?: string | null
  organization_code?: string | null
  uploaded_by_name?: string | null
  uploaded_by_employee_id?: string | null
  uploaded_at?: string | null
  uploaded_by_role?: string | null
  reviewed_by_user_id?: string | null
  rejection_reason?: string | null
  authorization_status?: 'Pending Authorization' | 'Authorized' | 'Revoked' | string
  authorized_by_name?: string | null
  authorized_by_employee_id?: string | null
  grand_total: string | number | null
  revision_number?: number
  pdf_reading_duration?: number | null
  ai_extraction_duration?: number | null
  total_workflow_duration?: number | null
}

export interface DocumentPage {
  items: DocumentRecord[]
  page: number
  page_size: number
  total: number
  pages: number
}

export interface ReviewLineItem {
  item_number: string | null
  product_description: string | null
  quantity: string | null
  unit_of_measurement: string | null
  unit_price: string | null
  line_amount: string | null
}

export interface ReviewData {
  purchase_order_number: string | null
  purchase_order_date: string | null
  buyer_customer_name: string | null
  supplier_name: string | null
  currency: string | null
  delivery_date: string | null
  delivery_address: string | null
  payment_terms: string | null
  line_items: ReviewLineItem[]
  subtotal: string | null
  discount: string | null
  tax: string | null
  shipping_charges: string | null
  grand_total: string | null
}

export interface ValidationIssue {
  field_name: string
  severity: 'error' | 'warning' | 'info'
  explanation: string
  suggested_action: string
  extracted_value: string | null
  expected_value: string | null
  line_number: number | null
}

export interface ValidationSummary {
  status: 'blocked' | 'needs_attention' | 'checks_passed'
  checks_passed: number
  error_count: number
  warning_count: number
  issues: ValidationIssue[]
}

export interface ApprovalAnalysisFinding {
  code: string
  severity: 'blocking' | 'warning' | 'info'
  field_name: string | null
  line_number?: number | null
  message: string
  original_value?: unknown
  submitted_value?: unknown
  expected_value?: unknown
  evidence: Array<{
    field_name: string
    value: string
    page_number: number | null
    excerpt: string | null
  }>
  recommended_correction?: string | null
}

export interface ApprovalAnalysis {
  document_id: string
  revision_id: string
  recommendation:
    | 'recommend_approval'
    | 'request_correction'
    | 'recommend_rejection'
    | 'unable_to_verify'
  summary: string
  verified_fields: string[]
  unverified_fields: string[]
  blocking_errors: ApprovalAnalysisFinding[]
  warnings: ApprovalAnalysisFinding[]
  affected_fields: string[]
  source_document_values: Record<string, unknown>
  ai_candidate_values: Record<string, unknown>
  original_ai_extracted_values: Record<string, unknown>
  employee_submitted_values: Record<string, unknown>
  employee_comment: string
  manual_corrections: Array<Record<string, unknown>>
  previous_correction_requests: Array<Record<string, unknown>>
  expected_values: Record<string, unknown>
  source_evidence: Array<{
    field_name: string
    value: string
    page_number: number | null
    excerpt: string | null
  }>
  recommended_corrections: string[]
  employee_feedback_note: string | null
  processing_method: string
  analysis_duration_ms: number
  analyzed_at: string
  cache_hit: boolean
}

export interface DocumentActivity {
  event_type: string
  summary: string
  details: Record<string, unknown>
  occurred_at: string
}

export interface DocumentRevision {
  revision_id: string
  revision_number: number
  status: string
  reviewed_data: ReviewData
  validation_summary: ValidationSummary | null
}

export interface DocumentDetails {
  document_id: string
  document_name: string
  status: string
  purchase_order_number?: string | null
  current_revision_id: string | null
  revision_number: number
  parent_document_id: string | null
  current_revision: DocumentRevision | null
  original_ai_extraction: Record<string, unknown> | null
  latest_reviewed_data: Partial<ReviewData> | null
  user_comment?: string
  organization_name?: string | null
  organization_code?: string | null
  uploaded_by_name?: string | null
  uploaded_by_employee_id?: string | null
  uploaded_at?: string | null
  uploaded_by_role?: string | null
  reviewed_by_user_id?: string | null
  rejection_reason?: string | null
  authorization_status?: 'Pending Authorization' | 'Authorized' | 'Revoked' | string
  authorization_history?: DocumentAuthorization[]
  activities?: DocumentActivity[]
}

export interface DocumentAuthorization {
  authorization_id: string
  revision_id: string
  authorization_method: 'employee_signature' | 'company_seal' | 'signature_and_seal'
  status: 'authorized' | 'revoked'
  authorized_by_name: string
  authorized_by_employee_id: string | null
  authorized_by_role: string
  authorized_at: string
  revoked_at: string | null
  revoked_by_name: string | null
  revocation_reason: string | null
  signature_image: string | null
  company_seal_image: string | null
}

export interface DocumentAuthorizationContext {
  purchase_order_number: string | null
  organization_id: string
  organization_name: string | null
  organization_code: string | null
  uploaded_by_name: string | null
  uploaded_by_employee_id: string | null
  uploaded_by_role: string | null
  user_comment: string
  submitted_at: string | null
  authorization_status: string
  current_signature: string | null
  company_seal: string | null
  authorization: {
    authorization_id: string
    status: 'authorized' | 'revoked'
    revision_id: string
    authorization_method: string
    authorized_by_name: string
    authorized_at: string
  } | null
}

export interface DuplicateCandidate {
  document_id: string | null
  match_type: 'file' | 'purchase_order'
  purchase_order_number: string | null
  buyer_customer_name: string | null
}

export interface DocumentProcessingStatus {
  document_id: string
  document_name: string
  status: string
  stage: string
  elapsed_seconds?: number
  stage_timings?: Record<string, number>
  error?: string | null
  is_scanned?: boolean
  user_comment?: string
  model?: string | null
  completed_stages?: Array<string | { stage: string; duration_seconds?: number }>
  duplicate_candidate?: DuplicateCandidate | null
  extraction_data?: Record<string, unknown> | null
  reviewed_data?: Partial<ReviewData> | null
  validation?: ValidationSummary | null
  document?: DocumentDetails | null
}

export interface UploadedDocument {
  document_id: string
  document_name: string
  status: string
  stage: string
  page_count: number
  file_size_bytes: number
  pdf_reading_duration: number
  completed_stages: Array<string | { stage: string; duration_seconds?: number }>
}

export interface ProcessDocumentResponse {
  document_id: string
  status: string
  stage: string
  processing_started: boolean
  already_processing: boolean
  already_processed: boolean
}

export interface BenchmarkSummary {
  manual_run_count: number
  ai_run_count: number
  paired_run_count: number
  average_manual_seconds: number | null
  average_ai_end_to_end_seconds: number | null
  average_time_saved_seconds: number | null
  average_time_saved_percent: number | null
  raw_accuracy: number | null
  raw_accuracy_denominator: number
  final_accuracy: number | null
  final_accuracy_denominator: number
  pairs?: BenchmarkPair[]
  pairings?: BenchmarkPairing[]
}

export interface BenchmarkPair {
  pair_id: string
  sample_document_reference: string
  manual_run_id: string
  ai_run_id: string
  manual_duration_seconds: number
  ai_duration_seconds: number
  saved_seconds: number
  saved_percent: number
}

export interface BenchmarkPairing {
  pair_id?: string
  manual_run_id?: string
  ai_run_id?: string
  sample_document_reference?: string
  output_requirements_confirmed?: boolean
}

export interface BenchmarkSample {
  sample_document_reference: string
  pdf_available: boolean
}

export interface BenchmarkRun {
  run_id: string
  sample_document_reference: string
  processing_method: 'manual' | 'ai_assisted' | string
  status: string
  manual_entry_duration_seconds?: number | null
  total_end_to_end_duration_seconds?: number | null
  pair_id?: string | null
}

export interface ProjectionResult {
  available: boolean
  reason?: string
  paired_run_count: number
  basis?: string
  average_time_saved_seconds?: number
  assumptions?: {
    documents_per_day: number
    working_days_per_month: number
    employee_hourly_cost_inr: number
  }
  projection: {
    daily_hours_saved: number
    monthly_hours_saved: number
    annual_hours_saved: number
    monthly_staff_time_value_inr: number
  } | null
}

export interface CorrectionRecord {
  correction_id: string
  field_name: string
  original_value: unknown
  corrected_value: unknown
  line_index: number | null
  corrected_at: string | null
}

export interface SystemStatus {
  application: {
    available: boolean
  }
  database: {
    available: boolean
    error: string | null
  }
  ollama: {
    connected: boolean
    model_available: boolean
    model_loaded: boolean
    model_name: string
    message: string
    inference_in_progress: boolean
  }
  memory: {
    available_bytes: number
    minimum_recommended_bytes: number
    sufficient_for_inference: boolean
    assessment: string
  }
  processing: {
    timeout_seconds: number
    timeout_configuration_error: string | null
    job_status_counts?: Record<string, number>
  }
}

export interface BackendHealth {
  status: string
  application: string
  database: string
}

export interface CopilotStatus {
  online: boolean
  status: 'Online' | 'Offline'
  model_name: string
  ollama_available: boolean
  memory_sufficient: boolean | null
}

export interface CopilotNavigation {
  label: string
  path: string
}

export interface CopilotResponse {
  intent: string
  answer: string
  data: Record<string, unknown>
  navigation: CopilotNavigation[]
  ai_used: boolean
}

export interface GeminiBackupStatus {
  primary_provider: 'Local Qwen'
  backup_provider: 'Gemini'
  enabled: boolean
  configured: boolean
  model: string | null
  connection_status: 'not_configured' | 'not_tested'
}

export interface OrganizationExternalAIStatus {
  organization_enabled: boolean
  backup_enabled: boolean
  can_authorize_document: boolean
}
