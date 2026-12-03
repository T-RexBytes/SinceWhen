// A small WOFF2 reader for the font tests: just enough to read the `name` and `fvar` tables
// (https://www.w3.org/TR/WOFF2/). Neither table is ever transformed, so they can be read
// straight from the decompressed table stream.
import { brotliDecompressSync } from "node:zlib";

// WOFF2 "known table" tags, by index (WOFF2 §4.1, Table 1).
const KNOWN_TAGS: readonly string[] = [
  "cmap",
  "head",
  "hhea",
  "hmtx",
  "maxp",
  "name",
  "OS/2",
  "post",
  "cvt ",
  "fpgm",
  "glyf",
  "loca",
  "prep",
  "CFF ",
  "VORG",
  "EBDT",
  "EBLC",
  "gasp",
  "hdmx",
  "kern",
  "LTSH",
  "PCLT",
  "VDMX",
  "vhea",
  "vmtx",
  "BASE",
  "GDEF",
  "GPOS",
  "GSUB",
  "EBSC",
  "JSTF",
  "MATH",
  "CBDT",
  "CBLC",
  "COLR",
  "CPAL",
  "SVG ",
  "sbix",
  "acnt",
  "avar",
  "bdat",
  "bloc",
  "bsln",
  "cvar",
  "fdsc",
  "feat",
  "fmtx",
  "fvar",
  "gvar",
  "hsty",
  "just",
  "lcar",
  "mort",
  "morx",
  "opbd",
  "prop",
  "trak",
  "Zapf",
  "Silf",
  "Glat",
  "Gloc",
  "Feat",
  "Sill",
];

export interface Axis {
  tag: string;
  min: number;
  default: number;
  max: number;
}

export interface FontInfo {
  /** Windows-platform (3) name records, by name ID. */
  names: Map<number, string>;
  axes: Axis[];
}

function readBase128(view: DataView, start: number): [number, number] {
  let value = 0;
  let pos = start;
  for (let i = 0; i < 5; i++) {
    const byte = view.getUint8(pos++);
    value = value * 128 + (byte & 0x7f);
    if ((byte & 0x80) === 0) return [value, pos];
  }
  throw new Error("Invalid UIntBase128");
}

function tag(view: DataView, pos: number): string {
  return String.fromCharCode(...[0, 1, 2, 3].map((i) => view.getUint8(pos + i)));
}

function readTables(bytes: Uint8Array): Map<string, DataView> {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  if (tag(view, 0) !== "wOF2") throw new Error("Not a WOFF2 file");
  const numTables = view.getUint16(12);
  const compressedSize = view.getUint32(20);

  const entries: { tag: string; length: number }[] = [];
  let pos = 48;
  for (let i = 0; i < numTables; i++) {
    const flags = view.getUint8(pos++);
    let name = KNOWN_TAGS[flags & 0x3f];
    if ((flags & 0x3f) === 63) {
      name = tag(view, pos);
      pos += 4;
    }
    if (name === undefined) throw new Error(`Unknown table index ${String(flags & 0x3f)}`);
    const version = flags >> 6;
    let length: number;
    [length, pos] = readBase128(view, pos);
    const glyfOrLoca = name === "glyf" || name === "loca";
    if ((glyfOrLoca && version === 0) || (!glyfOrLoca && version !== 0)) {
      [length, pos] = readBase128(view, pos); // transformed length is what's stored
    }
    entries.push({ tag: name, length });
  }

  const stream = brotliDecompressSync(bytes.subarray(pos, pos + compressedSize));
  const tables = new Map<string, DataView>();
  let offset = 0;
  for (const entry of entries) {
    tables.set(entry.tag, new DataView(stream.buffer, stream.byteOffset + offset, entry.length));
    offset += entry.length;
  }
  return tables;
}

function readNames(table: DataView): Map<number, string> {
  const count = table.getUint16(2);
  const storage = table.getUint16(4);
  const names = new Map<number, string>();
  for (let i = 0; i < count; i++) {
    const rec = 6 + i * 12;
    if (table.getUint16(rec) !== 3) continue; // Windows platform, UTF-16BE
    const nameId = table.getUint16(rec + 6);
    const length = table.getUint16(rec + 8);
    const start = storage + table.getUint16(rec + 10);
    const units: number[] = [];
    for (let j = 0; j < length; j += 2) units.push(table.getUint16(start + j));
    names.set(nameId, String.fromCharCode(...units));
  }
  return names;
}

function readAxes(table: DataView | undefined): Axis[] {
  if (table === undefined) return [];
  const fixed = (pos: number): number => table.getInt32(pos) / 65536;
  const axesOffset = table.getUint16(4);
  const axisCount = table.getUint16(8);
  const axisSize = table.getUint16(10);
  const axes: Axis[] = [];
  for (let i = 0; i < axisCount; i++) {
    const pos = axesOffset + i * axisSize;
    axes.push({
      tag: tag(table, pos),
      min: fixed(pos + 4),
      default: fixed(pos + 8),
      max: fixed(pos + 12),
    });
  }
  return axes;
}

export function readWoff2(bytes: Uint8Array): FontInfo {
  const tables = readTables(bytes);
  const name = tables.get("name");
  if (name === undefined) throw new Error("No name table");
  return { names: readNames(name), axes: readAxes(tables.get("fvar")) };
}
