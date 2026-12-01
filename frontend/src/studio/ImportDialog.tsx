import React, { useRef, useState } from 'react';
import { AlertCircle, CheckCircle2, Download, FileUp, Loader2, PackageOpen } from 'lucide-react';
import { api } from '../api/client';
import { Badge, Button, Modal } from '../components/ui';
import { STARTER_V2_TEMPLATE } from './types';

interface ImportDialogProps {
  open: boolean;
  onClose: () => void;
  onImported: (firstId?: string) => void;
}

export const ImportDialog: React.FC<ImportDialogProps> = ({ open, onClose, onImported }) => {
  const [policy, setPolicy] = useState<'rename' | 'overwrite' | 'skip'>('rename');
  const [jsonPaste, setJsonPaste] = useState('');
  const [files, setFiles] = useState<File[]>([]);
  const [checking, setChecking] = useState(false);
  const [importing, setImporting] = useState(false);
  const [dryReport, setDryReport] = useState<any | null>(null);
  const [errMsg, setErrMsg] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const runImport = async (dryRun: boolean) => {
    setErrMsg(null);
    dryRun ? setChecking(true) : setImporting(true);
    try {
      const url = `/api/styles/import?conflict_policy=${policy}&dry_run=${dryRun ? 'true' : 'false'}`;
      let res: any;
      if (files.length > 0) {
        const fd = new FormData();
        files.forEach((f) => fd.append('files', f));
        res = await api.post(url, fd);
      } else if (jsonPaste.trim()) {
        res = await api.post(url, { spec_json: jsonPaste.trim(), conflict_policy: policy, dry_run: dryRun });
      } else {
        setErrMsg('Upload a .style.json / .zip bundle or paste JSON below.');
        return;
      }
      setDryReport(res);
      if (!dryRun && res.ok) {
        onImported(res.id || res.imported?.[0]?.id);
        onClose();
      }
    } catch (err: any) {
      setErrMsg(err?.message || 'Import validation failed');
    } finally {
      setChecking(false);
      setImporting(false);
    }
  };

  const downloadStarter = () => {
    const blob = new Blob([JSON.stringify(STARTER_V2_TEMPLATE, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'starter_v2.style.json';
    a.click();
  };

  return (
    <Modal open={open} onClose={onClose} title="Import Style Templates (.json / .zip)">
      <div className="space-y-4 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-neutral-500">
            Supports single style JSON, array of styles, or portable `.zip` with custom fonts & PNG stickers.
          </div>
          <div className="flex gap-2">
            <Button size="sm" variant="secondary" onClick={downloadStarter}>
              <Download className="w-3.5 h-3.5" /> Starter JSON
            </Button>
            <a href="/api/styles/export" download>
              <Button size="sm" variant="secondary" type="button">
                <PackageOpen className="w-3.5 h-3.5" /> Export All ZIP
              </Button>
            </a>
          </div>
        </div>

        {/* Dropzone */}
        <div
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            if (e.dataTransfer.files?.length) {
              setFiles(Array.from(e.dataTransfer.files));
              setDryReport(null);
            }
          }}
          onClick={() => inputRef.current?.click()}
          className="border-2 border-dashed border-neutral-400/40 rounded-card p-5 text-center cursor-pointer hover:border-indigo-500/60 transition-standard"
        >
          <FileUp className="w-6 h-6 mx-auto mb-1.5 text-indigo-500" />
          <div className="font-medium">
            {files.length > 0
              ? `Selected: ${files.map((f) => f.name).join(', ')}`
              : 'Drop .style.json or .zip bundle here (or click to browse)'}
          </div>
          <input
            ref={inputRef}
            type="file"
            multiple
            accept=".json,.zip,application/json,application/zip"
            className="hidden"
            onChange={(e) => {
              if (e.target.files?.length) {
                setFiles(Array.from(e.target.files));
                setDryReport(null);
              }
            }}
          />
        </div>

        <div>
          <label className="block text-[11px] text-neutral-500 mb-1">Or paste JSON directly</label>
          <textarea
            rows={6}
            value={jsonPaste}
            onChange={(e) => {
              setJsonPaste(e.target.value);
              setFiles([]);
              setDryReport(null);
            }}
            placeholder='{ "name": "My Budol Preset", "cut_logic": { "mode": "pattern", "pattern": [2, 1, 2] }, ... }'
            className="w-full p-2.5 rounded-control hairline-border bg-black/5 dark:bg-black/40 font-mono text-[11px] focus:outline-none"
          />
        </div>

        <div className="flex items-center justify-between gap-4">
          <div className="flex items-center gap-2">
            <span className="text-neutral-500">On ID Conflict:</span>
            <select
              value={policy}
              onChange={(e) => setPolicy(e.target.value as any)}
              className="h-8 px-2 rounded-control hairline-border bg-white dark:bg-[#0A0A0A]"
            >
              <option value="rename">Auto Rename (Safe)</option>
              <option value="overwrite">Overwrite Override</option>
              <option value="skip">Skip Existing</option>
            </select>
          </div>
          <div className="flex gap-2">
            <Button size="sm" variant="secondary" onClick={() => runImport(true)} disabled={checking || importing}>
              {checking ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : 'Validate First'}
            </Button>
            <Button size="sm" onClick={() => runImport(false)} disabled={checking || importing}>
              {importing ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : 'Import Styles'}
            </Button>
          </div>
        </div>

        {errMsg && (
          <div className="p-2.5 rounded bg-red-500/15 text-red-400 flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" /> {errMsg}
          </div>
        )}

        {dryReport && (
          <div className="p-3 rounded-control hairline-border bg-black/5 dark:bg-white/5 space-y-2 max-h-48 overflow-y-auto">
            <div className="flex items-center gap-2 font-semibold">
              {dryReport.ok ? (
                <CheckCircle2 className="w-4 h-4 text-emerald-500" />
              ) : (
                <AlertCircle className="w-4 h-4 text-red-500" />
              )}
              <span>
                {dryReport.imported_count} valid, {dryReport.skipped_count} skipped
              </span>
              {dryReport.dry_run && <Badge variant="neutral">Dry Run</Badge>}
            </div>
            {(dryReport.reports || []).map((r: any, i: number) => (
              <div key={i} className="text-[11px] pl-2 border-l-2 border-indigo-500/40 space-y-0.5">
                <div className="font-medium">
                  {r.name} ({r.id}) — {r.ok ? 'OK' : 'Failed'}
                </div>
                {r.errors?.map((e: any, ei: number) => (
                  <div key={ei} className="text-red-400">Error: {e.path} — {e.message}</div>
                ))}
                {r.warnings?.map((w: any, wi: number) => (
                  <div key={wi} className="text-amber-400">Warn: {w.path} — {w.message}</div>
                ))}
                {r.unsupported?.map((u: any, ui: number) => (
                  <div key={ui} className="text-neutral-400">Ignored extra key: {u.path}</div>
                ))}
              </div>
            ))}
          </div>
        )}
      </div>
    </Modal>
  );
};
