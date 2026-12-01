import React, { useEffect, useState } from 'react';
import {
  ArrowRight,
  CheckCircle2,
  Copy,
  Download,
  FolderSync,
  Loader2,
  Upload,
  X,
} from 'lucide-react';
import { api } from '../../api/client';
import { useAccount } from '../../context/AccountContext';
import { Button, cn } from '../ui';

interface MigrateAccountDataModalProps {
  isOpen: boolean;
  initialTab?: 'share' | 'export' | 'import';
  initialTargetAccountId?: number;
  onClose: () => void;
  onCompleted?: () => void;
}

const DATA_SECTIONS = [
  { id: 'products', label: 'Products & Aliases', desc: 'Catalog items, rates, Yellow Basket IDs & title aliases' },
  { id: 'clips', label: 'Clips & Footage', desc: 'Video clip metadata + copies media files to target folder' },
  { id: 'settings', label: 'Workspace Settings', desc: 'Custom daily slot times, render style & planner rules' },
  { id: 'orders', label: 'Orders & Sales History', desc: 'Imported TikTok affiliate orders & daily sales buckets' },
  { id: 'posts', label: 'Posts & Metrics History', desc: 'Captions, post history & daily view/like metrics' },
  { id: 'credentials', label: 'Service Credentials', desc: 'Copy or share Buffer, Zernio, Drive, Gemini & Telegram keys' },
];

