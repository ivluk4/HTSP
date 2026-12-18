document.addEventListener('DOMContentLoaded', async () => {
  const { defaultTab, htspFeatures } = await chrome.storage.local.get(['defaultTab', 'htspFeatures']);
  const states = htspFeatures || {};
  const candidates = [
    defaultTab,
    'tab-manager-container',
    'gemini-frame',
    'json-viewer-container',
    'notes-container',
    'read-receipt-container',
  ].filter(Boolean);

  const target = candidates.find(id => {
    const el = document.querySelector(`.tab[data-target="${id}"]`);
    return el && states[id] !== false;
  }) || 'read-receipt-container';

  switchTab(target);
});
