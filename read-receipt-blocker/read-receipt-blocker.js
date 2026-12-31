// ── Feature Manager ─────────────────────────────────────────────────────────
const FEATURES = [
  { id: 'tab-manager-container',  label: 'Tab Manager' },
  { id: 'gemini-frame',           label: 'Gemini' },
  { id: 'pr-dashboard-container', label: 'GitHub' },
  { id: 'json-viewer-container',  label: 'JSON Viewer' },
  { id: 'notes-container',        label: 'Notes' },
];

async function loadFeatureStates() {
  const data = await chrome.storage.local.get('htspFeatures');
  const states = data.htspFeatures || {};
  FEATURES.forEach(f => {
    const enabled = states[f.id] !== false; // default ON
    const tab = document.querySelector(`.tab[data-target="${f.id}"]`);
    if (tab) tab.style.display = enabled ? '' : 'none';

    // Also update dropdown items
    const dropdownItem = document.querySelector(`.dropdown-item[data-target="${f.id}"]`);
    if (dropdownItem) dropdownItem.style.display = enabled ? '' : 'none';
  });

  // If the currently active tab was hidden, switch to first visible tab
  const activeTab = document.querySelector('.tab.active');
  if (activeTab && activeTab.style.display === 'none') {
    const firstVisible = [...document.querySelectorAll('.tab')].find(t => t.style.display !== 'none');
    if (firstVisible) switchTab(firstVisible.dataset.target);
  }
}

async function setFeatureEnabled(featureId, enabled) {
  const data = await chrome.storage.local.get('htspFeatures');
  const states = data.htspFeatures || {};
  states[featureId] = enabled;
  await chrome.storage.local.set({ htspFeatures: states });
  await loadFeatureStates();
}

// ── Tab Manager Settings ────────────────────────────────────────────────────
let dedupePatterns = [];

async function loadDedupePatterns() {
  const data = await chrome.storage.local.get('dedupePatterns');
  dedupePatterns = data.dedupePatterns || [];
}

async function saveDedupePatterns() {
  await chrome.storage.local.set({ dedupePatterns });
}

