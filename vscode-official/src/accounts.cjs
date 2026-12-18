'use strict';
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const MANAGER = 'wannanbigpig.codex-accounts-manager';

function authIdentity(home) {
  try {
    const auth = JSON.parse(fs.readFileSync(path.join(home, 'auth.json'), 'utf8').replace(/^\uFEFF/, ''));
    const tokens = auth.tokens || {};
    let claims = {};
    try { claims = JSON.parse(Buffer.from((tokens.id_token || '').split('.')[1] || '', 'base64url').toString('utf8')); } catch { /* Some credential stores omit the ID token. */ }
    const identity = claims['https://api.openai.com/auth'] || {};
    return { accountId: tokens.account_id || identity.chatgpt_account_id,
      userId: identity.chatgpt_user_id || claims.sub, email: claims.email };
  } catch { return null; }
}

function sameAccount(account, identity) {
  // Email alone cannot distinguish two workspaces belonging to the same person.
  if (!account?.accountId || account.accountId !== identity?.accountId) return false;
  if (account.userId && identity.userId && account.userId !== identity.userId) return false;
  return true;
}

function readAccounts(storage) {
  let index;
  try { index = JSON.parse(fs.readFileSync(path.join(storage, MANAGER, 'accounts-index.json'), 'utf8').replace(/^\uFEFF/, '')); }
  catch { throw new Error('无法读取 Codex Accounts 的账号列表，请先在该插件中添加账号；已有凭证可用 /account reload 应用。'); }
  return (Array.isArray(index.accounts) ? index.accounts : []).filter(account =>
    typeof account.id === 'string' && typeof account.email === 'string' && typeof account.accountId === 'string');
}

async function selectAccount({ vscode, context, home, progress }) {
  const managerHome = path.resolve((process.env.CODEX_HOME || path.join(os.homedir(), '.codex')).replace(/^['"]|['"]$/g, ''));
  if (managerHome.toLowerCase() !== path.resolve(home).toLowerCase()) throw new Error('Codex Accounts 与 Codexy 使用不同主目录；请统一 CODEX_HOME，或用 /account reload 应用 Codexy 当前目录的凭证。');
  if (!(await vscode.commands.getCommands(true)).includes('codexAccounts.switchAccount')) {
    const extension = vscode.extensions.getExtension(MANAGER);
    if (!extension) throw new Error('请先安装 Codex Accounts Manager；已有凭证可用 /account reload 应用。');
    await extension.activate();
  }
  const accounts = readAccounts(path.dirname(context.globalStorageUri.fsPath));
  if (!accounts.length) throw new Error('Codex Accounts 中没有可用账号，请先添加账号。');
  const current = authIdentity(home);
  progress?.report({ message: '请选择要应用到当前 Codexy 的官方账号…' });
  const picked = await vscode.window.showQuickPick(accounts.map(account => ({
    label: account.email,
    description: [account.accountName, account.planType, sameAccount(account, current) ? '当前凭证' : ''].filter(Boolean).join(' · '),
    detail: `Workspace: ${account.accountId} · 选择后应用到当前 Codexy`, account,
  })), { title: 'Codexy · 切换官方账号', placeHolder: '即使 CLI 已选中此账号，也会重新应用到当前 Codexy', matchOnDescription: true, matchOnDetail: true });
  if (!picked) return false;
  // The manager returns void both on cancellation and when already active. Own the
  // picker so an explicit selection remains distinguishable from cancellation.
  const account = { ...picked.account, isActive: sameAccount(picked.account, authIdentity(home)) };
  try { await vscode.commands.executeCommand('codexAccounts.switchAccount', account); }
  catch { throw new Error('账号插件未完成切换，请查看 Codex Accounts 的提示。'); }
  if (!sameAccount(account, authIdentity(home))) throw new Error('当前凭证与所选账号或工作区不符，未报告切换成功，请查看 Codex Accounts 的提示。');
  return true;
}

module.exports = { selectAccount, sameAccount, authIdentity, readAccounts };
