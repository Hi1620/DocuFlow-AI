import {
  BarChart3,
  BookOpen,
  ChevronLeft,
  ChevronRight,
  CircleHelp,
  FilePlus2,
  Files,
  LayoutDashboard,
  LogOut,
  Menu,
  Moon,
  Search,
  Sun,
  CircleUserRound,
  X,
} from 'lucide-react'
import type { LucideIcon } from 'lucide-react'
import { useEffect, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { ApiError } from '../../api/client'
import { LogoMark } from '../brand/Logo'
import { useTheme } from '../theme/ThemeProvider'
import { useBackendHealth, useSystemStatus } from '../../hooks/useSystemStatus'
import { useAuth } from '../../auth/context'
import { useToast } from '../ui/toast'
import { DocuFlowCopilot } from '../copilot/DocuFlowCopilot'

interface NavigationItem {
  to: string
  label: string
  icon: LucideIcon
  end?: boolean
}

interface NavigationGroup {
  label: string
  items: NavigationItem[]
}

type SystemStatusQuery = ReturnType<typeof useSystemStatus>
type BackendHealthQuery = ReturnType<typeof useBackendHealth>

function connectionState(query: BackendHealthQuery, sessionError: string | null) {
  const error = query.error
  if (
    sessionError === 'Your session expired. Sign in again.' ||
    (error instanceof ApiError && error.status === 401)
  ) {
    return 'Session expired'
  }
  if (sessionError) return 'Reconnecting'
  if (error instanceof ApiError && [404, 405, 501].includes(error.status ?? 0)) {
    return 'API endpoint unavailable'
  }
  if (query.isFetching && query.failureCount > 0) return 'Reconnecting'
  if (query.isError) return query.failureCount >= 3 ? 'Backend unavailable' : 'Reconnecting'
  if (query.isPending) return 'Checking'
  const health = query.data
  if (!health || health.status !== 'ok' || health.database !== 'available') {
    return 'Backend unavailable'
  }
  return 'Connected'
}

function isProcessingDocument(status: SystemStatusQuery['data']) {
  const activeJobs = status?.processing.job_status_counts ?? {}
  return Object.entries(activeJobs).some(
    ([stage, count]) =>
      count > 0 &&
      ['queued', 'reading_document', 'extracting', 'validating'].includes(stage),
  )
}

function connectionTone(state: string) {
  if (state === 'Connected' || state === 'Processing document') return 'success'
  if (state === 'Reconnecting') return 'warning'
  if (state === 'Checking') return 'loading'
  return 'error'
}

const clientNavigation: NavigationGroup[] = [
  {
    label: 'WORKSPACE',
    items: [
      { to: '/', label: 'Overview', icon: LayoutDashboard, end: true },
      { to: '/new-document', label: 'New Document', icon: FilePlus2 },
      { to: '/documents?status=Needs Review', label: 'Review Queue', icon: FilePlus2 },
      { to: '/documents', label: 'All Documents', icon: Files },
    ],
  },
  {
    label: 'INSIGHTS',
    items: [
      { to: '/analytics', label: 'Business Reports', icon: BarChart3 },
      { to: '/analytics?tab=benchmark', label: 'Benchmarks', icon: BarChart3 },
    ],
  },
  {
    label: 'RESOURCES',
    items: [
      { to: '/help', label: 'Help Center', icon: BookOpen },
      { to: '/profile', label: 'My Profile', icon: CircleHelp },
    ],
  },
]

const adminNavigation: NavigationGroup[] = [
  {
    label: 'OVERVIEW',
    items: [{ to: '/admin/overview', label: 'Overview', icon: LayoutDashboard, end: true }],
  },
  {
    label: 'CLIENTS',
    items: [
      { to: '/admin/users', label: 'Client Management', icon: Files },
      { to: '/admin/organizations', label: 'Organizations', icon: BookOpen },
      { to: '/admin/documents?status=Awaiting Approval', label: 'Review Queue', icon: FilePlus2 },
      { to: '/admin/documents', label: 'All Documents', icon: Files },
      { to: '/admin/progress', label: 'Client Progress', icon: BarChart3 },
    ],
  },
  {
    label: 'REPORTING',
    items: [
      { to: '/admin/analytics', label: 'Business Analytics', icon: BarChart3 },
      { to: '/admin/audit-logs', label: 'Audit Logs', icon: BookOpen },
    ],
  },
  {
    label: 'SYSTEM',
    items: [
      { to: '/admin/system', label: 'System Health', icon: CircleHelp },
      { to: '/profile', label: 'My Profile', icon: CircleUserRound },
    ],
  },
]

const organizationNavigation: NavigationGroup[] = [
  {
    label: 'ORGANIZATION',
    items: [
      { to: '/organization/dashboard', label: 'Dashboard', icon: LayoutDashboard, end: true },
      { to: '/organization/employees', label: 'Employee directory', icon: Files },
      { to: '/profile', label: 'My Profile', icon: CircleUserRound },
    ],
  },
  {
    label: 'MONITORING',
    items: [
      { to: '/documents', label: 'All documents', icon: Files },
      { to: '/analytics', label: 'Business Reports', icon: BarChart3 },
    ],
  },
]

const managerNavigation: NavigationGroup[] = [
  {
    label: 'TEAM WORKSPACE',
    items: [
      { to: '/manager/overview', label: 'Overview', icon: LayoutDashboard, end: true },
      { to: '/manager/documents?status=Awaiting Approval', label: 'Review queue', icon: FilePlus2 },
      { to: '/manager/documents', label: 'Team documents', icon: Files },
      { to: '/profile', label: 'My Profile', icon: CircleUserRound },
    ],
  },
]

const routeTitles: Record<string, string> = {
  '/': 'Overview',
  '/new-document': 'New Document',
  '/documents': 'Documents',
  '/analytics': 'Analytics',
  '/help': 'Help Center',
  '/profile': 'My Profile',
  '/client/overview': 'Overview',
  '/client/new-document': 'New Document',
  '/client/documents': 'Documents',
  '/client/analytics': 'Business Reports',
  '/client/help': 'Help Center',
  '/client/profile': 'My Profile',
  '/admin/overview': 'Overview',
  '/admin/users': 'Client Management',
  '/admin/organizations': 'Organizations',
  '/admin/documents': 'All Documents',
  '/admin/progress': 'Client Progress',
  '/admin/analytics': 'Business Analytics',
  '/admin/audit-logs': 'Audit Logs',
  '/admin/system': 'System Health',
  '/organization/dashboard': 'Organization Dashboard',
  '/organization/employees': 'Employee Directory',
  '/manager/overview': 'Team Overview',
  '/manager/documents': 'Team Documents',
}

function ServiceStatus({
  compact,
  healthQuery,
  systemQuery,
}: {
  compact: boolean
  healthQuery: BackendHealthQuery
  systemQuery: SystemStatusQuery
}) {
  const { sessionError } = useAuth()
  const status = systemQuery.data
  const baseState = connectionState(healthQuery, sessionError)
  const state =
    baseState === 'Connected' && isProcessingDocument(status)
      ? 'Processing document'
      : baseState

  if (state === 'Checking' || state === 'Reconnecting' || state === 'Session expired') {
    return (
      <div className="service-status" aria-live="polite">
        <span className="service-status__heading">Local system</span>
        <div className="service-status__row">
          <span className={`service-dot service-dot--${connectionTone(state)}`} />
          <span>{state}</span>
        </div>
      </div>
    )
  }

  if (state === 'API endpoint unavailable') {
    return (
      <div className="service-status" aria-live="polite">
        <span className="service-status__heading">Local system</span>
        <div
          className="service-status__row"
          title="The system status endpoint is missing or unsupported"
        >
          <span className="service-dot service-dot--error" />
          <span>API endpoint unavailable</span>
        </div>
      </div>
    )
  }

  if (state === 'Backend unavailable') {
    return (
      <div className="service-status" aria-live="polite">
        <span className="service-status__heading">Local system</span>
        <div className="service-status__row" title="The API or its database is unavailable">
          <span className="service-dot service-dot--error" />
          <span>Backend unavailable</span>
        </div>
      </div>
    )
  }

  if (!status) {
    return (
      <div className="service-status" aria-live="polite">
        <span className="service-status__heading">Local system</span>
        <div className="service-status__row">
          <span className="service-dot service-dot--success" />
          <span>{state}</span>
        </div>
        <div className="service-status__row" title={systemQuery.error instanceof Error ? systemQuery.error.message : undefined}>
          <span className="service-dot service-dot--warning" />
          <span>{systemQuery.isError ? 'AI status unavailable' : 'Checking AI status'}</span>
        </div>
      </div>
    )
  }

  const modelTone = !status.ollama.connected
    ? 'error'
    : status.ollama.model_available
      ? 'success'
      : 'warning'
  const memoryTone = status.memory.sufficient_for_inference ? 'success' : 'warning'
  const databaseOk = healthQuery.data?.database === 'available'

  return (
    <div className="service-status" aria-live="polite">
      <span className="service-status__heading">Local system</span>
      <div className="service-status__row" title={compact ? 'Backend' : undefined}>
        <span className={`service-dot service-dot--${databaseOk ? 'success' : 'error'}`} />
        <span>{state}</span>
      </div>
      <div className="service-status__row" title={status.ollama.message || status.ollama.model_name}>
        <span className={`service-dot service-dot--${modelTone}`} />
        <span>
          {!status.ollama.connected
            ? 'AI unavailable'
            : status.ollama.model_available
              ? status.ollama.model_name || 'AI model available'
              : 'AI model missing'}
        </span>
      </div>
      <div className="service-status__row" title={status.memory.assessment}>
        <span className={`service-dot service-dot--${memoryTone}`} />
        <span>{status.memory.sufficient_for_inference ? 'Memory sufficient' : 'Low memory'}</span>
      </div>
      {status.ollama.inference_in_progress ? (
        <div className="service-status__row">
          <span className="service-dot service-dot--active" />
          <span>Inference in progress</span>
        </div>
      ) : null}
    </div>
  )
}

export function AppShell() {
  const { user, logout, sessionError } = useAuth()
  const toast = useToast()
  const isPlatformAdmin = user?.role === 'admin' || user?.role === 'super_admin'
  const navigation = isPlatformAdmin
    ? adminNavigation
    : user?.role === 'organization_admin'
      ? organizationNavigation
      : user?.role === 'manager'
        ? managerNavigation
        : clientNavigation
  const [collapsed, setCollapsed] = useState(
    () => localStorage.getItem('docuflow-sidebar') === 'collapsed',
  )
  const [mobileOpen, setMobileOpen] = useState(false)
  const [globalSearch, setGlobalSearch] = useState('')
  const location = useLocation()
  const navigate = useNavigate()
  const { theme, toggleTheme } = useTheme()
  const healthQuery = useBackendHealth()
  const statusQuery = useSystemStatus()
  const state = connectionState(healthQuery, sessionError)
  const tone = connectionTone(state)
  const title =
    routeTitles[location.pathname] ??
    (location.pathname.startsWith('/documents/') ? 'Document review' : 'Workspace')

  async function onLogout() {
    try {
      await logout()
    } catch (error) {
      toast.push(error instanceof Error ? error.message : 'Sign out could not be confirmed.', 'error')
    } finally {
      navigate('/login', { replace: true })
    }
  }

  useEffect(() => {
    localStorage.setItem('docuflow-sidebar', collapsed ? 'collapsed' : 'expanded')
  }, [collapsed])

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      const target = event.target
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        document.querySelector<HTMLInputElement>('#global-document-search')?.focus()
        return
      }
      const typing =
        target instanceof HTMLElement &&
        (target.isContentEditable ||
          target.tagName === 'INPUT' ||
          target.tagName === 'TEXTAREA' ||
          target.tagName === 'SELECT')
      if (typing || event.metaKey || event.ctrlKey || event.altKey) return
      if (event.key === '?' || (event.key === '/' && event.shiftKey)) {
        event.preventDefault()
        navigate('/help')
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [navigate])

  return (
    <div className={`app-shell${collapsed ? ' app-shell--collapsed' : ''}`}>
      {mobileOpen ? (
        <button
          type="button"
          className="sidebar-scrim"
          aria-label="Close navigation"
          onClick={() => setMobileOpen(false)}
        />
      ) : null}
      <aside className={`sidebar${mobileOpen ? ' sidebar--open' : ''}`} aria-label="Main navigation">
        <div className="sidebar__brand-row">
          <NavLink to={isPlatformAdmin ? '/admin/overview' : user?.role === 'organization_admin' ? '/organization/dashboard' : user?.role === 'manager' ? '/manager/overview' : '/'} className="brand" aria-label="DocuFlow AI overview" onClick={() => setMobileOpen(false)}>
            <LogoMark />
            <span className="brand__copy">
              <strong>DocuFlow</strong>
              <small>Purchase orders</small>
            </span>
          </NavLink>
          <button
            type="button"
            className="icon-button sidebar__collapse"
            aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            onClick={() => setCollapsed((value) => !value)}
          >
            {collapsed ? <ChevronRight size={16} /> : <ChevronLeft size={16} />}
          </button>
          <button
            type="button"
            className="icon-button sidebar__mobile-close"
            aria-label="Close navigation"
            onClick={() => setMobileOpen(false)}
          >
            <X size={18} />
          </button>
        </div>
        <nav className="sidebar__nav">
          {navigation.map((group) => (
            <div className="nav-group" key={group.label}>
              <span className="nav-group__label">{group.label}</span>
              {group.items.map(({ to, label, icon: Icon, end }) => (
                <NavLink
                  key={`${group.label}-${label}-${to}`}
                  to={to}
                  end={end}
                  className={() => {
                    const [targetPath, targetQuery = ''] = to.split('?')
                    const currentSearch = new URLSearchParams(location.search)
                    const targetParams = new URLSearchParams(targetQuery)
                    let isActive =
                      location.pathname === targetPath &&
                      [...targetParams.entries()].every(([key, value]) => currentSearch.get(key) === value)
                    if (to === '/documents') {
                      isActive =
                        location.pathname === '/documents' &&
                        currentSearch.get('status') === null
                    }
                    if (to === '/analytics') {
                      isActive =
                        location.pathname === '/analytics' &&
                        currentSearch.get('tab') !== 'benchmark'
                    }
                    return `nav-link${isActive ? ' nav-link--active' : ''}`
                  }}
                  title={collapsed ? label : undefined}
                  onClick={() => setMobileOpen(false)}
                >
                  <Icon size={16} strokeWidth={1.8} aria-hidden="true" />
                  <span>{label}</span>
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        <div className="sidebar__bottom">
          <ServiceStatus
            compact={collapsed}
            healthQuery={healthQuery}
            systemQuery={statusQuery}
          />
          <div className="sidebar__footnote">
            <span>{isPlatformAdmin ? 'Super Admin access' : user?.organization_name}</span>
          </div>
          <button type="button" className="sidebar-logout" onClick={() => void onLogout()}>
            <LogOut size={15} aria-hidden="true" />
            <span>Log out</span>
          </button>
        </div>
      </aside>
      <div className="app-main">
        <header className="topbar">
          <button
            type="button"
            className="icon-button topbar__menu"
            aria-label="Open navigation"
            aria-expanded={mobileOpen}
            onClick={() => setMobileOpen(true)}
          >
            <Menu size={18} />
          </button>
          <nav className="breadcrumbs" aria-label="Breadcrumb">
            <span>DocuFlow</span>
            <span className="breadcrumbs__separator" aria-hidden="true">/</span>
            <strong>{title}</strong>
          </nav>
          <form
            className="global-search"
            onSubmit={(event) => {
              event.preventDefault()
              const value = globalSearch.trim()
              const documentPath = isPlatformAdmin
                ? '/admin/documents'
                : user?.role === 'manager'
                  ? '/manager/documents'
                  : '/documents'
              navigate(value ? `${documentPath}?search=${encodeURIComponent(value)}` : documentPath)
            }}
          >
            <Search size={15} aria-hidden="true" />
            <input
              id="global-document-search"
              type="search"
              value={globalSearch}
              onChange={(event) => setGlobalSearch(event.target.value)}
              placeholder="Search purchase orders"
              aria-label="Search documents"
            />
            <kbd>⌘K</kbd>
          </form>
          <div className="topbar__right">
            <span className="workspace-indicator" title={state}>
              <span className={`workspace-indicator__dot workspace-indicator__dot--${tone}`} />
              <span>{state}</span>
            </span>
            <button
              type="button"
              className="theme-toggle"
              aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
              onClick={toggleTheme}
            >
              {theme === 'dark' ? <Sun size={16} /> : <Moon size={16} />}
            </button>
            <NavLink className="topbar__help" to="/help" title="Help Center (question mark)">
              <CircleHelp size={16} />
              <span>Help</span>
            </NavLink>
          </div>
        </header>
        <main className="main-content">
          <Outlet />
        </main>
      </div>
      {user?.role === 'admin' || user?.role === 'super_admin' ? <DocuFlowCopilot /> : null}
    </div>
  )
}
