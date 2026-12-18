let showLinks = false;
let renderTimeout;

const icons = {
  merge: '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="M8 5C8 6.6569 6.6569 8 5 8C3.3431 8 2 6.6569 2 5C2 3.3431 3.3431 2 5 2C6.6569 2 8 3.3431 8 5Z"/><path d="M22 19C22 20.6569 20.6569 22 19 22C17.3431 22 16 20.6569 16 19C16 17.3431 17.3431 16 19 16C20.6569 16 22 17.3431 22 19Z"/><path d="M5 8V22"/><path d="M5 8C5 14.5 9.5 19 16 19"/></svg>',
  link: '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="M10.0464 14C8.54044 12.4882 8.67609 9.90087 10.3494 8.22108L15.197 3.35462C16.8703 1.67483 19.4476 1.53865 20.9536 3.05046C22.4596 4.56228 22.3239 7.14956 20.6506 8.82935L18.2268 11.2626"/><path d="M13.9536 10C15.4596 11.5118 15.3239 14.0991 13.6506 15.7789L11.2268 18.2121L8.80299 20.6454C7.12969 22.3252 4.55237 22.4613 3.0464 20.9495C1.54043 19.4377 1.67609 16.8504 3.34939 15.1706L5.77323 12.7373"/></svg>',
  pin: '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="M2 22L6.65323 17.342M19.0716 8.03562L15.9894 4.9502C13.8823 2.84101 12.8288 1.78641 11.6973 2.03606C10.5657 2.28571 10.0527 3.68593 9.02665 6.48636L8.3322 8.38177C8.05866 9.12835 7.92189 9.50164 7.67582 9.79038C7.56541 9.91994 7.43978 10.0357 7.30167 10.1351C6.99386 10.3567 6.61092 10.4623 5.84504 10.6735C4.11881 11.1494 3.2557 11.3873 2.93045 11.9521C2.78985 12.1962 2.71668 12.4734 2.71846 12.7552C2.72258 13.4071 3.35561 14.0408 4.62169 15.3081L8.73837 19.429C10.0125 20.7044 10.6496 21.3421 11.3052 21.3431C11.5816 21.3435 11.8532 21.2717 12.0933 21.1347C12.6629 20.8096 12.9021 19.9401 13.3806 18.2012C13.5909 17.4366 13.6961 17.0543 13.9169 16.7466C14.0136 16.6119 14.1257 16.489 14.251 16.3805C14.5372 16.1326 14.9081 15.9933 15.6498 15.7146L17.5669 14.9943C20.3364 13.9537 21.7211 13.4335 21.9652 12.3049C22.2092 11.1764 21.1633 10.1295 19.0716 8.03562Z"/></svg>',
  reload: '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="M3.67981 13L3.67981 11.3333C3.67981 6.73096 7.4402 3 12.0789 3C15.1178 3 17.7799 4.60136 19.2545 7M2 11.3333L3.67981 13L5.35962 11.3333"/><path d="M20.3139 11V12.6667C20.3139 17.269 16.5391 21 11.8827 21C8.83213 21 6.15995 19.3986 4.67969 17M22.0001 12.6667L20.3139 11L18.6277 12.6667"/></svg>',
  close: '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="M20.5001 6H3.5"/><path d="M18.8332 8.5L18.3732 15.3991C18.1962 18.054 18.1077 19.3815 17.2427 20.1907C16.3777 21 15.0473 21 12.3865 21H11.6132C8.95235 21 7.62195 21 6.75694 20.1907C5.89194 19.3815 5.80344 18.054 5.62644 15.3991L5.1665 8.5"/><path d="M9.5 11L10 16"/><path d="M14.5 11L14 16"/><path d="M6.5 6C6.55588 6 6.58382 6 6.60915 5.99936C7.43259 5.97849 8.15902 5.45491 8.43922 4.68032C8.44784 4.65649 8.45667 4.62999 8.47434 4.57697L8.57143 4.28571L8.57143 4.2857C8.65431 4.03708 8.69575 3.91275 8.75071 3.8072C8.97001 3.38607 9.37574 3.09364 9.84461 3.01877C9.96213 3 10.0932 3 10.3553 3H13.6447C13.9068 3 14.0379 3 14.1554 3.01877C14.6243 3.09364 15.03 3.38607 15.2493 3.8072C15.3043 3.91276 15.3457 4.03708 15.4286 4.28571L15.5257 4.57697L15.5258 4.57733C15.5433 4.63004 15.5522 4.65656 15.5608 4.68032C15.841 5.45491 16.5674 5.97849 17.3909 5.99936C17.4162 6 17.4441 6 17.5 6"/></svg>',
  folderOpen: '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="M14.5 6.5H17.5M17.5 6.5H20.5M17.5 6.5V9.5M17.5 6.5V3.5"/><path d="M6.5 10.5C4.61438 10.5 3.67157 10.5 3.08579 9.91421C2.5 9.32843 2.5 8.38562 2.5 6.5C2.5 4.61438 2.5 3.67157 3.08579 3.08579C3.67157 2.5 4.61438 2.5 6.5 2.5C8.38562 2.5 9.32843 2.5 9.91421 3.08579C10.5 3.67157 10.5 4.61438 10.5 6.5C10.5 8.38562 10.5 9.32843 9.91421 9.91421C9.32843 10.5 8.38562 10.5 6.5 10.5Z"/><path d="M17.5 21.5C15.6144 21.5 14.6716 21.5 14.0858 20.9142C13.5 20.3284 13.5 19.3856 13.5 17.5C13.5 15.6144 13.5 14.6716 14.0858 14.0858C14.6716 13.5 15.6144 13.5 17.5 13.5C19.3856 13.5 20.3284 13.5 20.9142 14.0858C21.5 14.6716 21.5 15.6144 21.5 17.5C21.5 19.3856 21.5 20.3284 20.9142 20.9142C20.3284 21.5 19.3856 21.5 17.5 21.5Z"/><path d="M6.5 21.5C4.61438 21.5 3.67157 21.5 3.08579 20.9142C2.5 20.3284 2.5 19.3856 2.5 17.5C2.5 15.6144 2.5 14.6716 3.08579 14.0858C3.67157 13.5 4.61438 13.5 6.5 13.5C8.38562 13.5 9.32843 13.5 9.91421 14.0858C10.5 14.6716 10.5 15.6144 10.5 17.5C10.5 19.3856 10.5 20.3284 9.91421 20.9142C9.32843 21.5 8.38562 21.5 6.5 21.5Z"/></svg>',
  ungroup: '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="M6.5 10.5C4.61438 10.5 3.67157 10.5 3.08579 9.91421C2.5 9.32843 2.5 8.38562 2.5 6.5C2.5 4.61438 2.5 3.67157 3.08579 3.08579C3.67157 2.5 4.61438 2.5 6.5 2.5C8.38562 2.5 9.32843 2.5 9.91421 3.08579C10.5 3.67157 10.5 4.61438 10.5 6.5C10.5 8.38562 10.5 9.32843 9.91421 9.91421C9.32843 10.5 8.38562 10.5 6.5 10.5Z"/><path d="M17.5 21.5C15.6144 21.5 14.6716 21.5 14.0858 20.9142C13.5 20.3284 13.5 19.3856 13.5 17.5C13.5 15.6144 13.5 14.6716 14.0858 14.0858C14.6716 13.5 15.6144 13.5 17.5 13.5C19.3856 13.5 20.3284 13.5 20.9142 14.0858C21.5 14.6716 21.5 15.6144 21.5 17.5C21.5 19.3856 21.5 20.3284 20.9142 20.9142C20.3284 21.5 19.3856 21.5 17.5 21.5Z"/><path d="M6.5 21.5C4.61438 21.5 3.67157 21.5 3.08579 20.9142C2.5 20.3284 2.5 19.3856 2.5 17.5C2.5 15.6144 2.5 14.6716 3.08579 14.0858C3.67157 13.5 4.61438 13.5 6.5 13.5C8.38562 13.5 9.32843 13.5 9.91421 14.0858C10.5 14.6716 10.5 15.6144 10.5 17.5C10.5 19.3856 10.5 20.3284 9.91421 20.9142C9.32843 21.5 8.38562 21.5 6.5 21.5Z"/><path d="M17.5 10.5C15.6144 10.5 14.6716 10.5 14.0858 9.91421C13.5 9.32843 13.5 8.38562 13.5 6.5C13.5 4.61438 13.5 3.67157 14.0858 3.08579C14.6716 2.5 15.6144 2.5 17.5 2.5C19.3856 2.5 20.3284 2.5 20.9142 3.08579C21.5 3.67157 21.5 4.61438 21.5 6.5C21.5 8.38562 21.5 9.32843 20.9142 9.91421C20.3284 10.5 19.3856 10.5 17.5 10.5Z"/></svg>',
  eye: '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="M12 4C7.81811 4 4.97196 6.49956 3.27489 8.70433C2.42496 9.80853 2 10.3606 2 12C2 13.6394 2.42496 14.1915 3.27489 15.2957C4.97196 17.5004 7.81811 20 12 20C16.1819 20 19.028 17.5004 20.7251 15.2957C21.575 14.1915 22 13.6394 22 12C22 10.3606 21.575 9.80853 20.7251 8.70433C19.028 6.49956 16.1819 4 12 4Z"/><path d="M15 12C15 13.6569 13.6569 15 12 15C10.3431 15 9 13.6569 9 12C9 10.3431 10.3431 9 12 9C13.6569 9 15 10.3431 15 12Z"/></svg>',
  plus: '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22C7.28595 22 4.92893 22 3.46447 20.5355C2 19.0711 2 16.714 2 12C2 7.28595 2 4.92893 3.46447 3.46447C4.92893 2 7.28595 2 12 2C16.714 2 19.0711 2 20.5355 3.46447C22 4.92893 22 7.28595 22 12C22 16.714 22 19.0711 20.5355 20.5355C19.0711 22 16.714 22 12 22Z"/><path d="M15 12L12 12M12 12L9 12M12 12L12 9M12 12L12 15"/></svg>',
  minus: '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22C7.28595 22 4.92893 22 3.46447 20.5355C2 19.0711 2 16.714 2 12C2 7.28595 2 4.92893 3.46447 3.46447C4.92893 2 7.28595 2 12 2C16.714 2 19.0711 2 20.5355 3.46447C22 4.92893 22 7.28595 22 12C22 16.714 22 19.0711 20.5355 20.5355C19.0711 22 16.714 22 12 22Z"/><path d="M15 12H9"/></svg>',
  dedupe: '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22H15C17.8284 22 19.2426 22 20.1213 21.1213C21 20.2426 21 18.8284 21 16V11C21 8.17157 21 6.75736 20.1213 5.87868C19.2426 5 17.8284 5 15 5H12C9.17157 5 7.75736 5 6.87868 5.87868C6 6.75736 6 8.17157 6 11V16C6 18.8284 6 20.2426 6.87868 21.1213C7.75736 22 9.17157 22 12 22Z"/><path d="M6 19C4.34315 19 3 17.6569 3 16V10C3 6.22876 3 4.34315 4.17157 3.17157C5.34315 2 7.22876 2 11 2H15C16.6569 2 18 3.34315 18 5"/><path d="M15.7979 15.7981L13.4998 13.5M13.4998 13.5L11.2017 11.2019M13.4998 13.5L15.7979 11.2019M13.4998 13.5L11.2017 15.7981"/></svg>',
  sleep: '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke-width="1.5" class="solar solar-moon-sleep-linear"><path d="M13.5 8H16.5L13.5 11H16.5" stroke-linecap="round" stroke-linejoin="round" stroke="currentColor"/><path d="M18 2H22L18 6H22" stroke-linecap="round" stroke-linejoin="round" stroke="currentColor"/><path d="M12 22C17.5228 22 22 17.5228 22 12C22 11.5373 21.3065 11.4608 21.0672 11.8568C19.9289 13.7406 17.8615 15 15.5 15C11.9101 15 9 12.0899 9 8.5C9 6.13845 10.2594 4.07105 12.1432 2.93276C12.5392 2.69347 12.4627 2 12 2C6.47715 2 2 6.47715 2 12C2 17.5228 6.47715 22 12 22Z" stroke-linecap="round" stroke-linejoin="round" stroke="currentColor"/></svg>',
  copy: '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>',
  volumeOn: '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/></svg>',
  volumeOff: '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><line x1="23" y1="9" x2="17" y2="15"/><line x1="17" y1="9" x2="23" y2="15"/></svg>'
};

