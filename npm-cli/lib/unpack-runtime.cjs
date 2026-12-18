'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { randomBytes, createHash } = require('node:crypto');
const { Transform } = require('node:stream');
const { pipeline } = require('node:stream/promises');
const { createBrotliDecompress } = require('node:zlib');

const required = ['bin/codex.exe', 'bin/codex-app-server.exe', 'bin/exec-server.exe'];
async function unpack(stage, metadata = require('../provenance.json').compressedRuntime,
                      directory = path.resolve(__dirname, '../vendor/patch-br')) {
  stage = path.resolve(stage);
  if (!path.basename(stage).startsWith('codexy-build-') || !metadata
      || Object.keys(metadata).sort().join('|') !== [...required].sort().join('|')) {
    throw new Error('Invalid compressed Codexy runtime manifest.');
  }
  for (const relative of required) {
    const destination = path.join(stage, relative);
    if (!destination.startsWith(stage + path.sep)) throw new Error('Invalid runtime output path.');
    fs.mkdirSync(path.dirname(destination), { recursive: true });
    const temporary = destination + '.codexy-' + randomBytes(8).toString('hex');
    const digest = createHash('sha256');
    try {
      await pipeline(fs.createReadStream(path.join(directory, relative + '.br')), createBrotliDecompress(),
        new Transform({ transform(chunk, encoding, callback) { digest.update(chunk); callback(null, chunk); } }),
        fs.createWriteStream(temporary, { flags: 'wx' }));
      if (digest.digest('hex') !== metadata[relative].sha256) throw new Error('Codexy runtime integrity check failed.');
      fs.renameSync(temporary, destination);
    } finally {
      if (fs.existsSync(temporary)) fs.unlinkSync(temporary);
    }
  }
}

if (require.main === module) {
  unpack(process.argv[2]).catch(() => {
    console.error('Codexy could not unpack or verify its runtime. Reinstall @agentself/codexy.');
    process.exitCode = 1;
  });
}
module.exports = { unpack };
