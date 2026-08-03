// src/lib/errorReporting.ts
// 统一错误上报（Sentry + 控制台日志）
// CloudBase system_logs 已移除，改用 FastAPI 后端日志

import * as Sentry from "@sentry/nextjs";

type ErrorLevel = "error" | "warn" | "info";

interface ErrorLogEntry {
  level: ErrorLevel;
  message: string;
  source: string;
  stack?: string;
  userId?: string;
  context?: Record<string, any>;
  timestamp: string;
}

const reportToSentry = (entry: ErrorLogEntry) => {
  try {
    if (!process.env.NEXT_PUBLIC_SENTRY_DSN) return;

    Sentry.withScope((scope) => {
      scope.setLevel(
        entry.level === "error" ? "error" : entry.level === "warn" ? "warning" : "info",
      );
      scope.setTag("source", entry.source);
      if (entry.userId) scope.setUser({ id: entry.userId });
      if (entry.context) scope.setExtras(entry.context);

      if (entry.level === "error") {
        const err = new Error(entry.message);
        if (entry.stack) err.stack = entry.stack;
        Sentry.captureException(err);
      } else {
        Sentry.captureMessage(entry.message, entry.level === "warn" ? "warning" : "info");
      }
    });
  } catch {
    // Sentry 上报失败，静默
  }
};

export const reportError = (
  message: string,
  source: string,
  context?: Record<string, any>,
) => {
  const entry: ErrorLogEntry = {
    level: "error", message, source,
    stack: new Error().stack, context,
    timestamp: new Date().toISOString(),
  };

  if (process.env.NODE_ENV === "development") {
    console.error(`[ERROR] ${source}:`, message, context || "");
  }

  reportToSentry(entry);
};

export const reportWarning = (
  message: string,
  source: string,
  context?: Record<string, any>,
) => {
  const entry: ErrorLogEntry = {
    level: "warn", message, source, context,
    timestamp: new Date().toISOString(),
  };

  console.warn(`[WARN] ${source}:`, message, context || "");
  reportToSentry(entry);
};

export const reportInfo = (
  message: string,
  source: string,
  context?: Record<string, any>,
) => {
  console.log(`[INFO] ${source}:`, message);
};

export const reportException = (error: unknown, source: string) => {
  const err = error instanceof Error ? error : new Error(String(error));
  const entry: ErrorLogEntry = {
    level: "error", message: err.message, source,
    stack: err.stack, timestamp: new Date().toISOString(),
  };

  console.error(`[EXCEPTION] ${source}:`, err);
  reportToSentry(entry);
};
