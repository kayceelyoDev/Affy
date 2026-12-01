import React, { useState, useEffect, useCallback } from "react";
import { UploadCloud, RefreshCw, FileText, Image as ImageIcon, Zap, RotateCcw, Undo2, Sparkles, Clock, Eye } from "lucide-react";
import { Button, Card, Badge, Table, PageHeader, PageContainer, SectionGroup, PageGuideBanner, Modal, EmptyState, ErrorBanner, LoadingState } from "../components/ui";
import { api } from "../api/client";

interface QuotaStats {
  daily_requests_used: number;
  daily_limit: number;
  remaining_today: number;
  reset_time: string;
  model?: string;
}

interface UploadItem {
  id: number;
  filename: string;
  file_type: string;
  status: string;
  file_hash: string;
  source_channel?: string;
  summary?: Record<string, any> | null;
  error_message?: string | null;
  ingest_summary_json?: string | null;
  created_at: string;
}

interface UploadDetail {
  id: number;
  filename: string;
  file_type: string;
  status: string;
  source_channel?: string;
  summary?: Record<string, any> | null;
  error_message?: string | null;
  created_at?: string | null;
  completed_at?: string | null;
  extractions_count: number;
  orders_touched: Array<{
    order_id: string;
    product_name_raw: string;
    status_stage: string;
    gmv: number;
    est_commission: number | null;
    actual_commission: number | null;
  }>;
}

interface UploadFreshnessStatus {
  last_screenshot_at?: string | null;
  last_xlsx_at?: string | null;
  daily_screenshot_due?: boolean;
  weekly_xlsx_due?: boolean;
}

