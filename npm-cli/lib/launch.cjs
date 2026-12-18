'use strict';
const fs = require('node:fs');
const path = require('node:path');
const { spawn } = require('node:child_process');
const { createHash, randomBytes } = require('node:crypto');
const { once } = require('node:events');
const { openaiOverrides } = require('./config.cjs');

let frontendPath, backendPath, hotSwitch;
const tokenEnvironment = 'CODEXY_LOCAL_RPC_TOKEN';
const management = new Set(['login', 'logout', 'mcp', 'features', 'completion', 'app-server', 'debug', 'cloud', 'update']);

async function runFrontend(args, env) {
  const child = spawn(frontendPath, args, { env, stdio: 'inherit' });
  return (await once(child, 'exit'))[0] ?? 1;
}

async function startBackend(env, token = randomBytes(48).toString('base64url'), extraArgs = []) {
  const digest = createHash('sha256').update(token).digest('hex');
  const child = spawn(backendPath, ['--listen', 'ws://127.0.0.1:0', '--session-source', 'cli',
    '--ws-auth', 'capability-token', '--ws-token-sha256', digest, ...openaiOverrides(env), ...extraArgs], {
    env: { ...env, NO_COLOR: '1' }, stdio: ['ignore', 'ignore', 'pipe'], windowsHide: true,
  });
  try {
    const endpoint = await new Promise((resolve, reject) => {
      const timer = setTimeout(() => fail(new Error('Codexy backend startup timed out.')), 120_000);
      let buffer = '';
      let settled = false;
      function fail(error) {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        reject(error);
      }
      child.once('error', fail);
      child.once('exit', () => fail(new Error('Codexy backend stopped during startup. Check your Codex configuration.')));
      child.stderr.on('data', chunk => {
        if (settled) return;
        buffer += chunk.toString('utf8');
        const found = /listening on:\s+(ws:\/\/127\.0\.0\.1:[0-9]+)/.exec(buffer);
        if (found) {
          settled = true;
          clearTimeout(timer);
          resolve(found[1]);
        }
        buffer = buffer.slice(-8192);
      });
    });
    await require('./rpc.cjs').waitForBackend(endpoint, token, () => child.exitCode === null && child.signalCode === null);
    return { child, endpoint, token };
  } catch (error) {
    child.kill();
    throw error;
  }
}

async function stopBackend(backend) {
  if (backend.child.exitCode !== null || backend.child.signalCode !== null) return;
  const stopped = once(backend.child, 'exit');
  backend.child.kill();
  await Promise.race([stopped, new Promise(resolve => { setTimeout(resolve, 5000).unref(); })]);
}

async function main(args) {
  if (args[0] === 'fix-terminal') return require('./terminal-paste.cjs').command(args.slice(1));
  const root = require('./runtime.cjs').runtimeRoot();
  frontendPath = path.join(root, 'bin/codex.exe');
  backendPath = path.join(root, 'bin/codex-app-server.exe');
  const runtimeManifest = path.join(root, 'build-info.json');
  hotSwitch = fs.existsSync(runtimeManifest)
    ? JSON.parse(fs.readFileSync(runtimeManifest, 'utf8')).codexyHotSwitch === true
    : require('../provenance.json').hotSwitch === true;
  for (const file of [frontendPath, backendPath]) {
    if (!fs.existsSync(file)) throw new Error('The bundled Codexy runtime is missing. Reinstall @agentself/codexy.');
  }
  if (args.some(arg => ['--remote', '--remote-auth-token-env', '--no-daemon'].includes(arg)
      || arg.startsWith('--remote=') || arg.startsWith('--remote-auth-token-env='))) {
    throw new Error('Codexy manages its private backend. Omit --remote and --no-daemon.');
  }
  process.on('SIGINT', () => {});
  if (args.some(arg => ['--help', '-h', '--version', '-V'].includes(arg)) || management.has(args[0])) {
    return runFrontend(args, process.env);
  }
  require('./terminal-paste.cjs').startupHint();
  let backend = await startBackend(process.env);
  let legacyAuthFile = false;
  let control;
  let handoff;
  let exitCode;
  try {
    control = await require('./control.cjs').startControl(async options => {
      // The development shortcut may still target the previously validated 0.3 runtime.
      // That runtime keeps its original behavior until the hot build is activated.
      if (!hotSwitch) {
        const useFile = legacyAuthFile || options.authFile;
        const replacement = await startBackend(process.env, backend.token,
          useFile ? ['-c', 'cli_auth_credentials_store="file"'] : []);
        const previous = backend;
        backend = replacement;
        legacyAuthFile = useFile;
        await stopBackend(previous);
        return backend.endpoint;
      }
      if (backend.child.exitCode !== null || backend.child.signalCode !== null) throw new Error('The private backend has stopped.');
      const result = await require('./rpc.cjs').reloadRuntime(backend.endpoint, backend.token,
        { threadId: options.threadId, reloadCredentials: options.authFile });
      if (result.backendProcessId !== backend.child.pid) throw new Error('The reload reached a different backend.');
      return backend.endpoint;
    }, process.env, { prepareVscode: async threadId => {
      const { thread } = await require('./rpc.cjs').backendRequest(backend.endpoint, backend.token, 'thread/read', { threadId, includeTurns: false });
      handoff = await require('./vscode-handoff.cjs').prepareHandoff(thread.id, thread.cwd);
    } });
    exitCode = await runFrontend(['--remote', backend.endpoint, '--remote-auth-token-env', tokenEnvironment, ...args],
      { ...process.env, ...control.env, [tokenEnvironment]: backend.token });
  } finally {
    control?.server.closeAllConnections();
    control?.server.close();
    await new Promise(resolve => setTimeout(resolve, 300));
    await stopBackend(backend);
  }
  if (handoff && exitCode === 0) {
    if (backend.child.exitCode === null && backend.child.signalCode === null) throw new Error('The CLI backend is still stopping. Retry the saved conversation in VS Code.');
    try {
      await require('./vscode-handoff.cjs').openHandoff(handoff);
      console.error('Codexy: continued the same conversation in VS Code.');
    } catch (error) {
      console.error(`Codexy: ${error.message}\nResume the saved conversation with: codexy resume ${handoff.body.threadId}`);
      return 1;
    }
  }
  return exitCode;
}

main(process.argv.slice(2)).then(code => { process.exitCode = code; }).catch(error => {
  console.error(`Codexy: ${error.message}`);
  process.exitCode = 1;
});
