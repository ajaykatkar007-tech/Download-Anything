import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Check,
  Copy,
  Download,
  Film,
  FolderOpen,
  Globe,
  Pause,
  Play,
  Plus,
  Search,
  Settings,
  ShieldAlert,
  Trash2,
  X,
} from 'lucide-react';

type DownloadStatus = 'downloading' | 'paused' | 'completed' | 'queued' | 'failed';
type TabFilter = 'All' | 'Downloading' | 'Completed' | 'Queued' | 'Failed';

interface SimSegment {
  index: number;
  start: number;
  end: number;
  downloaded: number;
}

interface SimDownload {
  id: string;
  filename: string;
  url: string;
  category: 'Video' | 'Music' | 'Documents' | 'Programs' | 'Compressed' | 'Others';
  totalSize: number;
  downloadedBytes: number;
  speedBps: number;
  status: DownloadStatus;
  errorMessage?: string;
  acceptRanges: boolean;
  segments: SimSegment[];
  isMedia?: boolean;
  scheduledAt?: string;
}

function makeSegments(totalSize: number, count: number, ratio: number): SimSegment[] {
  const segLen = Math.floor(totalSize / count);
  return Array.from({ length: count }, (_, idx) => {
    const start = idx * segLen;
    const end = idx === count - 1 ? totalSize - 1 : (idx + 1) * segLen - 1;
    const size = end - start + 1;
    const jitter = idx === count - 1 ? 0.96 : 1;
    const done = Math.min(size, Math.floor(size * Math.min(1, ratio * jitter)));
    return { index: idx, start, end, downloaded: done };
  });
}

function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  let val = bytes;
  let i = 0;
  while (val >= 1024 && i < units.length - 1) {
    val /= 1024;
    i += 1;
  }
  return i === 0 ? `${Math.round(val)} B` : `${val.toFixed(2)} ${units[i]}`;
}

function formatSpeed(bps: number): string {
  if (!bps || bps <= 0) return '--';
  return `${formatBytes(bps)}/s`;
}

function formatEta(remainingBytes: number, bps: number): string {
  if (!bps || bps <= 0 || remainingBytes <= 0) return '--';
  const secs = Math.ceil(remainingBytes / bps);
  const m = Math.floor(secs / 60);
  const s = secs % 60;
  return m > 0 ? `${m}m ${String(s).padStart(2, '0')}s` : `${s}s`;
}

function categorizeName(filename: string): SimDownload['category'] {
  const lower = filename.toLowerCase();
  if (/\.(mp4|mkv|webm|mov|avi)$/.test(lower)) return 'Video';
  if (/\.(mp3|flac|wav|m4a|opus)$/.test(lower)) return 'Music';
  if (/\.(pdf|docx|xlsx|txt|epub)$/.test(lower)) return 'Documents';
  if (/\.(exe|msi|dmg|deb)$/.test(lower)) return 'Programs';
  if (/\.(zip|rar|7z|tar|gz|iso)$/.test(lower)) return 'Compressed';
  return 'Others';
}

const INITIAL_DOWNLOADS: SimDownload[] = [
  {
    id: 'dl-1',
    filename: 'ubuntu-24.04.2-desktop-amd64.iso',
    url: 'https://releases.ubuntu.com/24.04/ubuntu-24.04.2-desktop-amd64.iso',
    category: 'Compressed',
    totalSize: 6180000000,
    downloadedBytes: 3831600000,
    speedBps: 24500000,
    status: 'downloading',
    acceptRanges: true,
    segments: makeSegments(6180000000, 8, 0.62),
  },
  {
    id: 'dl-2',
    filename: 'Blender_4.3_Windows_x64.msi',
    url: 'https://download.blender.org/release/Blender4.3/blender-4.3.2-windows-x64.msi',
    category: 'Programs',
    totalSize: 368000000,
    downloadedBytes: 176640000,
    speedBps: 14200000,
    status: 'downloading',
    acceptRanges: true,
    segments: makeSegments(368000000, 8, 0.48),
  },
  {
    id: 'dl-3',
    filename: '4K_Ocean_Documentary_HLS.mp4',
    url: 'https://cdn.example.org/streams/ocean_4k/master.m3u8',
    category: 'Video',
    totalSize: 1240000000,
    downloadedBytes: 1240000000,
    speedBps: 0,
    status: 'completed',
    acceptRanges: true,
    isMedia: true,
    segments: makeSegments(1240000000, 8, 1),
  },
  {
    id: 'dl-4',
    filename: 'FFmpeg_7.1_Essentials_Win64.zip',
    url: 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip',
    category: 'Compressed',
    totalSize: 94500000,
    downloadedBytes: 0,
    speedBps: 0,
    status: 'queued',
    acceptRanges: true,
    segments: makeSegments(94500000, 8, 0),
  },
  {
    id: 'dl-5',
    filename: 'Private_Archive_Protected.tar.gz',
    url: 'https://auth.example.com/exports/archive.tar.gz',
    category: 'Compressed',
    totalSize: 412000000,
    downloadedBytes: 42000000,
    speedBps: 0,
    status: 'failed',
    errorMessage: 'Access forbidden (HTTP 403). Check cookies, referer, or User-Agent.',
    acceptRanges: true,
    segments: makeSegments(412000000, 8, 0.1),
  },
];

interface DesktopSimulatorProps {
  theme: 'dark' | 'light';
  onThemeChange: (next: 'dark' | 'light') => void;
}

