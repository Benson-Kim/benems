import { Component, type ErrorInfo, type ReactNode } from 'react'
import { AlertTriangle } from 'lucide-react'
import { Button } from '@/components/ui/Button'
import { EmptyState } from '@/components/ui/EmptyState'

interface Props {
  children: ReactNode
  resetKey?: string
}

interface State {
  hasError: boolean
  referenceId: string | null
  resetKey: string | undefined
}

function makeReferenceId(): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return crypto.randomUUID().slice(0, 8).toUpperCase()
  }
  return Math.random().toString(36).slice(2, 10).toUpperCase()
}

/**
 * Top-level error boundary that prevents uncaught render errors from collapsing
 * the SPA into a blank page while avoiding leaking stack traces or PII to the UI.
 */
export class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, referenceId: null, resetKey: this.props.resetKey }

  static getDerivedStateFromError(): Partial<State> {
    return { hasError: true, referenceId: makeReferenceId() }
  }

  static getDerivedStateFromProps(props: Props, state: State): Partial<State> | null {
    if (props.resetKey !== state.resetKey) {
      return state.hasError
        ? { hasError: false, referenceId: null, resetKey: props.resetKey }
        : { resetKey: props.resetKey }
    }
    return null
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    // Emit only sanitized reference metadata; avoid dumping user-entered props in production logs.
    if (import.meta.env.DEV) {
      console.error(`[ErrorBoundary ${this.state.referenceId ?? 'unknown'}]`, error, info.componentStack)
    }
  }

  private handleReset = () => {
    this.setState({ hasError: false, referenceId: null })
  }

  render() {
    if (!this.state.hasError) return this.props.children

    return (
      <div className="flex min-h-[60vh] items-center justify-center p-6" role="alert">
        <EmptyState
          icon={AlertTriangle}
          title="Something went wrong"
          actions={
            <>
              <Button variant="primary" onClick={this.handleReset}>
                Try again
              </Button>
              <Button variant="secondary" onClick={() => window.location.reload()}>
                Reload page
              </Button>
            </>
          }
        >
          This view hit an unexpected error and could not finish loading. If the problem continues, share reference{' '}
          <span className="font-mono font-medium text-ink">{this.state.referenceId}</span> with a system administrator.
        </EmptyState>
      </div>
    )
  }
}