const tooltips = {
  merge: 'Merge All Windows',
  link: 'Show/Hide Links',
  close: 'Close Tab',
  folderOpen: 'Group Tabs',
  ungroup: 'Ungroup Tabs',
  dedupe: 'Close Duplicate Tabs',
  sleep: 'Sleep Inactive Tabs (Free RAM)'
};

let activeTargetId = null;
let tabAutoSleepTimer = null;
let tabAutoSleepMinutes = 0;

let themeMode = 'system';

function applyTheme(theme) {
  document.body.setAttribute('data-theme', theme);
}

function checkColorScheme() {
  if (themeMode !== 'system') return;
  if (window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches) {
    applyTheme('dark');
  } else {
    applyTheme('light');
  }
}

function applyThemeMode(mode) {
  themeMode = (mode === 'light' || mode === 'dark') ? mode : 'system';
  if (themeMode === 'system') {
    checkColorScheme();
  } else {
    applyTheme(themeMode);
  }
}

function createActionButton(iconName, isActive, onClick) {
  const btn = document.createElement('button');
  btn.classList.add('action-btn', iconName);
  if (isActive) btn.classList.add('active');
  btn.innerHTML = icons[iconName];
  btn.title = tooltips[iconName] || '';
  btn.addEventListener('click', (e) => {
    e.stopPropagation();
    onClick();
  });
  return btn;
}

