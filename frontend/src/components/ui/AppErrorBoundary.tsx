import { Component, type ErrorInfo, type ReactNode } from 'react'

interface AppErrorBoundaryProps {
  children: ReactNode
}

interface AppErrorBoundaryState {
  hasError: boolean
}

export class AppErrorBoundary extends Component<
  AppErrorBoundaryProps,
  AppErrorBoundaryState
> {
  state: AppErrorBoundaryState = { hasError: false }

  static getDerivedStateFromError(): AppErrorBoundaryState {
    return { hasError: true }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('DocuFlow could not render the application.', error, info.componentStack)
  }

  render() {
    if (this.state.hasError) {
      return (
        <main
          role="alert"
          style={{
            minHeight: '100vh',
            display: 'grid',
            placeContent: 'center',
            gap: 12,
            padding: 24,
            background: '#f7f7f3',
            color: '#181b18',
            fontFamily: 'Inter, Segoe UI, sans-serif',
            textAlign: 'center',
          }}
        >
          <h1 style={{ margin: 0, fontSize: 24 }}>DocuFlow could not load this page</h1>
          <p style={{ margin: 0, color: '#6b706b' }}>
            Reload the workspace. If the problem continues, contact your administrator.
          </p>
          <button
            type="button"
            onClick={() => window.location.reload()}
            style={{
              justifySelf: 'center',
              minHeight: 40,
              padding: '0 18px',
              border: 0,
              borderRadius: 7,
              background: '#3f5141',
              color: '#fff',
              font: 'inherit',
              cursor: 'pointer',
            }}
          >
            Reload workspace
          </button>
        </main>
      )
    }

    return this.props.children
  }
}
