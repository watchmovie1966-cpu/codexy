'use strict';
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const { parse } = require('smol-toml');

function openaiOverrides(env = process.env) {
  const home = env.CODEX_HOME || path.join(os.homedir(), '.codex');
  const file = env.CODEXY_CONFIG_FILE || path.join(home, 'codexy.toml');
  if (!fs.existsSync(file)) return [];
  let config;
  try { config = parse(fs.readFileSync(file, 'utf8').replace(/^\uFEFF/, '')); }
  catch { throw new Error('Cannot read the Codexy-only codexy.toml configuration'); }
  const provider = config.model_providers?.openai || {};
  const args = [];
  for (const table of ['http_headers', 'env_http_headers']) {
    const headers = provider[table] || {};
    if (!headers || typeof headers !== 'object' || Array.isArray(headers)) throw new Error('Codexy OpenAI headers must be a TOML table');
    for (const [name, value] of Object.entries(headers)) {
      if (!/^[A-Za-z0-9_-]+$/.test(name) || typeof value !== 'string' || /[\r\n]/.test(value)) {
        throw new Error('Codexy OpenAI headers require valid names and single-line string values');
      }
      args.push('-c', `model_providers.openai.${table}.${name}=${JSON.stringify(value)}`);
    }
  }
  return args;
}
module.exports = { openaiOverrides };
