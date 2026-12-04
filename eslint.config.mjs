import tsParser from "@typescript-eslint/parser";
import jsxA11y from "eslint-plugin-jsx-a11y";

const a11yRules = Object.fromEntries(
  Object.entries(jsxA11y.configs.recommended.rules ?? {}).map(
    ([rule, severity]) => [rule, severity === "error" ? "warn" : severity],
  ),
);

export default [
  {
    ignores: [
      "**/.next/**",
      "**/node_modules/**",
      "**/out/**",
      "_GATE_EVIDENCE/**",
      "**/*.mjs",
    ],
  },
  {
    files: ["apps/web/**/*.{ts,tsx}"],
    languageOptions: {
      parser: tsParser,
      parserOptions: {
        ecmaVersion: "latest",
        sourceType: "module",
        ecmaFeatures: { jsx: true },
      },
    },
    plugins: { "jsx-a11y": jsxA11y },
    rules: a11yRules,
  },
];
