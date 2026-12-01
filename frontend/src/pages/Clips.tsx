import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  CheckSquare,
  Cloud,
  CopyCheck,
  Film,
  Grid,
  Heart,
  Image as ImageIcon,
  Layers,
  List,
  Loader2,
  Play,
  RefreshCw,
  Search,
  Sparkles,
  Square,
  Trash2,
  Upload,
  Wand2,
} from 'lucide-react';
import { api, getCsrfToken } from '../api/client';
import {
  Badge,
  Button,
  Card,
  Drawer,
  Input,
  Modal,
  Skeleton,
  StatusDot,
  Tabs,
  ToastContainer,
  useToast,
  ConfirmDialog,
  PageHeader,
  PageContainer,
  SectionGroup,
} from '../components/ui';

interface ProductItem {
  id: number;
  name: string;
  category: string;
  folder_path: string;
  clip_count: number;
  usable_duration: number;
  active: boolean;
}

interface ClipItem {
  id: number;
  product_id: number;
  product_name?: string | null;
  filename: string;
  file_path: string;
  size_bytes: number;
  duration: number;
  width: number;
  height: number;
  rotation: number;
  resolution: string;
  is_portrait: boolean;
  fps: number;
  codec: string;
  is_hdr: boolean;
  needs_proxy: boolean;
  status: string;
  favorite: boolean;
  use_count: number;
  caption_cache?: string | null;
  tags: string;
  tag_list: string[];
  thumbnail_url: string;
  stream_url: string;
  has_thumbnail: boolean;
}

interface DuplicateGroup {
  hash: string;
  size_bytes: number;
  keep: { id: number; file_path: string; filename: string };
  duplicates: Array<{ id: number; file_path: string; filename: string }>;
}

const formatBytes = (b: number) => {
  if (!b) return '0 B';
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(0)} KB`;
  return `${(b / (1024 * 1024)).toFixed(1)} MB`;
};

const ClipThumbnailCard: React.FC<{
  clip: ClipItem;
  size: 'sm' | 'md' | 'lg';
  selected: boolean;
  thumbBust: number;
  onSelectToggle: (id: number) => void;
  onOpen: (clip: ClipItem) => void;
  onFavoriteToggle: (clip: ClipItem) => void;
}> = ({ clip, size, selected, thumbBust, onSelectToggle, onOpen, onFavoriteToggle }) => {
  const [hovered, setHovered] = useState(false);
  const [imgErr, setImgErr] = useState(false);

  const heightCls = size === 'sm' ? 'h-48' : size === 'lg' ? 'h-80' : 'h-64';

  return (
    <div
      className={`group rounded-card hairline-border bg-white dark:bg-[#0B0B0E] overflow-hidden shadow-sm transition-standard hover:shadow-md flex flex-col ${
        selected ? 'ring-2 ring-indigo-500' : ''
      }`}
    >
      <div
        className={`relative ${heightCls} bg-neutral-900 overflow-hidden cursor-pointer select-none`}
        onMouseEnter={() => setHovered(true)}
        onMouseLeave={() => setHovered(false)}
        onClick={() => onOpen(clip)}
      >
        {hovered ? (
          <video
            src={clip.stream_url}
            autoPlay
            muted
            loop
            playsInline
            className="w-full h-full object-cover"
          />
        ) : imgErr ? (
          <div className="w-full h-full flex flex-col items-center justify-center text-neutral-500 gap-1.5">
            <Film className="w-7 h-7" />
            <span className="text-[10px]">No Preview</span>
          </div>
        ) : (
          <img
            loading="lazy"
            src={`${clip.thumbnail_url}?v=${thumbBust}`}
            alt={clip.filename}
            onError={() => setImgErr(true)}
            className="w-full h-full object-cover transition-transform duration-300 group-hover:scale-[1.03]"
          />
        )}

        {/* Top overlay bar */}
        <div className="absolute top-2 left-2 right-2 flex items-start justify-between gap-1 pointer-events-none">
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onSelectToggle(clip.id);
            }}
            className="pointer-events-auto p-1 rounded bg-black/55 text-white hover:bg-black/80 cursor-pointer"
          >
            {selected ? <CheckSquare className="w-3.5 h-3.5 text-indigo-400" /> : <Square className="w-3.5 h-3.5" />}
          </button>

          <div className="flex flex-wrap justify-end gap-1">
            {clip.codec?.toLowerCase() === 'hevc' && (
              <span className="px-1.5 py-0.5 text-[9px] font-semibold rounded bg-violet-600/90 text-white">HEVC</span>
            )}
            {clip.is_hdr && (
              <span className="px-1.5 py-0.5 text-[9px] font-semibold rounded bg-amber-500/90 text-black">HDR</span>
            )}
            {clip.status !== 'usable' && (
              <span className="px-1.5 py-0.5 text-[9px] font-semibold rounded bg-red-600/90 text-white uppercase">
                {clip.status}
              </span>
            )}
          </div>
        </div>

        {/* Bottom overlay bar */}
        <div className="absolute bottom-2 left-2 right-2 flex items-center justify-between pointer-events-none">
          <span className="px-1.5 py-0.5 rounded bg-black/70 text-white text-[10px] font-mono">
            {clip.duration.toFixed(1)}s
          </span>
          <div className="flex items-center gap-1 pointer-events-auto">
            <button
              type="button"
              onClick={(e) => {
                e.stopPropagation();
                onFavoriteToggle(clip);
              }}
              className={`p-1 rounded bg-black/55 hover:bg-black/80 cursor-pointer ${
                clip.favorite ? 'text-rose-400' : 'text-white/80'
              }`}
              title="Toggle favorite"
            >
              <Heart className={`w-3.5 h-3.5 ${clip.favorite ? 'fill-current' : ''}`} />
            </button>
            <span className="p-1 rounded bg-black/55 text-white">
              <Play className="w-3.5 h-3.5" />
            </span>
          </div>
        </div>
      </div>

      {/* Card footer */}
      <div className="p-2.5 flex-1 flex flex-col justify-between gap-1 cursor-pointer" onClick={() => onOpen(clip)}>
        <div className="text-xs font-medium truncate" title={clip.filename}>
          {clip.filename}
        </div>
        <div className="flex items-center justify-between text-[10px] text-neutral-500">
          <span className="truncate">{clip.product_name || `Product #${clip.product_id}`}</span>
          <span className="font-mono shrink-0">{clip.resolution}</span>
        </div>
      </div>
    </div>
  );
};

