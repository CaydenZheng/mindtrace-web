import * as Sentry from "@sentry/nextjs";
import { monitoringPrivacy } from "./src/lib/monitoring-privacy";

Sentry.init({
  dsn: process.env.NEXT_PUBLIC_SENTRY_DSN || "",
  enabled: process.env.NODE_ENV === "production",
  ...monitoringPrivacy,
});
