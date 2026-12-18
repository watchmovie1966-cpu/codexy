'use strict';
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const { randomUUID } = require('node:crypto');
const { parseTree, modify, applyEdits } = require('jsonc-parser');
const compatibilitySettings = {
  'terminal.integrated.enableWin32InputMode': true,
  'terminal.integrated.ignoreBracketedPasteMode': false,
};

function settingsPath(env = process.env) {
  if (env.VSCODE_PORTABLE) return path.resolve(env.VSCODE_PORTABLE, 'user-data/User/settings.json');
  const application = /code - insiders/i.test(env.VSCODE_EXEC_PATH || env.VSCODE_APP_ROOT || '') ? 'Code - Insiders' : 'Code';
  return path.join(env.APPDATA || path.join(os.homedir(), 'AppData/Roaming'), application, 'User/settings.json');
}

function readSettings(file) {
  let raw;
  try { raw = fs.readFileSync(file); }
  catch (error) { if (error.code === 'ENOENT') return { raw: null, text: '{}\n', values: {} }; throw new Error('Cannot read the VS Code settings file.'); }
  const text = raw.toString('utf8').replace(/^\uFEFF/, '');
  const errors = [];
  const tree = parseTree(text, errors, { allowTrailingComma: true });
  if (errors.length || tree?.type !== 'object') throw new Error('VS Code settings contain invalid JSON/JSONC; no settings were changed.');
  const values = {};
  const seen = new Set();
  for (const property of tree.children || []) {
    const [key, value] = property.children;
    if (Object.hasOwn(compatibilitySettings, key.value)) {
      if (seen.has(key.value)) throw new Error('VS Code settings contain a duplicate terminal paste setting; resolve it before retrying.');
      seen.add(key.value);
      values[key.value] = value.value;
    }
  }
  return { raw, text, values };
}

function fixTerminal(file = settingsPath()) {
  file = path.resolve(file);
  const original = readSettings(file);
  if (Object.entries(compatibilitySettings).every(([key, value]) => original.values[key] === value)) {
    return { settings: file, changed: false, backup: null };
  }
  let text = original.text;
  const eol = text.includes('\r\n') ? '\r\n' : '\n';
  for (const [key, value] of Object.entries(compatibilitySettings)) {
    text = applyEdits(text, modify(text, [key], value, { formattingOptions: { insertSpaces: true, tabSize: 4, eol } }));
  }
  const output = Buffer.from((original.raw?.subarray(0, 3).equals(Buffer.from([0xef, 0xbb, 0xbf])) ? '\uFEFF' : '') + text);
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const suffix = randomUUID();
  const backup = original.raw ? file + '.codexy-paste-backup-' + suffix : null;
  const temporary = file + '.codexy-' + suffix + '.tmp';
  try {
    // Preserve the user's comments, unrelated values, BOM and original bytes in a
    // private backup. Never log settings content or overwrite a concurrent edit.
    if (backup) fs.writeFileSync(backup, original.raw, { flag: 'wx', mode: 0o600 });
    fs.writeFileSync(temporary, output, { flag: 'wx', mode: 0o600 });
    for (let attempt = 0; ; attempt++) {
      if (original.raw) {
        if (!fs.readFileSync(file).equals(original.raw)) throw new Error('VS Code settings changed during repair; retry the command.');
      } else if (fs.existsSync(file)) throw new Error('VS Code settings were created during repair; retry the command.');
      try { fs.renameSync(temporary, file); break; }
      catch (error) {
        if (!['EPERM', 'EACCES', 'EBUSY'].includes(error.code)) throw error;
        if (attempt >= 6) throw new Error('VS Code settings are temporarily in use. Wait a moment and rerun codexy fix-terminal.');
        Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, Math.min(25 * 2 ** attempt, 400));
      }
    }
  } finally {
    if (fs.existsSync(temporary)) fs.unlinkSync(temporary);
  }
  return { settings: file, changed: true, backup };
}

function command(args, env = process.env, output = console.log) {
  if (args.length && !(args.length === 2 && args[0] === '--settings' && args[1])) {
    throw new Error('Usage: codexy fix-terminal [--settings <VS Code settings.json path>]');
  }
  const result = fixTerminal(args.length ? args[1] : settingsPath(env));
  output(result.changed ? 'Codexy: enabled reliable multiline paste for the VS Code terminal.' : 'Codexy: VS Code terminal paste settings are already configured.');
  output('Settings: ' + result.settings);
  if (result.backup) output('Backup: ' + result.backup);
  output('Open a new VS Code terminal, then use codexy resume to continue the saved conversation.');
  return 0;
}

function startupHint(env = process.env, output = console.error) {
  if (!/^vscode$/i.test(env.TERM_PROGRAM || '')) return;
  try {
    const { values } = readSettings(settingsPath(env));
    if (values['terminal.integrated.enableWin32InputMode'] !== true || values['terminal.integrated.ignoreBracketedPasteMode'] === true) {
      output('Codexy: for reliable multiline paste in VS Code, run "codexy fix-terminal", then open a new terminal.');
    }
  } catch { /* A settings-file problem must not block normal CLI startup. */ }
}

module.exports = { command, fixTerminal, readSettings, settingsPath, startupHint };