export const ClipsPage: React.FC = () => {
  const navigate = useNavigate();
  const { toasts, push, dismiss } = useToast();

  const [products, setProducts] = useState<ProductItem[]>([]);
  const [selectedProductId, setSelectedProductId] = useState<number | 'all'>('all');
  const [clips, setClips] = useState<ClipItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [scanning, setScanning] = useState(false);
  const [syncingDrive, setSyncingDrive] = useState(false);
  const [backfilling, setBackfilling] = useState(false);

  const [activeTab, setActiveTab] = useState<'clips' | 'duplicates'>('clips');
  const [duplicates, setDuplicates] = useState<DuplicateGroup[]>([]);
  const [dupCount, setDupCount] = useState(0);

  // Filters
  const [query, setQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<'all' | 'usable' | 'excluded'>('all');
  const [codecFilter, setCodecFilter] = useState<'all' | 'hevc' | 'h264'>('all');
  const [hdrOnly, setHdrOnly] = useState(false);
  const [favoritesOnly, setFavoritesOnly] = useState(false);
  const [sortBy, setSortBy] = useState<'newest' | 'longest' | 'shortest' | 'most_used' | 'name'>('newest');
  const [viewMode, setViewMode] = useState<'grid' | 'list'>('grid');
  const [cardSize, setCardSize] = useState<'sm' | 'md' | 'lg'>('md');
  const [thumbBust, setThumbBust] = useState(1);

  // Multi-select
  const [selectedIds, setSelectedIds] = useState<number[]>([]);

  // Detail Drawer
  const [activeClip, setActiveClip] = useState<ClipItem | null>(null);
  const [drawerCaption, setDrawerCaption] = useState('');
  const [drawerTags, setDrawerTags] = useState('');
  const [savingMeta, setSavingMeta] = useState(false);

  // Upload progress
  const [uploadPct, setUploadPct] = useState<number | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const uploadInputRef = useRef<HTMLInputElement | null>(null);

  // Drive Status
  const [driveFolderId, setDriveFolderId] = useState<string>('');
  const [lastDriveSync, setLastDriveSync] = useState<string>('');

  // Quick Render Modal
  const [renderOpen, setRenderOpen] = useState(false);
  const [stylesList, setStylesList] = useState<Array<{ id: string; name: string }>>([]);
  const [renderStyleId, setRenderStyleId] = useState('punchy_zoom');
  const [renderTitle, setRenderTitle] = useState('');
  const [renderSubtitle, setRenderSubtitle] = useState('CHECK YELLOW BASKET');
  const [rendering, setRendering] = useState(false);
  const [confirmDeleteClip, setConfirmDeleteClip] = useState<ClipItem | null>(null);
  const [confirmBulkDelete, setConfirmBulkDelete] = useState(false);
  const [deletingBusy, setDeletingBusy] = useState(false);

  const loadProducts = useCallback(async () => {
    try {
      const res = await api.get<ProductItem[]>('/api/catalog/products');
      setProducts(res || []);
    } catch (err: any) {
      push(err?.message || 'Failed to load products', 'error');
    }
  }, [push]);

  const loadClips = useCallback(async () => {
    setLoading(true);
    try {
      const qs = new URLSearchParams();
      if (selectedProductId !== 'all') qs.set('product_id', String(selectedProductId));
      if (statusFilter !== 'all') qs.set('status', statusFilter);
      if (codecFilter !== 'all') qs.set('codec', codecFilter);
      if (hdrOnly) qs.set('hdr_only', 'true');
      if (favoritesOnly) qs.set('favorites_only', 'true');
      if (query.trim()) qs.set('q', query.trim());
      qs.set('sort', sortBy);
      qs.set('limit', '300');
      const res = await api.get<{ items: ClipItem[]; total: number }>(`/api/catalog/clips?${qs.toString()}`);
      setClips(res.items || []);
    } catch (err: any) {
      push(err?.message || 'Failed to load clips', 'error');
    } finally {
      setLoading(false);
    }
  }, [selectedProductId, statusFilter, codecFilter, hdrOnly, favoritesOnly, query, sortBy, push]);

  const loadDuplicates = useCallback(async () => {
    try {
      const res = await api.get<{ groups: DuplicateGroup[]; duplicate_count: number }>('/api/catalog/clips/duplicates');
      setDuplicates(res.groups || []);
      setDupCount(res.duplicate_count || 0);
    } catch (err: any) {
      push(err?.message || 'Failed to load duplicate groups', 'error');
    }
  }, [push]);

  useEffect(() => {
    loadProducts();
    loadDuplicates();
    api.get('/api/settings').then((rows: Array<{ key: string; value: string }>) => {
      const folder = rows?.find((r) => r.key === 'DRIVE_FOLDER_ID' || r.key === 'GOOGLE_DRIVE_FOLDER_ID');
      if (folder?.value) setDriveFolderId(folder.value);
    }).catch(() => {});
    api.get('/api/storage/meters').then((m: any) => {
      if (m?.last_sync) setLastDriveSync(m.last_sync);
    }).catch(() => {});
    api.get('/api/styles').then((s: any[]) => {
      if (Array.isArray(s) && s.length) setStylesList(s.map((x) => ({ id: x.id, name: x.name })));
    }).catch(() => {});
  }, [loadProducts, loadDuplicates]);

  useEffect(() => {
    loadClips();
  }, [loadClips]);

  const handleScan = async () => {
    setScanning(true);
    try {
      const res = await api.post('/api/catalog/rescan');
      push(`Catalog scanned: ${res.registered_clips ?? 0} new clip(s) added`, 'success');
      await Promise.all([loadProducts(), loadClips(), loadDuplicates()]);
    } catch (err: any) {
      push(err?.message || 'Scan failed', 'error');
    } finally {
      setScanning(false);
    }
  };

  const handleDriveSync = async () => {
    setSyncingDrive(true);
    try {
      const res = await api.post('/api/storage/sync');
      push(`Drive sync complete (${res.downloaded ?? 0} downloaded)`, 'success');
      await Promise.all([loadProducts(), loadClips(), loadDuplicates()]);
    } catch (err: any) {
      push(err?.message || 'Drive sync failed', 'error');
    } finally {
      setSyncingDrive(false);
    }
  };

  const handleBackfillThumbnails = async () => {
    setBackfilling(true);
    try {
      const res = await api.post('/api/catalog/thumbnails/backfill');
      setThumbBust((v) => v + 1);
      push(`Thumbnails: ${res.generated ?? 0} generated, ${res.skipped ?? 0} cached`, 'success');
      await loadClips();
    } catch (err: any) {
      push(err?.message || 'Thumbnail generation failed', 'error');
    } finally {
      setBackfilling(false);
    }
  };

  const handleUploadClips = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    const targetProdId = selectedProductId !== 'all' ? selectedProductId : products[0]?.id;
    if (!targetProdId) {
      push('Select or create a product first before uploading clips', 'error');
      return;
    }

    const fileArr = Array.from(files);
    for (let i = 0; i < fileArr.length; i++) {
      const f = fileArr[i];
      await new Promise<void>((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open('POST', `/api/catalog/products/${targetProdId}/clips/upload`);
        xhr.withCredentials = true;
        const csrf = getCsrfToken();
        if (csrf) xhr.setRequestHeader('X-CSRF-Token', csrf);
        xhr.upload.onprogress = (ev) => {
          if (ev.lengthComputable) {
            setUploadPct(Math.round(((i + ev.loaded / ev.total) / fileArr.length) * 100));
          }
        };
        xhr.onload = () => {
          if (xhr.status >= 200 && xhr.status < 300) resolve();
          else reject(new Error(xhr.responseText || `Upload failed (${xhr.status})`));
        };
        xhr.onerror = () => reject(new Error('Network error during upload'));
        const fd = new FormData();
        fd.append('file', f);
        xhr.send(fd);
      }).catch((err) => push(err?.message || 'Upload failed', 'error'));
    }

    setUploadPct(null);
    push(`Uploaded ${fileArr.length} clip(s)`, 'success');
    await Promise.all([loadProducts(), loadClips()]);
  };

  const openClipDrawer = (clip: ClipItem) => {
    setActiveClip(clip);
    setDrawerCaption(clip.caption_cache || '');
    setDrawerTags((clip.tag_list || []).join(', '));
  };

  const saveDrawerMetadata = async () => {
    if (!activeClip) return;
    setSavingMeta(true);
    try {
      const tagList = drawerTags.split(',').map((s) => s.trim()).filter(Boolean);
      const updated = await api.patch<ClipItem>(`/api/catalog/clips/${activeClip.id}`, { tags: tagList });
      await api.put(`/api/catalog/clips/${activeClip.id}/caption`, { caption_text: drawerCaption });
      setActiveClip({ ...updated, caption_cache: drawerCaption });
      push('Clip caption & tags saved', 'success');
      await loadClips();
    } catch (err: any) {
      push(err?.message || 'Failed saving metadata', 'error');
    } finally {
      setSavingMeta(false);
    }
  };

  const toggleClipStatus = async (clip: ClipItem) => {
    const next = clip.status === 'usable' ? 'excluded' : 'usable';
    try {
      const updated = await api.patch<ClipItem>(`/api/catalog/clips/${clip.id}`, { status: next });
      setActiveClip(updated);
      push(`Clip marked ${next}`, 'info');
      await Promise.all([loadClips(), loadProducts()]);
    } catch (err: any) {
      push(err?.message || 'Status update failed', 'error');
    }
  };

  const handleRegenThumbnail = async (clip: ClipItem) => {
    try {
      await api.post(`/api/catalog/clips/${clip.id}/thumbnail/regenerate`);
      setThumbBust((v) => v + 1);
      push('Thumbnail regenerated', 'success');
    } catch (err: any) {
      push(err?.message || 'Could not regenerate thumbnail', 'error');
    }
  };

  const handleDeleteClip = (clip: ClipItem) => {
    setConfirmDeleteClip(clip);
  };

  const confirmAndDeleteClip = async () => {
    if (!confirmDeleteClip) return;
    setDeletingBusy(true);
    try {
      await api.delete(`/api/catalog/clips/${confirmDeleteClip.id}`);
      if (activeClip?.id === confirmDeleteClip.id) setActiveClip(null);
      setSelectedIds((prev) => prev.filter((id) => id !== confirmDeleteClip.id));
      push(`Deleted ${confirmDeleteClip.filename}`, 'info');
      setConfirmDeleteClip(null);
      await Promise.all([loadProducts(), loadClips(), loadDuplicates()]);
    } catch (err: any) {
      push(err?.message || 'Delete failed', 'error');
    } finally {
      setDeletingBusy(false);
    }
  };

  const executeBulkAction = async (action: 'set_status' | 'delete' | 'favorite', status?: 'usable' | 'excluded') => {
    if (!selectedIds.length) return;
    setDeletingBusy(true);
    try {
      const res = await api.post('/api/catalog/clips/bulk', { clip_ids: selectedIds, action, status });
      setSelectedIds([]);
      setConfirmBulkDelete(false);
      push(`Updated ${res.affected} clip(s)`, 'success');
      await Promise.all([loadProducts(), loadClips(), loadDuplicates()]);
    } catch (err: any) {
      push(err?.message || 'Bulk action failed', 'error');
    } finally {
      setDeletingBusy(false);
    }
  };

  const runBulkAction = async (action: 'set_status' | 'delete' | 'favorite', status?: 'usable' | 'excluded') => {
    if (!selectedIds.length) return;
    if (action === 'delete') {
      setConfirmBulkDelete(true);
      return;
    }
    await executeBulkAction(action, status);
  };

  const activeProduct = useMemo(
    () => (selectedProductId === 'all' ? null : products.find((p) => p.id === selectedProductId) || null),
    [products, selectedProductId]
  );

  const handleQuickRender = async (e: React.FormEvent) => {
    e.preventDefault();
    const pid = activeProduct?.id || (selectedIds.length ? clips.find((c) => c.id === selectedIds[0])?.product_id : products[0]?.id);
    if (!pid) return;
    setRendering(true);
    try {
      await api.post('/api/renders/start', {
        product_id: pid,
        style_id: renderStyleId,
        title: renderTitle || activeProduct?.name || 'BEST SELLER DEAL',
        subtitle: renderSubtitle,
      });
      setRenderOpen(false);
      push('Render job queued!', 'success');
    } catch (err: any) {
      push(err?.message || 'Failed queuing render', 'error');
    } finally {
      setRendering(false);
    }
  };

  return (
    <PageContainer className="pb-20">
      <ToastContainer toasts={toasts} onDismiss={dismiss} />

      {/* Top Header */}
      <PageHeader
        title="Clips & B-Roll Library"
        subtitle="FFmpeg portrait thumbnails, HEVC/HDR proxy streaming, duplicate cleaner, and persistent clip captions."
        icon={<Film className="w-5 h-5 text-violet-500" />}
        actions={
          <div className="flex flex-wrap items-center gap-2 w-full sm:w-auto">
            <Button variant="secondary" size="sm" onClick={handleBackfillThumbnails} disabled={backfilling} className="flex-1 sm:flex-initial">
              <ImageIcon className={`w-3.5 h-3.5 ${backfilling ? 'animate-pulse' : ''}`} />
              {backfilling ? 'Rendering Thumbs...' : 'Regenerate Thumbs'}
            </Button>
            <Button variant="secondary" size="sm" onClick={handleScan} disabled={scanning} className="flex-1 sm:flex-initial">
              <RefreshCw className={`w-3.5 h-3.5 ${scanning ? 'animate-spin' : ''}`} />
              {scanning ? 'Scanning...' : 'Scan Disk'}
            </Button>
            <Button
              size="sm"
              onClick={() => {
                setRenderTitle(activeProduct?.name || '');
                setRenderOpen(true);
              }}
              className="w-full sm:w-auto"
            >
              <Wand2 className="w-3.5 h-3.5" />
              Quick Render
            </Button>
          </div>
        }
      />

      {/* Truthful Drive Sync Card */}
      <SectionGroup title="Cloud Mirror Sync">
      <Card className="p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="flex items-center gap-3 text-xs min-w-0">
          <Cloud className="w-4 h-4 text-sky-500 shrink-0" />
          <div className="min-w-0 truncate">
            <span className="font-semibold">Google Drive Media Mirror</span>
            <span className="text-neutral-500 ml-2">
              {driveFolderId ? `Folder ID: ${driveFolderId}` : 'Local storage / configure folder in Settings'}
              {lastDriveSync ? ` • Last sync: ${lastDriveSync}` : ''}
            </span>
          </div>
        </div>
        <Button size="sm" variant="secondary" onClick={handleDriveSync} disabled={syncingDrive} className="shrink-0">
          <RefreshCw className={`w-3.5 h-3.5 ${syncingDrive ? 'animate-spin' : ''}`} />
          {syncingDrive ? 'Syncing Drive...' : 'Sync Drive Now'}
        </Button>
      </Card>
      </SectionGroup>

      {/* Mobile Product Filter Strip + Library */}
      <SectionGroup
        title="Media Library & Deduplication"
        subtitle="Filter raw portrait clips by product, preview proxies, and detect perceptual duplicates."
      >
      <div className="lg:hidden flex items-center gap-1.5 overflow-x-auto pb-1 no-scrollbar">
        <button
          onClick={() => setSelectedProductId('all')}
          className={`px-3 py-1.5 rounded-full text-xs font-medium whitespace-nowrap border transition-colors ${
            selectedProductId === 'all'
              ? 'bg-neutral-900 text-white dark:bg-white dark:text-neutral-900 border-transparent'
              : 'bg-white dark:bg-[#131317] border-black/[0.06] dark:border-white/[0.08] text-neutral-600 dark:text-neutral-300'
          }`}
        >
          All ({products.reduce((acc, p) => acc + p.clip_count, 0)})
        </button>
        {products.map((p) => {
          const active = selectedProductId === p.id;
          return (
            <button
              key={p.id}
              onClick={() => setSelectedProductId(p.id)}
              className={`px-3 py-1.5 rounded-full text-xs font-medium whitespace-nowrap border inline-flex items-center gap-1.5 transition-colors ${
                active
                  ? 'bg-neutral-900 text-white dark:bg-white dark:text-neutral-900 border-transparent'
                  : 'bg-white dark:bg-[#131317] border-black/[0.06] dark:border-white/[0.08] text-neutral-600 dark:text-neutral-300'
              }`}
            >
              <StatusDot status={p.clip_count >= 4 ? 'active' : 'warning'} />
              <span className="max-w-[140px] truncate">{p.name}</span>
              <span className="opacity-70 font-mono text-[10px]">{p.clip_count}</span>
            </button>
          );
        })}
      </div>

      {/* Main Layout: Product Rail + Clip Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
        {/* Desktop Product Rail */}
        <Card className="hidden lg:block lg:col-span-3 p-3 space-y-2">
          <div className="text-[11px] font-semibold uppercase tracking-wider text-neutral-500 px-2 pt-1">
            Products ({products.length})
          </div>
          <div className="space-y-1 max-h-[65vh] overflow-y-auto pr-1">
            <button
              onClick={() => setSelectedProductId('all')}
              className={`w-full text-left px-2.5 py-2 rounded-xl text-xs flex items-center justify-between cursor-pointer transition-standard ${
                selectedProductId === 'all'
                  ? 'bg-neutral-900 text-white dark:bg-white dark:text-neutral-900 font-medium'
                  : 'hover:bg-black/5 dark:hover:bg-white/5'
              }`}
            >
              <span>All Products</span>
              <span className="font-mono text-[11px] opacity-75">
                {products.reduce((acc, p) => acc + p.clip_count, 0)}
              </span>
            </button>
            {products.map((p) => {
              const ready = p.clip_count >= 4;
              const active = selectedProductId === p.id;
              return (
                <button
                  key={p.id}
                  onClick={() => setSelectedProductId(p.id)}
                  className={`w-full text-left px-2.5 py-2 rounded-xl text-xs flex items-center justify-between gap-2 cursor-pointer transition-standard ${
                    active
                      ? 'bg-neutral-900 text-white dark:bg-white dark:text-neutral-900 font-medium'
                      : 'hover:bg-black/5 dark:hover:bg-white/5'
                  }`}
                >
                  <div className="flex items-center gap-2 min-w-0">
                    <StatusDot status={ready ? 'active' : 'warning'} />
                    <span className="truncate">{p.name}</span>
                  </div>
                  <span className="font-mono text-[11px] opacity-75 shrink-0">{p.clip_count}</span>
                </button>
              );
            })}
          </div>
        </Card>

        {/* Right Workspace */}
        <div className="lg:col-span-9 space-y-4">
          {/* Tabs & Upload Dropzone */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <Tabs
              value={activeTab}
              onChange={(v) => setActiveTab(v as any)}
              items={[
                { id: 'clips', label: 'Clips', badge: clips.length },
                { id: 'duplicates', label: 'Duplicates', badge: dupCount },
              ]}
            />

            <div className="flex items-center gap-2">
              <Button size="sm" variant="secondary" onClick={() => uploadInputRef.current?.click()}>
                <Upload className="w-3.5 h-3.5" />
                Upload Clips {activeProduct ? `to ${activeProduct.name}` : ''}
              </Button>
              <input
                ref={uploadInputRef}
                type="file"
                multiple
                accept=".mp4,.mov,.mkv,.webm,video/*"
                className="hidden"
                onChange={(e) => handleUploadClips(e.target.files)}
              />
            </div>
          </div>

          {activeTab === 'duplicates' ? (
            <Card className="space-y-4">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-sm font-semibold flex items-center gap-2">
                    <CopyCheck className="w-4 h-4 text-indigo-500" />
                    Duplicate Video Inspector ({dupCount} redundant copies)
                  </h2>
                  <p className="text-xs text-neutral-500">
                    Detects byte-for-byte identical clips across product folders by SHA-1 hash.
                  </p>
                </div>
                {dupCount > 0 && (
                  <Button
                    size="sm"
                    variant="destructive"
                    onClick={async () => {
                      const res = await api.post('/api/catalog/clips/duplicates/resolve?delete_files=true');
                      push(`Removed ${res.removed_rows} duplicate rows & ${res.removed_files} files`, 'success');
                      await Promise.all([loadProducts(), loadClips(), loadDuplicates()]);
                    }}
                  >
                    Clean Up All Duplicates
                  </Button>
                )}
              </div>

              {duplicates.length === 0 ? (
                <div className="py-10 text-center text-xs text-neutral-500">
                  All clips are unique — no duplicates detected.
                </div>
              ) : (
                <div className="divide-y divide-black/10 dark:divide-white/10">
                  {duplicates.map((g) => (
                    <div key={g.hash} className="py-3 text-xs space-y-1">
                      <div className="font-medium text-emerald-600 dark:text-emerald-400">
                        Keep: {g.keep.file_path} ({formatBytes(g.size_bytes)})
                      </div>
                      {g.duplicates.map((d) => (
                        <div key={d.id} className="text-red-500 pl-4">
                          Duplicate: {d.file_path}
                        </div>
                      ))}
                    </div>
                  ))}
                </div>
              )}
            </Card>
          ) : (
            <>
              {/* Filter Toolbar */}
              <div
                onDragOver={(e) => {
                  e.preventDefault();
                  setDragOver(true);
                }}
                onDragLeave={() => setDragOver(false)}
                onDrop={(e) => {
                  e.preventDefault();
                  setDragOver(false);
                  handleUploadClips(e.dataTransfer.files);
                }}
                className={`p-3 rounded-card hairline-border bg-white dark:bg-[#0A0A0A] space-y-2.5 ${
                  dragOver ? 'ring-2 ring-indigo-500' : ''
                }`}
              >
                {uploadPct !== null && (
                  <div className="w-full h-1.5 rounded-full bg-neutral-200 dark:bg-neutral-800 overflow-hidden">
                    <div className="h-full bg-indigo-500 transition-all" style={{ width: `${uploadPct}%` }} />
                  </div>
                )}
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="relative flex-1 min-w-[200px]">
                    <Search className="w-3.5 h-3.5 text-neutral-400 absolute left-2.5 top-2.5" />
                    <Input
                      value={query}
                      onChange={(e) => setQuery(e.target.value)}
                      placeholder="Filter clips by filename or drag & drop video files..."
                      className="pl-8"
                    />
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <select
                      value={statusFilter}
                      onChange={(e) => setStatusFilter(e.target.value as any)}
                      className="h-9 px-2.5 text-xs rounded-xl border border-black/[0.08] dark:border-white/[0.1] bg-neutral-100/80 dark:bg-[#19191F]"
                    >
                      <option value="all">All Status</option>
                      <option value="usable">Usable Only</option>
                      <option value="excluded">Excluded</option>
                    </select>

                    <select
                      value={codecFilter}
                      onChange={(e) => setCodecFilter(e.target.value as any)}
                      className="h-9 px-2.5 text-xs rounded-xl border border-black/[0.08] dark:border-white/[0.1] bg-neutral-100/80 dark:bg-[#19191F]"
                    >
                      <option value="all">All Codecs</option>
                      <option value="hevc">HEVC</option>
                      <option value="h264">H.264</option>
                    </select>

                    <button
                      onClick={() => setHdrOnly((v) => !v)}
                      className={`h-9 px-2.5 rounded-xl text-xs border border-black/[0.08] dark:border-white/[0.1] cursor-pointer ${
                        hdrOnly ? 'bg-amber-500/20 text-amber-500 border-amber-500/40' : ''
                      }`}
                    >
                      HDR
                    </button>

                    <button
                      onClick={() => setFavoritesOnly((v) => !v)}
                      className={`h-9 px-2.5 rounded-xl text-xs border border-black/[0.08] dark:border-white/[0.1] cursor-pointer inline-flex items-center gap-1 ${
                        favoritesOnly ? 'bg-rose-500/15 text-rose-500 border-rose-500/40' : ''
                      }`}
                    >
                      <Heart className="w-3.5 h-3.5" /> Fav
                    </button>

                    <select
                      value={sortBy}
                      onChange={(e) => setSortBy(e.target.value as any)}
                      className="h-9 px-2.5 text-xs rounded-xl border border-black/[0.08] dark:border-white/[0.1] bg-neutral-100/80 dark:bg-[#19191F]"
                    >
                      <option value="newest">Newest</option>
                      <option value="longest">Longest</option>
                      <option value="shortest">Shortest</option>
                      <option value="most_used">Most Used</option>
                      <option value="name">Filename</option>
                    </select>

                    <div className="inline-flex rounded-control hairline-border overflow-hidden">
                      <button
                        onClick={() => setViewMode('grid')}
                        className={`p-2 cursor-pointer ${viewMode === 'grid' ? 'bg-black text-white dark:bg-white dark:text-black' : ''}`}
                      >
                        <Grid className="w-3.5 h-3.5" />
                      </button>
                      <button
                        onClick={() => setViewMode('list')}
                        className={`p-2 cursor-pointer ${viewMode === 'list' ? 'bg-black text-white dark:bg-white dark:text-black' : ''}`}
                      >
                        <List className="w-3.5 h-3.5" />
                      </button>
                    </div>

                    {viewMode === 'grid' && (
                      <select
                        value={cardSize}
                        onChange={(e) => setCardSize(e.target.value as any)}
                        className="h-9 px-2 text-xs rounded-control hairline-border bg-white dark:bg-[#0A0A0A]"
                      >
                        <option value="sm">Small</option>
                        <option value="md">Medium</option>
                        <option value="lg">Large</option>
                      </select>
                    )}
                  </div>
                </div>
              </div>

              {/* Clips Grid or List */}
              {loading ? (
                <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 gap-4">
                  {Array.from({ length: 8 }).map((_, i) => (
                    <Skeleton key={i} className="h-64 rounded-card" />
                  ))}
                </div>
              ) : clips.length === 0 ? (
                <Card className="py-12 text-center">
                  <Layers className="w-8 h-8 text-neutral-400 mx-auto mb-2" />
                  <div className="text-sm font-medium">No clips found matching current filters</div>
                  <p className="text-xs text-neutral-500 mt-1">Try clearing filters or drop videos above to upload.</p>
                </Card>
              ) : viewMode === 'grid' ? (
                <div
                  className={`grid gap-3.5 ${
                    cardSize === 'sm'
                      ? 'grid-cols-2 sm:grid-cols-4 md:grid-cols-5'
                      : cardSize === 'lg'
                        ? 'grid-cols-1 sm:grid-cols-2 md:grid-cols-3'
                        : 'grid-cols-2 sm:grid-cols-3 md:grid-cols-4'
                  }`}
                >
                  {clips.map((c) => (
                    <ClipThumbnailCard
                      key={c.id}
                      clip={c}
                      size={cardSize}
                      thumbBust={thumbBust}
                      selected={selectedIds.includes(c.id)}
                      onSelectToggle={(id) =>
                        setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]))
                      }
                      onOpen={openClipDrawer}
                      onFavoriteToggle={async (clip) => {
                        await api.patch(`/api/catalog/clips/${clip.id}`, { favorite: !clip.favorite });
                        await loadClips();
                      }}
                    />
                  ))}
                </div>
              ) : (
                <Card className="p-0 overflow-hidden divide-y divide-black/10 dark:divide-white/10">
                  {clips.map((c) => (
                    <div
                      key={c.id}
                      onClick={() => openClipDrawer(c)}
                      className="px-3.5 py-2.5 flex items-center gap-3 hover:bg-black/[0.02] dark:hover:bg-white/[0.02] cursor-pointer"
                    >
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          setSelectedIds((prev) => (prev.includes(c.id) ? prev.filter((x) => x !== c.id) : [...prev, c.id]));
                        }}
                        className="text-neutral-400 hover:text-current cursor-pointer"
                      >
                        {selectedIds.includes(c.id) ? <CheckSquare className="w-4 h-4 text-indigo-500" /> : <Square className="w-4 h-4" />}
                      </button>
                      <img
                        loading="lazy"
                        src={`${c.thumbnail_url}?v=${thumbBust}`}
                        alt={c.filename}
                        className="w-10 h-16 object-cover rounded bg-neutral-900 shrink-0"
                      />
                      <div className="min-w-0 flex-1">
                        <div className="text-xs font-medium truncate">{c.filename}</div>
                        <div className="text-[11px] text-neutral-500 truncate">
                          {c.product_name} • {c.resolution} • {c.fps} fps • {formatBytes(c.size_bytes)}
                        </div>
                      </div>
                      <Badge variant="neutral">{c.duration.toFixed(1)}s</Badge>
                      <Badge variant={c.status === 'usable' ? 'secondary' : 'destructive'}>{c.status}</Badge>
                    </div>
                  ))}
                </Card>
              )}
            </>
          )}
        </div>
      </div>
      </SectionGroup>

      {/* Bulk Floating Action Bar */}
      {selectedIds.length > 0 && (
        <div className="fixed bottom-16 md:bottom-5 left-1/2 -translate-x-1/2 z-40 rounded-full px-4 py-2 bg-neutral-900/95 backdrop-blur-md text-white shadow-2xl border border-white/15 flex flex-wrap items-center justify-center gap-2 text-xs max-w-[92vw]">
          <span className="font-semibold">{selectedIds.length} selected</span>
          <Button size="sm" variant="secondary" className="text-white border-white/20" onClick={() => runBulkAction('set_status', 'usable')}>
            Mark Usable
          </Button>
          <Button size="sm" variant="secondary" className="text-white border-white/20" onClick={() => runBulkAction('set_status', 'excluded')}>
            Exclude
          </Button>
          <Button size="sm" variant="secondary" className="text-white border-white/20" onClick={() => runBulkAction('favorite')}>
            Favorite
          </Button>
          <Button size="sm" variant="destructive" onClick={() => runBulkAction('delete')}>
            Delete
          </Button>
          <button onClick={() => setSelectedIds([])} className="text-neutral-400 hover:text-white px-1.5 cursor-pointer">
            Clear
          </button>
        </div>
      )}

      {/* Slide-Over Detail Drawer */}
      <Drawer
        open={!!activeClip}
        onClose={() => setActiveClip(null)}
        title={activeClip ? `${activeClip.filename} — Clip Inspector` : ''}
      >
        {activeClip && (
          <div className="space-y-4">
            <div className="aspect-[9/16] max-h-96 mx-auto bg-black rounded-card overflow-hidden">
              <video key={activeClip.id} src={activeClip.stream_url} controls className="w-full h-full object-contain" />
            </div>

            <div className="grid grid-cols-3 gap-2 text-xs">
              <div className="p-2 rounded bg-black/5 dark:bg-white/5">
                <div className="text-[10px] text-neutral-500">Resolution</div>
                <div className="font-mono font-semibold">{activeClip.resolution}</div>
              </div>
              <div className="p-2 rounded bg-black/5 dark:bg-white/5">
                <div className="text-[10px] text-neutral-500">Duration</div>
                <div className="font-mono font-semibold">{activeClip.duration.toFixed(2)}s</div>
              </div>
              <div className="p-2 rounded bg-black/5 dark:bg-white/5">
                <div className="text-[10px] text-neutral-500">Codec / HDR</div>
                <div className="font-mono font-semibold uppercase">
                  {activeClip.codec} {activeClip.is_hdr ? 'HDR' : ''}
                </div>
              </div>
              <div className="p-2 rounded bg-black/5 dark:bg-white/5">
                <div className="text-[10px] text-neutral-500">FPS / Rot</div>
                <div className="font-mono">{activeClip.fps} / {activeClip.rotation}°</div>
              </div>
              <div className="p-2 rounded bg-black/5 dark:bg-white/5">
                <div className="text-[10px] text-neutral-500">Size</div>
                <div className="font-mono">{formatBytes(activeClip.size_bytes)}</div>
              </div>
              <div className="p-2 rounded bg-black/5 dark:bg-white/5">
                <div className="text-[10px] text-neutral-500">Used</div>
                <div className="font-mono">{activeClip.use_count}x</div>
              </div>
            </div>

            <div className="space-y-2">
              <label className="block text-xs font-medium">Persistent Overlay Caption (&#123;clip_caption&#125;)</label>
              <Input
                value={drawerCaption}
                onChange={(e) => setDrawerCaption(e.target.value)}
                placeholder="e.g. Super cold airflow kahit outdoor..."
              />
              <label className="block text-xs font-medium pt-1">Tags (comma separated)</label>
              <Input
                value={drawerTags}
                onChange={(e) => setDrawerTags(e.target.value)}
                placeholder="hook, demo, closeup"
              />
              <Button size="sm" onClick={saveDrawerMetadata} disabled={savingMeta}>
                {savingMeta ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : 'Save Caption & Tags'}
              </Button>
            </div>

            <div className="pt-3 border-t border-black/10 dark:border-white/10 flex flex-wrap gap-2">
              <Button
                size="sm"
                onClick={() => {
                  setActiveClip(null);
                  navigate(`/styles?product_id=${activeClip.product_id}&clip_id=${activeClip.id}`);
                }}
              >
                <Sparkles className="w-3.5 h-3.5" /> Open in Style Studio
              </Button>
              <Button size="sm" variant="secondary" onClick={() => handleRegenThumbnail(activeClip)}>
                <ImageIcon className="w-3.5 h-3.5" /> Refresh Thumb
              </Button>
              <Button size="sm" variant="secondary" onClick={() => toggleClipStatus(activeClip)}>
                {activeClip.status === 'usable' ? 'Exclude Clip' : 'Mark Usable'}
              </Button>
              <Button size="sm" variant="destructive" onClick={() => handleDeleteClip(activeClip)}>
                <Trash2 className="w-3.5 h-3.5" /> Delete
              </Button>
            </div>
          </div>
        )}
      </Drawer>

      {/* Quick Render Modal */}
      <Modal open={renderOpen} onClose={() => setRenderOpen(false)} title="Quick Render Product Video">
        <form onSubmit={handleQuickRender} className="space-y-3 text-xs">
          <div>
            <label className="block font-medium mb-1">Editing Style Template</label>
            <select
              value={renderStyleId}
              onChange={(e) => setRenderStyleId(e.target.value)}
              className="w-full h-9 px-2.5 rounded-control hairline-border bg-white dark:bg-[#0A0A0A]"
            >
              {stylesList.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name} ({s.id})
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="block font-medium mb-1">Hook Title</label>
            <Input value={renderTitle} onChange={(e) => setRenderTitle(e.target.value)} required />
          </div>
          <div>
            <label className="block font-medium mb-1">Subtitle / CTA</label>
            <Input value={renderSubtitle} onChange={(e) => setRenderSubtitle(e.target.value)} />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="secondary" size="sm" onClick={() => setRenderOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" size="sm" disabled={rendering}>
              {rendering ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : 'Queue Render'}
            </Button>
          </div>
        </form>
      </Modal>

      <ConfirmDialog
        open={Boolean(confirmDeleteClip)}
        onClose={() => !deletingBusy && setConfirmDeleteClip(null)}
        onConfirm={confirmAndDeleteClip}
        title="Delete Clip"
        description={
          confirmDeleteClip
            ? `Delete "${confirmDeleteClip.filename}" from the catalog and local disk?`
            : ''
        }
        confirmLabel="Delete Clip"
        variant="danger"
        loading={deletingBusy}
      />

      <ConfirmDialog
        open={confirmBulkDelete}
        onClose={() => !deletingBusy && setConfirmBulkDelete(false)}
        onConfirm={() => executeBulkAction('delete')}
        title={`Delete ${selectedIds.length} Clip(s)`}
        description={`Permanently delete ${selectedIds.length} selected clip(s) from catalog and disk?`}
        confirmLabel="Delete Selected"
        variant="danger"
        loading={deletingBusy}
      />
    </PageContainer>
  );
};
