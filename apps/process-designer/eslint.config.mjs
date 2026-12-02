import { FlatCompat } from "@eslint/eslintrc";
import jsxA11y from "eslint-plugin-jsx-a11y";

const compat = new FlatCompat({ baseDirectory: import.meta.dirname });

const eslintConfig = [
  ...compat.extends("next/core-web-vitals", "next/typescript"),
  {
    // Accessibility (P105-S18, ADR 0286): jsx-a11y's full recommended set,
    // not only the few rules next/core-web-vitals turns on. One option
    // differs from the defaults (docs/accessibility/patterns.md): a focusable
    // `group` (a scrollable box must be reachable by keyboard, WCAG 2.1.1)
    // and a focusable `separator` (the WAI-ARIA window splitter) may carry
    // tabIndex.
    files: ["src/**/*.tsx"],
    rules: {
      ...jsxA11y.configs.recommended.rules,
      "jsx-a11y/no-noninteractive-tabindex": [
        "error",
        { tags: [], roles: ["tabpanel", "group", "separator"], allowExpressionValues: true },
      ],
    },
  },
  {
    ignores: [".next/**", "out/**", "node_modules/**", "next-env.d.ts"],
  },
  {
    // Playwright's own fixture API conventionally names its callback
    // parameter `use` (`base.extend({ x: async ({}, use) => { ... } })`) -
    // not a React hook, but the react-hooks rule can't tell the difference
    // from the name alone. e2e/ isn't React code at all.
    files: ["e2e/**"],
    rules: {
      "react-hooks/rules-of-hooks": "off",
    },
  },
];

export default eslintConfig;
