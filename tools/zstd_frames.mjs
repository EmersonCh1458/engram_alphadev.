#!/usr/bin/env node
/**
 * Decompress a DSH session log (concatenated zstd frames) to stdout.
 *
 * DSH appends one zstd frame per batch; Node's zstd decoder returns only the
 * first frame, so every frame is split on the zstd magic number and decoded
 * separately. This helper is optional: `engram capture --file plain.jsonl`
 * needs no Node at all.
 *
 * Usage: zstd_frames.mjs <session.v4.jsonl.zstd> [--first]
 *   --first   decode only the first frame (it holds the session JSON header)
 *             and print just that; ENGRAM_ZSTD_FIRST=1 is the env equivalent.
 *   default   decode every frame and print the concatenation.
 *
 * Exit codes: 2 = not a zstd file / helper unavailable / bad usage,
 *             3 = a frame failed.
 */
import fs from "node:fs";
import zlib from "node:zlib";

const args = process.argv.slice(2);
const firstOnly = args.includes("--first") || process.env.ENGRAM_ZSTD_FIRST === "1";
const files = args.filter((arg) => !arg.startsWith("-"));
const file = files[0];
if (!file) {
  process.stderr.write("usage: zstd_frames.mjs <session.v4.jsonl.zstd> [--first]\n");
  process.exit(2);
}
if (typeof zlib.zstdDecompressSync !== "function") {
  process.stderr.write(`node ${process.version} has no zstd support\n`);
  process.exit(2);
}

const MAGIC = Buffer.from([0x28, 0xb5, 0x2f, 0xfd]);
let buffer;
try {
  buffer = fs.readFileSync(file);
} catch (error) {
  process.stderr.write(`cannot read ${file}: ${error.message}\n`);
  process.exit(2);
}

const offsets = [];
let cursor = 0;
while ((cursor = buffer.indexOf(MAGIC, cursor)) !== -1) {
  offsets.push(cursor);
  cursor += MAGIC.length;
}
if (offsets.length === 0) {
  process.stderr.write(`${file} has no zstd frame\n`);
  process.exit(2);
}

if (firstOnly) {
  // Node's decoder stops after the first frame, which is exactly the frame the
  // session header lives in — no need to split anything.
  try {
    process.stdout.write(zlib.zstdDecompressSync(buffer.subarray(offsets[0])));
  } catch (error) {
    process.stderr.write(`frame 0 at ${offsets[0]} failed: ${error.message}\n`);
    process.exit(3);
  }
  process.exit(0);
}

const chunks = [];
for (let index = 0; index < offsets.length; index += 1) {
  const start = offsets[index];
  const end = index + 1 < offsets.length ? offsets[index + 1] : buffer.length;
  try {
    chunks.push(zlib.zstdDecompressSync(buffer.subarray(start, end)));
  } catch (error) {
    process.stderr.write(`frame ${index} at ${start} failed: ${error.message}\n`);
    process.exit(3);
  }
}
process.stdout.write(Buffer.concat(chunks));
