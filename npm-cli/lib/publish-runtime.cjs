'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { randomUUID } = require('node:crypto');
const transient = new Set(['EPERM', 'EACCES', 'EBUSY', 'ENOTEMPTY', 'EEXIST']);
const pause = ms => Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);

function publishRuntime(stage, target, version, required, { retryMs = 10000, waitMs = 120000,
  rename = fs.renameSync, copy = fs.cpSync, sleep = pause, now = Date.now,
  alive = pid => { try { process.kill(pid, 0); return true; } catch (error) { return error.code !== 'ESRCH'; } },
} = {}) {
  const cache = path.dirname(target), marker = path.join(target, '.codexy-ready.json');
  if (path.dirname(stage) !== cache || !path.basename(stage).startsWith('codexy-build-')
      || path.basename(target) !== version || path.resolve(target) === path.resolve(cache)) throw new Error('Invalid runtime cache destination.');
  const ready = () => fs.existsSync(marker) && required.every(name => fs.existsSync(path.join(target, 'bin', name)));
  const deadline = now() + retryMs;
  for (;;) {
    if (ready()) return;
    try { rename(stage, target); return; }
    catch (error) {
      if (!transient.has(error.code)) throw error;
      if (now() >= deadline) break;
      sleep(100);
    }
  }
  // Some Windows watchers keep an extracted directory open. Copy to one
  // exclusively owned destination instead, publishing the ready marker last.
  console.error('Codexy: completing first-time runtime setup...');
  const ownerFile = path.join(target, '.codexy-installing.json');
  const owner = { pid: process.pid, nonce: randomUUID(), version };
  const waiting = now() + waitMs;
  for (;;) {
    if (ready()) return;
    try {
      fs.mkdirSync(target);
      fs.writeFileSync(ownerFile, JSON.stringify(owner), { flag: 'wx' });
      break;
    } catch (error) {
      if (error.code !== 'EEXIST') throw error;
      let previous;
      try { previous = JSON.parse(fs.readFileSync(ownerFile, 'utf8')); } catch { /* Another creator may still be writing it. */ }
      if (previous?.version === version && Number.isSafeInteger(previous.pid) && !alive(previous.pid)) {
        if (fs.lstatSync(target).isSymbolicLink()
            || path.dirname(fs.realpathSync(target)) !== fs.realpathSync(cache)) throw new Error('Invalid runtime recovery directory.');
        fs.rmSync(target, { recursive: true, force: true });
        continue;
      }
      if (now() >= waiting) throw new Error('Another runtime installation is incomplete. Retry after it finishes.');
      sleep(100);
    }
  }
  try {
    for (const entry of fs.readdirSync(stage)) {
      if (entry === '.codexy-ready.json') continue;
      copy(path.join(stage, entry), path.join(target, entry), { recursive: true, force: false, errorOnExist: true });
    }
    if (!required.every(name => fs.existsSync(path.join(target, 'bin', name)))) throw new Error('The runtime copy is incomplete.');
    fs.writeFileSync(marker, JSON.stringify({ version }), { flag: 'wx' });
    try { fs.unlinkSync(ownerFile); } catch (error) { if (!ready()) throw error; }
  } catch (error) {
    // Keep the ownership record so a later start can recover only our failed
    // cache directory. Never delete an unknown or user-supplied directory.
    throw error;
  }
}
module.exports = { publishRuntime };
