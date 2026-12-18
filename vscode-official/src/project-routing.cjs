'use strict';
const path = require('node:path');
const fs = require('node:fs/promises');
const { createHash } = require('node:crypto');

function directoryKey(value) {
  const normalized = path.normalize(path.resolve(value));
  return process.platform === 'win32' ? normalized.toLowerCase() : normalized;
}
async function existingDirectory(value) {
  if (typeof value !== 'string' || !path.isAbsolute(value)) throw new Error('请选择一个完整的本地文件夹路径。');
  let resolved;
  try {
    resolved = await fs.realpath(value);
    if (!(await fs.stat(resolved)).isDirectory()) throw new Error('not_directory');
  } catch { throw new Error('项目目录不存在或无法访问，请重新选择文件夹。'); }
  return resolved;
}
function projectCreationKey(cwd) {
  const hex = createHash('sha256').update('codexy-project:' + directoryKey(cwd)).digest('hex');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-5${hex.slice(13, 16)}-8${hex.slice(17, 20)}-${hex.slice(20, 32)}`;
}
function scopedParams(method, params, cwd, projectId) {
  if (!params) return params;
  const result = { ...params };
  if (method === 'thread/start' && cwd) {
    result.cwd = cwd;
    result.runtimeWorkspaceRoots = [cwd];
    if (projectId) result.projectId = projectId;
  }
  if (['thread/resume', 'turn/start', 'turn/steer'].includes(method)) {
    // These UI requests can carry the Explorer directory. Omission retains the
    // directory already stored on the thread instead of moving an old chat.
    delete result.cwd;
    delete result.runtimeWorkspaceRoots;
  }
  if (['thread/start', 'thread/resume', 'turn/start', 'turn/steer'].includes(method) && result.config) {
    result.config = { ...result.config };
    delete result.config.cwd;
    delete result.config.runtime_workspace_roots;
  }
  if (cwd && ['fuzzyFileSearch', 'fuzzyFileSearch/sessionStart'].includes(method)) result.roots = [cwd];
  return result;
}

module.exports = { directoryKey, existingDirectory, projectCreationKey, scopedParams };
