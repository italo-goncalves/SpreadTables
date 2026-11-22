import { Component, ReactNode } from "react";

interface Props {
  children: ReactNode;
  label: string; // what failed, for the message
  compact?: boolean;
  resetKey?: unknown; // a change clears the error (for example the selected card)
}

/** Keeps a failure inside one card, panel or dialog instead of blanking the whole app. */
export class ErrorBoundary extends Component<Props, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: { componentStack?: string | null }) {
    console.error(`[${this.props.label}]`, error, info.componentStack);
  }

  componentDidUpdate(prev: Props) {
    if (this.state.error && prev.resetKey !== this.props.resetKey) this.setState({ error: null });
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className={`err-box${this.props.compact ? " compact" : ""}`}>
        <div className="err-title">The {this.props.label} hit an error.</div>
        <div className="err-msg mono">{this.state.error.message}</div>
        <button className="btn outline" onClick={() => this.setState({ error: null })}>
          Try again
        </button>
      </div>
    );
  }
}