export const UploadPage: React.FC = () => {
  const [quota, setQuota] = useState<QuotaStats | null>(null);
  const [uploads, setUploads] = useState<UploadItem[]>([]);
  const [uploadStatus, setUploadStatus] = useState<UploadFreshnessStatus | null>(null);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [isDragging, setIsDragging] = useState(false);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [rowBusyId, setRowBusyId] = useState<number | null>(null);
  const [aiTesting, setAiTesting] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [detailOpen, setDetailOpen] = useState(false);
  const [detailLoading, setDetailLoading] = useState(false);
  const [uploadDetail, setUploadDetail] = useState<UploadDetail | null>(null);

  const fetchStatsAndUploads = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [qData, uData, fData] = await Promise.all([
        api.get<QuotaStats>("/api/ai/quota"),
        api.get<any>("/api/ingest/uploads"),
        api.get<UploadFreshnessStatus>("/api/analytics/upload-status").catch(() => null),
      ]);
      if (qData) setQuota(qData);
      if (uData) setUploads(uData.uploads || []);
      if (fData) setUploadStatus(fData);
    } catch (err: any) {
      setError(err?.message || "Failed to load upload history & quota");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchStatsAndUploads();
  }, [fetchStatsAndUploads]);

  const handleFileSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files) {
      setSelectedFiles(Array.from(e.target.files));
    }
  };

  const handleDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault();
    setIsDragging(false);
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      setSelectedFiles((prev) => [...prev, ...Array.from(e.dataTransfer.files)]);
    }
  };

  const handleTestAI = async () => {
    setAiTesting(true);
    setError(null);
    setMessage(null);
    try {
      const res = await api.post<any>("/api/ai/test", {});
      setMessage(
        res.ok
          ? `AI connection OK (${res.model || "Gemini"}): ${res.message || "Ready for OCR"}`
          : `AI check failed: ${res.error || res.message}`
      );
      if (!res.ok) setError(res.error || res.message || "AI check failed");
    } catch (err: any) {
      setError(err?.message || "Failed to test AI connection");
    } finally {
      setAiTesting(false);
    }
  };

  const handleUploadAndProcess = async () => {
    if (selectedFiles.length === 0) return;
    setUploading(true);
    setMessage(null);
    setError(null);

    try {
      const formData = new FormData();
      selectedFiles.forEach((file) => formData.append("files", file));

      const res = await api.post<any>("/api/ingest/upload-and-process", formData);
      const summary = res.summary || res;

      setMessage(
        `Batch complete: +${summary.orders_inserted ?? 0} new, ` +
        `${summary.orders_updated ?? 0} updated, ` +
        `${summary.orders_unchanged ?? 0} unchanged, ` +
        `${summary.review_required ?? 0} queued for review ` +
        `(${summary.ai_api_calls_made ?? 0} Gemini call(s)).`
      );

      setSelectedFiles([]);
      await fetchStatsAndUploads();
    } catch (err: any) {
      setError(err?.message || "Batch upload failed");
    } finally {
      setUploading(false);
    }
  };

  const handleRetryUpload = async (id: number) => {
    setRowBusyId(id);
    setError(null);
    try {
      await api.post(`/api/ingest/uploads/${id}/retry`, {});
      setMessage(`Re-processed upload #${id}.`);
      await fetchStatsAndUploads();
    } catch (err: any) {
      setError(`Retry failed for #${id}: ${err?.message || "Unknown error"}`);
    } finally {
      setRowBusyId(null);
    }
  };

  const handleUndoUpload = async (id: number) => {
    setRowBusyId(id);
    setError(null);
    try {
      const res = await api.post<any>(`/api/ingest/uploads/${id}/undo`, {});
      setMessage(`Rolled back upload #${id} (${res.deleted_orders ?? 0} inserted order(s) removed).`);
      await fetchStatsAndUploads();
    } catch (err: any) {
      setError(`Undo failed for #${id}: ${err?.message || "Unknown error"}`);
    } finally {
      setRowBusyId(null);
    }
  };

  const parseSummaryJson = (raw?: string | null) => {
    if (!raw) return null;
    try {
      return JSON.parse(raw);
    } catch {
      return null;
    }
  };

  const getUploadSummary = (u: UploadItem) => {
    return u.summary || parseSummaryJson(u.ingest_summary_json);
  };

  const handleOpenDetail = async (id: number) => {
    setDetailOpen(true);
    setDetailLoading(true);
    setUploadDetail(null);
    try {
      const detail = await api.get<UploadDetail>(`/api/ingest/uploads/${id}`);
      setUploadDetail(detail);
    } catch (err: any) {
      setError(`Could not load upload #${id} details: ${err?.message || "Unknown error"}`);
      setDetailOpen(false);
    } finally {
      setDetailLoading(false);
    }
  };

  const quotaPercent = quota && quota.daily_limit > 0
    ? Math.min(100, Math.round((quota.daily_requests_used / quota.daily_limit) * 100))
    : 0;

  return (
    <PageContainer>
      <PageHeader
        title="Data Upload & OCR Ingest"
        subtitle="Batch-upload daily 11:55 PM TikTok mobile screenshots and Monday 00:00 weekly XLSX order exports."
        icon={<UploadCloud className="w-5 h-5 text-sky-500" />}
        actions={
          <div className="flex flex-wrap items-center gap-2 w-full sm:w-auto">
            <Button variant="secondary" size="sm" onClick={handleTestAI} disabled={aiTesting} className="flex-1 sm:flex-initial">
              <Sparkles className="w-3.5 h-3.5 mr-1.5 text-amber-500" />
              {aiTesting ? "Testing AI..." : "Test Gemini"}
            </Button>
            <Button variant="secondary" size="sm" onClick={fetchStatsAndUploads} disabled={loading} className="flex-1 sm:flex-initial">
              <RefreshCw className={`w-3.5 h-3.5 mr-1.5 ${loading ? "animate-spin" : ""}`} /> Refresh
            </Button>
          </div>
        }
      />

      <PageGuideBanner
        storageKey="upload"
        title="How screenshots & order exports are processed"
        summary="Upload multiple TikTok Shop mobile order screenshots or weekly .xlsx exports here (or send them directly to your Telegram bot)."
        steps={[
          "Screenshots are batched 4–5 per Gemini Vision call",
          "New Order IDs insert; status changes (e.g. Unpaid → Pending/Settled) update",
          "Same Order IDs with identical status/amounts show as Unchanged",
          "Blurry or uncertain rows go to Review Queue",
        ]}
      />

      <ErrorBanner error={error} onRetry={fetchStatsAndUploads} onDismiss={() => setError(null)} />

      {/* Freshness Strip + Quota Meter */}
      <SectionGroup
        title="Ingestion Cadence & AI Quota"
        subtitle="Daily screenshot readiness, weekly XLSX export sync, and Gemini batch request capacity."
      >
      {uploadStatus && (
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
          <Card className="p-3.5 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2.5 min-w-0">
              <ImageIcon className="w-4 h-4 text-emerald-500 shrink-0" />
              <div className="min-w-0">
                <div className="text-xs font-semibold text-neutral-800 dark:text-neutral-200">
                  Daily Screenshots (11:55 PM schedule)
                </div>
                <div className="text-[11px] text-neutral-500 truncate">
                  Last upload: {uploadStatus.last_screenshot_at ? new Date(uploadStatus.last_screenshot_at).toLocaleString() : "Never"}
                </div>
              </div>
            </div>
            <Badge variant={uploadStatus.daily_screenshot_due ? "warning" : "success"}>
              {uploadStatus.daily_screenshot_due ? "Due Tonight" : "Up to Date"}
            </Badge>
          </Card>

          <Card className="p-3.5 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2.5 min-w-0">
              <Clock className="w-4 h-4 text-sky-500 shrink-0" />
              <div className="min-w-0">
                <div className="text-xs font-semibold text-neutral-800 dark:text-neutral-200">
                  Weekly Sales XLSX (Monday 00:00 schedule)
                </div>
                <div className="text-[11px] text-neutral-500 truncate">
                  Last export: {uploadStatus.last_xlsx_at ? new Date(uploadStatus.last_xlsx_at).toLocaleString() : "Never"}
                </div>
              </div>
            </div>
            <Badge variant={uploadStatus.weekly_xlsx_due ? "warning" : "success"}>
              {uploadStatus.weekly_xlsx_due ? "Weekly Due" : "Synced"}
            </Badge>
          </Card>
        </div>
      )}

      {/* Quota Meter */}
      <Card className="p-5">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <div className="flex items-center space-x-2">
            <Zap className="w-4 h-4 text-amber-500" />
            <span className="text-sm font-semibold text-neutral-900 dark:text-neutral-100">
              AI Request Quota {quota?.model ? `(${quota.model})` : "(500 RPD Flash-Lite Tier)"}
            </span>
          </div>
          <span className="text-xs font-medium tabular-nums text-neutral-500">
            {quota ? `${quota.daily_requests_used} / ${quota.daily_limit} requests used (${quota.remaining_today} remaining)` : "Loading quota..."}
          </span>
        </div>
        <div className="w-full bg-neutral-200/80 dark:bg-white/[0.08] rounded-full h-2 overflow-hidden">
          <div
            className={`h-2 rounded-full transition-all ${
              quotaPercent > 80 ? "bg-rose-500" : quotaPercent > 50 ? "bg-amber-500" : "bg-sky-500"
            }`}
            style={{ width: `${quotaPercent}%` }}
          />
        </div>
        <p className="text-xs text-neutral-500 mt-2">
          Screenshots are batched 4-6 per Gemini request; XLSX exports are parsed deterministically with 0 AI calls.
        </p>
      </Card>
      </SectionGroup>

      {/* Upload Dropzone */}
      <SectionGroup title="Batch Upload & OCR Parsing">
      <Card
        onDragOver={(e) => {
          e.preventDefault();
          setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={handleDrop}
        className={`p-8 border-dashed border-2 text-center transition-standard ${
          isDragging
            ? "border-sky-500 bg-sky-500/[0.06]"
            : "border-neutral-300 dark:border-white/[0.15]"
        }`}
      >
        <UploadCloud className="w-10 h-10 mx-auto text-sky-500 mb-3" />
        <h3 className="text-base font-semibold text-neutral-900 dark:text-neutral-100 mb-1">
          Drag and drop screenshots or spreadsheets
        </h3>
        <p className="text-xs text-neutral-500 mb-4">
          Accepts multi-select .png, .jpg, .webp mobile screenshots and TikTok Affiliate .xlsx / .csv exports
        </p>
        <div className="flex flex-wrap items-center justify-center gap-3">
          <label className="cursor-pointer">
            <input
              type="file"
              multiple
              accept="image/*,.csv,.xlsx,.xls"
              className="hidden"
              onChange={handleFileSelect}
            />
            <span className="inline-flex items-center px-4 py-2 border border-black/[0.08] dark:border-white/[0.12] bg-neutral-100/80 dark:bg-[#19191F] rounded-xl text-xs font-medium hover:bg-neutral-200/70 dark:hover:bg-white/[0.1]">
              Select Files ({selectedFiles.length} selected)
            </span>
          </label>
          {selectedFiles.length > 0 && (
            <Button
              variant="ghost"
              size="sm"
              disabled={uploading}
              onClick={() => setSelectedFiles([])}
            >
              Clear
            </Button>
          )}
          <Button
            size="sm"
            disabled={selectedFiles.length === 0 || uploading}
            onClick={handleUploadAndProcess}
          >
            {uploading ? "Uploading & Processing..." : "Upload & Ingest Batch"}
          </Button>
        </div>

        {selectedFiles.length > 0 && (
          <div className="mt-4 max-h-40 overflow-y-auto border-t border-black/[0.06] dark:border-white/[0.08] pt-3 text-left">
            <div className="text-xs font-semibold text-neutral-500 mb-1">Files in batch:</div>
            {selectedFiles.map((f, i) => (
              <div key={i} className="text-xs text-neutral-700 dark:text-neutral-300 py-0.5 flex items-center gap-2">
                {f.name.endsWith(".csv") || f.name.endsWith(".xlsx") ? (
                  <FileText className="w-3.5 h-3.5 text-sky-500 shrink-0" />
                ) : (
                  <ImageIcon className="w-3.5 h-3.5 text-emerald-500 shrink-0" />
                )}
                <span className="truncate">{f.name}</span>
                <span className="text-neutral-400 shrink-0 tabular-nums">({Math.round(f.size / 1024)} KB)</span>
              </div>
            ))}
          </div>
        )}
      </Card>
      </SectionGroup>

      {message && (
        <div className="p-3.5 rounded-card bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 text-xs border border-emerald-500/20">
          {message}
        </div>
      )}

      {/* Upload History Table */}
      <SectionGroup title="Recent Upload History">
      <Card className="p-5 overflow-hidden">
        <h3 className="text-sm font-semibold text-neutral-900 dark:text-neutral-100 mb-4">
          Recent Upload History
        </h3>
        {loading && uploads.length === 0 ? (
          <LoadingState label="Loading upload history..." />
        ) : uploads.length === 0 ? (
          <EmptyState
            icon={<FileText className="w-5 h-5" />}
            title="No files uploaded yet"
            description="Upload screenshots or TikTok XLSX exports above (or send them directly to your Telegram bot)."
          />
        ) : (
          <div className="overflow-x-auto">
            <Table>
              <thead>
                <tr className="border-b border-black/[0.06] dark:border-white/[0.08] text-left text-[11px] uppercase tracking-wider font-semibold text-neutral-500">
                  <th className="py-2 pr-3">File</th>
                  <th className="py-2 pr-3">Channel / Type</th>
                  <th className="py-2 pr-3">Status</th>
                  <th className="py-2 pr-3">Parse Summary</th>
                  <th className="py-2 pr-3">Uploaded</th>
                  <th className="py-2 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-black/[0.05] dark:divide-white/[0.06] text-xs">
                {uploads.map((u) => {
                  const summary = getUploadSummary(u);
                  const isBusy = rowBusyId === u.id;
                  const unchangedCount = summary?.unchanged ?? summary?.orders_unchanged ?? 0;
                  const insertedCount = summary?.inserted ?? summary?.orders_inserted ?? 0;
                  const updatedCount = summary?.updated ?? summary?.orders_updated ?? 0;
                  const reviewCount = summary?.review_required ?? 0;
                  return (
                    <tr
                      key={u.id}
                      onClick={() => handleOpenDetail(u.id)}
                      className="hover:bg-black/[0.02] dark:hover:bg-white/[0.03] cursor-pointer transition-colors"
                    >
                      <td className="py-2.5 pr-3 font-medium max-w-[220px] truncate">{u.filename}</td>
                      <td className="py-2.5 pr-3">
                        <div className="flex items-center gap-1.5">
                          <Badge variant="outline">{u.file_type}</Badge>
                          {u.source_channel && u.source_channel !== "web" && (
                            <Badge variant="secondary">{u.source_channel}</Badge>
                          )}
                        </div>
                      </td>
                      <td className="py-2.5 pr-3">
                        <Badge
                          variant={
                            u.status === "completed"
                              ? "success"
                              : u.status === "review_required"
                              ? "warning"
                              : u.status === "failed"
                              ? "destructive"
                              : "secondary"
                          }
                        >
                          {u.status}
                        </Badge>
                      </td>
                      <td className="py-2.5 pr-3 text-[11px] text-neutral-500 tabular-nums">
                        {u.error_message ? (
                          <span className="text-rose-500 truncate max-w-[260px] inline-block" title={u.error_message}>
                            {u.error_message}
                          </span>
                        ) : summary ? (
                          <span>
                            +{insertedCount} new • {updatedCount} upd • {unchangedCount} same
                            {reviewCount > 0 ? ` • ${reviewCount} review` : ""}
                            {summary.date_range?.start && summary.date_range?.end
                              ? ` (${summary.date_range.start} → ${summary.date_range.end})`
                              : summary.date_min && summary.date_max
                                ? ` (${summary.date_min} → ${summary.date_max})`
                                : ""}
                          </span>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td className="py-2.5 pr-3 text-neutral-400 tabular-nums whitespace-nowrap">
                        {u.created_at ? new Date(u.created_at).toLocaleString() : "-"}
                      </td>
                      <td className="py-2.5 text-right whitespace-nowrap" onClick={(e) => e.stopPropagation()}>
                        <div className="inline-flex items-center gap-1">
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => handleOpenDetail(u.id)}
                            title="Inspect extracted orders"
                          >
                            <Eye className="w-3.5 h-3.5 text-sky-500" />
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={isBusy}
                            onClick={() => handleRetryUpload(u.id)}
                            title="Re-process upload"
                          >
                            <RotateCcw className={`w-3.5 h-3.5 ${isBusy ? "animate-spin" : ""}`} />
                          </Button>
                          <Button
                            variant="ghost"
                            size="sm"
                            disabled={isBusy}
                            onClick={() => handleUndoUpload(u.id)}
                            title="Undo orders first inserted by this upload"
                          >
                            <Undo2 className="w-3.5 h-3.5 text-amber-500" />
                          </Button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </Table>
          </div>
        )}
      </Card>
      </SectionGroup>

      <Modal
        open={detailOpen}
        onClose={() => setDetailOpen(false)}
        title={uploadDetail ? `Upload #${uploadDetail.id}: ${uploadDetail.filename}` : "Upload Details"}
        className="max-w-2xl"
      >
        {detailLoading || !uploadDetail ? (
          <LoadingState label="Loading extracted orders..." />
        ) : (
          <div className="space-y-4 text-xs">
            <div className="flex flex-wrap items-center gap-2">
              <Badge variant="outline">{uploadDetail.file_type}</Badge>
              <Badge variant={uploadDetail.status === "completed" ? "success" : uploadDetail.status === "failed" ? "destructive" : "warning"}>
                {uploadDetail.status}
              </Badge>
              <span className="text-neutral-500">
                Extractions: <strong>{uploadDetail.extractions_count}</strong> · Orders touched:{" "}
                <strong>{uploadDetail.orders_touched.length}</strong>
              </span>
            </div>
            {uploadDetail.error_message && (
              <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/20 text-rose-600 dark:text-rose-300">
                {uploadDetail.error_message}
              </div>
            )}
            {uploadDetail.orders_touched.length === 0 ? (
              <p className="text-neutral-500 py-3">
                No new order records are currently linked to this upload (all items may have been unchanged or routed to Review Queue).
              </p>
            ) : (
              <div className="max-h-72 overflow-y-auto divide-y divide-black/[0.05] dark:divide-white/[0.06] hairline-border rounded-xl">
                {uploadDetail.orders_touched.map((o) => (
                  <div key={o.order_id} className="p-2.5 flex items-center justify-between gap-2">
                    <div className="min-w-0">
                      <div className="font-mono font-semibold text-neutral-900 dark:text-white">{o.order_id}</div>
                      <div className="text-[11px] text-neutral-500 truncate">{o.product_name_raw}</div>
                    </div>
                    <div className="flex items-center gap-2 shrink-0 tabular-nums">
                      <Badge variant="secondary">{o.status_stage}</Badge>
                      <span className="font-medium">₱{Number(o.gmv || 0).toFixed(2)}</span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </Modal>
    </PageContainer>
  );
};
