import { defineConfig } from "vite";

// Relative paths everywhere: the mirror host serves the site under a sub-path
// (TRD §11.1).
export default defineConfig({
  base: "./",
  plugins: [
    {
      name: "omit-csp-in-dev",
      apply: "serve",
      // Vite's hot reload injects style tags. The built site uses an external stylesheet.
      transformIndexHtml: (html) =>
        html.replace(/\s*<meta\s+http-equiv="Content-Security-Policy"[^>]*\/>/i, ""),
    },
  ],
  build: {
    outDir: "dist",
  },
});
