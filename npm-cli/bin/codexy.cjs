#!/usr/bin/env node
'use strict';
const path = require('node:path');
const { spawn } = require('node:child_process');

if (process.platform !== 'win32' || process.arch !== 'x64') {
  console.error('This Codexy build supports Windows x64.');
  process.exitCode = 1;
} else {
  const jobRunner = path.join(__dirname, '../vendor/job-runner.exe');
  const worker = path.join(__dirname, '../lib/launch.cjs');
  process.on('SIGINT', () => {});
  const child = spawn(jobRunner, [process.execPath, worker, ...process.argv.slice(2)], { stdio: 'inherit' });
  child.once('error', () => {
    console.error('Codexy could not start its bundled runtime. Reinstall @agentself/codexy.');
    process.exitCode = 1;
  });
  child.once('exit', code => { process.exitCode = code ?? 1; });
}
