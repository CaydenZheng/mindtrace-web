import nextConfig from "eslint-config-next/core-web-vitals";

export default [
  ...nextConfig,
  { ignores: [".next/**", "node_modules/**", "本地辅助/**"] },
  // Existing effects synchronize drafts, viewport and query loading state.
  // Keep the new React 19 performance guidance visible without requiring a UI rewrite.
  { rules: { "react-hooks/set-state-in-effect": "warn" } },
];
