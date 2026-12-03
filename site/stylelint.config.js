// Banned-style rules for the reader site (TRD §11.5, FR-SITE-07, Theme.md §1.2).
// Built-in Stylelint rules only; no shared config packages (TRD §1.2).

const GRADIENT = /gradient/i;
const COLOUR_FUNCTIONS = /^(rgba?|hsla?|hwb|lab|lch|oklab|oklch|color|color-mix)$/i;

const msg = (text) => ({ message: `${text} (TRD §11.5, Theme.md §1.2)` });

/** @type {import("stylelint").Config} */
export default {
  reportNeedlessDisables: true,
  reportInvalidScopeDisables: true,
  rules: {
    // No rounded corners of any kind.
    "declaration-property-value-allowed-list": [
      { "/radius$/i": ["0"] },
      msg("Rounded corners are banned: border radius must be 0"),
    ],

    // No shadows, glow, blur or glass.
    "property-disallowed-list": [
      [/^(-webkit-|-moz-)?(box-shadow|text-shadow|filter|backdrop-filter)$/i],
      msg("Shadows, filters and blur are banned"),
    ],

    // No gradients; no raw colour functions outside tokens.css (see overrides).
    "function-disallowed-list": [
      [GRADIENT, COLOUR_FUNCTIONS],
      msg("Gradients are banned, and colours must come from tokens.css as var(--token)"),
    ],

    // Colours only as tokens defined in tokens.css.
    "color-no-hex": [true, msg("Use a colour token from tokens.css, not a hex value")],
    "color-named": ["never", msg("Use a colour token from tokens.css, not a named colour")],

    // No remote CSS. Stylelint has no built-in rule that inspects @import preludes, so
    // @import is banned outright: CSS files are imported from TypeScript and bundled by Vite.
    "at-rule-disallowed-list": [
      ["import"],
      msg("@import is banned (no remote CSS); import stylesheets from main.ts instead"),
    ],

    // url() may only point at relative, same-origin files (self-hosted fonts).
    "function-url-scheme-allowed-list": [
      [],
      msg("Only relative URLs are allowed in CSS; no remote or data: URLs"),
    ],
    "function-url-no-scheme-relative": [
      true,
      msg("Protocol-relative URLs load remote files and are banned"),
    ],

    // No images or icons in CSS. Fonts in @font-face src are unaffected.
    "declaration-property-value-disallowed-list": [
      {
        "/^(-webkit-)?(background|background-image|border-image|border-image-source|list-style|list-style-image|mask|mask-image|content|cursor)$/i":
          [/url\(/i, /image-set\(/i],
      },
      msg("Images and icons are banned in CSS"),
    ],
  },
  overrides: [
    {
      // tokens.css is the one place raw colours are defined.
      files: ["src/styles/tokens.css"],
      rules: {
        "color-no-hex": null,
        "color-named": null,
        "function-disallowed-list": [[GRADIENT], msg("Gradients are banned")],
      },
    },
  ],
};
