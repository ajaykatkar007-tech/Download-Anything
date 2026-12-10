import React, { useState } from 'react';
import { Check, Copy } from 'lucide-react';

interface CommandBlockProps {
  label: string;
  command: string;
}

const CommandBlock: React.FC<CommandBlockProps> = ({ label, command }) => {
  const [copied, setCopied] = useState(false);

  const handleCopy = async () => {
    await navigator.clipboard.writeText(command);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  };

  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium text-slate-600 dark:text-slate-300">{label}</span>
        <button
          type="button"
          onClick={handleCopy}
          className="inline-flex items-center gap-1 text-xs text-teal-600 dark:text-teal-400 hover:underline whitespace-nowrap shrink-0"
        >
          {copied ? <Check className="w-3.5 h-3.5" /> : <Copy className="w-3.5 h-3.5" />}
          {copied ? 'Copied' : 'Copy'}
        </button>
      </div>
      <pre className="p-3.5 rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-950 text-slate-100 text-xs font-mono overflow-x-auto">
        <code>{command}</code>
      </pre>
    </div>
  );
};

export const BuildGuide: React.FC = () => {
  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 items-start">
      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-6 space-y-5">
        <div>
          <h2 className="text-base font-semibold text-slate-900 dark:text-slate-100">
            01. Build DownloadAnything.exe with PyInstaller
          </h2>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
            Package the Python 3.11+ application into a single Windows desktop executable.
          </p>
        </div>

        <CommandBlock
          label="Install Python dependencies (Windows PowerShell)"
          command={`cd download_anything\npython -m venv .venv\n.venv\\Scripts\\activate\npip install -r requirements.txt`}
        />

        <CommandBlock
          label="Generate original Download Anything icon (.ico)"
          command={`python -c "from utils import create_brand_icon; from pathlib import Path; Path('assets').mkdir(exist_ok=True); create_brand_icon(256).save('assets/icon.ico', format='ICO', sizes=[(16,16),(32,32),(48,48),(64,64),(128,128),(256,256)])"`}
        />

        <CommandBlock
          label="Single-file PyInstaller build command"
          command={`pyinstaller --noconfirm --onefile --windowed --name "DownloadAnything" --icon "assets/icon.ico" --collect-all customtkinter --collect-all yt_dlp --hidden-import pystray._win32 main.py`}
        />

        <p className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
          Output executable is written to <code className="font-mono">dist/DownloadAnything.exe</code>. Place{' '}
          <code className="font-mono">ffmpeg.exe</code> on your Windows <code className="font-mono">PATH</code> or next to{' '}
          <code className="font-mono">DownloadAnything.exe</code> to automatically merge adaptive HD video and audio streams.
        </p>
      </section>

      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-6 space-y-5">
        <div>
          <h2 className="text-base font-semibold text-slate-900 dark:text-slate-100">
            02. Load the Chrome / Edge Manifest V3 Extension
          </h2>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
            Pair the browser extension with the token-protected <code className="font-mono">127.0.0.1</code> bridge inside the desktop app.
          </p>
        </div>

        <ol className="space-y-3 text-xs text-slate-700 dark:text-slate-300 list-decimal list-inside leading-relaxed">
          <li>
            Launch <strong>Download Anything</strong> (<code className="font-mono">python main.py</code> or{' '}
            <code className="font-mono">DownloadAnything.exe</code>) and click <strong>Browser Ext</strong> in the top toolbar.
          </li>
          <li>
            Note the randomly assigned <strong>Local Bridge Port</strong> and copy your <strong>API Auth Token</strong>.
          </li>
          <li>
            Open <code className="font-mono">chrome://extensions</code> in Google Chrome or{' '}
            <code className="font-mono">edge://extensions</code> in Microsoft Edge.
          </li>
          <li>
            Enable the <strong>Developer mode</strong> toggle in the corner of the extensions page.
          </li>
          <li>
            Click <strong>Load unpacked</strong> and select the <code className="font-mono">download_anything/extension</code> folder.
          </li>
          <li>
            Open the <strong>Download Anything</strong> extension popup, enter the Port and API Token, and click <strong>Save &amp; Test</strong>.
          </li>
        </ol>

        <div className="pt-2 border-t border-slate-200 dark:border-slate-800 text-xs text-slate-500 dark:text-slate-400 space-y-1.5">
          <p>
            <strong className="text-slate-700 dark:text-slate-200">Included Extension Capabilities:</strong>
          </p>
          <p>Automatic download interception with cookies, referer, and User-Agent forwarding.</p>
          <p>Shadow DOM floating &ldquo;Download with Download Anything&rdquo; button on HTML5 video and audio players.</p>
          <p>Configurable extension list and instant master interception toggle inside the popup.</p>
        </div>
      </section>
    </div>
  );
};
