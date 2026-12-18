/* Isolated test host only. Production HTML is returned unchanged. */
(() => {
  const documentIdentity = crypto.randomUUID();
  const acquire = window.acquireVsCodeApi;
  let api;
  let continuity;
  function sampleChat() {
    if (!continuity) return;
    continuity.samples++;
    if (!document.body.innerText.includes(continuity.marker)) continuity.historyDisappeared = true;
    if (!continuity.editor.isConnected) continuity.editorDetached = true;
  }
  const observer = new MutationObserver(sampleChat);
  observer.observe(document.documentElement, { subtree: true, childList: true, characterData: true });
  setInterval(sampleChat, 16);
  window.acquireVsCodeApi = (...args) => { api = acquire(...args); return api; };
  window.addEventListener('message', async ({ data }) => {
    if (data?.type !== 'codexy-probe' || !api) return;
    const action = data.action;
    try {
    const editable = [...document.querySelectorAll('[contenteditable]:not([contenteditable="false"]),textarea')].find(x => x.offsetParent !== null);
    if (action?.type === 'monitor-chat') {
      if (!editable || !document.body.innerText.includes(action.marker)) throw new Error('Chat continuity baseline is unavailable');
      continuity = { marker: action.marker, editor: editable, samples: 0, historyDisappeared: false, editorDetached: false };
      sampleChat();
    }
    if (action?.type === 'click') {
      const pattern = new RegExp(action.pattern, 'i');
      const element = [...document.querySelectorAll(action.selector || 'button,[role="menuitem"],[role="menuitemradio"],[role="option"]')]
        .find(x => x.offsetParent !== null && !x.disabled && pattern.test([x.getAttribute('aria-label'), x.title, x.innerText].filter(Boolean).join(' ')));
      if (!element) throw new Error('Probe target not found: ' + action.pattern);
      if (action.pointer) {
        element.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, cancelable: true, button: 0, buttons: 1, pointerType: 'mouse', pointerId: 1, isPrimary: true }));
        element.dispatchEvent(new PointerEvent('pointerup', { bubbles: true, cancelable: true, button: 0, buttons: 0, pointerType: 'mouse', pointerId: 1, isPrimary: true }));
      }
      element.click();
      await new Promise(resolve => setTimeout(resolve, 250));
    }
    if (action?.type === 'key') {
      const element = [...document.querySelectorAll(action.selector || '[role="slider"]')].find(x => x.offsetParent !== null);
      if (!element) throw new Error('Probe keyboard target not found');
      element.focus();
      element.dispatchEvent(new KeyboardEvent('keydown', { key: action.key, code: action.key, bubbles: true, cancelable: true }));
      await new Promise(resolve => setTimeout(resolve, 300));
    }
    if (action?.type === 'history-search') {
      const input = document.querySelector('[data-codexy-history-search] input');
      if (!input) throw new Error('History search is not available');
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, action.text);
      input.dispatchEvent(new Event('input', { bubbles: true }));
      await new Promise(resolve => setTimeout(resolve, 200));
    }
    if (action?.type === 'send' || action?.type === 'input') {
      if (!editable) throw new Error('Official composer not found');
      editable.focus();
      if (editable.tagName === 'TEXTAREA') {
        Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value').set.call(editable, action.text);
        editable.dispatchEvent(new Event('input', { bubbles: true }));
      } else {
        document.execCommand('selectAll', false);
        document.execCommand('insertText', false, action.text);
      }
      await new Promise(resolve => setTimeout(resolve, 150));
      if (action.type === 'send') {
        const send = [...document.querySelectorAll('button')].find(x => !x.disabled && x.offsetParent !== null && /send|submit|发送|提交/i.test([x.getAttribute('aria-label'), x.title, x.innerText].join(' ')));
        if (send) send.click();
        else editable.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', keyCode: 13, which: 13, bubbles: true, cancelable: true }));
      }
    }
    api.postMessage({ type: 'codexy-probe-result', id: data.id, result: {
      documentIdentity,
      continuity: continuity && { samples: continuity.samples, historyDisappeared: continuity.historyDisappeared, editorDetached: continuity.editorDetached },
      text: document.body.innerText.slice(-40000),
      composerFocused: !!editable && (document.activeElement === editable || editable.contains(document.activeElement)),
      history: (() => {
        const panel = document.querySelector('[data-codexy-pinned-history]');
        const body = panel?.querySelector('[data-codexy-history-body]');
        const bounds = panel?.getBoundingClientRect(), editorBounds = editable?.getBoundingClientRect();
        return { visible: !!panel && panel.offsetParent !== null, expanded: !!body && body.offsetParent !== null,
          composerClear: !!bounds && !!editorBounds && bounds.bottom <= editorBounds.top + 2 && editorBounds.bottom <= innerHeight + 2,
          items: [...panel?.querySelectorAll('[data-codexy-history-id]') || []].map(row => ({
            id: row.getAttribute('data-codexy-history-id'), running: row.getAttribute('data-running') === 'true', text: row.innerText,
            working: !!row.querySelector('[role="status"][aria-label="Working"]'),
            html: row.outerHTML.slice(0, 6000),
          })) };
      })(),
      project: (() => {
        const container = document.querySelector('[data-codexy-project]');
        const button = container?.querySelector('[data-codexy-project-picker]');
        const menu = container?.querySelector('[role="menu"]');
        const location = document.querySelector('[data-composer-navigation-target="run-location"]');
        const barBounds = container?.getBoundingClientRect(), locationBounds = location?.getBoundingClientRect();
        const menuClipped = (() => {
          if (!menu) return false;
          const rect = menu.getBoundingClientRect();
          if (rect.bottom > innerHeight || rect.top < 0) return true;
          if (menu.matches(':popover-open')) return !menu.contains(document.elementFromPoint(rect.left + rect.width / 2, rect.top + rect.height / 2));
          for (let node = menu.parentElement; node; node = node.parentElement) {
            const style = getComputedStyle(node), bounds = node.getBoundingClientRect();
            if (/(hidden|clip|auto|scroll)/.test(style.overflowY) && (rect.top < bounds.top - 1 || rect.bottom > bounds.bottom + 1)) return true;
          }
          return false;
        })();
        return { text: container?.innerText, title: button?.title, disabled: button?.disabled,
          connected: container?.isConnected, menuClipped, menuPosition: menu ? getComputedStyle(menu).position : null,
          besideRunLocation: !!location && location.nextElementSibling === container,
          sameRow: !!barBounds && !!locationBounds && Math.abs((barBounds.top + barBounds.bottom - locationBounds.top - locationBounds.bottom) / 2) < 8,
          };
      })(),
      editables: [...document.querySelectorAll('[contenteditable],textarea')].map(x => ({ tag: x.tagName, label: x.getAttribute('aria-label'), placeholder: x.getAttribute('placeholder'), editable: x.getAttribute('contenteditable'), text: x.innerText, visible: x.offsetParent !== null })),
      buttons: [...document.querySelectorAll('button')].filter(x => x.offsetParent !== null).map(x => ({ label: x.getAttribute('aria-label'), title: x.title, disabled: x.disabled, text: x.innerText.slice(0, 100) })).slice(-50),
      options: [...document.querySelectorAll('[role="menuitem"],[role="menuitemradio"],[role="menuitemcheckbox"],[role="option"],[role="slider"]')].filter(x => x.offsetParent !== null).map(x => ({ role: x.getAttribute('role'), label: x.getAttribute('aria-label'), text: x.innerText, checked: x.getAttribute('aria-checked'), value: x.getAttribute('aria-valuetext'), min: x.getAttribute('aria-valuemin'), max: x.getAttribute('aria-valuemax'), now: x.getAttribute('aria-valuenow') })),
      images: document.querySelectorAll('img').length,
      menuHtml: document.querySelector('[role="menu"]')?.outerHTML.slice(0, 60000),
    } });
    } catch (error) { api.postMessage({ type: 'codexy-probe-result', id: data.id, result: { probeError: String(error) } }); }
  });
})();
