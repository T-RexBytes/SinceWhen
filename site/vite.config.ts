import { defineConfig } from "vite";

// Relative paths everywhere: the mirror host serves the site under a sub-path
// (TRD §11.1).
export default defineConfig({
  base: "./",
  build: {
    outDir: "dist",
  },
});
