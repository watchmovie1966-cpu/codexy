'use strict';

async function readBackendAccount(request) {
  // account/read follows the global provider, which may still be a relay.
  // The managed-session API reads AuthManager's cached identity without loading
  // changed credentials from disk or consulting a different provider.
  const sessions = await request('accountSession/list', { refreshWorkspaceMetadata: false });
  const current = sessions.sessions.find(session => session.isActive && session.sessionId === sessions.activeSessionId);
  if (current) return { account: { email: current.email, workspaceName:
    current.workspaces.find(workspace => workspace.accountId === current.selectedWorkspaceAccountId)?.name },
    workspaceRouting: { chatgptAccountId: current.selectedWorkspaceAccountId } };
  return request('account/read', { refreshToken: false });
}

async function readStatus(request, threadId, preferred) {
  const [configuration, selected] = await Promise.all([
    request('config/read', {}), threadId ? request('thread/read', { threadId }) : null,
  ]);
  const config = configuration.config;
  const thread = selected?.thread;
  const provider = thread?.modelProvider || preferred || config.model_provider || 'openai';
  const definition = config.model_providers?.[provider];
  const official = provider === 'openai' || provider === 'openai-compat' || definition?.requires_openai_auth === true;
  const result = { threadId: thread?.id || null, provider, model: thread?.model || config.model || null,
    account: official ? 'Unavailable' : 'Provider credentials', rateLimitRows: [] };
  // A thread-scoped read selects the effective provider. Without it, this API
  // reads the global default and can return an unrelated account's usage.
  const [account, limits] = await Promise.allSettled([
    official ? readBackendAccount(request) : null,
    threadId || provider === (config.model_provider || 'openai')
      ? request('account/rateLimits/read', { ...(threadId ? { threadId } : {}), excludeResetCreditDetails: true })
      : Promise.reject(new Error('usageUnavailable')),
  ]);
  if (official && account.status === 'fulfilled') {
    const value = account.value?.account;
    result.account = value?.email || (value?.type === 'apiKey' ? 'API key' : 'Unavailable');
    result.workspace = value?.workspaceName || null;
    result.accountId = account.value?.workspaceRouting?.chatgptAccountId || null;
  }
  if (limits.status === 'fulfilled') {
    const value = limits.value;
    const snapshots = value.rateLimitsByLimitId && Object.keys(value.rateLimitsByLimitId).length
      ? Object.values(value.rateLimitsByLimitId) : [value.rateLimits];
    for (const snapshot of snapshots.filter(Boolean)) {
      for (const bucket of [snapshot.primary, snapshot.secondary].filter(Boolean)) {
        result.rateLimitRows.push({ limitName: snapshot.limitName || snapshot.limitId || null, bucket: {
          usedPercent: bucket.usedPercent, windowDurationMins: bucket.windowDurationMins, resetsAt: bucket.resetsAt,
        } });
      }
    }
  } else {
    const error = limits.reason;
    result.usageMessage = error?.data?.reason === 'usageUnavailable' || /usage.*unavailable|usageUnavailable/.test(String(error?.message))
      ? '当前渠道未提供额度查询' : '当前渠道额度暂时无法读取';
  }
  return result;
}

module.exports = { readStatus };