export const MigrateAccountDataModal: React.FC<MigrateAccountDataModalProps> = ({
  isOpen,
  initialTab = 'share',
  initialTargetAccountId,
  onClose,
  onCompleted,
}) => {
  const { accounts, activeAccountId, refreshAccounts } = useAccount();
  const [tab, setTab] = useState<'share' | 'export' | 'import'>(initialTab);
  const [sourceId, setSourceId] = useState<number>(1);
  const [targetId, setTargetId] = useState<number>(activeAccountId || 1);
  const [sections, setSections] = useState<string[]>(['products', 'clips', 'settings']);
  const [onConflict, setOnConflict] = useState<'skip' | 'overwrite'>('skip');
  const [credentialMode, setCredentialMode] = useState<'copy' | 'link'>('copy');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resultText, setResultText] = useState<string | null>(null);
  const [exportedJson, setExportedJson] = useState<string>('');
  const [importText, setImportText] = useState<string>('');

  useEffect(() => {
    if (!isOpen) return;
    setTab(initialTab);
    setError(null);
    setResultText(null);
    const tgt = initialTargetAccountId || activeAccountId || accounts[0]?.id || 1;
    const src = accounts.find((a) => a.id !== tgt)?.id || accounts[0]?.id || 1;
    setTargetId(tgt);
    setSourceId(src);
  }, [isOpen, initialTab, initialTargetAccountId, activeAccountId, accounts]);

  if (!isOpen) return null;

  const toggleSection = (id: string) => {
    setSections((prev) => (prev.includes(id) ? prev.filter((s) => s !== id) : [...prev, id]));
  };

  const handleMigrate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (sourceId === targetId) {
      setError('Source and target accounts must be different.');
      return;
    }
    if (sections.length === 0) {
      setError('Select at least one data section to share.');
      return;
    }
    setBusy(true);
    setError(null);
    setResultText(null);
    try {
      const res = await api.post<{ counts: Record<string, any> }>(`/api/accounts/${targetId}/migrate-data`, {
        source_account_id: sourceId,
        sections,
        clip_copy_mode: 'copy',
        on_conflict: onConflict,
        credential_mode: credentialMode,
      });
      await refreshAccounts();
      window.dispatchEvent(new CustomEvent('account:credentials-updated', { detail: { accountId: targetId } }));
      setResultText(`Migration complete: ${JSON.stringify(res.counts)}`);
      onCompleted?.();
    } catch (err: any) {
      setError(err?.message || 'Migration failed');
    } finally {
      setBusy(false);
    }
  };

  const handleExport = async (downloadFile: boolean) => {
    setBusy(true);
    setError(null);
    setResultText(null);
    try {
      const bundle = await api.get<any>(`/api/accounts/${sourceId}/export`);
      const pretty = JSON.stringify(bundle, null, 2);
      setExportedJson(pretty);
      if (downloadFile) {
        const blob = new Blob([pretty], { type: 'application/json' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `${bundle?.account?.slug || `account-${sourceId}`}-export.json`;
        a.click();
        URL.revokeObjectURL(url);
        setResultText('Export JSON downloaded (secrets omitted for safety).');
      } else {
        await navigator.clipboard.writeText(pretty);
        setResultText('Export JSON copied to clipboard.');
      }
    } catch (err: any) {
      setError(err?.message || 'Export failed');
    } finally {
      setBusy(false);
    }
  };

  const handleFileUpload = async (file?: File) => {
    if (!file) return;
    const text = await file.text();
    setImportText(text);
  };

  const handleImport = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!importText.trim()) {
      setError('Paste an exported JSON bundle or select a .json file first.');
      return;
    }
    let parsed: any;
    try {
      parsed = JSON.parse(importText);
    } catch {
      setError('Invalid JSON format.');
      return;
    }
    setBusy(true);
    setError(null);
    setResultText(null);
    try {
      const importSections = sections.filter((s) => s !== 'credentials');
      const res = await api.post<{ counts: Record<string, any> }>(`/api/accounts/${targetId}/import`, {
        bundle: parsed,
        sections: importSections.length > 0 ? importSections : ['products', 'clips', 'settings'],
        on_conflict: onConflict,
      });
      await refreshAccounts();
      setResultText(`Import complete: ${JSON.stringify(res.counts)}`);
      onCompleted?.();
    } catch (err: any) {
      setError(err?.message || 'Import failed');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/60 backdrop-blur-sm">
      <div className="w-full max-w-2xl rounded-2xl border border-black/[0.08] dark:border-white/[0.1] bg-white dark:bg-[#15151B] shadow-2xl overflow-hidden max-h-[92vh] flex flex-col">
        <div className="px-5 py-4 border-b border-black/[0.06] dark:border-white/[0.08] flex items-center justify-between">
          <div>
            <h2 className="text-base font-semibold text-neutral-950 dark:text-white flex items-center gap-2">
              <FolderSync size={17} className="text-sky-500" />
              Account Data Migration, Export &amp; Share
            </h2>
            <p className="text-xs text-neutral-500 dark:text-neutral-400 mt-0.5">
              One-click share between accounts, or export &amp; import a portable account bundle.
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-neutral-400 hover:text-neutral-700 dark:hover:text-white cursor-pointer"
          >
            <X size={18} />
          </button>
        </div>

        {/* Mode Tabs */}
        <div className="px-5 pt-3 flex items-center gap-2 border-b border-black/[0.05] dark:border-white/[0.06] pb-3">
          {[
            { id: 'share', label: 'One-Click Share' },
            { id: 'export', label: 'One-Export (.json)' },
            { id: 'import', label: 'Import Bundle' },
          ].map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => {
                setTab(t.id as 'share' | 'export' | 'import');
                setError(null);
                setResultText(null);
              }}
              className={cn(
                'px-3 py-1.5 rounded-lg text-xs font-medium cursor-pointer transition-colors',
                tab === t.id
                  ? 'bg-neutral-900 text-white dark:bg-white dark:text-neutral-900'
                  : 'bg-neutral-100 dark:bg-white/[0.06] text-neutral-600 dark:text-neutral-300'
              )}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="p-5 space-y-4 overflow-y-auto">
          {error && (
            <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/20 text-xs text-rose-600 dark:text-rose-400">
              {error}
            </div>
          )}
          {resultText && (
            <div className="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-xs text-emerald-700 dark:text-emerald-300 flex items-start gap-2">
              <CheckCircle2 size={15} className="shrink-0 mt-0.5" />
              <span className="break-all">{resultText}</span>
            </div>
          )}

          {tab === 'share' && (
            <form onSubmit={handleMigrate} className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-[1fr_auto_1fr] gap-2.5 items-end">
                <div>
                  <label className="block text-xs font-medium text-neutral-700 dark:text-neutral-300 mb-1">
                    From Source Account
                  </label>
                  <select
                    value={sourceId}
                    onChange={(e) => setSourceId(Number(e.target.value))}
                    className="w-full px-3 py-2 text-xs rounded-xl border border-black/[0.1] dark:border-white/[0.1] bg-neutral-50 dark:bg-black/30 text-neutral-900 dark:text-white"
                  >
                    {accounts.map((a) => (
                      <option key={a.id} value={a.id}>
                        #{a.id} {a.name} ({a.stats.products_count} products)
                      </option>
                    ))}
                  </select>
                </div>
                <div className="hidden sm:flex items-center justify-center pb-2 text-neutral-400">
                  <ArrowRight size={16} />
                </div>
                <div>
                  <label className="block text-xs font-medium text-neutral-700 dark:text-neutral-300 mb-1">
                    Into Target Account
                  </label>
                  <select
                    value={targetId}
                    onChange={(e) => setTargetId(Number(e.target.value))}
                    className="w-full px-3 py-2 text-xs rounded-xl border border-black/[0.1] dark:border-white/[0.1] bg-neutral-50 dark:bg-black/30 text-neutral-900 dark:text-white"
                  >
                    {accounts.map((a) => (
                      <option key={a.id} value={a.id}>
                        #{a.id} {a.name} ({a.stats.products_count} products)
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {DATA_SECTIONS.map((sec) => {
                  const checked = sections.includes(sec.id);
                  return (
                    <label
                      key={sec.id}
                      className={cn(
                        'flex items-start gap-2.5 p-2.5 rounded-xl border text-xs cursor-pointer',
                        checked
                          ? 'border-sky-500/40 bg-sky-50/40 dark:bg-sky-500/[0.06]'
                          : 'border-black/[0.07] dark:border-white/[0.08]'
                      )}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleSection(sec.id)}
                        className="mt-0.5 rounded border-neutral-300 text-sky-600"
                      />
                      <div>
                        <div className="font-medium text-neutral-900 dark:text-neutral-100">{sec.label}</div>
                        <div className="text-[10.5px] text-neutral-500 dark:text-neutral-400">{sec.desc}</div>
                      </div>
                    </label>
                  );
                })}
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                <div>
                  <label className="block font-medium text-neutral-700 dark:text-neutral-300 mb-1">
                    Existing Items Conflict Rule
                  </label>
                  <select
                    value={onConflict}
                    onChange={(e) => setOnConflict(e.target.value as 'skip' | 'overwrite')}
                    className="w-full px-3 py-2 rounded-xl border border-black/[0.1] dark:border-white/[0.1] bg-neutral-50 dark:bg-black/30 text-neutral-900 dark:text-white"
                  >
                    <option value="skip">Skip existing items (Safe)</option>
                    <option value="overwrite">Overwrite matching items</option>
                  </select>
                </div>
                {sections.includes('credentials') && (
                  <div>
                    <label className="block font-medium text-neutral-700 dark:text-neutral-300 mb-1">
                      Credentials Share Mode
                    </label>
                    <select
                      value={credentialMode}
                      onChange={(e) => setCredentialMode(e.target.value as 'copy' | 'link')}
                      className="w-full px-3 py-2 rounded-xl border border-black/[0.1] dark:border-white/[0.1] bg-neutral-50 dark:bg-black/30 text-neutral-900 dark:text-white"
                    >
                      <option value="copy">Copy independent snapshot</option>
                      <option value="link">Link live to source</option>
                    </select>
                  </div>
                )}
              </div>

              <div className="flex justify-end gap-2 pt-2">
                <Button type="button" variant="secondary" onClick={onClose} disabled={busy}>
                  Close
                </Button>
                <Button type="submit" variant="primary" disabled={busy || sourceId === targetId}>
                  {busy ? <Loader2 size={14} className="animate-spin" /> : <FolderSync size={14} />}
                  {busy ? 'Migrating...' : 'Migrate Selected Data'}
                </Button>
              </div>
            </form>
          )}

          {tab === 'export' && (
            <div className="space-y-4">
              <div>
                <label className="block text-xs font-medium text-neutral-700 dark:text-neutral-300 mb-1">
                  Account to Export
                </label>
                <select
                  value={sourceId}
                  onChange={(e) => setSourceId(Number(e.target.value))}
                  className="w-full px-3 py-2 text-xs rounded-xl border border-black/[0.1] dark:border-white/[0.1] bg-neutral-50 dark:bg-black/30 text-neutral-900 dark:text-white"
                >
                  {accounts.map((a) => (
                    <option key={a.id} value={a.id}>
                      #{a.id} {a.name} ({a.stats.products_count} products, {a.stats.orders_count} orders)
                    </option>
                  ))}
                </select>
              </div>
              <p className="text-xs text-neutral-500">
                Exports products, Yellow Basket IDs, aliases, clip metadata, orders, posts, metrics, and workspace settings as portable JSON. Encrypted API secrets are omitted for security.
              </p>
              <div className="flex flex-wrap gap-2">
                <Button type="button" variant="primary" size="sm" onClick={() => handleExport(true)} disabled={busy}>
                  <Download size={14} /> Download .json Bundle
                </Button>
                <Button type="button" variant="secondary" size="sm" onClick={() => handleExport(false)} disabled={busy}>
                  <Copy size={14} /> Copy JSON to Clipboard
                </Button>
              </div>
              {exportedJson && (
                <textarea
                  readOnly
                  rows={8}
                  value={exportedJson}
                  className="w-full text-[11px] font-mono rounded-xl border border-black/[0.1] dark:border-white/[0.1] bg-neutral-50 dark:bg-black/30 p-3 text-neutral-800 dark:text-neutral-200"
                />
              )}
            </div>
          )}

          {tab === 'import' && (
            <form onSubmit={handleImport} className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-medium text-neutral-700 dark:text-neutral-300 mb-1">
                    Import Into Target Account
                  </label>
                  <select
                    value={targetId}
                    onChange={(e) => setTargetId(Number(e.target.value))}
                    className="w-full px-3 py-2 text-xs rounded-xl border border-black/[0.1] dark:border-white/[0.1] bg-neutral-50 dark:bg-black/30 text-neutral-900 dark:text-white"
                  >
                    {accounts.map((a) => (
                      <option key={a.id} value={a.id}>
                        #{a.id} {a.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-xs font-medium text-neutral-700 dark:text-neutral-300 mb-1">
                    Load Export File (.json)
                  </label>
                  <input
                    type="file"
                    accept=".json,application/json"
                    onChange={(e) => handleFileUpload(e.target.files?.[0])}
                    className="w-full text-xs text-neutral-600 dark:text-neutral-300"
                  />
                </div>
              </div>
              <textarea
                rows={7}
                value={importText}
                onChange={(e) => setImportText(e.target.value)}
                placeholder='Paste exported JSON bundle here ({"format": "affiliate-autopilot-account-export", ...})'
                className="w-full text-[11px] font-mono rounded-xl border border-black/[0.1] dark:border-white/[0.1] bg-neutral-50 dark:bg-black/30 p-3 text-neutral-900 dark:text-white"
              />
              <div className="flex justify-end gap-2">
                <Button type="button" variant="secondary" onClick={onClose} disabled={busy}>
                  Close
                </Button>
                <Button type="submit" variant="primary" disabled={busy}>
                  {busy ? <Loader2 size={14} className="animate-spin" /> : <Upload size={14} />}
                  {busy ? 'Importing...' : 'Import Bundle'}
                </Button>
              </div>
            </form>
          )}
        </div>
      </div>
    </div>
  );
};
