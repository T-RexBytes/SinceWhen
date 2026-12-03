// ESLint flat config for the reader site (TRD §1.2).
// Security and look rules: SEC-07 / TRD §12 (text only via textContent),
// Theme.md §1.2 (no images, icons or embedded media).
import js from "@eslint/js";
import { defineConfig } from "eslint/config";
import tseslint from "typescript-eslint";

const HTML_SINKS = "/^(innerHTML|outerHTML|insertAdjacentHTML)$/";
const MEDIA_ELEMENTS = "/^(img|picture|svg|iframe|video)$/i";

const HTML_SINK_MESSAGE =
  "HTML parsing sinks are banned; insert text with textContent (SEC-07, TRD §12).";
const MEDIA_MESSAGE = "Images, icons and embedded media are banned on the site (Theme.md §1.2).";
const EVAL_MESSAGE = "Dynamic code evaluation is banned (SEC-07, TRD §11.7 CSP script-src 'self').";

export default defineConfig(
  {
    ignores: ["dist/", "coverage/", "test-results/", "playwright-report/"],
  },
  js.configs.recommended,
  tseslint.configs.strictTypeChecked,
  {
    languageOptions: {
      parserOptions: {
        projectService: true,
      },
    },
    rules: {
      "no-restricted-syntax": [
        "error",
        { selector: `MemberExpression[property.name=${HTML_SINKS}]`, message: HTML_SINK_MESSAGE },
        { selector: `MemberExpression[property.value=${HTML_SINKS}]`, message: HTML_SINK_MESSAGE },
        { selector: "CallExpression[callee.name='eval']", message: EVAL_MESSAGE },
        { selector: "MemberExpression[property.name='eval']", message: EVAL_MESSAGE },
        { selector: "NewExpression[callee.name='Function']", message: EVAL_MESSAGE },
        { selector: "CallExpression[callee.name='Function']", message: EVAL_MESSAGE },
        {
          selector: `CallExpression[callee.property.name='createElement'][arguments.0.value=${MEDIA_ELEMENTS}]`,
          message: MEDIA_MESSAGE,
        },
      ],
      "no-restricted-properties": [
        "error",
        { object: "document", property: "write", message: HTML_SINK_MESSAGE },
        { object: "document", property: "writeln", message: HTML_SINK_MESSAGE },
      ],
    },
  },
  {
    // Plain JS config files are not part of the TypeScript project.
    files: ["**/*.js"],
    extends: [tseslint.configs.disableTypeChecked],
  },
);