export const DesktopSimulator: React.FC<DesktopSimulatorProps> = ({ theme, onThemeChange }) => {
  const [downloads, setDownloads] = useState<SimDownload[]>(INITIAL_DOWNLOADS);
  const [activeTab, setActiveTab] = useState<TabFilter>('All');
  const [search, setSearch] = useState('');
  const [selectedId, setSelectedId] = useState<string>('dl-1');
  const [contextMenu, setContextMenu] = useState<{ x: number; y: number; id: string } | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  // Modals
  const [showAddModal, setShowAddModal] = useState(false);
  const [showMediaModal, setShowMediaModal] = useState(false);
  const [showSettingsModal, setShowSettingsModal] = useState(false);
  const [showExtModal, setShowExtModal] = useState(false);

  // Settings state
  const [saveFolder, setSaveFolder] = useState('C:\\Users\\Personal\\Downloads\\Download Anything');
  const [segmentsCount, setSegmentsCount] = useState(8);
  const [globalLimitKbps, setGlobalLimitKbps] = useState(0);
  const [maxParallel, setMaxParallel] = useState(3);
  const [proxyUrl, setProxyUrl] = useState('');
  const [autoCategorize, setAutoCategorize] = useState(true);
  const [clipboardMonitor, setClipboardMonitor] = useState(true);
  const [startWithWindows, setStartWithWindows] = useState(false);
  const [shutdownOnComplete, setShutdownOnComplete] = useState(false);
  const [hookEnabled, setHookEnabled] = useState(false);
  const [hookCmd, setHookCmd] = useState('"C:\\Program Files\\Windows Defender\\MpCmdRun.exe" -Scan -ScanType 3 -File "{file}"');

  // Add URL modal state
  const [newUrl, setNewUrl] = useState('https://download.pytorch.org/whl/cu124/torch-2.5.1-win_amd64.whl');
  const [newFilename, setNewFilename] = useState('');
  const [newSegments, setNewSegments] = useState(8);
  const [newSpeedLimit, setNewSpeedLimit] = useState(0);
  const [newSchedule, setNewSchedule] = useState('');
  const [newUserAgent, setNewUserAgent] = useState('');
  const [newReferer, setNewReferer] = useState('');
  const [newCookies, setNewCookies] = useState('');
  const [newAuthUser, setNewAuthUser] = useState('');
  const [newAuthPass, setNewAuthPass] = useState('');

  // Media modal state
  const [mediaUrl, setMediaUrl] = useState('https://www.youtube.com/watch?v=dQw4w9WgXcQ');
  const [mediaMode, setMediaMode] = useState<'ready' | 'drm' | 'hls'>('ready');
  const [selectedFormat, setSelectedFormat] = useState('bestvideo+bestaudio/best');

  // Extension pairing state
  const [bridgeToken, setBridgeToken] = useState('da_live_9f4b2a7c8d1e46c0a193f7e2b84c');
  const [copiedToken, setCopiedToken] = useState(false);

  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const closeMenu = () => setContextMenu(null);
    window.addEventListener('click', closeMenu);
    return () => window.removeEventListener('click', closeMenu);
  }, []);

  // Live transfer simulation tick
  useEffect(() => {
    const timer = window.setInterval(() => {
      setDownloads((prev) => {
        const capBytesPerTick = globalLimitKbps > 0 ? Math.max(32768, (globalLimitKbps * 1024) * 0.35) : Infinity;
        let changed = false;
        const next = prev.map((item) => {
          if (item.status !== 'downloading') return item;
          changed = true;
          const baseDelta = Math.min(capBytesPerTick, Math.max(450000, item.totalSize * 0.008));
          const perSegDelta = baseDelta / Math.max(1, item.segments.length);

          const updatedSegs = item.segments.map((seg) => {
            const segCap = seg.end - seg.start + 1;
            const inc = Math.floor(perSegDelta * (0.85 + Math.random() * 0.3));
            return { ...seg, downloaded: Math.min(segCap, seg.downloaded + inc) };
          });

          const newDone = updatedSegs.reduce((sum, s) => sum + s.downloaded, 0);
          const done = newDone >= item.totalSize;
          if (done) {
            setNotice(`Completed: ${item.filename} → ${autoCategorize ? item.category : 'Root'} folder`);
          }
          return {
            ...item,
            downloadedBytes: Math.min(item.totalSize, newDone),
            speedBps: done ? 0 : Math.round((baseDelta / 0.35)),
            status: done ? ('completed' as const) : ('downloading' as const),
            segments: updatedSegs,
          };
        });

        // Promote queued item if under maxParallel
        const activeCount = next.filter((d) => d.status === 'downloading').length;
        if (activeCount < maxParallel) {
          const queuedIdx = next.findIndex((d) => d.status === 'queued');
          if (queuedIdx !== -1) {
            changed = true;
            next[queuedIdx] = {
              ...next[queuedIdx],
              status: 'downloading',
              speedBps: 8400000,
            };
          }
        }
        return changed ? next : prev;
      });
    }, 350);
    return () => window.clearInterval(timer);
  }, [globalLimitKbps, maxParallel, autoCategorize]);

  const filteredDownloads = useMemo(() => {
    return downloads.filter((d) => {
      if (activeTab !== 'All' && d.status !== activeTab.toLowerCase()) return false;
      if (search.trim()) {
        const q = search.toLowerCase();
        return d.filename.toLowerCase().includes(q) || d.url.toLowerCase().includes(q);
      }
      return true;
    });
  }, [downloads, activeTab, search]);

  const selectedDownload = downloads.find((d) => d.id === selectedId) || null;
  const activeSpeedSum = downloads
    .filter((d) => d.status === 'downloading')
    .reduce((acc, d) => acc + d.speedBps, 0);

  const updateItemStatus = (id: string, status: DownloadStatus) => {
    setDownloads((prev) =>
      prev.map((d) =>
        d.id === id
          ? {
              ...d,
              status,
              errorMessage: status === 'downloading' ? undefined : d.errorMessage,
              speedBps: status === 'downloading' ? 12500000 : 0,
            }
          : d
      )
    );
  };

  const deleteItem = (id: string) => {
    setDownloads((prev) => prev.filter((d) => d.id !== id));
    if (selectedId === id) setSelectedId('');
  };

  const handleAddSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!newUrl.trim()) return;
    const derivedName =
      newFilename.trim() || newUrl.split('/').pop()?.split('?')[0] || 'download.bin';
    const size = 248000000;
    const segs = Math.max(1, Math.min(16, newSegments));
    const item: SimDownload = {
      id: `dl-${Date.now()}`,
      filename: derivedName,
      url: newUrl.trim(),
      category: categorizeName(derivedName),
      totalSize: size,
      downloadedBytes: 0,
      speedBps: 0,
      status: newSchedule ? 'queued' : 'downloading',
      acceptRanges: true,
      scheduledAt: newSchedule || undefined,
      segments: makeSegments(size, segs, 0),
    };
    setDownloads((prev) => [item, ...prev]);
    setSelectedId(item.id);
    setShowAddModal(false);
    setNewFilename('');
  };

  const handleMediaAdd = () => {
    if (mediaMode === 'drm') return;
    const name =
      mediaMode === 'hls'
        ? 'Live_Keynote_Stream_1080p.mp4'
        : 'Featured_Video_1080p_Merged.mp4';
    const size = 415000000;
    const item: SimDownload = {
      id: `dl-${Date.now()}`,
      filename: name,
      url: mediaUrl.trim(),
      category: 'Video',
      totalSize: size,
      downloadedBytes: 0,
      speedBps: 15800000,
      status: 'downloading',
      acceptRanges: true,
      isMedia: true,
      segments: makeSegments(size, 8, 0.05),
    };
    setDownloads((prev) => [item, ...prev]);
    setSelectedId(item.id);
    setShowMediaModal(false);
  };

  const mediaFormatOptions =
    mediaMode === 'hls'
      ? [
          { id: 'hls-1080', label: '[HLS] 1920x1080 60fps · MP4 · ~415 MB · m3u8' },
          { id: 'hls-720', label: '[HLS] 1280x720 30fps · MP4 · ~210 MB · m3u8' },
          { id: 'hls-audio', label: '[Audio Only] 192 kbps · AAC · ~38 MB' },
        ]
      : [
          { id: 'bestvideo+bestaudio/best', label: '[Video+Audio] Best Quality (Auto-Merge via ffmpeg) · MP4' },
          { id: '137+140', label: '[Video+Audio] 1920x1080 60fps · MP4 · ~382 MB' },
          { id: '247+251', label: '[DASH] 1280x720 30fps · WEBM · ~164 MB' },
          { id: '140', label: '[Audio Only] 128 kbps · M4A · ~14.2 MB' },
        ];

  return (
    <div ref={containerRef} className="relative space-y-6">
      {notice && (
        <div className="flex items-center justify-between border border-teal-500/30 bg-teal-500/10 px-4 py-2.5 rounded-lg text-sm text-teal-700 dark:text-teal-300">
          <span>{notice}</span>
          <button
            type="button"
            onClick={() => setNotice(null)}
            className="text-xs font-medium underline hover:no-underline whitespace-nowrap shrink-0"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Simulated CustomTkinter Desktop Window */}
      <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden shadow-sm">
        {/* Window Titlebar */}
        <div className="flex items-center justify-between px-4 py-2.5 border-b border-slate-200 dark:border-slate-800 bg-slate-100/80 dark:bg-slate-950/60">
          <div className="flex items-center gap-2.5">
            <svg width="20" height="20" viewBox="0 0 32 32" aria-hidden="true">
              <rect x="2" y="2" width="28" height="28" rx="7" fill="#0f172a" stroke="#14b8a6" strokeWidth="2" />
              <rect x="14" y="7" width="4" height="10" rx="1.5" fill="#2dd4bf" />
              <polygon points="10,15 22,15 16,22" fill="#2dd4bf" />
              <rect x="9" y="24" width="14" height="2.5" rx="1.25" fill="#e2e8f0" />
            </svg>
            <span className="text-sm font-semibold text-slate-900 dark:text-slate-100">
              Download Anything
            </span>
            <span className="text-xs text-slate-500 dark:text-slate-400 hidden sm:inline">
              · Desktop Workspace Preview
            </span>
          </div>
          <div className="flex items-center gap-2 text-xs text-slate-500 dark:text-slate-400">
            <span>{autoCategorize ? 'Auto-Categorize On' : 'Flat Folder'}</span>
            <span aria-hidden="true">·</span>
            <span>{segmentsCount} Segments</span>
          </div>
        </div>

        {/* Desktop App Toolbar */}
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 border-b border-slate-200 dark:border-slate-800">
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setShowAddModal(true)}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-teal-600 hover:bg-teal-700 text-white text-xs font-semibold transition-colors whitespace-nowrap shrink-0"
            >
              <Plus className="w-3.5 h-3.5" />
              Add URL
            </button>
            <button
              type="button"
              onClick={() => setShowMediaModal(true)}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 dark:bg-slate-800 dark:hover:bg-slate-700 text-white text-xs font-semibold transition-colors whitespace-nowrap shrink-0"
            >
              <Film className="w-3.5 h-3.5" />
              Media (yt-dlp)
            </button>
            <button
              type="button"
              onClick={() =>
                setDownloads((prev) =>
                  prev.map((d) =>
                    d.status === 'downloading' || d.status === 'queued'
                      ? { ...d, status: 'paused', speedBps: 0 }
                      : d
                  )
                )
              }
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors whitespace-nowrap shrink-0"
            >
              <Pause className="w-3.5 h-3.5" />
              Pause All
            </button>
            <button
              type="button"
              onClick={() =>
                setDownloads((prev) =>
                  prev.map((d) =>
                    d.status === 'paused' || d.status === 'failed'
                      ? { ...d, status: 'downloading', errorMessage: undefined, speedBps: 11200000 }
                      : d
                  )
                )
              }
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors whitespace-nowrap shrink-0"
            >
              <Play className="w-3.5 h-3.5" />
              Resume All
            </button>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setShowExtModal(true)}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors whitespace-nowrap shrink-0"
            >
              <Globe className="w-3.5 h-3.5" />
              Browser Ext
            </button>
            <button
              type="button"
              onClick={() => setShowSettingsModal(true)}
              className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors whitespace-nowrap shrink-0"
            >
              <Settings className="w-3.5 h-3.5" />
              Settings
            </button>
          </div>
        </div>

        {/* Filter Tabs + Search */}
        <div className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 border-b border-slate-200 dark:border-slate-800">
          <div className="flex items-center gap-1 p-1 bg-slate-100 dark:bg-slate-950 rounded-lg overflow-x-auto">
            {(['All', 'Downloading', 'Completed', 'Queued', 'Failed'] as TabFilter[]).map((tab) => (
              <button
                key={tab}
                type="button"
                onClick={() => setActiveTab(tab)}
                className={`px-3 py-1.5 text-xs font-medium rounded-md transition-colors whitespace-nowrap shrink-0 ${
                  activeTab === tab
                    ? 'bg-white dark:bg-slate-800 text-slate-900 dark:text-white shadow-sm'
                    : 'text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200'
                }`}
              >
                {tab}
              </button>
            ))}
          </div>

          <div className="relative w-full sm:w-64">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter filename or URL..."
              className="w-full pl-8 pr-3 py-1.5 text-xs rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-slate-100 focus:outline-none focus:ring-2 focus:ring-teal-500"
            />
          </div>
        </div>

        {/* Downloads Table */}
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-slate-200 dark:border-slate-800 text-xs font-semibold text-slate-500 dark:text-slate-400 bg-slate-50/70 dark:bg-slate-950/40">
                <th className="py-2.5 px-4">Filename</th>
                <th className="py-2.5 px-3 text-right">Size</th>
                <th className="py-2.5 px-4 w-56">Progress</th>
                <th className="py-2.5 px-3 text-right">Speed</th>
                <th className="py-2.5 px-3 text-right">ETA</th>
                <th className="py-2.5 px-4">Status</th>
                <th className="py-2.5 px-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200/70 dark:divide-slate-800/70 text-xs">
              {filteredDownloads.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-12 text-center text-slate-500 dark:text-slate-400">
                    No downloads match the current filter. Click Add URL to start a transfer.
                  </td>
                </tr>
              ) : (
                filteredDownloads.map((item) => {
                  const pct =
                    item.totalSize > 0
                      ? Math.min(100, Math.round((item.downloadedBytes / item.totalSize) * 100))
                      : 0;
                  const isSelected = item.id === selectedId;
                  return (
                    <tr
                      key={item.id}
                      onClick={() => setSelectedId(item.id)}
                      onContextMenu={(e) => {
                        e.preventDefault();
                        setSelectedId(item.id);
                        setContextMenu({ x: e.clientX, y: e.clientY, id: item.id });
                      }}
                      className={`cursor-pointer transition-colors ${
                        isSelected
                          ? 'bg-teal-50/70 dark:bg-teal-950/30'
                          : 'hover:bg-slate-50 dark:hover:bg-slate-800/40'
                      }`}
                    >
                      <td className="py-2.5 px-4">
                        <div className="font-medium text-slate-900 dark:text-slate-100 truncate max-w-[260px]">
                          {item.filename}
                        </div>
                        <div className="text-[11px] text-slate-500 dark:text-slate-400">
                          {item.category}
                          <span aria-hidden="true"> · </span>
                          {item.isMedia ? 'yt-dlp Stream' : `${item.segments.length} segments`}
                        </div>
                      </td>
                      <td className="py-2.5 px-3 text-right font-mono tabular-nums text-slate-700 dark:text-slate-300 whitespace-nowrap">
                        {formatBytes(item.totalSize)}
                      </td>
                      <td className="py-2.5 px-4">
                        <div className="flex items-center gap-2.5">
                          <div className="flex-1 h-2 bg-slate-200 dark:bg-slate-800 rounded-full overflow-hidden">
                            <div
                              className={`h-full transition-all duration-200 ${
                                item.status === 'failed'
                                  ? 'bg-red-500'
                                  : item.status === 'completed'
                                  ? 'bg-emerald-500'
                                  : 'bg-teal-500'
                              }`}
                              style={{ width: `${pct}%` }}
                            />
                          </div>
                          <span className="font-mono tabular-nums w-9 text-right text-slate-700 dark:text-slate-300">
                            {pct}%
                          </span>
                        </div>
                      </td>
                      <td className="py-2.5 px-3 text-right font-mono tabular-nums text-slate-700 dark:text-slate-300 whitespace-nowrap">
                        {item.status === 'downloading' ? formatSpeed(item.speedBps) : '--'}
                      </td>
                      <td className="py-2.5 px-3 text-right font-mono tabular-nums text-slate-700 dark:text-slate-300 whitespace-nowrap">
                        {item.status === 'downloading'
                          ? formatEta(item.totalSize - item.downloadedBytes, item.speedBps)
                          : '--'}
                      </td>
                      <td className="py-2.5 px-4">
                        <span
                          className={`font-medium ${
                            item.status === 'completed'
                              ? 'text-emerald-600 dark:text-emerald-400'
                              : item.status === 'downloading'
                              ? 'text-teal-600 dark:text-teal-400'
                              : item.status === 'failed'
                              ? 'text-red-600 dark:text-red-400'
                              : 'text-amber-600 dark:text-amber-400'
                          }`}
                        >
                          {item.status === 'failed'
                            ? 'Failed (403)'
                            : item.scheduledAt
                            ? `Scheduled (${item.scheduledAt})`
                            : item.status.charAt(0).toUpperCase() + item.status.slice(1)}
                        </span>
                      </td>
                      <td className="py-2.5 px-3 text-right whitespace-nowrap">
                        <div className="inline-flex items-center gap-1" onClick={(e) => e.stopPropagation()}>
                          {item.status === 'downloading' ? (
                            <button
                              type="button"
                              title="Pause"
                              onClick={() => updateItemStatus(item.id, 'paused')}
                              className="p-1.5 rounded hover:bg-slate-200 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300"
                            >
                              <Pause className="w-3.5 h-3.5" />
                            </button>
                          ) : item.status !== 'completed' ? (
                            <button
                              type="button"
                              title="Resume"
                              onClick={() => updateItemStatus(item.id, 'downloading')}
                              className="p-1.5 rounded hover:bg-slate-200 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300"
                            >
                              <Play className="w-3.5 h-3.5" />
                            </button>
                          ) : null}
                          <button
                            type="button"
                            title="Delete"
                            onClick={() => deleteItem(item.id)}
                            className="p-1.5 rounded hover:bg-red-100 dark:hover:bg-red-950/60 text-slate-500 hover:text-red-600 dark:text-slate-400 dark:hover:text-red-400"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {/* Footer */}
        <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 border-t border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/50 text-xs text-slate-500 dark:text-slate-400">
          <span>
            Right-click any row for context menu · Local bridge 127.0.0.1:54128 · Active speed:{' '}
            <strong className="font-mono tabular-nums text-slate-800 dark:text-slate-200">
              {formatSpeed(activeSpeedSum)}
            </strong>
          </span>
          <span>
            {globalLimitKbps > 0 ? `Global limit: ${globalLimitKbps} KB/s` : 'Speed limit: Unlimited'}
          </span>
        </div>
      </div>

      {/* Selected Download Multi-Segment Byte-Range Inspector */}
      {selectedDownload && (
        <div className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-5">
          <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
            <div>
              <h3 className="text-sm font-semibold text-slate-900 dark:text-slate-100">
                Segment Thread Inspector — {selectedDownload.filename}
              </h3>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5 truncate max-w-2xl">
                {selectedDownload.url}
              </p>
            </div>
            <div className="text-xs font-mono tabular-nums text-slate-600 dark:text-slate-300">
              {formatBytes(selectedDownload.downloadedBytes)} / {formatBytes(selectedDownload.totalSize)}
            </div>
          </div>

          {selectedDownload.errorMessage && (
            <div className="mb-4 px-3.5 py-2.5 rounded-lg border border-red-500/30 bg-red-500/10 text-xs text-red-600 dark:text-red-300">
              {selectedDownload.errorMessage}
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            {selectedDownload.segments.map((seg) => {
              const segSize = seg.end - seg.start + 1;
              const segPct = segSize > 0 ? Math.min(100, Math.round((seg.downloaded / segSize) * 100)) : 0;
              return (
                <div
                  key={seg.index}
                  className="p-3 rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/60"
                >
                  <div className="flex items-center justify-between text-xs mb-1.5">
                    <span className="font-medium text-slate-800 dark:text-slate-200">
                      Thread #{seg.index + 1}
                    </span>
                    <span className="font-mono tabular-nums text-teal-600 dark:text-teal-400">
                      {segPct}%
                    </span>
                  </div>
                  <div className="h-1.5 bg-slate-200 dark:bg-slate-800 rounded-full overflow-hidden mb-1.5">
                    <div className="h-full bg-teal-500" style={{ width: `${segPct}%` }} />
                  </div>
                  <div className="text-[11px] font-mono tabular-nums text-slate-500 dark:text-slate-400 truncate">
                    Range: {seg.start.toLocaleString()}–{seg.end.toLocaleString()}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Right-Click Context Menu */}
      {contextMenu && (
        <div
          style={{ top: contextMenu.y, left: contextMenu.x }}
          className="fixed z-50 w-44 rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 shadow-lg py-1 text-xs"
        >
          <button
            type="button"
            onClick={() => updateItemStatus(contextMenu.id, 'paused')}
            className="w-full text-left px-3 py-1.5 hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200"
          >
            Pause
          </button>
          <button
            type="button"
            onClick={() => updateItemStatus(contextMenu.id, 'downloading')}
            className="w-full text-left px-3 py-1.5 hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200"
          >
            Resume
          </button>
          <div className="my-1 border-t border-slate-200 dark:border-slate-800" />
          <button
            type="button"
            onClick={() => setNotice('Opened completed file in default Windows handler.')}
            className="w-full text-left px-3 py-1.5 hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200"
          >
            Open File
          </button>
          <button
            type="button"
            onClick={() => setNotice(`Opened folder: ${saveFolder}`)}
            className="w-full text-left px-3 py-1.5 hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200"
          >
            Open Folder
          </button>
          <button
            type="button"
            onClick={() => {
              const found = downloads.find((d) => d.id === contextMenu.id);
              if (found) navigator.clipboard.writeText(found.url);
              setNotice('Copied download URL to clipboard.');
            }}
            className="w-full text-left px-3 py-1.5 hover:bg-slate-100 dark:hover:bg-slate-800 text-slate-700 dark:text-slate-200"
          >
            Copy URL
          </button>
          <div className="my-1 border-t border-slate-200 dark:border-slate-800" />
          <button
            type="button"
            onClick={() => deleteItem(contextMenu.id)}
            className="w-full text-left px-3 py-1.5 hover:bg-red-50 dark:hover:bg-red-950/60 text-red-600 dark:text-red-400"
          >
            Delete
          </button>
        </div>
      )}

      {/* Add URL Modal */}
      {showAddModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <form
            onSubmit={handleAddSubmit}
            className="w-full max-w-xl rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-6 space-y-4 max-h-[90vh] overflow-y-auto"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-slate-900 dark:text-slate-100">
                Add File Download
              </h3>
              <button type="button" onClick={() => setShowAddModal(false)} className="text-slate-400 hover:text-slate-200">
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="space-y-3 text-xs">
              <label className="block">
                <span className="text-slate-600 dark:text-slate-300 font-medium">Download URL</span>
                <input
                  type="url"
                  required
                  value={newUrl}
                  onChange={(e) => setNewUrl(e.target.value)}
                  className="mt-1 w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-slate-100"
                />
              </label>

              <label className="block">
                <span className="text-slate-600 dark:text-slate-300 font-medium">Filename (optional)</span>
                <input
                  type="text"
                  value={newFilename}
                  onChange={(e) => setNewFilename(e.target.value)}
                  placeholder="Auto-detected from Content-Disposition or URL"
                  className="mt-1 w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-slate-100"
                />
              </label>

              <div className="grid grid-cols-3 gap-3">
                <label className="block">
                  <span className="text-slate-600 dark:text-slate-300 font-medium">Segments (1–16)</span>
                  <input
                    type="number"
                    min={1}
                    max={16}
                    value={newSegments}
                    onChange={(e) => setNewSegments(Number(e.target.value))}
                    className="mt-1 w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 font-mono tabular-nums"
                  />
                </label>
                <label className="block">
                  <span className="text-slate-600 dark:text-slate-300 font-medium">Speed Limit (KB/s)</span>
                  <input
                    type="number"
                    min={0}
                    value={newSpeedLimit}
                    onChange={(e) => setNewSpeedLimit(Number(e.target.value))}
                    className="mt-1 w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 font-mono tabular-nums"
                  />
                </label>
                <label className="block">
                  <span className="text-slate-600 dark:text-slate-300 font-medium">Schedule (HH:MM)</span>
                  <input
                    type="text"
                    value={newSchedule}
                    onChange={(e) => setNewSchedule(e.target.value)}
                    placeholder="e.g. 23:30"
                    className="mt-1 w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 font-mono tabular-nums"
                  />
                </label>
              </div>

              <div className="pt-2 border-t border-slate-200 dark:border-slate-800 space-y-2.5">
                <p className="font-semibold text-slate-800 dark:text-slate-200">
                  Request Headers, Cookies & Basic Auth
                </p>
                <div className="grid grid-cols-2 gap-3">
                  <input
                    type="text"
                    value={newUserAgent}
                    onChange={(e) => setNewUserAgent(e.target.value)}
                    placeholder="Custom User-Agent"
                    className="px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950"
                  />
                  <input
                    type="text"
                    value={newReferer}
                    onChange={(e) => setNewReferer(e.target.value)}
                    placeholder="Referer URL"
                    className="px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950"
                  />
                  <input
                    type="text"
                    value={newAuthUser}
                    onChange={(e) => setNewAuthUser(e.target.value)}
                    placeholder="Basic Auth Username"
                    className="px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950"
                  />
                  <input
                    type="password"
                    value={newAuthPass}
                    onChange={(e) => setNewAuthPass(e.target.value)}
                    placeholder="Basic Auth Password"
                    className="px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950"
                  />
                </div>
                <input
                  type="text"
                  value={newCookies}
                  onChange={(e) => setNewCookies(e.target.value)}
                  placeholder="Cookies (session=abc123; token=xyz)"
                  className="w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950"
                />
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setShowAddModal(false)}
                className="px-4 py-2 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-medium"
              >
                Cancel
              </button>
              <button
                type="submit"
                className="px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-700 text-white text-xs font-semibold"
              >
                Start Download
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Media (yt-dlp) Modal */}
      {showMediaModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="w-full max-w-xl rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-6 space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-slate-900 dark:text-slate-100">
                Media Downloader (yt-dlp + ffmpeg)
              </h3>
              <button type="button" onClick={() => setShowMediaModal(false)} className="text-slate-400 hover:text-slate-200">
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="space-y-3 text-xs">
              <input
                type="url"
                value={mediaUrl}
                onChange={(e) => setMediaUrl(e.target.value)}
                className="w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950"
              />
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-slate-500 dark:text-slate-400">Test probe scenarios:</span>
                <button
                  type="button"
                  onClick={() => {
                    setMediaMode('ready');
                    setMediaUrl('https://www.youtube.com/watch?v=dQw4w9WgXcQ');
                    setSelectedFormat('bestvideo+bestaudio/best');
                  }}
                  className={`px-2.5 py-1 rounded border text-xs ${
                    mediaMode === 'ready'
                      ? 'border-teal-500 bg-teal-500/10 text-teal-600 dark:text-teal-300'
                      : 'border-slate-200 dark:border-slate-700'
                  }`}
                >
                  Adaptive Video + Audio
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setMediaMode('hls');
                    setMediaUrl('https://cdn.example.org/live/stream_master.m3u8');
                    setSelectedFormat('hls-1080');
                  }}
                  className={`px-2.5 py-1 rounded border text-xs ${
                    mediaMode === 'hls'
                      ? 'border-teal-500 bg-teal-500/10 text-teal-600 dark:text-teal-300'
                      : 'border-slate-200 dark:border-slate-700'
                  }`}
                >
                  HLS (.m3u8) / DASH
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setMediaMode('drm');
                    setMediaUrl('https://stream.example.com/protected/widevine.mpd');
                  }}
                  className={`px-2.5 py-1 rounded border text-xs ${
                    mediaMode === 'drm'
                      ? 'border-red-500 bg-red-500/10 text-red-600 dark:text-red-300'
                      : 'border-slate-200 dark:border-slate-700'
                  }`}
                >
                  DRM-Protected Stream
                </button>
              </div>

              {mediaMode === 'drm' ? (
                <div className="flex items-start gap-2.5 p-3.5 rounded-lg border border-red-500/30 bg-red-500/10 text-red-600 dark:text-red-300">
                  <ShieldAlert className="w-4 h-4 shrink-0 mt-0.5" />
                  <div>
                    <p className="font-semibold">DRM-Protected Stream Blocked</p>
                    <p className="mt-1">
                      This media stream is DRM-protected (Widevine / PlayReady / FairPlay) and cannot be
                      downloaded by Download Anything.
                    </p>
                  </div>
                </div>
              ) : (
                <div className="space-y-1.5 max-h-48 overflow-y-auto border border-slate-200 dark:border-slate-800 rounded-lg p-2">
                  {mediaFormatOptions.map((opt) => (
                    <label
                      key={opt.id}
                      className="flex items-center gap-2.5 p-2 rounded hover:bg-slate-100 dark:hover:bg-slate-800 cursor-pointer"
                    >
                      <input
                        type="radio"
                        name="mediaFormat"
                        checked={selectedFormat === opt.id}
                        onChange={() => setSelectedFormat(opt.id)}
                        className="accent-teal-500"
                      />
                      <span className="font-mono text-[11px]">{opt.label}</span>
                    </label>
                  ))}
                </div>
              )}
            </div>

            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setShowMediaModal(false)}
                className="px-4 py-2 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-medium"
              >
                Close
              </button>
              <button
                type="button"
                disabled={mediaMode === 'drm'}
                onClick={handleMediaAdd}
                className="px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-700 disabled:opacity-40 text-white text-xs font-semibold"
              >
                Download Selected
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Settings Modal */}
      {showSettingsModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="w-full max-w-xl rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-6 space-y-4 max-h-[90vh] overflow-y-auto text-xs">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-slate-900 dark:text-slate-100">
                Application Settings
              </h3>
              <button type="button" onClick={() => setShowSettingsModal(false)} className="text-slate-400 hover:text-slate-200">
                <X className="w-4 h-4" />
              </button>
            </div>

            <label className="block">
              <span className="font-medium text-slate-600 dark:text-slate-300">Default Save Folder</span>
              <div className="mt-1 flex items-center gap-2">
                <input
                  type="text"
                  value={saveFolder}
                  onChange={(e) => setSaveFolder(e.target.value)}
                  className="flex-1 px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 font-mono"
                />
                <FolderOpen className="w-4 h-4 text-slate-400 shrink-0" />
              </div>
            </label>

            <div className="grid grid-cols-3 gap-3">
              <label className="block">
                <span className="font-medium text-slate-600 dark:text-slate-300">Segments (1–16)</span>
                <input
                  type="number"
                  min={1}
                  max={16}
                  value={segmentsCount}
                  onChange={(e) => setSegmentsCount(Math.max(1, Math.min(16, Number(e.target.value))))}
                  className="mt-1 w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 font-mono tabular-nums"
                />
              </label>
              <label className="block">
                <span className="font-medium text-slate-600 dark:text-slate-300">Global Limit (KB/s)</span>
                <input
                  type="number"
                  min={0}
                  value={globalLimitKbps}
                  onChange={(e) => setGlobalLimitKbps(Math.max(0, Number(e.target.value)))}
                  className="mt-1 w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 font-mono tabular-nums"
                />
              </label>
              <label className="block">
                <span className="font-medium text-slate-600 dark:text-slate-300">Max Parallel</span>
                <input
                  type="number"
                  min={1}
                  max={10}
                  value={maxParallel}
                  onChange={(e) => setMaxParallel(Math.max(1, Math.min(10, Number(e.target.value))))}
                  className="mt-1 w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 font-mono tabular-nums"
                />
              </label>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <label className="block">
                <span className="font-medium text-slate-600 dark:text-slate-300">Proxy URL</span>
                <input
                  type="text"
                  value={proxyUrl}
                  onChange={(e) => setProxyUrl(e.target.value)}
                  placeholder="http://127.0.0.1:8888"
                  className="mt-1 w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950"
                />
              </label>
              <label className="block">
                <span className="font-medium text-slate-600 dark:text-slate-300">Theme</span>
                <select
                  value={theme}
                  onChange={(e) => onThemeChange(e.target.value as 'dark' | 'light')}
                  className="mt-1 w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950"
                >
                  <option value="dark">Dark</option>
                  <option value="light">Light</option>
                </select>
              </label>
            </div>

            <div className="space-y-2 pt-1">
              <label className="flex items-center gap-2 cursor-pointer">
                <input type="checkbox" checked={autoCategorize} onChange={(e) => setAutoCategorize(e.target.checked)} className="accent-teal-500" />
                <span>Auto-categorize completed files (Video, Music, Documents, Programs, Compressed, Others)</span>
              </label>
              <label className="flex items-center gap-2 cursor-pointer">
                <input type="checkbox" checked={clipboardMonitor} onChange={(e) => setClipboardMonitor(e.target.checked)} className="accent-teal-500" />
                <span>Monitor clipboard for download URLs</span>
              </label>
              <label className="flex items-center gap-2 cursor-pointer">
                <input type="checkbox" checked={startWithWindows} onChange={(e) => setStartWithWindows(e.target.checked)} className="accent-teal-500" />
                <span>Start Download Anything with Windows</span>
              </label>
              <label className="flex items-center gap-2 cursor-pointer">
                <input type="checkbox" checked={shutdownOnComplete} onChange={(e) => setShutdownOnComplete(e.target.checked)} className="accent-teal-500" />
                <span>Shut down Windows after all queued downloads complete</span>
              </label>
              <label className="flex items-center gap-2 cursor-pointer">
                <input type="checkbox" checked={hookEnabled} onChange={(e) => setHookEnabled(e.target.checked)} className="accent-teal-500" />
                <span>Run post-completion command hook (e.g. antivirus scan)</span>
              </label>
              {hookEnabled && (
                <input
                  type="text"
                  value={hookCmd}
                  onChange={(e) => setHookCmd(e.target.value)}
                  className="w-full px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 font-mono text-[11px]"
                />
              )}
            </div>

            <div className="flex justify-end pt-2">
              <button
                type="button"
                onClick={() => setShowSettingsModal(false)}
                className="px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-700 text-white text-xs font-semibold"
              >
                Save Settings
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Browser Extension Pairing Modal */}
      {showExtModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
          <div className="w-full max-w-md rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-6 space-y-4 text-xs">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-semibold text-slate-900 dark:text-slate-100">
                Chrome / Edge Extension Pairing
              </h3>
              <button type="button" onClick={() => setShowExtModal(false)} className="text-slate-400 hover:text-slate-200">
                <X className="w-4 h-4" />
              </button>
            </div>

            <p className="text-slate-600 dark:text-slate-300">
              The desktop app binds a random localhost port on <code className="font-mono">127.0.0.1</code> and protects every request with a cryptographic token.
            </p>

            <div>
              <span className="text-slate-500 dark:text-slate-400">Local Bridge Port</span>
              <div className="mt-1 px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 font-mono">
                54128
              </div>
            </div>

            <div>
              <span className="text-slate-500 dark:text-slate-400">API Auth Token</span>
              <div className="mt-1 flex items-center gap-2">
                <input
                  type="text"
                  readOnly
                  value={bridgeToken}
                  className="flex-1 px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 font-mono"
                />
                <button
                  type="button"
                  onClick={() => {
                    navigator.clipboard.writeText(bridgeToken);
                    setCopiedToken(true);
                    window.setTimeout(() => setCopiedToken(false), 1500);
                  }}
                  className="inline-flex items-center gap-1 px-3 py-2 rounded-lg border border-slate-200 dark:border-slate-700 hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  {copiedToken ? <Check className="w-3.5 h-3.5 text-teal-500" /> : <Copy className="w-3.5 h-3.5" />}
                  Copy
                </button>
                <button
                  type="button"
                  onClick={() => setBridgeToken(`da_live_${Math.random().toString(36).slice(2, 14)}`)}
                  className="px-3 py-2 rounded-lg bg-slate-800 text-white"
                >
                  Rotate
                </button>
              </div>
            </div>

            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => setShowExtModal(false)}
                className="px-4 py-2 rounded-lg bg-teal-600 hover:bg-teal-700 text-white font-semibold"
              >
                Done
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
