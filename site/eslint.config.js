// ESLint flat config for the reader site (TRD §1.2).
// Security and look rules: SEC-07 / TRD §12 (text only via textContent),
// Theme.md §1.2 (no images, icons or embedded media).
import js from "@eslint/js";
import { defineConfig } from "eslint/config";
import tseslint from "typescript-eslint";

const HTML_PARSING_METHODS = "/^(setHTMLUnsafe|parseHTMLUnsafe|createContextualFragment)$/";
const HTML_SINKS = "/^(innerHTML|outerHTML|insertAdjacentHTML|srcdoc)$/";
const UNSAFE_ATTRIBUTES = "/^(href|src|srcdoc|action|formaction|on.*)$/i";
const URL_PROPERTIES = "/^(href|src|action)$/";
const TIMERS = "/^(setTimeout|setInterval)$/";
const MEDIA_ELEMENTS = "/^(img|picture|svg|iframe|video)$/i";
const UNSAFE_ELEMENTS = "/^(script|iframe|object|embed)$/i";

const HTML_SINK_MESSAGE =
  "HTML parsing sinks are banned; insert text with textContent (SEC-07, TRD §12).";
const ATTRIBUTE_MESSAGE =
  "Unsafe attributes are banned; use createElement and textContent for page content (SEC-07, TRD §12).";
const URL_MESSAGE =
  "Direct URL assignment is banned; use the safe URL helper (to be added in T-M3-05).";
const MEDIA_MESSAGE =
  "Images, icons, scripts and embedded media are banned; use createElement with a permitted tag (SEC-07, Theme.md §1.2).";
const EVAL_MESSAGE = "Dynamic code evaluation is banned (SEC-07, TRD §11.7 CSP script-src 'self').";
const TIMER_MESSAGE = "Code strings in timers are banned; pass a function (SEC-07).";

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
        {
          selector: `MemberExpression:matches([computed=false][property.name=${HTML_PARSING_METHODS}], [property.value=${HTML_PARSING_METHODS}])`,
          message: HTML_SINK_MESSAGE,
        },
        {
          selector: `CallExpression[callee.name=${HTML_PARSING_METHODS}]`,
          message: HTML_SINK_MESSAGE,
        },
        { selector: "Identifier[name='DOMParser']", message: HTML_SINK_MESSAGE },
        {
          selector: `CallExpression[arguments.0.value=${UNSAFE_ATTRIBUTES}]:matches([callee.computed=false][callee.property.name='setAttribute'], [callee.property.value='setAttribute'])`,
          message: ATTRIBUTE_MESSAGE,
        },
        {
          // setAttributeNS(namespace, name, value): the attribute name is the second argument.
          selector: `CallExpression[arguments.1.value=${UNSAFE_ATTRIBUTES}]:matches([callee.computed=false][callee.property.name='setAttributeNS'], [callee.property.value='setAttributeNS'])`,
          message: ATTRIBUTE_MESSAGE,
        },
        {
          selector: `AssignmentExpression[left.type='MemberExpression']:matches([left.computed=false][left.property.name=${URL_PROPERTIES}], [left.property.value=${URL_PROPERTIES}])`,
          message: URL_MESSAGE,
        },
        { selector: "CallExpression[callee.name='eval']", message: EVAL_MESSAGE },
        { selector: "MemberExpression[property.name='eval']", message: EVAL_MESSAGE },
        { selector: "NewExpression[callee.name='Function']", message: EVAL_MESSAGE },
        { selector: "CallExpression[callee.name='Function']", message: EVAL_MESSAGE },
        {
          selector: `CallExpression:matches([arguments.0.value=type(string)], [arguments.0.type='TemplateLiteral']):matches([callee.name=${TIMERS}], [callee.computed=false][callee.property.name=${TIMERS}], [callee.property.value=${TIMERS}])`,
          message: TIMER_MESSAGE,
        },
        {
          selector: `CallExpression:matches([callee.property.name='createElement'][arguments.0.value=${MEDIA_ELEMENTS}], [callee.object.name='document'][arguments.0.value=${UNSAFE_ELEMENTS}]:matches([callee.computed=false][callee.property.name='createElement'], [callee.property.value='createElement']))`,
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
