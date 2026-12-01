import React, { useEffect, useState } from 'react';
import { ArrowRight, CheckCircle2, GitMerge, Link2, Loader2, ShieldCheck, X } from 'lucide-react';
import { api } from '../../api/client';
import { useAccount } from '../../context/AccountContext';
import { Button, cn } from '../ui';

const SERVICE_META = [
  { id: 'buffer', label: 'Buffer Publisher' },
  { id: 'zernio', label: 'Zernio Direct Publisher' },
  { id: 'cloudinary', label: 'Cloudinary / MediaHost' },
  { id: 'google_drive', label: 'Google Drive Sync' },
  { id: 'gemini', label: 'Google Gemini AI' },
  { id: 'telegram', label: 'Telegram Bot & Alerts' },
];

export const MergeCredentialsModal: React.FC = () => {
  const {
    accounts,
    activeAccountId,
    mergeModalState,
    closeMergeModal,
    refreshAccounts,
  } = useAccount();

  const [targetId, setTargetId] = useState<number>(1);
  const [sourceId, setSourceId] = useState<number>(1);
  const [mode, setMode] = useState<'copy' | 'link'>('copy');
  const [onlyMissing, setOnlyMissing] = useState<boolean>(false);
  const [selectedServices, setSelectedServices] = useState<string[]>([
    'buffer',
    'cloudinary',
    'google_drive',
    'gemini',
    'telegram',
  ]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resultMsg, setResultMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!mergeModalState.open || accounts.length === 0) return;
    const tgt = mergeModalState.targetAccountId || activeAccountId || accounts[0].id;
    const defaultSrc =
      mergeModalState.sourceAccountId ||
      accounts.find((a) => a.id !== tgt && a.is_default)?.id ||
      accounts.find((a) => a.id !== tgt)?.id ||
      accounts[0].id;
    setTargetId(tgt);
    setSourceId(defaultSrc);
    setError(null);
    setResultMsg(null);
  }, [mergeModalState, accounts, activeAccountId]);

  if (!mergeModalState.open) return null;

  const sourceAcct = accounts.find((a) => a.id === sourceId);
  const targetAcct = accounts.find((a) => a.id === targetId);
  const sourceMap = new Map((sourceAcct?.credentials_status || []).map((c) => [c.service, c]));
  const targetMap = new Map((targetAcct?.credentials_status || []).map((c) => [c.service, c]));

  const toggleService = (svc: string) => {
    setSelectedServices((prev) =>
      prev.includes(svc) ? prev.filter((item) => item !== svc) : [...prev, svc]
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (sourceId === targetId) {
      setError('Source and target accounts must be different.');
      return;
    }
    if (selectedServices.length === 0) {
      setError('Select at least one service to merge.');
      return;
    }
    setSubmitting(true);
    setError(null);
    setResultMsg(null);
    try {
      const res = await api.post<{
        ok: boolean;
        merged_services: string[];
        skipped_services: string[];
      }>(`/api/accounts/${targetId}/merge-credentials`, {
        source_account_id: sourceId,
        services: selectedServices,
        mode,
        only_missing: onlyMissing,
      });
      await refreshAccounts();
      window.dispatchEvent(new CustomEvent('account:credentials-updated', { detail: { accountId: targetId } }));
      const mergedList = res?.merged_services || [];
      const skippedCount = res?.skipped_services?.length || 0;
      setResultMsg(
        mergedList.length > 0
          ? `Merged ${mergedList.join(', ')} into ${targetAcct?.name || `#${targetId}`} (${mode} mode)${skippedCount ? `, ${skippedCount} skipped` : ''}.`
          : `No changes applied (${skippedCount} skipped).`
      );
    } catch (err: any) {
      setError(err?.message || 'Failed to merge credentials');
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
              <GitMerge size={17} className="text-sky-500" />
              Merge Credentials Between Accounts
            </h2>
            <p className="text-xs text-neutral-500 dark:text-neutral-400 mt-0.5">
              Copy or link selected service credentials into another workspace cleanly.
            </p>
          </div>
          <button
            type="button"
            onClick={closeMergeModal}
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

          {resultMsg && (
            <div className="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-xs text-emerald-700 dark:text-emerald-300 flex items-center gap-2">
              <CheckCircle2 size={15} className="shrink-0" />
              <span>{resultMsg}</span>
            </div>
          )}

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
                    #{a.id} {a.name} ({a.configured_services_count}/{a.credentials_status?.length || 6})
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
                    #{a.id} {a.name} ({a.configured_services_count}/{a.credentials_status?.length || 6})
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-neutral-700 dark:text-neutral-300 mb-1">
                Merge Mode
              </label>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => setMode('copy')}
                  className={cn(
                    'px-3 py-2 rounded-xl border text-xs font-medium cursor-pointer text-left',
                    mode === 'copy'
                      ? 'border-sky-500 bg-sky-500/10 text-sky-700 dark:text-sky-300'
                      : 'border-black/[0.08] dark:border-white/[0.08] text-neutral-600 dark:text-neutral-400'
                  )}
                >
                  <div className="font-semibold">Copy Snapshot</div>
                  <div className="text-[10px] opacity-80">Independent duplicate</div>
                </button>
                <button
                  type="button"
                  onClick={() => setMode('link')}
                  className={cn(
                    'px-3 py-2 rounded-xl border text-xs font-medium cursor-pointer text-left',
                    mode === 'link'
                      ? 'border-violet-500 bg-violet-500/10 text-violet-700 dark:text-violet-300'
                      : 'border-black/[0.08] dark:border-white/[0.08] text-neutral-600 dark:text-neutral-400'
                  )}
                >
                  <div className="font-semibold flex items-center gap-1">
                    <Link2 size={11} /> Live Link
                  </div>
                  <div className="text-[10px] opacity-80">Tracks source updates</div>
                </button>
              </div>
            </div>

            <label className="flex items-center gap-2.5 p-3 rounded-xl border border-black/[0.08] dark:border-white/[0.08] bg-neutral-50/70 dark:bg-white/[0.02] cursor-pointer self-end">
              <input
                type="checkbox"
                checked={onlyMissing}
                onChange={(e) => setOnlyMissing(e.target.checked)}
                className="rounded border-neutral-300 text-sky-600"
              />
              <div>
                <div className="text-xs font-medium text-neutral-900 dark:text-neutral-100">
                  Only fill missing services
                </div>
                <div className="text-[10.5px] text-neutral-500 dark:text-neutral-400">
                  Skip services already configured on target
                </div>
              </div>
            </label>
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-medium text-neutral-700 dark:text-neutral-300">
                Services to Merge
              </span>
              <button
                type="button"
                onClick={() =>
                  setSelectedServices(
                    selectedServices.length === SERVICE_META.length
                      ? []
                      : SERVICE_META.map((s) => s.id)
                  )
                }
                className="text-[11px] font-medium text-sky-600 dark:text-sky-400 hover:underline cursor-pointer"
              >
                {selectedServices.length === SERVICE_META.length ? 'Clear All' : 'Select All'}
              </button>
            </div>

            <div className="space-y-1.5">
              {SERVICE_META.map((svc) => {
                const src = sourceMap.get(svc.id);
                const tgt = targetMap.get(svc.id);
                const checked = selectedServices.includes(svc.id);
                return (
                  <label
                    key={svc.id}
                    className={cn(
                      'flex items-center justify-between gap-3 p-2.5 rounded-xl border text-xs cursor-pointer transition-colors',
                      checked
                        ? 'border-sky-500/40 bg-sky-50/40 dark:bg-sky-500/[0.06]'
                        : 'border-black/[0.06] dark:border-white/[0.07]'
                    )}
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleService(svc.id)}
                        className="rounded border-neutral-300 text-sky-600"
                      />
                      <div className="min-w-0">
                        <div className="font-medium text-neutral-900 dark:text-neutral-100">
                          {svc.label}
                        </div>
                        <div className="text-[10.5px] text-neutral-500 dark:text-neutral-400 truncate">
                          Source: {src?.configured ? (src.summary || 'Configured') : 'Not configured'}
                        </div>
                      </div>
                    </div>

                    <div className="text-right shrink-0">
                      <span
                        className={cn(
                          'inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-medium',
                          tgt?.ownership === 'linked'
                            ? 'bg-violet-500/15 text-violet-600 dark:text-violet-300'
                            : tgt?.configured
                            ? 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400'
                            : 'bg-neutral-100 dark:bg-white/10 text-neutral-500'
                        )}
                      >
                        Target:{' '}
                        {tgt?.ownership === 'linked'
                          ? `Linked (${tgt.linked_from_account_name || 'Source'})`
                          : tgt?.configured
                          ? 'Own'
                          : 'Empty'}
                      </span>
                    </div>
                  </label>
                );
              })}
            </div>
          </div>

          <div className="flex items-start gap-2 p-3 rounded-xl bg-neutral-50 dark:bg-white/[0.03] border border-black/[0.06] dark:border-white/[0.07] text-[11px] text-neutral-600 dark:text-neutral-300">
            <ShieldCheck size={15} className="text-emerald-500 shrink-0 mt-0.5" />
            <span>
              <strong>Per-Account Override Protection:</strong> Even after linking or copying, if you later change any single service (e.g., Google Drive) on the target account, only that service detaches onto the target account — other services and the source account remain unchanged.
            </span>
          </div>

          <div className="pt-2 flex items-center justify-end gap-2">
            <Button type="button" variant="secondary" onClick={closeMergeModal} disabled={submitting}>
              Close
            </Button>
            <Button type="submit" variant="primary" disabled={submitting || sourceId === targetId}>
              {submitting ? (
                <>
                  <Loader2 size={14} className="animate-spin" /> Merging...
                </>
              ) : (
                <>
                  <GitMerge size={14} /> Apply Merge
                </>
              )}
            </Button>
          </div>
        </form>
      </div>
    </div>
  );
};
