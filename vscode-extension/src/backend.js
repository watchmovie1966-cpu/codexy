'use strict';

const { spawn } = require('node:child_process');
const { EventEmitter } = require('node:events');
const path = require('node:path');

class RpcError extends Error {
  constructor(error) {
    super(error.message || '后端请求失败');
    this.name = 'RpcError';
    this.code = error.code;
    this.data = error.data;
  }
}

class Backend extends EventEmitter {
  constructor(options) {
    super();
    this.options = options;
    this.pending = new Map();
    this.sequence = 0;
    this.closed = false;
  }

  async start() {
    const env = { ...process.env, ...(this.options.env || {}) };
    if (this.options.home) env.CODEX_HOME = this.options.home;
    const args = ['-u', path.join(__dirname, '..', 'server', 'runner.py'), '--backend', this.options.backend];
    if (this.options.testMode) args.push('--skip-plugin-startup');
    this.child = spawn(this.options.python, args, {
      cwd: this.options.cwd, env, windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'],
    });
    this.child.on('error', () => this._ended(new Error('无法启动后端，请检查 Codexy 的 Python 和后端路径设置。')));
    this.child.on('exit', (code) => this._ended(new Error(`后端已退出（${code ?? 'terminated'}）。可使用“重新连接后端”。`)));
    this.child.stdin.on('error', () => {});
    // Drain stderr without recording credentials, request payloads, or account data.
    this.child.stderr.resume();
    let buffer = '';
    this.child.stdout.setEncoding('utf8');
    this.child.stdout.on('data', (chunk) => {
      buffer += chunk;
      if (buffer.length > 128 * 1024 * 1024) {
        this._ended(new Error('后端消息过大，连接已关闭。'));
        this.child.kill();
        return;
      }
      let end;
      while ((end = buffer.indexOf('\n')) >= 0) {
        const line = buffer.slice(0, end);
        buffer = buffer.slice(end + 1);
        if (!line.trim()) continue;
        let message;
        try { message = JSON.parse(line); } catch { continue; }
        if (message.id !== undefined && !message.method) {
          const pending = this.pending.get(String(message.id));
          if (!pending) continue;
          clearTimeout(pending.timer);
          this.pending.delete(String(message.id));
          if (message.error) pending.reject(new RpcError(message.error));
          else pending.resolve(message.result);
        } else if (message.method && message.id !== undefined) {
          this.emit('request', message);
        } else if (message.method) {
          this.emit('notification', message);
        }
      }
    });
    const result = await this.request('initialize', {
      clientInfo: { name: this.options.clientName || 'codexy_vscode', version: '0.1.0', title: 'Codexy' },
      capabilities: { experimentalApi: true },
    });
    this.notify('initialized', {});
    if (this.options.prepareClient) await this.options.prepareClient(this);
    return result;
  }

  _write(message) {
    if (this.closed || !this.child?.stdin.writable) throw new Error('后端尚未连接。');
    this.child.stdin.write(JSON.stringify(message) + '\n');
  }

  request(method, params, timeout = 120000) {
    const id = ++this.sequence;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(String(id));
        reject(new Error(`后端请求超时：${method}`));
      }, timeout);
      this.pending.set(String(id), { resolve, reject, timer });
      try { this._write({ id, method, params }); } catch (error) {
        clearTimeout(timer);
        this.pending.delete(String(id));
        reject(error);
      }
    });
  }

  notify(method, params) { this._write({ method, params }); }
  respond(id, result) { this._write({ id, result }); }
  reject(id, message = '该客户端不支持此请求') { this._write({ id, error: { code: -32601, message } }); }

  _ended(error) {
    if (this.closed) return;
    this.closed = true;
    for (const pending of this.pending.values()) { clearTimeout(pending.timer); pending.reject(error); }
    this.pending.clear();
    this.emit('closed', error);
  }

  async close() {
    if (!this.child) return;
    const child = this.child;
    const exited = new Promise(resolve => child.once('exit', resolve));
    if (child.exitCode === null && child.signalCode === null) {
      child.stdin.end();
      let timer;
      await Promise.race([exited, new Promise(resolve => { timer = setTimeout(resolve, 10000); })]);
      clearTimeout(timer);
      if (child.exitCode === null && child.signalCode === null) {
        child.kill();
        await Promise.race([exited, new Promise(resolve => setTimeout(resolve, 2000))]);
      }
    }
    this._ended(new Error('连接已关闭。'));
  }
}

module.exports = { Backend, RpcError };