function switchTab(targetId) {
  const allTabs = document.querySelectorAll('.tab');
  const iframesAndContainers = document.querySelectorAll('.ai-frame');
  const dropdownContent = document.getElementById('dropdown-content');
  activeTargetId = targetId;

  iframesAndContainers.forEach(c => c.classList.add('hidden'));
  const target = document.getElementById(targetId);
  if (target) {
    if (target.tagName === 'IFRAME' && (!target.src || target.src === 'about:blank') && target.dataset.src) {
      target.src = target.dataset.src;
    }
    target.classList.remove('hidden');
  }

  if (dropdownContent) dropdownContent.classList.remove('show');
  const dropdownBtn = document.getElementById('dropdown-btn');
  if (dropdownBtn) dropdownBtn.setAttribute('aria-expanded', 'false');

  if (targetId === 'tab-manager-container') {
    // Always force a full cache refresh when the user navigates to the tab
    // manager so any events that arrived while it was hidden are reflected
    // immediately, not from a potentially stale cache snapshot.
    forceRefreshRender();
  }
  if (targetId === 'json-viewer-container') {
    if (typeof onJsonViewerActivated === 'function') onJsonViewerActivated();
  }
  if (targetId === 'notes-container') {
    if (typeof onNotesActivated === 'function') onNotesActivated();
  }
  if (targetId === 'read-receipt-container') {
    if (typeof onOptionsActivated === 'function') onOptionsActivated();
  }


  allTabs.forEach(t => {
    if (t.dataset.target === targetId) {
      t.classList.add('active');
      t.setAttribute('aria-selected', 'true');
      t.scrollIntoView({ behavior: 'smooth', inline: 'center', block: 'nearest' });
    } else {
      t.classList.remove('active');
      t.setAttribute('aria-selected', 'false');
    }
  });
}


