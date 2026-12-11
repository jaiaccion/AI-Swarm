import { Component, ReactNode } from 'react'

export default class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null }
  static getDerivedStateFromError(error: Error) { return { error } }
  componentDidCatch(e: Error) { console.error(e) }
  render() {
    if (!this.state.error) return this.props.children
    return (
      <div className="card" style={{ margin: 24 }}>
        <h3>Something went wrong on this page</h3>
        <div className="err">{this.state.error.message}</div>
        <div className="row" style={{ marginTop: 12 }}>
          <button className="btn primary" onClick={() => this.setState({ error: null })}>Try again</button>
          <button className="btn" onClick={() => location.reload()}>Reload</button>
        </div>
      </div>
    )
  }
}
