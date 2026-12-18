<div align="center">

<img src="images/icon.png" width="80" alt="HTSP Logo" />

# HTSP - Help Tools Side Panel

**A Chrome extension that supercharges your browser's native Side Panel**  
with a powerful Tab Manager, AI workspace, JSON viewer, and more.

[![Version](https://img.shields.io/badge/version-4.1.1-6366f1?style=flat-square)](https://github.com/ivluca/HTSP)
[![Manifest](https://img.shields.io/badge/Manifest-V3-brightgreen?style=flat-square)](https://developer.chrome.com/docs/extensions/mv3/)
[![License](https://img.shields.io/badge/license-MIT-blue?style=flat-square)](LICENSE)

</div>

---

## Features

### Tab Manager

> The heart of HTSP - a full tab manager living right inside the side panel.

| Capability | Details |
|---|---|
| **Overview** | All tabs across every window, grouped into Pinned, Tab Groups, and per-Window sections with live tab/RAM stats |
| **Quick Search** | Filter by title or URL (`/` or `Ctrl/Cmd+K` to focus, `Enter` to switch to the top match) |
| **Multi-Select** | Click · `Ctrl+Click` multi-select · `Shift+Click` range select |
| **Actions** | Close (via right-click menu), Pin/Unpin, Reload, Sleep, Mute/Unmute, Group/Ungroup, Copy URL(s), Copy as Markdown |
| **Tab Groups** | Create groups with 9 colors, collapse/expand, sleep group, ungroup in bulk |
| **Memory Saver** | One-click **Sleep Inactive Tabs** (`chrome.tabs.discard`), sleeping icon indicator, and optional **Tab Auto-Sleep** |
| **Merge Windows** | Pull all unpinned tabs (with groups) from other normal windows into the current one |
| **Close Duplicates** | Closes duplicate tabs (preserving pinned tabs), keeping the most recently accessed |
| **Show/Hide URLs** | Toggle displaying full tab URLs inline |
| **Always in sync** | Stays accurate after long idle periods, app switches, or panel section changes |

---

### Gemini

Embeds Google Gemini directly inside the Side Panel - no tab switching needed (lazy-loaded on first open).

---

### Notes

> Persistent scratchpad living inside the Side Panel - auto-saved locally across browser restarts and synced across windows.

- Create, switch, search, and rename multiple notes (via `⋯` menu modal)
- Supports `Tab` / `Shift+Tab` indentation and automatic list continuation (`-`, `*`, `1.`) on `Enter`
- Copy note contents, export to `.txt`, or delete with 2-step confirmation

---

### JSON Viewer

> A clean, interactive JSON formatter for developers (lazy-initialized on tab open).

- Paste JSON → press **Enter** to format instantly (auto-collapses and lazy-renders deep subtrees on large payloads)
- Expand / collapse nested objects and arrays
- Search keys or values - cycle with `Enter` / `Shift+Enter` (auto-expands matching branches)
- One-click **copy** for any node, object, array, or primitive value

---

### Save Image As *(Right-Click)*

Adds a **Save image as** sub-menu to the browser context menu on any image.

- Re-encode to **PNG**, **JPEG**, or **WebP** before saving
- Conversion via `OffscreenCanvas` in the service worker - no tainted-canvas issues
- Downloads instantly with a clean filename derived from the source URL and shows a brief badge status (`✓` / `!`)

---

### Options Tab

| Setting | Description |
|---|---|
| **Theme** | Switch between `System`, `Light`, and `Dark` appearance |
| **Default Startup Tab** | Choose which tab opens first when launching the extension |
| **Tab Auto-Sleep** | Automatically discard inactive tabs while the Side Panel is open (`Off`, `5`, `15`, `30`, `60 min`) |
| **Feature Visibility** | Toggle Tab Manager, Gemini, JSON Viewer, and Notes on/off individually |
| **Dedupe Patterns** | Define URL keywords for smart duplicate detection |
| **Shortcuts** | Quick reference for keyboard and selection shortcuts |
| **Reset Settings** | One-click restore to defaults (with confirmation) |

> Settings persist across browser restarts via `chrome.storage.local`.  
> If the active tab is hidden, the panel automatically switches to the next available one.

---

## Installation

```
1. Clone this repository
2. Go to chrome://extensions
3. Enable Developer mode (top right)
4. Click "Load unpacked" → select the project folder
```

---

## Development

```
1. Load the folder as an unpacked extension
2. Edit source files
3. Click Reload on the extension card in chrome://extensions
```

---

## License

MIT © [ivluca](https://github.com/ivluca)
