import React, { useEffect, useState } from 'react';
import { GitMerge, Link2, Loader2, Plus, ShieldCheck, X } from 'lucide-react';
import { api } from '../../api/client';
import { useAccount } from '../../context/AccountContext';
import { Button, cn } from '../ui';

const COLOR_SWATCHES = [
  '#0ea5e9',
  '#8b5cf6',
  '#10b981',
  '#f97316',
  '#ec4899',
  '#f59e0b',
  '#6366f1',
  '#14b8a6',
];

const SERVICE_OPTIONS = [
  { id: 'buffer', label: 'Buffer Publisher', desc: 'Buffer API token & channel' },
  { id: 'zernio', label: 'Zernio Direct Publisher', desc: 'Zernio API key & TikTok account' },
  { id: 'cloudinary', label: 'Cloudinary / MediaHost', desc: 'Cloud name, API keys & preset' },
  { id: 'google_drive', label: 'Google Drive Sync', desc: 'Service account JSON & folder ID' },
  { id: 'gemini', label: 'Google Gemini AI', desc: 'Gemini API keys & model settings' },
  { id: 'telegram', label: 'Telegram Bot & Alerts', desc: 'Bot token & allowed chat IDs' },
];

const MIGRATE_SECTION_OPTIONS = [
  { id: 'products', label: 'Products & Aliases' },
  { id: 'clips', label: 'Clips & Footage' },
  { id: 'settings', label: 'Planner & Engine Settings' },
  { id: 'orders', label: 'Orders History' },
];

