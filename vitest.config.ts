// vitest.config.ts — 前端单测配置（vitest + jsdom）
// 只覆盖 src/**/*.test.ts 纯逻辑模块（当前：lib/api-client.ts）
import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.ts"],
  },
});
