import { lazy, Suspense, type ReactNode } from 'react'
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { AuthProvider } from './auth/AuthContext'
import { useAuth } from './auth/context'
import { AppShell } from './components/layout/AppShell'
import { LoginPage } from './pages/LoginPage'

const DashboardPage = lazy(() =>
  import('./features/dashboard/DashboardPage').then((module) => ({
    default: module.DashboardPage,
  })),
)
const NewDocumentPage = lazy(() =>
  import('./pages/NewDocumentPage').then((module) => ({
    default: module.NewDocumentPage,
  })),
)
const DocumentsPage = lazy(() =>
  import('./pages/DocumentsPage').then((module) => ({
    default: module.DocumentsPage,
  })),
)
const DocumentReviewPage = lazy(() =>
  import('./pages/DocumentReviewPage').then((module) => ({
    default: module.DocumentReviewPage,
  })),
)
const AnalyticsPage = lazy(() =>
  import('./pages/AnalyticsPage').then((module) => ({
    default: module.AnalyticsPage,
  })),
)
const HelpPage = lazy(() =>
  import('./pages/HelpPage').then((module) => ({
    default: module.HelpPage,
  })),
)
const AdminUsersPage = lazy(() =>
  import('./pages/AdminClientManagementPage').then((module) => ({ default: module.AdminUsersPage })),
)
const EmployeeDirectoryPage = lazy(() =>
  import('./pages/AdminClientManagementPage').then((module) => ({ default: module.EmployeeDirectoryPage })),
)
const AdminOverviewPage = lazy(() =>
  import('./pages/AdminAnalyticsPages').then((module) => ({ default: module.AdminOverviewPage })),
)
const OrganizationAdminDashboardPage = lazy(() =>
  import('./pages/AdminAnalyticsPages').then((module) => ({ default: module.OrganizationAdminDashboardPage })),
)
const AdminProgressPage = lazy(() =>
  import('./pages/AdminAnalyticsPages').then((module) => ({ default: module.AdminProgressPage })),
)
const AdminReportsPage = lazy(() =>
  import('./pages/AdminAnalyticsPages').then((module) => ({ default: module.AdminReportsPage })),
)
const AdminOrganizationsPage = lazy(() =>
  import('./pages/AdminPages').then((module) => ({ default: module.AdminOrganizationsPage })),
)
const AdminAuditPage = lazy(() =>
  import('./pages/AdminPages').then((module) => ({ default: module.AdminAuditPage })),
)
const AdminSystemPage = lazy(() =>
  import('./pages/AdminPages').then((module) => ({ default: module.AdminSystemPage })),
)
const ClientProfilePage = lazy(() =>
  import('./pages/AdminPages').then((module) => ({ default: module.ClientProfilePage })),
)
const ForcePasswordChangePage = lazy(() =>
  import('./pages/AdminPages').then((module) => ({ default: module.ForcePasswordChangePage })),
)

function RouteLoading() {
  return (
    <div className="route-loading" role="status" aria-live="polite">
      Loading workspace page…
    </div>
  )
}

function NotFoundPage() {
  return (
    <div className="page-content">
      <div className="not-found">
        <span>404</span>
        <h1>Page not found</h1>
        <p>The requested workspace page does not exist.</p>
        <a className="button button--primary" href="/">
          Return to overview
        </a>
      </div>
    </div>
  )
}

function UnauthorizedPage() {
  const location = useLocation()
  const requestedPath = (location.state as { from?: string } | null)?.from
  const description = requestedPath === '/admin/organizations'
    ? 'Organization creation and management are restricted to Super Admins.'
    : 'This page is not available for your account.'

  return (
    <div className="page-content">
      <div className="not-found">
        <span>403</span>
        <h1>Access not available</h1>
        <p>{description}</p>
      </div>
    </div>
  )
}

function RequireAuthentication() {
  const { user, isLoading } = useAuth()
  const location = useLocation()
  if (isLoading) return <RouteLoading />
  if (!user) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />
  }
  if (user.must_change_password) {
    return location.pathname === '/change-password'
      ? <ForcePasswordChangePage />
      : <Navigate to="/change-password" replace />
  }
  return <AppShell />
}

