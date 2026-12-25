import { Component, type ErrorInfo, type ReactNode } from "react";

interface ErrorBoundaryState {
  error: Error | null;
}

export class ErrorBoundary extends Component<{ children: ReactNode }, ErrorBoundaryState> {
  state: ErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("UI crash caught by ErrorBoundary:", error, info);
  }

  render(): ReactNode {
    if (!this.state.error) return this.props.children;
    return (
      <div className="center-screen" role="alert">
        <p className="kicker">Display Error</p>
        <p className="error">{this.state.error.message || "Something went wrong while rendering this view."}</p>
        <button
          type="button"
          className="btn btn-accent"
          onClick={() => {
            window.location.hash = "";
            window.location.reload();
          }}
        >
          Back to lobby
        </button>
      </div>
    );
  }
}
