import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Download,
  FileSpreadsheet,
  FileText,
  Send,
  Table2,
  ChevronDown,
  Loader2,
  Settings as SettingsIcon,
} from 'lucide-react';
import { api, getActiveAccountId, getCsrfToken } from '../../api/client';
import { useWorkspace } from '../../context/WorkspaceContext';
import { Button, ToastContainer, cn, useToast } from './index';

export type ExportDataset =
  | 'orders'
  | 'analytics'
  | 'products'
  | 'posts'
  | 'withdrawals'
  | string;

export interface ExportMenuProps {
  dataset: ExportDataset;
  filters?: Record<string, string | number | boolean | undefined | null>;
  label?: string;
  size?: 'sm' | 'md';
  variant?: 'primary' | 'secondary' | 'ghost';
  className?: string;
  onToast?: (message: string, tone?: 'info' | 'success' | 'error') => void;
}

function parseDownloadFilename(disposition: string | null, fallback: string): string {
  if (!disposition) return fallback;
  const utf8Match = disposition.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8Match?.[1]) {
    try {
      return decodeURIComponent(utf8Match[1].trim().replace(/['"]/g, ''));
    } catch {
      /* fallback below */
    }
  }
  const plainMatch = disposition.match(/filename=([^;]+)/i);
  if (plainMatch?.[1]) {
    return plainMatch[1].trim().replace(/['"]/g, '') || fallback;
  }
  return fallback;
}

export const ExportMenu: React.FC<ExportMenuProps> = ({
  dataset,
  filters,
  label = 'Export',
  size = 'sm',
  variant = 'secondary',
  className,
  onToast,
}) => {
  const [open, setOpen] = useState(false);
  const [busyAction, setBusyAction] = useState<string | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const { features } = useWorkspace();
  const { toasts, push, dismiss } = useToast();

  const notify = (msg: string, tone: 'info' | 'success' | 'error' = 'info') => {
    push(msg, tone);
    onToast?.(msg, tone);
  };

  useEffect(() => {
    if (!open) return;
    const handleOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const handleKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', handleOutside);
    window.addEventListener('keydown', handleKey);
    return () => {
      document.removeEventListener('mousedown', handleOutside);
      window.removeEventListener('keydown', handleKey);
    };
  }, [open]);

  const telegramEnabled = features.feature_telegram_exports !== false;
  const sheetsEnabled = features.feature_google_sheets_sync === true;

  const buildQueryString = (format: 'csv' | 'xlsx') => {
    const params = new URLSearchParams();
    params.set('format', format);
    if (filters) {
      for (const [k, v] of Object.entries(filters)) {
        if (v !== undefined && v !== null && String(v).trim() !== '') {
          params.set(k, String(v));
        }
      }
    }
    return params.toString();
  };

  const handleDownload = async (format: 'csv' | 'xlsx') => {
    const actionKey = `download-${format}`;
    setBusyAction(actionKey);
    try {
      const qs = buildQueryString(format);
      const url = `/api/exports/${encodeURIComponent(dataset)}?${qs}`;
      const res = await fetch(url, {
        method: 'GET',
        credentials: 'include',
        headers: {
          'X-Account-Id': String(getActiveAccountId()),
          ...(getCsrfToken() ? { 'X-CSRF-Token': getCsrfToken() } : {}),
        },
      });

      if (res.status === 401) {
        window.dispatchEvent(new CustomEvent('auth:unauthorized'));
        throw new Error('Please sign in to export data.');
      }

      if (!res.ok) {
        let msg = `Export failed (${res.status})`;
        try {
          const err = await res.json();
          msg = err.detail || err.message || msg;
        } catch {
          /* ignore non-JSON body */
        }
        throw new Error(msg);
      }

      const blob = await res.blob();
      const fallbackName = `${dataset}-export.${format}`;
      const filename = parseDownloadFilename(res.headers.get('Content-Disposition'), fallbackName);
      const blobUrl = window.URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = blobUrl;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.URL.revokeObjectURL(blobUrl);

      notify(`Downloaded ${filename}`, 'success');
      setOpen(false);
    } catch (err: any) {
      notify(err?.message || `Failed to export ${format.toUpperCase()}`, 'error');
    } finally {
      setBusyAction(null);
    }
  };

  const handleTelegramExport = async () => {
    if (!telegramEnabled) return;
    setBusyAction('telegram');
    try {
      await api.post('/api/exports/telegram', {
        dataset,
        format: 'xlsx',
        filters: filters || {},
      });
      notify(`Sent ${dataset} export to Telegram.`, 'success');
      setOpen(false);
    } catch (err: any) {
      notify(err?.message || 'Failed to send export to Telegram.', 'error');
    } finally {
      setBusyAction(null);
    }
  };

  const handleGoogleSheetsSync = async () => {
    if (!sheetsEnabled) return;
    setBusyAction('google-sheets');
    try {
      const res = await api.post<{ message?: string; sheet_title?: string; rows?: number }>(
        '/api/exports/google-sheets',
        {
          dataset,
          filters: filters || {},
        }
      );
      notify(
        res?.message ||
          `Synced ${dataset}${typeof res?.rows === 'number' ? ` (${res.rows} rows)` : ''} to Google Sheets.`,
        'success'
      );
      setOpen(false);
    } catch (err: any) {
      notify(err?.message || 'Failed to push to Google Sheets.', 'error');
    } finally {
      setBusyAction(null);
    }
  };

  return (
    <div ref={containerRef} className={cn('relative inline-block', className)}>
      <Button
        type="button"
        variant={variant}
        size={size}
        onClick={() => setOpen((prev) => !prev)}
        aria-haspopup="menu"
        aria-expanded={open}
        disabled={busyAction !== null}
      >
        {busyAction ? (
          <Loader2 className="w-3.5 h-3.5 animate-spin" />
        ) : (
          <Download className="w-3.5 h-3.5" />
        )}
        <span>{label}</span>
        <ChevronDown className={cn('w-3.5 h-3.5 transition-transform', open && 'rotate-180')} />
      </Button>

      {open && (
        <div
          role="menu"
          aria-label={`Export ${dataset}`}
          className="absolute right-0 mt-1.5 w-64 rounded-2xl hairline-border bg-[var(--raised)] shadow-xl p-1.5 z-40 space-y-0.5"
        >
          <div className="px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider text-neutral-400 dark:text-neutral-500">
            Download File
          </div>

          <button
            type="button"
            role="menuitem"
            disabled={busyAction !== null}
            onClick={() => handleDownload('csv')}
            className="w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-xs text-left text-[var(--text-primary)] hover:bg-black/[0.04] dark:hover:bg-white/[0.06] transition-colors cursor-pointer disabled:opacity-50"
          >
            <span className="inline-flex items-center gap-2 font-medium">
              <FileText className="w-3.5 h-3.5 text-neutral-500" />
              Download CSV
            </span>
            {busyAction === 'download-csv' ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin text-sky-500" />
            ) : (
              <span className="text-[10px] font-mono text-neutral-400">.csv</span>
            )}
          </button>

          <button
            type="button"
            role="menuitem"
            disabled={busyAction !== null}
            onClick={() => handleDownload('xlsx')}
            className="w-full flex items-center justify-between gap-2 px-2.5 py-2 rounded-xl text-xs text-left text-[var(--text-primary)] hover:bg-black/[0.04] dark:hover:bg-white/[0.06] transition-colors cursor-pointer disabled:opacity-50"
          >
            <span className="inline-flex items-center gap-2 font-medium">
              <FileSpreadsheet className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
              Download Excel (.xlsx)
            </span>
            {busyAction === 'download-xlsx' ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin text-sky-500" />
            ) : (
              <span className="text-[10px] font-mono text-neutral-400">.xlsx</span>
            )}
          </button>

          <div className="my-1 hairline-t" />

          <div className="px-2.5 py-1 text-[10px] font-semibold uppercase tracking-wider text-neutral-400 dark:text-neutral-500">
            Connected Destinations
          </div>

          <button
            type="button"
            role="menuitem"
            disabled={!telegramEnabled || busyAction !== null}
            onClick={handleTelegramExport}
            className={cn(
              'w-full flex items-start justify-between gap-2 px-2.5 py-2 rounded-xl text-xs text-left transition-colors',
              telegramEnabled
                ? 'text-[var(--text-primary)] hover:bg-black/[0.04] dark:hover:bg-white/[0.06] cursor-pointer'
                : 'text-neutral-400 dark:text-neutral-500 opacity-65 cursor-not-allowed'
            )}
          >
            <div className="flex items-start gap-2 min-w-0">
              <Send className="w-3.5 h-3.5 text-sky-500 shrink-0 mt-0.5" />
              <div className="min-w-0">
                <div className="font-medium">Send to Telegram</div>
                {!telegramEnabled && (
                  <div className="text-[10px] text-neutral-400 mt-0.5">
                    Enable Telegram Exports in Settings
                  </div>
                )}
              </div>
            </div>
            {busyAction === 'telegram' && (
              <Loader2 className="w-3.5 h-3.5 animate-spin text-sky-500 shrink-0 mt-0.5" />
            )}
          </button>

          <div className="space-y-1">
            <button
              type="button"
              role="menuitem"
              disabled={!sheetsEnabled || busyAction !== null}
              onClick={handleGoogleSheetsSync}
              className={cn(
                'w-full flex items-start justify-between gap-2 px-2.5 py-2 rounded-xl text-xs text-left transition-colors',
                sheetsEnabled
                  ? 'text-[var(--text-primary)] hover:bg-black/[0.04] dark:hover:bg-white/[0.06] cursor-pointer'
                  : 'text-neutral-400 dark:text-neutral-500 opacity-65 cursor-not-allowed'
              )}
            >
              <div className="flex items-start gap-2 min-w-0">
                <Table2 className="w-3.5 h-3.5 text-emerald-500 shrink-0 mt-0.5" />
                <div className="min-w-0">
                  <div className="font-medium">Push to Google Sheets</div>
                  {!sheetsEnabled && (
                    <div className="text-[10px] text-neutral-400 mt-0.5">
                      Google Sheets Sync is disabled
                    </div>
                  )}
                </div>
              </div>
              {busyAction === 'google-sheets' && (
                <Loader2 className="w-3.5 h-3.5 animate-spin text-sky-500 shrink-0 mt-0.5" />
              )}
            </button>
            {!sheetsEnabled && (
              <Link
                to="/settings?tab=features"
                onClick={() => setOpen(false)}
                className="flex items-center gap-1.5 px-2.5 py-1 text-[10.5px] font-medium text-sky-600 dark:text-sky-400 hover:underline"
              >
                <SettingsIcon className="w-3 h-3" />
                Enable in Settings → Features
              </Link>
            )}
          </div>
        </div>
      )}

      <ToastContainer toasts={toasts} onDismiss={dismiss} />
    </div>
  );
};