function setupEventListeners() {
  const tabsContainer = document.querySelector('.tabs');
  const allTabs = document.querySelectorAll('.tab');
  const tabManagerContainer = document.getElementById('tab-manager-container');
  const dropdownBtn = document.getElementById('dropdown-btn');
  const dropdownContent = document.getElementById('dropdown-content');

  // Populate Dropdown
  if (dropdownContent && allTabs) {
    allTabs.forEach(tab => {
      const item = document.createElement('a');
      item.textContent = tab.textContent;
      item.classList.add('dropdown-item');
      item.dataset.target = tab.dataset.target;
      item.addEventListener('click', () => switchTab(item.dataset.target));
      dropdownContent.appendChild(item);
    });
  }

  if (dropdownBtn && dropdownContent) {
    dropdownBtn.addEventListener('click', (e) => {
      e.stopPropagation();
      const isOpen = dropdownContent.classList.toggle('show');
      dropdownBtn.setAttribute('aria-expanded', String(isOpen));
    });
  }

  document.addEventListener('click', (e) => {
    if (dropdownContent && dropdownContent.classList.contains('show') && !e.target.closest('.dropdown')) {
      dropdownContent.classList.remove('show');
      if (dropdownBtn) dropdownBtn.setAttribute('aria-expanded', 'false');
    }
  });

  allTabs.forEach(tab => tab.addEventListener('click', () => switchTab(tab.dataset.target)));

  // Keyboard support for the tab bar (Enter/Space activate, arrows move).
  allTabs.forEach(tab => tab.addEventListener('keydown', (e) => {
    const visible = [...allTabs].filter(t => t.style.display !== 'none');
    const i = visible.indexOf(tab);
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault();
      switchTab(tab.dataset.target);
    } else if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
      e.preventDefault();
      const next = visible[(i + (e.key === 'ArrowRight' ? 1 : -1) + visible.length) % visible.length];
      if (next) { next.focus(); switchTab(next.dataset.target); }
    }
  }));

  tabManagerContainer.addEventListener('click', (e) => {
    if (!e.target.closest('.browser-tab-item') && selectedTabs.size > 0) {
      selectedTabs.clear();
      syncSelectionUI();
    }
  });

  let isDown = false, startX, scrollLeft;
  tabsContainer.addEventListener('mousedown', (e) => {
    if (e.target.closest('.dropdown')) return;
    isDown = true;
    startX = e.pageX - tabsContainer.offsetLeft;
    scrollLeft = tabsContainer.scrollLeft;
  });
  tabsContainer.addEventListener('mouseleave', () => isDown = false);
  tabsContainer.addEventListener('mouseup', () => isDown = false);
  tabsContainer.addEventListener('mousemove', (e) => {
    if(!isDown) return;
    e.preventDefault();
    const x = e.pageX - tabsContainer.offsetLeft;
    const walk = (x - startX) * 2;
    tabsContainer.scrollLeft = scrollLeft - walk;
  });

  tabsContainer.addEventListener('wheel', (e) => {
    if (e.deltaY === 0 && e.deltaX === 0) return;
    e.preventDefault();
    tabsContainer.scrollLeft += e.deltaX || e.deltaY;
  });
}

