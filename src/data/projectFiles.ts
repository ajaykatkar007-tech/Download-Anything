import mainPy from '../../download_anything/main.py?raw';
import enginePy from '../../download_anything/engine.py?raw';
import mediaPy from '../../download_anything/media.py?raw';
import dbPy from '../../download_anything/db.py?raw';
import serverPy from '../../download_anything/server.py?raw';
import schedulerPy from '../../download_anything/scheduler.py?raw';
import utilsPy from '../../download_anything/utils.py?raw';
import uiPy from '../../download_anything/ui.py?raw';
import requirementsTxt from '../../download_anything/requirements.txt?raw';
import readmeMd from '../../download_anything/README.md?raw';

import manifestJson from '../../download_anything/extension/manifest.json?raw';
import backgroundJs from '../../download_anything/extension/background.js?raw';
import contentJs from '../../download_anything/extension/content.js?raw';
import popupHtml from '../../download_anything/extension/popup.html?raw';
import popupCss from '../../download_anything/extension/popup.css?raw';
import popupJs from '../../download_anything/extension/popup.js?raw';

import icon16Url from '../../download_anything/extension/icons/icon16.png?url';
import icon48Url from '../../download_anything/extension/icons/icon48.png?url';
import icon128Url from '../../download_anything/extension/icons/icon128.png?url';

export interface ProjectSourceFile {
  path: string;
  group: 'Python Desktop' | 'Browser Extension' | 'Packaging';
  language: string;
  summary: string;
  content: string;
}

export const PROJECT_SOURCE_FILES: ProjectSourceFile[] = [
  {
    path: 'download_anything/main.py',
    group: 'Python Desktop',
    language: 'python',
    summary: 'Application entrypoint wiring SQLite DB, DownloadEngine, Scheduler, HTTP bridge, and CustomTkinter UI.',
    content: mainPy,
  },
  {
    path: 'download_anything/engine.py',
    group: 'Python Desktop',
    language: 'python',
    summary: 'Multi-segment HTTP engine (64 KB buffers, Range probing, exponential backoff, token-bucket speed limits).',
    content: enginePy,
  },
  {
    path: 'download_anything/media.py',
    group: 'Python Desktop',
    language: 'python',
    summary: 'yt-dlp format extraction, HLS/DASH stream handling, ffmpeg merge, and strict DRM rejection.',
    content: mediaPy,
  },
  {
    path: 'download_anything/db.py',
    group: 'Python Desktop',
    language: 'python',
    summary: 'Thread-safe SQLite storage with WAL mode for downloads, per-segment offsets, and settings.',
    content: dbPy,
  },
  {
    path: 'download_anything/server.py',
    group: 'Python Desktop',
    language: 'python',
    summary: 'Token-protected 127.0.0.1 random-port HTTP server bridge for Chrome/Edge extension.',
    content: serverPy,
  },
  {
    path: 'download_anything/scheduler.py',
    group: 'Python Desktop',
    language: 'python',
    summary: 'Background queue scheduler for timed start triggers and post-completion Windows shutdown.',
    content: schedulerPy,
  },
  {
    path: 'download_anything/utils.py',
    group: 'Python Desktop',
    language: 'python',
    summary: 'Token-bucket rate limiter, auto-categorizer, icon generator, Windows Registry startup, and hooks.',
    content: utilsPy,
  },
  {
    path: 'download_anything/ui.py',
    group: 'Python Desktop',
    language: 'python',
    summary: 'CustomTkinter GUI, right-click menu, media format picker, clipboard watcher, and pystray tray icon.',
    content: uiPy,
  },
  {
    path: 'download_anything/extension/manifest.json',
    group: 'Browser Extension',
    language: 'json',
    summary: 'Manifest V3 definition for Chrome and Microsoft Edge.',
    content: manifestJson,
  },
  {
    path: 'download_anything/extension/background.js',
    group: 'Browser Extension',
    language: 'javascript',
    summary: 'Service worker intercepting configured extensions with cookies, referer, and User-Agent forwarding.',
    content: backgroundJs,
  },
  {
    path: 'download_anything/extension/content.js',
    group: 'Browser Extension',
    language: 'javascript',
    summary: 'Shadow DOM floating "Download with Download Anything" overlay attached to detected video/audio.',
    content: contentJs,
  },
  {
    path: 'download_anything/extension/popup.html',
    group: 'Browser Extension',
    language: 'html',
    summary: 'Extension popup markup for toggles, pairing credentials, and extension list.',
    content: popupHtml,
  },
  {
    path: 'download_anything/extension/popup.css',
    group: 'Browser Extension',
    language: 'css',
    summary: 'Extension popup styling.',
    content: popupCss,
  },
  {
    path: 'download_anything/extension/popup.js',
    group: 'Browser Extension',
    language: 'javascript',
    summary: 'Popup state controller for interception, bridge connection test, and file type filter.',
    content: popupJs,
  },
  {
    path: 'download_anything/requirements.txt',
    group: 'Packaging',
    language: 'text',
    summary: 'Python 3.11+ dependencies including CustomTkinter, requests, yt-dlp, pystray, and PyInstaller.',
    content: requirementsTxt,
  },
  {
    path: 'download_anything/README.md',
    group: 'Packaging',
    language: 'markdown',
    summary: 'Installation guide, PyInstaller single-exe command, and unpacked extension setup.',
    content: readmeMd,
  },
];

export const BINARY_ICON_ASSETS = [
  { path: 'download_anything/extension/icons/icon16.png', url: icon16Url },
  { path: 'download_anything/extension/icons/icon48.png', url: icon48Url },
  { path: 'download_anything/extension/icons/icon128.png', url: icon128Url },
];
