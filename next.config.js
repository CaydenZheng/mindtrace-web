/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  images: {
    remotePatterns: [
      { protocol: "https", hostname: "*.tcb.qcloud.la" },
    ],
  },
};

// Sentry 构建集成（自动注入 sourcemap 上传等）
// 仅在配置了 SENTRY_AUTH_TOKEN 且为生产构建时启用
const { withSentryConfig } = require("@sentry/nextjs");

module.exports = process.env.SENTRY_AUTH_TOKEN
  ? withSentryConfig(nextConfig, {
      silent: true,
      org: process.env.SENTRY_ORG || "",
      project: process.env.SENTRY_PROJECT || "",
      authToken: process.env.SENTRY_AUTH_TOKEN,
      widenClientFileUpload: true,
      hideSourceMaps: true,
      disableLogger: true,
    })
  : nextConfig;
