import { expect, it } from "vitest";
import {
  monitoringPrivacy,
  sanitizeMonitoringEvent,
} from "./monitoring-privacy";

it("监控只保留定位信息，正文、凭证、日志和上下文不出站", () => {
  const marker = "PRIVATE_PAYLOAD";
  const event = {
    event_id: "a".repeat(32),
    request: { data: marker, headers: { Authorization: marker } },
    user: { email: marker },
    extra: { diary: marker },
    contexts: { profile: marker },
    breadcrumbs: [{ message: marker }],
    logentry: { message: marker },
    exception: {
      values: [
        {
          type: "TypeError",
          value: marker,
          stacktrace: {
            frames: [
              {
                filename: "https://example.invalid/_next/static/chunks/app.js",
                lineno: 42,
                vars: { answer: marker },
                pre_context: [marker],
                context_line: marker,
              },
            ],
          },
        },
      ],
    },
  };
  const clean = sanitizeMonitoringEvent(event);
  expect(JSON.stringify(clean)).not.toContain(marker);
  expect(clean.exception.values[0].type).toBe("TypeError");
  expect(clean.exception.values[0].stacktrace.frames[0].lineno).toBe(42);
  expect(monitoringPrivacy.beforeBreadcrumb()).toBeNull();
  expect(monitoringPrivacy.beforeSendTransaction()).toBeNull();
  expect(monitoringPrivacy.replaysOnErrorSampleRate).toBe(0);
});
