import React, { useState } from 'react';
import { Check, Copy, FileCode2 } from 'lucide-react';
import { PROJECT_SOURCE_FILES, ProjectSourceFile } from '../data/projectFiles';

export const SourceExplorer: React.FC = () => {
  const [selectedPath, setSelectedPath] = useState<string>(PROJECT_SOURCE_FILES[0].path);
  const [copied, setCopied] = useState(false);

  const activeFile: ProjectSourceFile =
    PROJECT_SOURCE_FILES.find((f) => f.path === selectedPath) || PROJECT_SOURCE_FILES[0];

  const groups: ProjectSourceFile['group'][] = [
    'Python Desktop',
    'Browser Extension',
    'Packaging',
  ];

  const handleCopy = async () => {
    await navigator.clipboard.writeText(activeFile.content);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  };

  return (
    <div className="grid grid-cols-1 lg:grid-cols-[290px_1fr] gap-5 items-start">
      <aside className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 p-4 space-y-5">
        {groups.map((group) => {
          const items = PROJECT_SOURCE_FILES.filter((f) => f.group === group);
          return (
            <div key={group}>
              <h3 className="text-xs font-semibold text-slate-500 dark:text-slate-400 mb-2 px-2">
                {group}
              </h3>
              <ul className="space-y-1">
                {items.map((file) => {
                  const isCurrent = file.path === activeFile.path;
                  const shortName = file.path.replace(/^download_anything\//, '');
                  return (
                    <li key={file.path}>
                      <button
                        type="button"
                        onClick={() => setSelectedPath(file.path)}
                        className={`w-full flex items-center gap-2 px-2.5 py-2 rounded-lg text-left text-xs font-mono transition-colors ${
                          isCurrent
                            ? 'bg-teal-600 text-white font-medium'
                            : 'text-slate-700 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800'
                        }`}
                      >
                        <FileCode2 className="w-3.5 h-3.5 shrink-0 opacity-80" />
                        <span className="truncate">{shortName}</span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </div>
          );
        })}
      </aside>

      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900 overflow-hidden">
        <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5 border-b border-slate-200 dark:border-slate-800">
          <div>
            <h2 className="text-sm font-mono font-semibold text-slate-900 dark:text-slate-100">
              {activeFile.path}
            </h2>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
              {activeFile.summary}
            </p>
          </div>
          <button
            type="button"
            onClick={handleCopy}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700 text-xs font-medium text-slate-700 dark:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors whitespace-nowrap shrink-0"
          >
            {copied ? <Check className="w-3.5 h-3.5 text-teal-500" /> : <Copy className="w-3.5 h-3.5" />}
            {copied ? 'Copied' : 'Copy File'}
          </button>
        </div>

        <pre className="p-5 overflow-x-auto text-xs leading-relaxed font-mono text-slate-800 dark:text-slate-200 max-h-[680px] overflow-y-auto bg-slate-50/60 dark:bg-slate-950/60">
          <code>{activeFile.content}</code>
        </pre>
      </section>
    </div>
  );
};