function RequireRole({
  role,
  children,
}: {
  role: string | string[]
  children: ReactNode
}) {
  const { user } = useAuth()
  const location = useLocation()
  if (!(Array.isArray(role) ? role : [role]).includes(user?.role ?? '')) {
    return (
      <Navigate
        to="/unauthorized"
        replace
        state={{ from: location.pathname }}
      />
    )
  }
  return children
}

function WorkspaceRedirect() {
  const { user } = useAuth()
  const destination = user?.role === 'admin' || user?.role === 'super_admin'
    ? '/admin/overview'
    : user?.role === 'organization_admin'
      ? '/organization/dashboard'
      : user?.role === 'manager'
        ? '/manager/overview'
        : '/client/overview'
  return <Navigate to={destination} replace />
}

function ClientOnly({ children }: { children: ReactNode }) {
  return <RequireRole role={['client', 'officer']}>{children}</RequireRole>
}

function ManagerOnly({ children }: { children: ReactNode }) {
  return <RequireRole role="manager">{children}</RequireRole>
}

function OrganizationAdminOnly({ children }: { children: ReactNode }) {
  return <RequireRole role="organization_admin">{children}</RequireRole>
}

function AdminOnly({ children }: { children: ReactNode }) {
  return <RequireRole role={['admin', 'super_admin']}>{children}</RequireRole>
}

function RoutedApp() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Suspense fallback={<RouteLoading />}>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route element={<RequireAuthentication />}>
              <Route index element={<WorkspaceRedirect />} />
              <Route path="change-password" element={<ForcePasswordChangePage />} />
              <Route path="client/overview" element={<ClientOnly><DashboardPage /></ClientOnly>} />
              <Route path="client/new-document" element={<ClientOnly><NewDocumentPage /></ClientOnly>} />
              <Route path="client/documents" element={<ClientOnly><DocumentsPage /></ClientOnly>} />
              <Route path="client/documents/:documentId" element={<ClientOnly><DocumentReviewPage /></ClientOnly>} />
              <Route path="client/analytics" element={<ClientOnly><AnalyticsPage /></ClientOnly>} />
              <Route path="client/help" element={<ClientOnly><HelpPage /></ClientOnly>} />
              <Route path="client/profile" element={<ClientOnly><ClientProfilePage /></ClientOnly>} />

              <Route path="manager/overview" element={<ManagerOnly><DashboardPage /></ManagerOnly>} />
              <Route path="manager/documents" element={<ManagerOnly><DocumentsPage /></ManagerOnly>} />
              <Route path="manager/documents/:documentId" element={<ManagerOnly><DocumentReviewPage /></ManagerOnly>} />

              <Route path="organization/dashboard" element={<OrganizationAdminOnly><OrganizationAdminDashboardPage /></OrganizationAdminOnly>} />
              <Route path="organization/employees" element={<OrganizationAdminOnly><EmployeeDirectoryPage /></OrganizationAdminOnly>} />

              <Route path="admin/overview" element={<AdminOnly><AdminOverviewPage /></AdminOnly>} />
              <Route path="admin/users" element={<AdminOnly><AdminUsersPage /></AdminOnly>} />
              <Route path="admin/organizations" element={<AdminOnly><AdminOrganizationsPage /></AdminOnly>} />
              <Route path="admin/documents" element={<AdminOnly><DocumentsPage /></AdminOnly>} />
              <Route path="admin/progress" element={<AdminOnly><AdminProgressPage /></AdminOnly>} />
              <Route path="admin/analytics" element={<AdminOnly><AdminReportsPage /></AdminOnly>} />
              <Route path="admin/audit-logs" element={<AdminOnly><AdminAuditPage /></AdminOnly>} />
              <Route path="admin/system" element={<AdminOnly><AdminSystemPage /></AdminOnly>} />

              <Route path="new-document" element={<ClientOnly><NewDocumentPage /></ClientOnly>} />
              <Route path="documents" element={<DocumentsPage />} />
              <Route path="documents/:documentId" element={<DocumentReviewPage />} />
              <Route path="analytics" element={<AnalyticsPage />} />
              <Route path="help" element={<HelpPage />} />
              <Route path="profile" element={<ClientProfilePage />} />
              <Route path="unauthorized" element={<UnauthorizedPage />} />
            </Route>
            <Route path="*" element={<NotFoundPage />} />
          </Routes>
        </Suspense>
      </AuthProvider>
    </BrowserRouter>
  )
}

export default function App() {
  return <RoutedApp />
}
