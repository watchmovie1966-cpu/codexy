/* Share official history state with the editor tab without adding chat UI. */
(() => {
  window.__codexyObserveHistory = function ({ React, useThreads, mergeThreads, useRunning, useTitles, useCurrent }) {
    const data = useThreads().data, threads = data || [];
    const items = mergeThreads(threads), running = useRunning(items), titles = useTitles(threads), current = useCurrent();
    const active = new Set(running.map(item => item.hostId + ':' + item.threadId));
    const rows = items.map(item => ({
      id: item.conversation?.conversationId || item.pendingThreadStart?.clientThreadId || item.key,
      hostId: item.conversation?.hostId || 'local',
      title: item.pendingThreadStart?.title || item.pendingWorktree?.label
        || titles.find(value => value.hostId === item.conversation?.hostId && value.threadId === item.conversation?.conversationId)?.title || '',
      cwd: item.conversation?.cwd || '', updatedAt: item.at,
      running: !!item.pendingThreadStart || (!!item.pendingWorktree && item.pendingWorktree.phase !== 'failed')
        || (!!item.conversation && active.has(item.conversation.hostId + ':' + item.conversation.conversationId)),
    }));
    React.useEffect(() => { if (data !== undefined) window.__codexyControl?.historySnapshot({ rows, current }); });
    return null;
  };
})();
