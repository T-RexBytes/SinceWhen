// Minimal types for the Node built-ins the unit tests use to read files from disk.
// The site has no @types/node (no new dependencies, TRD §1), so only what the tests call
// is declared here.
declare module "node:fs" {
  export function readFileSync(path: URL): Uint8Array;
  export function readFileSync(path: URL, encoding: "utf8"): string;
  export function readdirSync(path: URL): string[];
}

declare module "node:zlib" {
  export function brotliDecompressSync(data: Uint8Array): Uint8Array;
}