function renderDedupePatterns() {
  const listEl = document.getElementById('dedupe-pattern-list');
  if (!listEl) return;

  if (dedupePatterns.length === 0) {
    listEl.innerHTML = '<div class="dedupe-empty">No patterns added</div>';
    return;
  }

  listEl.innerHTML = dedupePatterns.map((p, i) => `
    <div class="dedupe-pattern-item" data-index="${i}">
      <span class="dedupe-pattern-text">${escapeSettingHtml(p)}</span>
      <div class="dedupe-pattern-edit-container hidden">
        <input type="text" class="dedupe-edit-input" value="${escapeSettingHtml(p)}">
        <button class="dedupe-save-btn" data-index="${i}" title="Save">
          <svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 24 24" fill="currentColor"><path d="M20.5355 20.5355C22 19.0711 22 16.714 22 12C22 7.28595 22 4.92893 20.5355 3.46447C19.0711 2 16.714 2 12 2C7.28595 2 4.92893 2 3.46447 3.46447C2 4.92893 2 7.28595 2 12C2 16.714 2 19.0711 3.46447 20.5355C4.92893 22 7.28595 22 12 22C16.714 22 19.0711 22 20.5355 20.5355Z" opacity=".5"/><path d="M17.4545 6.90347C17.784 7.1545 17.8476 7.62509 17.5966 7.95457L10.7394 16.9546C10.6029 17.1338 10.393 17.2421 10.1678 17.2496C9.94267 17.2571 9.72605 17.163 9.57788 16.9933L6.43502 13.3933C6.16261 13.0812 6.19473 12.6075 6.50677 12.3351C6.8188 12.0626 7.29259 12.0948 7.565 12.4068L10.1034 15.3144L16.4034 7.04551C16.6545 6.71603 17.1251 6.65243 17.4545 6.90347Z"/></svg>
        </button>
      </div>
      <div class="dedupe-item-actions">
        <button class="dedupe-edit-btn" data-index="${i}" title="Edit">
          <svg xmlns="http://www.w3.org/2000/svg" width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/><path d="m15 5 4 4"/></svg>
        </button>
        <button class="dedupe-remove-btn" data-index="${i}" title="Remove">
          <svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="M19.0068 5L5.00684 19"/><path d="M19 19L5 5"/></svg>
        </button>
      </div>
    </div>
  `).join('');

  listEl.querySelectorAll('.dedupe-remove-btn').forEach(btn => {
    btn.addEventListener('click', async () => {
      const idx = parseInt(btn.dataset.index);
      dedupePatterns.splice(idx, 1);
      await saveDedupePatterns();
      renderDedupePatterns();
    });
  });

  listEl.querySelectorAll('.dedupe-edit-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      // Hide all other open edits
      listEl.querySelectorAll('.dedupe-pattern-item.is-editing').forEach(el => el.classList.remove('is-editing'));
      listEl.querySelectorAll('.dedupe-pattern-edit-container:not(.hidden)').forEach(el => el.classList.add('hidden'));
      listEl.querySelectorAll('.dedupe-pattern-text.hidden').forEach(el => el.classList.remove('hidden'));
      listEl.querySelectorAll('.dedupe-item-actions.hidden').forEach(el => el.classList.remove('hidden'));

      const idx = parseInt(btn.dataset.index);
      const itemEl = listEl.querySelector(`.dedupe-pattern-item[data-index="${idx}"]`);
      itemEl.classList.add('is-editing');
      itemEl.querySelector('.dedupe-pattern-text').classList.add('hidden');
      itemEl.querySelector('.dedupe-item-actions').classList.add('hidden');
      const editContainer = itemEl.querySelector('.dedupe-pattern-edit-container');
      editContainer.classList.remove('hidden');
      const input = editContainer.querySelector('.dedupe-edit-input');
      input.focus();
      input.selectionStart = input.selectionEnd = input.value.length;
    });
  });

  listEl.querySelectorAll('.dedupe-save-btn').forEach(btn => {
    btn.addEventListener('click', async () => {
      const idx = parseInt(btn.dataset.index);
      const itemEl = listEl.querySelector(`.dedupe-pattern-item[data-index="${idx}"]`);
      const newVal = itemEl.querySelector('.dedupe-edit-input').value.trim();
      
      if (newVal) {
        const isDuplicate = dedupePatterns.some((p, i) => i !== idx && p === newVal);
        if (!isDuplicate) {
          dedupePatterns[idx] = newVal;
          await saveDedupePatterns();
        }
      }
      renderDedupePatterns();
    });
  });

  listEl.querySelectorAll('.dedupe-edit-input').forEach(input => {
    input.addEventListener('keydown', async (e) => {
      if (e.key === 'Enter') {
        const btn = input.nextElementSibling;
        btn.click();
      } else if (e.key === 'Escape') {
        renderDedupePatterns();
      }
    });
  });
}

function showOptionsToast(msg = 'Saved') {
  const toast = document.getElementById('options-toast');
  if (!toast) return;
  toast.textContent = msg;
  toast.classList.add('visible');
  clearTimeout(showOptionsToast._t);
  showOptionsToast._t = setTimeout(() => toast.classList.remove('visible'), 1600);
}

