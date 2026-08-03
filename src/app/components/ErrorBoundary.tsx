"use client";

import { Component, type ReactNode } from "react";
import { reportException } from "@/lib/errorReporting";
import { AlertTriangle } from "lucide-react";

interface Props {
  children: ReactNode;
  fallback?: ReactNode;
}

interface State {
  hasError: boolean;
  errorMessage: string;
}

/**
 * 全局 React 错误边界
 * 捕获渲染期间抛出的异常，防止整个页面白屏
 * 使用时包裹在 layout 或 page 最外层
 */
export class ErrorBoundary extends Component<Props, State> {
  constructor(props: Props) {
    super(props);
    this.state = { hasError: false, errorMessage: "" };
  }

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, errorMessage: error.message };
  }

  componentDidCatch(error: Error, errorInfo: React.ErrorInfo) {
    reportException(error, `ErrorBoundary`);
    console.error("React Error Boundary 捕获:", error, errorInfo.componentStack);
  }

  handleReset = () => {
    this.setState({ hasError: false, errorMessage: "" });
    window.location.reload();
  };

  render() {
    if (this.state.hasError) {
      return (
        this.props.fallback || (
          <div className="flex flex-col items-center justify-center min-h-screen p-8 text-center">
            <AlertTriangle className="w-16 h-16 text-amber-500 mb-4" />
            <h2 className="text-lg font-medium text-[var(--foreground)] mb-2">
              页面发生错误
            </h2>
            <p className="text-sm text-[var(--muted-foreground)] mb-6 max-w-md">
              {this.state.errorMessage || "应用遇到了意外问题，请刷新页面重试。"}
            </p>
            <button
              onClick={this.handleReset}
              className="px-6 py-2 bg-[var(--morandi-purple)] text-white rounded-lg hover:opacity-90 transition-opacity"
            >
              刷新页面
            </button>
          </div>
        )
      );
    }

    return this.props.children;
  }
}
