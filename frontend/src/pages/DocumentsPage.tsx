import { useQuery } from '@tanstack/react-query'
import { Files, RotateCcw, Search, SlidersHorizontal } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import { useAuth } from '../auth/context'
import { EmptyState } from '../components/common/EmptyState'
import { PageHeader } from '../components/common/PageHeader'
import { StatusBadge } from '../components/common/StatusBadge'
import { Button } from '../components/ui/button'
import { Card } from '../components/ui/card'
import { useDebouncedValue } from '../hooks/useDebouncedValue'
import { errorMessage, formatCount, formatDate } from '../lib/format'

const PAGE_SIZE = 10

export function DocumentsPage() {
  const [searchParams] = useSearchParams()
  const { user } = useAuth()
  const isAdmin = user?.role === 'admin' || user?.role === 'super_admin'
  const [search, setSearch] = useState(() => searchParams.get('search') ?? '')
  const [status, setStatus] = useState(() => searchParams.get('status') ?? '')
  const [organizationId, setOrganizationId] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [sortBy, setSortBy] = useState<
    'processed_at' | 'purchase_order_number' | 'customer' | 'supplier_name' | 'status'
  >('processed_at')
  const [order, setOrder] = useState<'asc' | 'desc'>('desc')
  const [page, setPage] = useState(1)
  const debouncedSearch = useDebouncedValue(search.trim(), 300)
  const invalidDateRange = Boolean(dateFrom && dateTo && dateFrom > dateTo)
  const organizationsQuery = useQuery({
    queryKey: ['admin-organizations'],
    queryFn: api.admin.organizations,
    enabled: isAdmin,
    staleTime: 30_000,
  })

  useEffect(() => {
    const nextSearch = searchParams.get('search')
    const nextStatus = searchParams.get('status')
    if (nextSearch !== null) setSearch(nextSearch)
    if (nextStatus !== null) setStatus(nextStatus)
  }, [searchParams])

  const documentsQuery = useQuery({
    queryKey: [
      'documents',
      debouncedSearch,
      status,
      dateFrom,
      dateTo,
      sortBy,
      order,
      page,
      organizationId,
    ],
    queryFn: ({ signal }) =>
      api.documents(
        {
          search: debouncedSearch || undefined,
          status: status || undefined,
          dateFrom: dateFrom || undefined,
          dateTo: dateTo || undefined,
          sortBy,
          order,
          page,
          pageSize: PAGE_SIZE,
          organizationId: isAdmin ? organizationId || undefined : undefined,
        },
        signal,
      ),
    enabled: !invalidDateRange,
    staleTime: 20_000,
  })

  function resetFilters() {
    setSearch('')
    setStatus('')
    setDateFrom('')
    setDateTo('')
    setOrganizationId('')
    setSortBy('processed_at')
    setOrder('desc')
    setPage(1)
  }

  return (
    <div className="page-content">
      <PageHeader
        title="All documents"
        description={isAdmin
          ? 'Monitor purchase orders across client organizations.'
          : 'Search and review saved purchase order records.'}
      />

      <Card className="documents-card">
        <div className="document-toolbar">
          <div className="document-toolbar__intro">
            <div className="section-heading__icon" aria-hidden="true">
              <Files size={17} />
            </div>
            <div>
              <strong>Document history</strong>
              <span>
                {documentsQuery.data
                  ? `${formatCount(documentsQuery.data.total)} records`
                  : 'Operational records'}
              </span>
            </div>
          </div>
          <Button size="small" onClick={resetFilters}>
            <RotateCcw size={14} aria-hidden="true" />
            Reset filters
          </Button>
        </div>

        <div className={`filter-grid${isAdmin ? ' filter-grid--admin-documents' : ''}`}>
          {isAdmin ? (
            <label className="field-control">
              <span>Organization</span>
              <select
                value={organizationId}
                onChange={(event) => {
                  setOrganizationId(event.target.value)
                  setPage(1)
                }}
              >
                <option value="">All organizations</option>
                {(organizationsQuery.data ?? []).map((organization) => (
                  <option key={organization.organization_id} value={organization.organization_id}>
                    {organization.company_name}
                  </option>
                ))}
              </select>
            </label>
          ) : null}
          <label className="field-control field-control--search">
            <span>Search</span>
            <span className="input-with-icon">
              <Search size={15} aria-hidden="true" />
              <input
                type="search"
                placeholder="PO number, buyer or supplier"
                value={search}
                onChange={(event) => {
                  setSearch(event.target.value)
                  setPage(1)
                }}
              />
            </span>
          </label>
          <label className="field-control">
            <span>Status</span>
            <select
              value={status}
              onChange={(event) => {
                setStatus(event.target.value)
                setPage(1)
              }}
            >
              <option value="">All statuses</option>
              <option value="Approved">Approved</option>
              <option value="Needs Review">Needs review</option>
              <option value="Awaiting Approval">Awaiting approval</option>
              <option value="Correction Required">Correction required</option>
              <option value="Rejected">Rejected</option>
            </select>
          </label>
          <label className="field-control">
            <span>Date from</span>
            <input
              type="date"
              value={dateFrom}
              onChange={(event) => {
                setDateFrom(event.target.value)
                setPage(1)
              }}
            />
          </label>
          <label className="field-control">
            <span>Date to</span>
            <input
              type="date"
              value={dateTo}
              onChange={(event) => {
                setDateTo(event.target.value)
                setPage(1)
              }}
            />
          </label>
          <label className="field-control">
            <span>Sort by</span>
            <select
              value={sortBy}
              onChange={(event) => {
                setSortBy(
                  event.target.value as
                    | 'processed_at'
                    | 'purchase_order_number'
                    | 'customer'
                    | 'supplier_name'
                    | 'status',
                )
                setPage(1)
              }}
            >
              <option value="processed_at">Processed date</option>
              <option value="purchase_order_number">PO number</option>
              <option value="customer">Buyer</option>
              <option value="supplier_name">Supplier</option>
              <option value="status">Status</option>
            </select>
          </label>
          <label className="field-control">
            <span>Order</span>
            <select
              value={order}
              onChange={(event) => {
                setOrder(event.target.value as 'asc' | 'desc')
                setPage(1)
              }}
            >
              <option value="desc">Newest first</option>
              <option value="asc">Oldest first</option>
            </select>
          </label>
        </div>

        {invalidDateRange ? (
          <div className="inline-alert inline-alert--warning" role="alert">
            The start date must be on or before the end date.
          </div>
        ) : null}

        {documentsQuery.isPending && !invalidDateRange ? (
          <div className="table-skeleton" aria-label="Loading documents">
            <span />
            <span />
            <span />
          </div>
        ) : documentsQuery.isError ? (
          <div className="query-error" role="alert">
            <p>{errorMessage(documentsQuery.error)}</p>
            <Button size="small" onClick={() => void documentsQuery.refetch()}>
              <RotateCcw size={14} aria-hidden="true" /> Retry
            </Button>
          </div>
        ) : !documentsQuery.data?.items.length ? (
          <EmptyState
            title="No documents match these filters"
            description="Try a different search term or clear some filters."
            icon={<SlidersHorizontal size={18} />}
          />
        ) : (
          <>
            <div className="table-wrap">
              <table className="business-table">
                <thead>
                  <tr>
                    <th scope="col">Purchase order ID</th>
                    <th scope="col">Organization</th>
                    <th scope="col">Uploaded by</th>
                    <th scope="col">Document status</th>
                    <th scope="col">Authorization status</th>
                    <th scope="col">Authorized by</th>
                    <th scope="col">Upload date</th>
                    <th scope="col">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {documentsQuery.data.items.map((document) => (
                    <tr key={document.document_id}>
                      <td>
                        <span className="table-primary">{document.purchase_order_number || '—'}</span>
                        <span className="table-secondary">{document.document_name}</span>
                      </td>
                      <td>{document.organization_name || '—'}{document.organization_code ? ` (${document.organization_code})` : ''}</td>
                      <td>
                        {document.uploaded_by_name || '—'}
                        {document.uploaded_by_employee_id ? <span className="table-secondary">{document.uploaded_by_employee_id}</span> : null}
                      </td>
                      <td>
                        <StatusBadge status={document.status} />
                      </td>
                      <td><StatusBadge status={document.authorization_status || 'Pending Authorization'} /></td>
                      <td>
                        {document.authorized_by_name || '—'}
                        {document.authorized_by_employee_id ? <span className="table-secondary">{document.authorized_by_employee_id}</span> : null}
                      </td>
                      <td>{formatDate(document.uploaded_at || document.processed_at)}</td>
                      <td>
                        <Link className="button button--secondary button--small" to={`/documents/${document.document_id}`}>
                          View Document
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="pagination">
              <span>
                Page {documentsQuery.data.page} of {Math.max(documentsQuery.data.pages, 1)}
                {' · '}
                {formatCount(documentsQuery.data.total)} total
              </span>
              <div>
                <Button
                  size="small"
                  disabled={documentsQuery.data.page <= 1}
                  onClick={() => setPage((current) => Math.max(1, current - 1))}
                >
                  Previous
                </Button>
                <Button
                  size="small"
                  disabled={
                    documentsQuery.data.pages === 0 ||
                    documentsQuery.data.page >= documentsQuery.data.pages
                  }
                  onClick={() => setPage((current) => current + 1)}
                >
                  Next
                </Button>
              </div>
            </div>
          </>
        )}
      </Card>
    </div>
  )
}
