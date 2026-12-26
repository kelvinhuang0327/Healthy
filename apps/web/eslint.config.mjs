import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import { uiText } from "./eslint-rules/ui-text.mjs";

const healthy = { rules: { "ui-text": uiText } };

export default defineConfig([
  ...nextVitals,
  {
    files: ["app/**/*.{ts,tsx}", "lib/**/*.{ts,tsx}"],
    plugins: { healthy },
    rules: { "healthy/ui-text": "error" },
  },
  {
    files: ["lib/strings.ts"],
    plugins: { healthy },
    rules: { "healthy/ui-text": ["error", { stringsFile: true }] },
  },
  globalIgnores([".next/**", "next-env.d.ts"]),
]);
