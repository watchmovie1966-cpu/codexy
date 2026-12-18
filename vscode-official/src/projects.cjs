'use strict';
const vscode = require('vscode');
const path = require('node:path');
const { directoryKey, existingDirectory, projectCreationKey } = require('./codexy-project-routing.cjs');
const SELECTED = 'codexy.projectForNewChats';

class Projects {
  constructor(context, request, changed) {
    this.context = context;
    this.request = request;
    this.changed = changed;
    this.cache = null;
    this.loading = null;
    this.revision = 0;
    this.creating = new Map();
    this.threadCwds = new Map();
    this.events = new vscode.EventEmitter();
    this.onDidChangeTreeData = this.events.event;
    context.subscriptions.push(this.events, vscode.workspace.onDidChangeWorkspaceFolders(() => this.refresh()));
  }
  defaultCwd() {
    const saved = this.context.workspaceState.get(SELECTED);
    if (typeof saved === 'string' && path.isAbsolute(saved)) return saved;
    const active = vscode.window.activeTextEditor?.document.uri;
    return (active && vscode.workspace.getWorkspaceFolder(active)?.uri.fsPath) || vscode.workspace.workspaceFolders?.[0]?.uri.fsPath || null;
  }
  async load(force = false) {
    if (force) { this.cache = null; this.revision++; }
    if (this.cache && !force) return this.cache;
    if (!this.loading) {
      const revision = this.revision;
      this.loading = (async () => {
        const projects = [];
        let cursor = null;
        do {
          const result = await this.request('project/list', { limit: 100, cursor, sortKey: 'recencyAt' });
          projects.push(...result.data);
          cursor = result.nextCursor;
        } while (cursor);
        if (revision === this.revision) this.cache = projects;
      })().finally(() => { this.loading = null; });
    }
    await this.loading;
    // A project/changed event can precede its create response or arrive while
    // listing. Never turn an invalidated snapshot into a partial project list.
    return this.cache || this.load();
  }
  async entries() {
    return (await this.load()).flatMap(project => project.roots.map(root => ({
      kind: 'project', projectId: project.id, name: project.roots.length > 1 ? `${project.name} · ${path.basename(root.path) || root.path}` : project.name,
      cwd: root.path,
    })));
  }
  async ensure(value) {
    const cwd = await existingDirectory(value);
    const key = directoryKey(cwd);
    if (this.creating.has(key)) return this.creating.get(key);
    const operation = (async () => {
      const entries = await this.entries();
      const found = entries.find(item => directoryKey(item.cwd) === key);
      if (found) return found;
      const result = await this.request('project/create', { name: path.basename(cwd) || cwd, roots: [{ path: cwd }],
        metadata: { source: 'codexy' }, idempotencyKey: projectCreationKey(cwd) });
      this.refresh();
      this.changed?.();
      return { kind: 'project', projectId: result.project.id, name: result.project.name, cwd };
    })();
    this.creating.set(key, operation);
    try { return await operation; } finally { this.creating.delete(key); }
  }
  async select(cwd) {
    const project = await this.ensure(cwd);
    await this.context.workspaceState.update(SELECTED, project.cwd);
    this.changed?.();
    return project;
  }
  async browse() {
    const selected = await vscode.window.showOpenDialog({ canSelectFiles: false, canSelectFolders: true, canSelectMany: false,
      title: 'Codexy · 添加项目目录', openLabel: '使用此项目',
      ...(this.defaultCwd() ? { defaultUri: vscode.Uri.file(this.defaultCwd()) } : {}) });
    return selected?.[0]?.fsPath || null;
  }
  async choose(value) {
    if (typeof value === 'string') return this.select(value);
    if (value?.cwd) return this.select(value.cwd);
    if (value?.fsPath) return this.select(value.fsPath);
    const entries = await this.entries();
    const defaultCwd = this.defaultCwd();
    const choices = entries.map(entry => ({ label: entry.name, description: entry.cwd, cwd: entry.cwd }));
    if (defaultCwd && !choices.some(item => directoryKey(item.cwd) === directoryKey(defaultCwd))) {
      choices.unshift({ label: path.basename(defaultCwd) || defaultCwd, description: defaultCwd, cwd: defaultCwd });
    }
    choices.push({ label: '$(new-folder) 选择其他文件夹…', browse: true });
    const selected = await vscode.window.showQuickPick(choices, { title: 'Codexy · 选择新会话的项目', matchOnDescription: true });
    if (!selected) return null;
    const cwd = selected.browse ? await this.browse() : selected.cwd;
    return cwd ? this.select(cwd) : null;
  }
  observeThread(thread) {
    if (thread?.id && thread.cwd) this.threadCwds.set(thread.id, thread.cwd);
  }
  async cwdForThread(threadId) {
    if (!this.threadCwds.has(threadId)) this.observeThread((await this.request('thread/read', { threadId, includeTurns: false })).thread);
    return this.threadCwds.get(threadId) || null;
  }
  refresh(invalidate = true) {
    if (invalidate) { this.cache = null; this.revision++; }
    this.events.fire();
  }
  async threads(entry) {
    return this.request('thread/list', { cwd: entry.cwd, limit: 50, modelProviders: [], archived: false, sortKey: 'updated_at' });
  }
  async getChildren(element) {
    try {
      if (!element) {
        for (const folder of vscode.workspace.workspaceFolders || []) await this.ensure(folder.uri.fsPath);
        const entries = await this.entries();
        return entries.length ? entries : [{ kind: 'add', name: '添加项目目录…' }];
      }
      if (element.kind !== 'project') return [];
      const result = await this.threads(element);
      return [{ kind: 'new', cwd: element.cwd, projectId: element.projectId }, ...result.data
        .filter(thread => !thread.ephemeral && (thread.name || thread.preview))
        .map(thread => ({ kind: 'thread', thread, project: element }))];
    } catch (error) {
      return [{ kind: 'error', name: '项目列表暂不可用，点击刷新', detail: String(error.message || error) }];
    }
  }
  getTreeItem(element) {
    if (element.kind === 'project') {
      const item = new vscode.TreeItem(element.name, vscode.TreeItemCollapsibleState.Collapsed);
      item.id = 'project:' + element.projectId + ':' + directoryKey(element.cwd);
      item.description = element.cwd;
      item.tooltip = element.cwd;
      item.iconPath = new vscode.ThemeIcon('folder');
      item.contextValue = 'codexyProject';
      return item;
    }
    if (element.kind === 'thread') {
      const thread = element.thread;
      const item = new vscode.TreeItem(thread.name || thread.preview || '未命名会话');
      item.id = element.project.projectId + ':' + directoryKey(element.project.cwd) + ':' + thread.id;
      item.tooltip = (thread.cwd || element.project.cwd) + '\n' + (thread.name || thread.preview || '');
      item.iconPath = new vscode.ThemeIcon('comment-discussion');
      item.command = { command: 'codexy.openProjectThread', title: '打开会话', arguments: [thread.id] };
      return item;
    }
    const item = new vscode.TreeItem(element.kind === 'new' ? '新建会话' : element.name);
    item.iconPath = new vscode.ThemeIcon(element.kind === 'error' ? 'warning' : 'add');
    item.command = { command: element.kind === 'error' ? 'codexy.refreshProjects' : element.kind === 'add' ? 'codexy.addProject' : 'codexy.newProjectChat',
      title: element.kind === 'error' ? '刷新项目' : '新建项目会话', arguments: element.cwd ? [element.cwd] : [] };
    return item;
  }
}

module.exports = { Projects };
