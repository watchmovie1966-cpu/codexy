'use strict';
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { execFileSync } = require('node:child_process');
const { publishRuntime } = require('./publish-runtime.cjs');
const { version } = require('../package.json');
const { baseVersion } = require('../provenance.json');

function runtimeRoot() {
  if (process.env.CODEXY_RUNTIME_ROOT) return path.resolve(process.env.CODEXY_RUNTIME_ROOT);
  const cache = path.resolve(process.env.CODEXY_RUNTIME_CACHE || path.join(
    process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData/Local'), 'Codexy/runtime'));
  const target = path.join(cache, version);
  const marker = path.join(target, '.codexy-ready.json');
  const required = ['codex.exe', 'codex-app-server.exe', 'exec-server.exe', 'codex-code-mode-host.exe'];
  function ready() {
    return fs.existsSync(marker) && required.every(name => fs.existsSync(path.join(target, 'bin', name)));
  }
  if (ready()) return target;
  const dependency = require.resolve('@openai/codex-win32-x64/package.json');
  const official = JSON.parse(fs.readFileSync(dependency, 'utf8'));
  if (official.version !== baseVersion + '-win32-x64') throw new Error('The official Codex runtime dependency has an unexpected version.');
  const source = path.join(path.dirname(dependency), 'vendor/x86_64-pc-windows-msvc');
  fs.mkdirSync(cache, { recursive: true });
  const stage = fs.mkdtempSync(path.join(cache, 'codexy-build-'));
  // Only these directly owned cache directories may be moved or removed.
  if (path.dirname(stage) !== cache || path.dirname(target) !== cache) throw new Error('Invalid runtime cache destination.');
  console.error('Codexy: preparing the runtime for its first start...');
  try {
    fs.cpSync(source, stage, { recursive: true });
    if (fs.existsSync(path.join(__dirname, '../vendor/patch-br'))) {
      execFileSync(process.execPath, [path.join(__dirname, 'unpack-runtime.cjs'), stage], {
        stdio: ['ignore', 'inherit', 'inherit'], windowsHide: true,
      });
    } else {
      fs.cpSync(path.join(__dirname, '../vendor/patch'), stage, { recursive: true });
    }
    fs.writeFileSync(path.join(stage, '.codexy-ready.json'), JSON.stringify({ version }));
    publishRuntime(stage, target, version, required);
    return target;
  } finally {
    if (fs.existsSync(stage)) {
      try { fs.rmSync(stage, { recursive: true, force: true }); }
      catch (error) { if (!ready()) throw error; }
    }
  }
}

module.exports = { runtimeRoot };