export const CreateAccountModal: React.FC = () => {
  const {
    accounts,
    createModalOpen,
    setCreateModalOpen,
    refreshAccounts,
    switchAccount,
  } = useAccount();

  const [name, setName] = useState('');
  const [handle, setHandle] = useState('');
  const [color, setColor] = useState(COLOR_SWATCHES[1]);
  const [notes, setNotes] = useState('');
  const [publisherProvider, setPublisherProvider] = useState<'buffer' | 'zernio'>('zernio');
  const [zernioDispatchMode, setZernioDispatchMode] = useState<'app_schedule' | 'zernio_cloud'>('app_schedule');
  const [enableSchedules, setEnableSchedules] = useState(false);

  const [setupMode, setSetupMode] = useState<'blank' | 'merge'>('blank');
  const [sourceAccountId, setSourceAccountId] = useState<number>(1);
  const [mergeMode, setMergeMode] = useState<'copy' | 'link'>('copy');
  const [selectedServices, setSelectedServices] = useState<string[]>([
    'google_drive',
    'gemini',
    'telegram',
  ]);
  const [migrateSections, setMigrateSections] = useState<string[]>([]);

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (createModalOpen) {
      setError(null);
      if (accounts.length > 0 && !accounts.some((a) => a.id === sourceAccountId)) {
        setSourceAccountId(accounts[0].id);
      }
    }
  }, [createModalOpen, accounts, sourceAccountId]);

  if (!createModalOpen) return null;

  const sourceAcct = accounts.find((a) => a.id === sourceAccountId);
  const sourceStatusBySvc = new Map(
    (sourceAcct?.credentials_status || []).map((s) => [s.service, s])
  );

  const toggleService = (svc: string) => {
    setSelectedServices((prev) =>
      prev.includes(svc) ? prev.filter((item) => item !== svc) : [...prev, svc]
    );
  };

  const toggleMigrateSection = (sec: string) => {
    setMigrateSections((prev) =>
      prev.includes(sec) ? prev.filter((item) => item !== sec) : [...prev, sec]
    );
  };

  const handleSelectProvider = (prov: 'buffer' | 'zernio') => {
    setPublisherProvider(prov);
    if (prov === 'buffer') {
      setSelectedServices((prev) => Array.from(new Set([...prev, 'cloudinary', 'buffer'])));
    } else {
      setSelectedServices((prev) => prev.filter((s) => s !== 'buffer' && s !== 'cloudinary'));
    }
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) {
      setError('Please enter an account name.');
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const payload = {
        name: name.trim(),
        handle: handle.trim() || null,
        color,
        notes: notes.trim() || null,
        publisher_provider: publisherProvider,
        zernio_dispatch_mode: zernioDispatchMode,
        enable_schedules: enableSchedules,
        merge_from_account_id: setupMode === 'merge' ? sourceAccountId : null,
        merge_services: setupMode === 'merge' ? selectedServices : [],
        merge_mode: setupMode === 'merge' ? mergeMode : 'copy',
        migrate_from_account_id: setupMode === 'merge' && migrateSections.length > 0 ? sourceAccountId : null,
        migrate_sections: setupMode === 'merge' ? migrateSections : [],
      };
      const created = await api.post<{ id: number }>('/api/accounts', payload);
      await refreshAccounts();
      setCreateModalOpen(false);
      setName('');
      setHandle('');
      setNotes('');
      setSetupMode('blank');
      setMigrateSections([]);
      if (created?.id) {
        switchAccount(created.id);
      }
    } catch (err: any) {
      setError(err?.message || 'Failed to create account');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/55 backdrop-blur-sm">
      <div className="w-full max-w-xl rounded-2xl border border-black/[0.08] dark:border-white/[0.1] bg-white dark:bg-[#15151B] shadow-2xl overflow-hidden max-h-[92vh] flex flex-col">
        <div className="px-5 py-4 border-b border-black/[0.06] dark:border-white/[0.08] flex items-center justify-between">
          <div>
            <h2 className="text-base font-semibold text-neutral-950 dark:text-white flex items-center gap-2">
              <Plus size={17} className="text-sky-500" />
              Create New Account Workspace
            </h2>
            <p className="text-xs text-neutral-500 dark:text-neutral-400 mt-0.5">
              Same features & automation pipeline with isolated products, orders, analytics, and credentials.
            </p>
          </div>
          <button
            type="button"
            onClick={() => setCreateModalOpen(false)}
            className="p-1.5 rounded-lg text-neutral-400 hover:text-neutral-700 dark:hover:text-white hover:bg-black/[0.05] dark:hover:bg-white/[0.08] cursor-pointer"
          >
            <X size={18} />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-5 space-y-4 overflow-y-auto">
          {error && (
            <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/20 text-xs text-rose-600 dark:text-rose-400">
              {error}
            </div>
          )}

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5">
            <div>
              <label className="block text-xs font-medium text-neutral-700 dark:text-neutral-300 mb-1">
                Account Name <span className="text-rose-500">*</span>
              </label>
              <input
                type="text"
                required
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g. Beauty Finds PH"
                className="w-full px-3 py-2 text-sm rounded-xl border border-black/[0.1] dark:border-white/[0.1] bg-neutral-50 dark:bg-black/30 text-neutral-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-sky-500/40"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-neutral-700 dark:text-neutral-300 mb-1">
                TikTok Handle / Tag
              </label>
              <input
                type="text"
                value={handle}
                onChange={(e) => setHandle(e.target.value)}
                placeholder="e.g. @beautyfinds.ph"
                className="w-full px-3 py-2 text-sm rounded-xl border border-black/[0.1] dark:border-white/[0.1] bg-neutral-50 dark:bg-black/30 text-neutral-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-sky-500/40"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3.5 items-center">
            <div>
              <label className="block text-xs font-medium text-neutral-700 dark:text-neutral-300 mb-1.5">
                Workspace Color
              </label>
              <div className="flex items-center gap-2 flex-wrap">
                {COLOR_SWATCHES.map((swatch) => (
                  <button
                    key={swatch}
                    type="button"
                    onClick={() => setColor(swatch)}
                    className={cn(
                      'w-6 h-6 rounded-full transition-transform cursor-pointer',
                      color === swatch ? 'scale-110 ring-2 ring-offset-2 ring-neutral-900 dark:ring-white dark:ring-offset-[#15151B]' : 'opacity-80 hover:opacity-100'
                    )}
                    style={{ backgroundColor: swatch }}
                  />
                ))}
              </div>
            </div>

            <label className="flex items-center gap-2.5 p-2.5 rounded-xl border border-black/[0.07] dark:border-white/[0.08] bg-neutral-50/70 dark:bg-white/[0.02] cursor-pointer">
              <input
                type="checkbox"
                checked={enableSchedules}
                onChange={(e) => setEnableSchedules(e.target.checked)}
                className="rounded border-neutral-300 text-sky-600 focus:ring-sky-500"
              />
              <div>
                <div className="text-xs font-medium text-neutral-900 dark:text-neutral-100">
                  Enable schedules now
                </div>
                <div className="text-[10.5px] text-neutral-500 dark:text-neutral-400">
                  Keep off until credentials are ready
                </div>
              </div>
            </label>
          </div>

          <div>
            <label className="block text-xs font-medium text-neutral-700 dark:text-neutral-300 mb-1.5">
              Publishing Provider
            </label>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
              <button
                type="button"
                onClick={() => handleSelectProvider('zernio')}
                className={cn(
                  'p-3 rounded-xl border text-left transition-colors cursor-pointer',
                  publisherProvider === 'zernio'
                    ? 'border-emerald-500 bg-emerald-500/10'
                    : 'border-black/[0.08] dark:border-white/[0.08] hover:border-neutral-400'
                )}
              >
                <div className="flex items-center justify-between gap-1">
                  <span className="text-xs font-semibold text-neutral-900 dark:text-white">
                    Zernio (No Buffer)
                  </span>
                  <span className="text-[9.5px] px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-700 dark:text-emerald-300 font-semibold">
                    Recommended
                  </span>
                </div>
                <p className="text-[10.5px] text-neutral-500 dark:text-neutral-400 mt-1">
                  Flexible in-app scheduling + instant public TikTok post &amp; analytics. No Cloudinary needed.
                </p>
              </button>

              <button
                type="button"
                onClick={() => handleSelectProvider('buffer')}
                className={cn(
                  'p-3 rounded-xl border text-left transition-colors cursor-pointer',
                  publisherProvider === 'buffer'
                    ? 'border-sky-500 bg-sky-500/10'
                    : 'border-black/[0.08] dark:border-white/[0.08] hover:border-neutral-400'
                )}
              >
                <div className="text-xs font-semibold text-neutral-900 dark:text-white">
                  Buffer (Classic Queue)
                </div>
                <p className="text-[10.5px] text-neutral-500 dark:text-neutral-400 mt-1">
                  Uses your Buffer Queue / Exact schedule &amp; Cloudinary media host config.
                </p>
              </button>
            </div>
            {publisherProvider === 'zernio' && (
              <div className="mt-2 flex items-center gap-2 text-[11px]">
                <span className="text-neutral-500">Zernio Schedule Mode:</span>
                <select
                  value={zernioDispatchMode}
                  onChange={(e) => setZernioDispatchMode(e.target.value as 'app_schedule' | 'zernio_cloud')}
                  className="px-2 py-1 rounded-lg border border-black/[0.1] dark:border-white/[0.1] bg-neutral-50 dark:bg-[#18181F] text-neutral-900 dark:text-white text-[11px]"
                >
                  <option value="app_schedule">In-App Schedule → Instant Zernio Post (Flexible)</option>
                  <option value="zernio_cloud">Zernio Cloud Schedule</option>
                </select>
              </div>
            )}
          </div>

          <div>
            <label className="block text-xs font-medium text-neutral-700 dark:text-neutral-300 mb-1">
              Notes (optional)
            </label>
            <input
              type="text"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Niche focus, affiliate tier, or notes..."
              className="w-full px-3 py-2 text-sm rounded-xl border border-black/[0.1] dark:border-white/[0.1] bg-neutral-50 dark:bg-black/30 text-neutral-900 dark:text-white focus:outline-none focus:ring-2 focus:ring-sky-500/40"
            />
          </div>

          <div className="pt-2 border-t border-black/[0.06] dark:border-white/[0.08] space-y-3">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-neutral-900 dark:text-neutral-100">
                Credentials Setup
              </span>
              <div className="inline-flex p-0.5 rounded-lg bg-neutral-100 dark:bg-white/[0.06]">
                <button
                  type="button"
                  onClick={() => setSetupMode('blank')}
                  className={cn(
                    'px-2.5 py-1 rounded-md text-xs font-medium transition-colors cursor-pointer',
                    setupMode === 'blank'
                      ? 'bg-white dark:bg-[#1E1E26] text-neutral-950 dark:text-white shadow-sm'
                      : 'text-neutral-500 dark:text-neutral-400'
                  )}
                >
                  Start Fresh
                </button>
                <button
                  type="button"
                  onClick={() => setSetupMode('merge')}
                  disabled={accounts.length === 0}
                  className={cn(
                    'px-2.5 py-1 rounded-md text-xs font-medium transition-colors cursor-pointer flex items-center gap-1',
                    setupMode === 'merge'
                      ? 'bg-white dark:bg-[#1E1E26] text-neutral-950 dark:text-white shadow-sm'
                      : 'text-neutral-500 dark:text-neutral-400'
                  )}
                >
                  <GitMerge size={12} /> Merge from Account
                </button>
              </div>
            </div>

            {setupMode === 'merge' && (
              <div className="p-3.5 rounded-xl border border-sky-500/20 bg-sky-50/40 dark:bg-sky-500/[0.05] space-y-3">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label className="block text-[11px] font-medium text-neutral-600 dark:text-neutral-300 mb-1">
                      Source Account
                    </label>
                    <select
                      value={sourceAccountId}
                      onChange={(e) => setSourceAccountId(Number(e.target.value))}
                      className="w-full px-2.5 py-1.5 text-xs rounded-lg border border-black/[0.1] dark:border-white/[0.1] bg-white dark:bg-[#18181F] text-neutral-900 dark:text-white"
                    >
                      {accounts.map((a) => (
                        <option key={a.id} value={a.id}>
                          #{a.id} {a.name} ({a.configured_services_count}/{a.credentials_status?.length || 6} configured)
                        </option>
                      ))}
                    </select>
                  </div>

                  <div>
                    <label className="block text-[11px] font-medium text-neutral-600 dark:text-neutral-300 mb-1">
                      Merge Behavior
                    </label>
                    <div className="grid grid-cols-2 gap-1.5">
                      <button
                        type="button"
                        onClick={() => setMergeMode('copy')}
                        className={cn(
                          'px-2.5 py-1.5 rounded-lg border text-xs font-medium flex items-center justify-center gap-1 cursor-pointer',
                          mergeMode === 'copy'
                            ? 'border-sky-500 bg-sky-500/15 text-sky-700 dark:text-sky-300'
                            : 'border-black/[0.08] dark:border-white/[0.08] text-neutral-600 dark:text-neutral-400'
                        )}
                      >
                        Copy Snapshot
                      </button>
                      <button
                        type="button"
                        onClick={() => setMergeMode('link')}
                        className={cn(
                          'px-2.5 py-1.5 rounded-lg border text-xs font-medium flex items-center justify-center gap-1 cursor-pointer',
                          mergeMode === 'link'
                            ? 'border-violet-500 bg-violet-500/15 text-violet-700 dark:text-violet-300'
                            : 'border-black/[0.08] dark:border-white/[0.08] text-neutral-600 dark:text-neutral-400'
                        )}
                      >
                        <Link2 size={12} /> Link Live
                      </button>
                    </div>
                  </div>
                </div>

                <div>
                  <div className="text-[11px] font-medium text-neutral-600 dark:text-neutral-300 mb-1.5">
                    Select Services to Merge:
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                    {SERVICE_OPTIONS.map((svc) => {
                      const srcInfo = sourceStatusBySvc.get(svc.id);
                      const checked = selectedServices.includes(svc.id);
                      return (
                        <label
                          key={svc.id}
                          className={cn(
                            'flex items-start gap-2 p-2 rounded-lg border text-xs cursor-pointer transition-colors',
                            checked
                              ? 'border-sky-500/40 bg-white dark:bg-[#1A1A22]'
                              : 'border-black/[0.06] dark:border-white/[0.06] bg-white/50 dark:bg-black/20'
                          )}
                        >
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => toggleService(svc.id)}
                            className="mt-0.5 rounded border-neutral-300 text-sky-600"
                          />
                          <div className="min-w-0 flex-1">
                            <div className="font-medium text-neutral-900 dark:text-neutral-100 flex items-center justify-between gap-1">
                              <span className="truncate">{svc.label}</span>
                              <span
                                className={cn(
                                  'text-[9.5px] px-1.5 rounded font-medium shrink-0',
                                  srcInfo?.configured
                                    ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400'
                                    : 'bg-neutral-200/70 dark:bg-white/10 text-neutral-500'
                                )}
                              >
                                {srcInfo?.configured ? 'Ready' : 'Empty'}
                              </span>
                            </div>
                            <div className="text-[10.5px] text-neutral-500 dark:text-neutral-400 truncate">
                              {srcInfo?.summary || svc.desc}
                            </div>
                          </div>
                        </label>
                      );
                    })}
                  </div>
                </div>

                <div className="flex items-start gap-2 text-[11px] text-sky-800 dark:text-sky-300 bg-white/70 dark:bg-black/25 p-2 rounded-lg">
                  <ShieldCheck size={14} className="shrink-0 mt-0.5 text-sky-500" />
                  <span>
                    Per-account override isolation: editing any single service later (for example Google Drive) only updates this new account and leaves all other accounts untouched.
                  </span>
                </div>

                <div>
                  <div className="text-[11px] font-medium text-neutral-600 dark:text-neutral-300 mb-1.5">
                    Also Migrate Data from Source Account (Optional):
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {MIGRATE_SECTION_OPTIONS.map((sec) => {
                      const active = migrateSections.includes(sec.id);
                      return (
                        <label
                          key={sec.id}
                          className={cn(
                            'inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg border text-[11px] cursor-pointer',
                            active
                              ? 'border-emerald-500/50 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 font-medium'
                              : 'border-black/[0.08] dark:border-white/[0.08] text-neutral-600 dark:text-neutral-400'
                          )}
                        >
                          <input
                            type="checkbox"
                            checked={active}
                            onChange={() => toggleMigrateSection(sec.id)}
                            className="rounded border-neutral-300 text-emerald-600"
                          />
                          {sec.label}
                        </label>
                      );
                    })}
                  </div>
                </div>
              </div>
            )}
          </div>

          <div className="pt-2 flex items-center justify-end gap-2">
            <Button
              type="button"
              variant="secondary"
              onClick={() => setCreateModalOpen(false)}
              disabled={submitting}
            >
              Cancel
            </Button>
            <Button type="submit" variant="primary" disabled={submitting}>
              {submitting ? (
                <>
                  <Loader2 size={14} className="animate-spin" /> Creating...
                </>
              ) : (
                <>
                  <Plus size={14} /> Create Account
                </>
              )}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
};
