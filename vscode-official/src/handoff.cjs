'use strict';

// Runtime recycling is an internal handoff, not a user-visible conversation close/start.
// Keep permanent lifecycle changes and real turn activity observable.
function isTransientHandoff(message, threadIds) {
  const id = message.params?.threadId || message.params?.thread?.id;
  if (!id || !threadIds?.has(id)) return false;
  if (message.method === 'thread/closed' || message.method === 'thread/started') return true;
  if (message.method !== 'thread/status/changed') return false;
  const status = message.params?.status?.type || message.params?.status;
  return status === 'notLoaded' || status === 'idle';
}

module.exports = { isTransientHandoff };
