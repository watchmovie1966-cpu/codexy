'use strict';
// Preserve JSONC comments and all unrelated runtime arguments.
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const assert = require('node:assert/strict');
const jsonc = require('../tools/node_modules/jsonc-parser');
const target = process.argv[2] || path.join(os.homedir(), '.vscode', 'argv.json');
const text = fs.existsSync(target) ? fs.readFileSync(target, 'utf8') : '{\n}\n';
const errors = [];
const before = jsonc.parse(text, errors, { allowTrailingComma: true });
if (errors.length || !before || Array.isArray(before)) throw new Error('VS Code runtime arguments are not a valid JSONC object');
const current = before['enable-proposed-api'] || [];
if (!Array.isArray(current) || current.some(x => typeof x !== 'string')) throw new Error('enable-proposed-api is not an extension ID array');
let changed = false;
if (!current.includes('*') && !current.includes('codexy-local.codexy')) {
  const updated = [...current, 'codexy-local.codexy'];
  const edits = jsonc.modify(text, ['enable-proposed-api'], updated, { formattingOptions: {
    insertSpaces: true, tabSize: 4, eol: text.includes('\r\n') ? '\r\n' : '\n',
  } });
  const output = jsonc.applyEdits(text, edits);
  const after = jsonc.parse(output);
  const previousRest = { ...before }, afterRest = { ...after };
  delete previousRest['enable-proposed-api']; delete afterRest['enable-proposed-api'];
  assert.deepEqual(previousRest, afterRest);
  assert.deepEqual(after['enable-proposed-api'], updated);
  fs.mkdirSync(path.dirname(target), { recursive: true });
  const temporary = target + '.codexy-tmp';
  fs.writeFileSync(temporary, output);
  fs.renameSync(temporary, target);
  changed = true;
}
console.log(JSON.stringify({ path: target, changed, authorizedExtension: 'codexy-local.codexy', previousAuthorization: current }));
