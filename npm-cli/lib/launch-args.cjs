'use strict';

const management = new Set(['login', 'logout', 'mcp', 'features', 'completion', 'app-server', 'debug', 'cloud', 'update']);
const valueOptions = new Set(['-c', '--config', '--enable', '--disable', '-C', '--cd', '-m', '--model',
  '-p', '--profile', '-s', '--sandbox', '-a', '--ask-for-approval', '-i', '--image', '--local-provider', '--add-dir', '--env']);

function commandName(args) {
  for (let i = 0; i < args.length; i++) {
    const arg = args[i];
    if (arg === '--') return null;
    if (valueOptions.has(arg)) { i++; continue; }
    if (arg.startsWith('-')) continue;
    // Stop at the first positional argument: later words can be prompt text.
    return arg;
  }
  return null;
}

function isManagementCommand(args) { return management.has(commandName(args)); }

module.exports = { commandName, isManagementCommand };