function escapeSettingHtml(text) {
  return String(text ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

async function renderPanel() {
  const container = document.getElementById('read-receipt-container');
  if (!container) return;

  // Load feature states and PR Dashboard server URL
  const stored = await chrome.storage.local.get([
    'htspFeatures', 'prDashboardUrl', 'defaultTab', 'themeMode', 'tabAutoSleepMinutes'
  ]);
  const featureStates = stored.htspFeatures || {};
  const prDashboardUrl = stored.prDashboardUrl || 'http://127.0.0.1:8765';
  const defaultTab = stored.defaultTab || 'tab-manager-container';
  const themeMode = stored.themeMode || 'system';
  const tabAutoSleepMinutes = typeof stored.tabAutoSleepMinutes === 'number'
    ? stored.tabAutoSleepMinutes
    : 0;

  const DEFAULT_TAB_OPTIONS = [
    ...FEATURES,
    { id: 'read-receipt-container', label: 'Options' },
  ];
  const defaultTabOptionsHtml = DEFAULT_TAB_OPTIONS.map(t => {
    const selected = t.id === defaultTab ? 'selected' : '';
    const disabled = featureStates[t.id] === false ? 'disabled' : '';
    return `<option value="${t.id}" ${selected} ${disabled}>${t.label}</option>`;
  }).join('');

  const featureTogglesHtml = FEATURES.map(f => {
    const checked = featureStates[f.id] !== false ? 'checked' : '';
    return `
      <div class="setting-item">
        <label class="setting-text" for="feature-toggle-${f.id}">
          <span class="setting-title">${f.label}</span>
        </label>
        <label class="rrb-switch">
          <input type="checkbox" role="switch" id="feature-toggle-${f.id}" class="feature-toggle" data-feature="${f.id}" ${checked}>
          <span class="rrb-slider"></span>
        </label>
      </div>
    `;
  }).join('');

  const manifestVersion = (typeof chrome !== 'undefined' && chrome.runtime && chrome.runtime.getManifest)
    ? chrome.runtime.getManifest().version
    : '';

  const THEME_OPTIONS = [
    { id: 'system', label: 'System' },
    { id: 'light', label: 'Light' },
    { id: 'dark', label: 'Dark' },
  ];
  const themeSegmentsHtml = THEME_OPTIONS.map(t => `
    <button type="button" class="rrb-seg-btn ${themeMode === t.id ? 'active' : ''}" data-theme-mode="${t.id}" aria-pressed="${themeMode === t.id}">${t.label}</button>
  `).join('');

  container.innerHTML = `
    <div id="options-toast" role="status" aria-live="polite">Saved</div>
    <div class="setting-list">
      <div class="setting-group">
        <div class="setting-section-header">General</div>
        <div class="setting-section-card">
          <div class="setting-item">
            <div class="setting-text">
              <span class="setting-title">Theme</span>
            </div>
            <div class="rrb-segmented" role="group" aria-label="Theme">
              ${themeSegmentsHtml}
            </div>
          </div>
          <div class="setting-item">
            <label class="setting-text" for="default-tab-select">
              <span class="setting-title">Default Startup Tab</span>
            </label>
            <div class="rrb-select-wrap">
              <select id="default-tab-select" class="rrb-select">
                ${defaultTabOptionsHtml}
              </select>
              <svg xmlns="http://www.w3.org/2000/svg" class="rrb-select-chevron" aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M19 9L12 15L5 9"/></svg>
            </div>
          </div>
        </div>
      </div>

      <div class="setting-group">
        <div class="setting-section-header">Tab Manager</div>
        <div class="setting-section-card">
          <div class="setting-item">
            <label class="setting-text" for="tab-sleep-select">
              <span class="setting-title">Tab Auto-Sleep</span>
            </label>
            <div class="rrb-select-wrap">
              <select id="tab-sleep-select" class="rrb-select">
                <option value="0" ${tabAutoSleepMinutes === 0 ? 'selected' : ''}>Off</option>
                <option value="5" ${tabAutoSleepMinutes === 5 ? 'selected' : ''}>5 min</option>
                <option value="15" ${tabAutoSleepMinutes === 15 ? 'selected' : ''}>15 min</option>
                <option value="30" ${tabAutoSleepMinutes === 30 ? 'selected' : ''}>30 min</option>
                <option value="60" ${tabAutoSleepMinutes === 60 ? 'selected' : ''}>60 min</option>
              </select>
              <svg xmlns="http://www.w3.org/2000/svg" class="rrb-select-chevron" aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"><path d="M19 9L12 15L5 9"/></svg>
            </div>
          </div>
          <div class="setting-item dedupe-setting">
            <label class="setting-text" for="dedupe-pattern-input">
              <span class="setting-title">Dedupe URL Patterns</span>
            </label>
            <div class="dedupe-input-row">
              <input type="text" id="dedupe-pattern-input" placeholder="e.g. chat.google.com">
              <button type="button" id="dedupe-add-btn" class="dedupe-add-btn">Add</button>
            </div>
            <div id="dedupe-pattern-list" class="dedupe-pattern-list"></div>
          </div>
        </div>
      </div>

      <div class="setting-group">
        <div class="setting-section-header">PR Dashboard</div>
        <div class="setting-section-card">
          <div class="setting-item dedupe-setting">
            <label class="setting-text" for="prd-url-input">
              <span class="setting-title">Local Backend URL</span>
            </label>
            <div class="dedupe-input-row">
              <input type="url" id="prd-url-input" placeholder="http://127.0.0.1:8765" value="${escapeSettingHtml(prDashboardUrl)}">
              <button type="button" id="prd-url-save-btn" class="dedupe-add-btn">Save</button>
            </div>
          </div>
        </div>
      </div>

      <div class="setting-group">
        <div class="setting-section-header">Features</div>
        <div class="setting-section-card rrb-features-grid">
          ${featureTogglesHtml}
        </div>
      </div>

      <div class="setting-group">
        <div class="setting-section-header">Shortcuts</div>
        <div class="setting-section-card rrb-shortcuts-card">
          <div class="rrb-shortcut-row"><span>Focus search</span><span class="rrb-kbd-group"><kbd>/</kbd><kbd>Ctrl+K</kbd></span></div>
          <div class="rrb-shortcut-row"><span>Range / Multi-select</span><span class="rrb-kbd-group"><kbd>Shift+Click</kbd><kbd>Ctrl+Click</kbd></span></div>
          <div class="rrb-shortcut-row"><span>Open top match</span><span class="rrb-kbd-group"><kbd>Enter</kbd></span></div>
        </div>
      </div>

      <button type="button" id="reset-all-settings" class="reset-settings-btn">Reset All Settings</button>
      ${manifestVersion ? `<div class="options-version">HTSP v${escapeSettingHtml(manifestVersion)}</div>` : ''}
    </div>
  `;

  // Dedupe pattern handlers
  const dedupeInput = document.getElementById('dedupe-pattern-input');
  const dedupeAddBtn = document.getElementById('dedupe-add-btn');

  async function addPattern() {
    const val = dedupeInput.value.trim();
    if (val && !dedupePatterns.includes(val)) {
      dedupePatterns.push(val);
      await saveDedupePatterns();
      dedupeInput.value = '';
      renderDedupePatterns();
      showOptionsToast('Pattern added');
    }
  }

  dedupeAddBtn.addEventListener('click', addPattern);
  dedupeInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      addPattern();
    }
  });

   renderDedupePatterns();

  // PR Dashboard URL handler
  const prdUrlInput = document.getElementById('prd-url-input');
  const prdUrlSaveBtn = document.getElementById('prd-url-save-btn');
  async function savePrdUrl() {
    const val = (prdUrlInput.value || '').trim().replace(/\/+$/, '') || 'http://127.0.0.1:8765';
    try {
      const u = new URL(val);
      if (u.protocol !== 'http:' && u.protocol !== 'https:') throw new Error('Invalid protocol');
    } catch (_) {
      prdUrlSaveBtn.textContent = 'Invalid';
      prdUrlSaveBtn.classList.add('is-error');
      setTimeout(() => {
        prdUrlSaveBtn.textContent = 'Save';
        prdUrlSaveBtn.classList.remove('is-error');
      }, 1500);
      return;
    }
    await chrome.storage.local.set({ prDashboardUrl: val });
    prdUrlInput.value = val;
    prdUrlSaveBtn.textContent = 'Saved';
    prdUrlSaveBtn.classList.add('is-saved');
    setTimeout(() => {
      prdUrlSaveBtn.textContent = 'Save';
      prdUrlSaveBtn.classList.remove('is-saved');
    }, 1500);
  }
  prdUrlSaveBtn.addEventListener('click', savePrdUrl);
  prdUrlInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      savePrdUrl();
    }
  });

  // Theme mode segmented control handler
  container.querySelectorAll('.rrb-seg-btn').forEach(btn => {
    btn.addEventListener('click', async () => {
      const val = btn.dataset.themeMode;
      container.querySelectorAll('.rrb-seg-btn').forEach(b => {
        const active = b.dataset.themeMode === val;
        b.classList.toggle('active', active);
        b.setAttribute('aria-pressed', String(active));
      });
      await chrome.storage.local.set({ themeMode: val });
      if (typeof applyThemeMode === 'function') applyThemeMode(val);
      showOptionsToast();
    });
  });

  // Default startup tab handler
  const defaultTabSelect = document.getElementById('default-tab-select');
  defaultTabSelect.addEventListener('change', async (e) => {
    await chrome.storage.local.set({ defaultTab: e.target.value });
    showOptionsToast();
  });

  // Tab auto-sleep handler
  const tabSleepSelect = document.getElementById('tab-sleep-select');
  tabSleepSelect.addEventListener('change', async (e) => {
    await chrome.storage.local.set({ tabAutoSleepMinutes: parseInt(e.target.value, 10) || 0 });
    showOptionsToast();
  });

  // Feature toggles
  container.querySelectorAll('.feature-toggle').forEach(toggle => {
    toggle.addEventListener('change', async (e) => {
      const featureId = e.target.dataset.feature;
      const enabled = e.target.checked;
      await setFeatureEnabled(featureId, enabled);

      const opt = defaultTabSelect.querySelector(`option[value="${featureId}"]`);
      if (opt) opt.disabled = !enabled;
      if (!enabled && defaultTabSelect.value === featureId) {
        const fallback = [...defaultTabSelect.options].find(o => !o.disabled);
        if (fallback) {
          defaultTabSelect.value = fallback.value;
          await chrome.storage.local.set({ defaultTab: fallback.value });
        }
      }
      showOptionsToast();
    });
  });

  // Reset all settings
  document.getElementById('reset-all-settings').addEventListener('click', async () => {
    const btn = document.getElementById('reset-all-settings');
    if (btn.dataset.confirm !== 'true') {
      btn.textContent = 'Confirm Reset?';
      btn.classList.add('confirm');
      btn.dataset.confirm = 'true';
      setTimeout(() => {
        btn.textContent = 'Reset All Settings';
        btn.classList.remove('confirm');
        btn.dataset.confirm = '';
      }, 3000);
      return;
    }

    await chrome.storage.local.remove([
      'dedupePatterns', 'htspFeatures', 'prDashboardUrl', 'prDashboardState', 'prDashboardRepo',
      'defaultTab', 'themeMode', 'collapsedGroups', 'tabAutoSleepMinutes'
    ]);
    if (chrome.storage.session) {
      await chrome.storage.session.remove('prDashboardSession');
    }
    dedupePatterns = [];
    if (typeof applyThemeMode === 'function') applyThemeMode('system');
    await loadFeatureStates();
    renderPanel();
  });
}

let optionsRendered = false;

async function onOptionsActivated() {
  if (optionsRendered) return;
  optionsRendered = true;
  await loadDedupePatterns();
  await renderPanel();
}

document.addEventListener('DOMContentLoaded', async () => {
  await loadFeatureStates();
});