function startTabAutoSleepMonitor() {
  if (tabAutoSleepTimer) {
    clearInterval(tabAutoSleepTimer);
    tabAutoSleepTimer = null;
  }
  if (tabAutoSleepMinutes <= 0) return;
  const thresholdMs = tabAutoSleepMinutes * 60 * 1000;
  tabAutoSleepTimer = setInterval(async () => {
    try {
      const allTabs = await chrome.tabs.query({});
      const now = Date.now();
      const targets = allTabs.filter(t =>
        typeof isTabDiscardable === 'function' &&
        isTabDiscardable(t) &&
        t.lastAccessed &&
        (now - t.lastAccessed) >= thresholdMs
      );
      if (targets.length > 0) {
        await Promise.allSettled(targets.map(t => chrome.tabs.discard(t.id)));
        if (typeof forceRefreshRender === 'function' && activeTargetId === 'tab-manager-container') {
          forceRefreshRender();
        }
      }
    } catch (err) {
      console.error('Tab auto-sleep check failed:', err);
    }
  }, 60 * 1000);
}

document.addEventListener('DOMContentLoaded', async () => {
  setupEventListeners();
  checkColorScheme();
  const {
    themeMode: savedThemeMode,
    tabAutoSleepMinutes: savedTabSleepMin
  } = await chrome.storage.local.get(['themeMode', 'tabAutoSleepMinutes']);
  applyThemeMode(savedThemeMode || 'system');
  if (typeof savedTabSleepMin === 'number') {
    tabAutoSleepMinutes = savedTabSleepMin;
  }
  startTabAutoSleepMonitor();

  // Global search focus shortcut: "/" or Ctrl/Cmd+K focuses the active panel's search input.
  document.addEventListener('keydown', (e) => {
    const isCmdK = (e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k';
    const activeEl = document.activeElement;
    const isTyping = activeEl && (activeEl.tagName === 'INPUT' || activeEl.tagName === 'TEXTAREA' || activeEl.isContentEditable);
    const isSlash = e.key === '/' && !isTyping && !e.ctrlKey && !e.metaKey && !e.altKey;
    if (!isCmdK && !isSlash) return;
    const searchMap = {
      'tab-manager-container': '#tm-search',
      'json-viewer-container': '#jv-search',
      'notes-container': '#notes-search'
    };
    const sel = searchMap[activeTargetId];
    const input = sel ? document.querySelector(sel) : null;
    if (input) {
      e.preventDefault();
      input.focus();
      input.select?.();
    }
  });

  // Refresh the tab list when the user switches back to this window/panel
  // after working elsewhere.  visibilitychange fires when the browser window
  // regains focus or a DevTools panel is foregrounded - covers the "idle for
  // a long time then back" scenario that the port-disconnect path may miss.
  document.addEventListener('visibilitychange', () => {
    const tmContainer = document.getElementById('tab-manager-container');
    if (document.visibilityState === 'visible' && tmContainer && !tmContainer.classList.contains('hidden')) {
      forceRefreshRender();
    }
  });
});

chrome.runtime.onMessage.addListener((request) => {
  if (request.type === 'CACHE_UPDATED') {
    requestRenderBrowserTabs();
  }
});

chrome.storage.onChanged.addListener((changes, area) => {
  if (area === 'local' && changes.themeMode) {
    applyThemeMode(changes.themeMode.newValue || 'system');
  }
  if (area === 'local' && changes.tabAutoSleepMinutes) {
    tabAutoSleepMinutes = typeof changes.tabAutoSleepMinutes.newValue === 'number'
      ? changes.tabAutoSleepMinutes.newValue
      : 0;
    startTabAutoSleepMonitor();
  }
});

window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', checkColorScheme);

