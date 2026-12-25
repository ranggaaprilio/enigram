import { Component, type ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import ErrorAlert from './ErrorAlert'

// Shows an error thrown while rendering instead of an empty page. A reload also brings the new
// files when a page's chunk is gone because the web UI was updated under an open tab. `resetKey`:
// another value (the user went to another page) tries again.
export default class ErrorBoundary extends Component<
  { children: ReactNode; resetKey?: string },
  { error: Error | null }
> {
  state: { error: Error | null } = { error: null }

  static getDerivedStateFromError(error: unknown) {
    return { error: error instanceof Error ? error : new Error(String(error)) }
  }

  componentDidUpdate(before: { resetKey?: string }) {
    if (this.state.error && before.resetKey !== this.props.resetKey) this.setState({ error: null })
  }

  render() {
    if (!this.state.error) return this.props.children
    return (
      <div className="p-4">
        <p className="m-0 font-semibold">This page could not be shown.</p>
        <ErrorAlert>{this.state.error.message || 'Unknown error'}</ErrorAlert>
        <Button type="button" onClick={() => window.location.reload()}>
          Reload page
        </Button>
      </div>
    )
  }
}
