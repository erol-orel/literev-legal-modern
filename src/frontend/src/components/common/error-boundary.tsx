import { AlertTriangle, RotateCcw } from "lucide-react";
import { Component, type ErrorInfo, type ReactNode } from "react";

import { Button } from "@/components/ui/button";

interface ErrorBoundaryProps {
  children: ReactNode;
  /** When this value changes (e.g. the route), a caught error is cleared. */
  resetKey?: unknown;
}

interface ErrorBoundaryState {
  error: Error | null;
}

/**
 * Catches a rendering error in its subtree and shows a recoverable message
 * instead of a blank page: try again, reload, or go elsewhere (navigating
 * clears the error through `resetKey`).
 */
export class ErrorBoundary extends Component<
  ErrorBoundaryProps,
  ErrorBoundaryState
> {
  state: ErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo): void {
    console.error("Page crashed", error, info.componentStack);
  }

  componentDidUpdate(previous: ErrorBoundaryProps): void {
    if (this.state.error && previous.resetKey !== this.props.resetKey) {
      this.setState({ error: null });
    }
  }

  render(): ReactNode {
    if (!this.state.error) return this.props.children;
    return (
      <div
        role="alert"
        className="mx-auto my-10 max-w-lg rounded-lg border border-destructive/40 bg-card p-6 text-center shadow-xs"
      >
        <AlertTriangle
          className="mx-auto mb-3 size-8 text-destructive-text"
          aria-hidden
        />
        <h2 className="text-lg font-semibold text-foreground">
          Something went wrong on this page
        </h2>
        <p className="mt-1 text-sm text-muted-foreground">
          Your data is safe. Try again, or reload the page if the problem
          persists.
        </p>
        <div className="mt-5 flex flex-wrap justify-center gap-2">
          <Button onClick={() => this.setState({ error: null })}>
            <RotateCcw aria-hidden /> Try again
          </Button>
          <Button variant="outline" onClick={() => window.location.reload()}>
            Reload the page
          </Button>
        </div>
      </div>
    );
  }
}
