import React, { useEffect, useState } from 'react';
import { Archive } from 'lucide-react';
import { BuildGuide } from './components/BuildGuide';
import { DesktopSimulator } from './components/DesktopSimulator';
import { SourceExplorer } from './components/SourceExplorer';
import { BINARY_ICON_ASSETS, PROJECT_SOURCE_FILES } from './data/projectFiles';
import { buildZipBlob, ZipEntryInput } from './utils/zipBuilder';

type WorkspaceTab = 'preview' | 'source' | 'guide';

export default function App() {
  const [activeTab, setActiveTab] = useState<WorkspaceTab>('preview');
  const [theme, setTheme] = useState<'dark' | 'light'>('dark');
  const [downloadingZip, setDownloadingZip] = useState(false);

  useEffect(() => {
    const root = document.documentElement;
    if (theme === 'dark') {
      root.classList.add('dark');
    } else {
      root.classList.remove('dark');
    }
  }, [theme]);

  const handleDownloadZip = async () => {
    setDownloadingZip(true);
    try {
      const entries: ZipEntryInput[] = PROJECT_SOURCE_FILES.map((file) => ({
        path: file.path,
        data: file.content,
      }));

      for (const asset of BINARY_ICON_ASSETS) {
        try {
          const resp = await fetch(asset.url);
          if (resp.ok) {
            const buf = new Uint8Array(await resp.arrayBuffer());
            entries.push({ path: asset.path, data: buf });
          }
        } catch {
          // Skip binary fetch errors gracefully
        }
      }

      const blob = buildZipBlob(entries);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = 'DownloadAnything-Python-And-Extension.zip';
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
    } finally {
      setDownloadingZip(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-slate-100">
      {/* Three-Zone Top Bar Contract */}
      <header className="border-b border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900">
        <div className="max-w-[1380px] mx-auto px-6 py-3.5 flex items-center justify-between gap-8">
          <a
            href="#top"
            onClick={(e) => {
              e.preventDefault();
              setActiveTab('preview');
            }}
            className="text-lg font-bold tracking-tight text-slate-900 dark:text-white whitespace-nowrap shrink-0"
          >
            Download Anything
          </a>

          <nav className="flex items-center gap-6 text-sm font-medium">
            <button
              type="button"
              onClick={() => setActiveTab('preview')}
              className={`whitespace-nowrap shrink-0 pb-0.5 border-b-2 transition-colors ${
                activeTab === 'preview'
                  ? 'border-teal-500 text-slate-900 dark:text-white'
                  : 'border-transparent text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
              }`}
            >
              Desktop Preview
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('source')}
              className={`whitespace-nowrap shrink-0 pb-0.5 border-b-2 transition-colors ${
                activeTab === 'source'
                  ? 'border-teal-500 text-slate-900 dark:text-white'
                  : 'border-transparent text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
              }`}
            >
              Source Explorer
            </button>
            <button
              type="button"
              onClick={() => setActiveTab('guide')}
              className={`whitespace-nowrap shrink-0 pb-0.5 border-b-2 transition-colors ${
                activeTab === 'guide'
                  ? 'border-teal-500 text-slate-900 dark:text-white'
                  : 'border-transparent text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
              }`}
            >
              Build &amp; Extension
            </button>
          </nav>

          <div className="shrink-0">
            <button
              type="button"
              onClick={handleDownloadZip}
              disabled={downloadingZip}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-700 disabled:opacity-60 text-white text-xs font-semibold transition-colors whitespace-nowrap shrink-0"
            >
              <Archive className="w-3.5 h-3.5" />
              {downloadingZip ? 'Bundling...' : 'Download .zip Bundle'}
            </button>
          </div>
        </div>
      </header>

      <main className="max-w-[1380px] mx-auto px-6 py-7 space-y-6">
        <div className="flex flex-wrap items-baseline justify-between gap-4">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
              {activeTab === 'preview' && 'Windows Desktop Download Manager'}
              {activeTab === 'source' && 'Modular Python & Extension Source'}
              {activeTab === 'guide' && 'PyInstaller Packaging & Browser Extension Setup'}
            </h1>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
              Python 3.11+ · CustomTkinter · ThreadPoolExecutor (64 KB buffers) · SQLite WAL · yt-dlp · pystray · Manifest V3
            </p>
          </div>
        </div>

        {activeTab === 'preview' && (
          <DesktopSimulator theme={theme} onThemeChange={setTheme} />
        )}
        {activeTab === 'source' && <SourceExplorer />}
        {activeTab === 'guide' && <BuildGuide />}
      </main>
    </div>
  );
}
