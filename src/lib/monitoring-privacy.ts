// Final event allowlist: bodies, URLs, headers, user data, logs and replay stay out.
export function sanitizeMonitoringEvent<
  T extends { event_id?: string; exception?: any },
>(event: T): T {
  return {
    event_id: /^[a-f0-9]{32}$/.test(event.event_id || "")
      ? event.event_id
      : undefined,
    platform: "javascript",
    level: "error",
    message: "Application error",
    exception: event.exception
      ? {
          values: (event.exception.values || []).map((error: any) => ({
            type: [
              "Error",
              "TypeError",
              "RangeError",
              "ReferenceError",
              "SyntaxError",
              "ApiError",
            ].includes(error.type)
              ? error.type
              : "Error",
            value: "[redacted]",
            stacktrace: {
              frames: (error.stacktrace?.frames || []).map((frame: any) => ({
                filename: /^[a-zA-Z0-9_.-]+\.js$/.test(
                  (frame.filename || "").split("/").pop() || "",
                )
                  ? frame.filename.split("/").pop()
                  : "application.js",
                lineno: Number.isInteger(frame.lineno) ? frame.lineno : 0,
                colno: Number.isInteger(frame.colno) ? frame.colno : 0,
              })),
            },
          })),
        }
      : undefined,
  } as unknown as T;
}

export const monitoringPrivacy = {
  sendDefaultPii: false,
  enableLogs: false,
  tracesSampleRate: 0,
  replaysSessionSampleRate: 0,
  replaysOnErrorSampleRate: 0,
  beforeSend: sanitizeMonitoringEvent,
  beforeBreadcrumb: () => null,
  beforeSendTransaction: () => null,
};
