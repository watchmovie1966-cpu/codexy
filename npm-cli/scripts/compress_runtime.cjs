'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { pipeline } = require('node:stream/promises');
const { createBrotliCompress, constants } = require('node:zlib');

async function main() {
  const [source, destination, quality] = process.argv.slice(2);
  fs.mkdirSync(path.dirname(destination), { recursive: true });
  const temporary = destination + '.tmp';
  const input = fs.createReadStream(source);
  const output = fs.createWriteStream(temporary);
  const total = fs.statSync(source).size;
  const timer = setInterval(() => console.log(JSON.stringify({ file: path.basename(source), bytesRead: input.bytesRead, totalBytes: total, compressedBytes: output.bytesWritten })), 30_000);
  try {
    await pipeline(input, createBrotliCompress({ params: {
      [constants.BROTLI_PARAM_QUALITY]: Number(quality),
      [constants.BROTLI_PARAM_LGWIN]: 24,
    } }), output);
    fs.renameSync(temporary, destination);
  } finally { clearInterval(timer); if (fs.existsSync(temporary)) fs.unlinkSync(temporary); }
}
main().catch(error => { console.error(error.message); process.exitCode = 1; });
