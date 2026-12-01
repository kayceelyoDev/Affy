import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import {
  Check,
  Download,
  Loader2,
  Play,
  Redo2,
  RotateCcw,
  Save,
  Sliders,
  Sparkles,
  Undo2,
  Upload,
  Zap,
} from 'lucide-react';
import { api } from '../api/client';
import { Badge, Button, ConfirmDialog, Input, Modal, ToastContainer, useToast, cn } from '../components/ui';
import { useMusicTracks } from '../hooks/useMusicTracks';
import { CanvasStage, SelectedLayerRef } from '../studio/CanvasStage';
import { CapCutDrawer } from '../studio/CapCutDrawer';
import { ImportDialog } from '../studio/ImportDialog';
import { InspectorPanel, InspectorTabId } from '../studio/InspectorPanel';
import { TimelineStrip } from '../studio/TimelineStrip';
import {
  LaidOutLayer,
  PlanPreviewResponse,
  StyleSpec,
  StyleSummary,
} from '../studio/types';
import { useStyleDraft } from '../studio/useStyleDraft';

interface ProductSummary {
  id: number;
  name: string;
  category: string;
}

interface ClipSummary {
  id: number;
  filename: string;
  thumbnail_url: string;
  stream_url: string;
}

export const StyleStudio: React.FC = () => {
  const [searchParams] = useSearchParams();
  const { toasts, push, dismiss } = useToast();
  const { tracks, loadTracks: refreshTracks } = useMusicTracks(true);
  const musicUploadRef = useRef<HTMLInputElement | null>(null);
  const [autoBeatSync, setAutoBeatSync] = useState(true);
  const [syncingBeats, setSyncingBeats] = useState(false);
  const [uploadingMusic, setUploadingMusic] = useState(false);

  const [styles, setStyles] = useState<StyleSummary[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [selectedLayer, setSelectedLayer] = useState<SelectedLayerRef>({ kind: 'text', index: 0 });
  const [recoverableDraft, setRecoverableDraft] = useState<StyleSpec | null>(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const [loop, setLoop] = useState(true);
  const [musicMuted, setMusicMuted] = useState(false);
  const [clipMuted, setClipMuted] = useState(true);
  const [inspectorTabRequest, setInspectorTabRequest] = useState<{ tab: InspectorTabId; nonce: number } | null>(null);
  const [mobileStudioTab, setMobileStudioTab] = useState<'canvas' | 'drawer' | 'inspector'>('canvas');
  const [pendingSwitchStyleId, setPendingSwitchStyleId] = useState<string | null>(null);
  const [confirmResetOpen, setConfirmResetOpen] = useState(false);
  const [confirmDeleteStyleId, setConfirmDeleteStyleId] = useState<string | null>(null);
  const [dialogBusy, setDialogBusy] = useState(false);

  const handleTimelineError = useCallback((msg: string) => {
    push(msg, 'error');
  }, [push]);

  const {
    spec,
    dirty,
    canUndo,
    canRedo,
    loadSpec,
    updateSpec,
    undo,
    redo,
    markSaved,
    checkRecoverableDraft,
    discardRecoveredDraft,
  } = useStyleDraft(null);

  const [fonts, setFonts] = useState<Array<{ id: string; name: string; label: string; url: string }>>([]);
  const [assets, setAssets] = useState<Array<{ id: string; label: string; url: string }>>([]);
  const [products, setProducts] = useState<ProductSummary[]>([]);
  const [selectedProductId, setSelectedProductId] = useState<number | null>(() => {
    const q = searchParams.get('product_id');
    return q ? Number(q) : null;
  });
  const [productClips, setProductClips] = useState<ClipSummary[]>([]);
  const [selectedClipId, setSelectedClipId] = useState<number | null>(() => {
    const q = searchParams.get('clip_id');
    return q ? Number(q) : null;
  });
  const [selectedTrackId, setSelectedTrackId] = useState<number | null>(null);

  const [sampleTitle, setSampleTitle] = useState('3IN1 COOLING FAN');
  const [sampleSubtitle, setSampleSubtitle] = useState('Zero-Wait AI Product Hook');
  const [samplePrice, setSamplePrice] = useState('₱299');
  const [generatingSeo, setGeneratingSeo] = useState(false);

  const [layoutLayers, setLayoutLayers] = useState<LaidOutLayer[]>([]);
  const [planPreview, setPlanPreview] = useState<PlanPreviewResponse | null>(null);
  const [currentTime, setCurrentTime] = useState(0);

  const [saving, setSaving] = useState(false);
  const [renderingPreview, setRenderingPreview] = useState(false);
  const [previewQuality, setPreviewQuality] = useState<'draft' | 'full'>('draft');
  const [previewModalUrl, setPreviewModalUrl] = useState<string | null>(null);
  const [importOpen, setImportOpen] = useState(false);

  const [createOpen, setCreateOpen] = useState(false);
  const [newStyleName, setNewStyleName] = useState('');
  const [creatingStyle, setCreatingStyle] = useState(false);

  const loadStylesCatalog = useCallback(async (selectAfterId?: string) => {
    const list = await api.get<StyleSummary[]>('/api/styles');
    setStyles(list || []);
    const targetId = selectAfterId || selectedId || list.find((s) => s.is_default)?.id || list[0]?.id || null;
    if (targetId) {
      const found = list.find((s) => s.id === targetId) || list[0];
      if (found?.spec) {
        setSelectedId(found.id);
        loadSpec(found.spec);
        const draft = checkRecoverableDraft(found.id);
        setRecoverableDraft(draft);
      }
    }
  }, [selectedId, loadSpec, checkRecoverableDraft]);

  const refreshAssets = useCallback(() => {
    api.get('/api/styles/assets').then((r: any) => {
      setAssets([...(r?.builtin || []), ...(r?.user || [])]);
    }).catch(() => {});
  }, []);

  useEffect(() => {
    loadStylesCatalog().catch(() => {});
    api.get('/api/styles/fonts').then(setFonts).catch(() => {});
    refreshAssets();
    api.get<ProductSummary[]>('/api/catalog/products').then((prods) => {
      setProducts(prods || []);
      if (!selectedProductId && prods?.length) {
        setSelectedProductId(prods[0].id);
      }
    }).catch(() => {});
  }, []); // mount once

  useEffect(() => {
    if (!selectedTrackId && tracks.length) {
      setSelectedTrackId(tracks[0].id);
    }
  }, [tracks, selectedTrackId]);

  const generateSeoSubtitle = useCallback(
    async (prodId: number, avoid?: string[]) => {
      setGeneratingSeo(true);
      try {
        const res = await api.post<{ subtitle: string; caption?: string; hook_angle?: string }>(
          '/api/styles/seo-hook',
          { product_id: prodId, avoid_subtitles: avoid }
        );
        if (res?.subtitle) {
          setSampleSubtitle(res.subtitle);
        }
      } catch {
        /* ignore fallback */
      } finally {
        setGeneratingSeo(false);
      }
    },
    []
  );

  useEffect(() => {
    if (!selectedProductId) {
      setProductClips([]);
      return;
    }
    const prod = products.find((p) => p.id === selectedProductId);
    if (prod) {
      setSampleTitle(prod.name.toUpperCase());
      generateSeoSubtitle(prod.id).catch(() => {});
    }
    api.get<ClipSummary[]>(`/api/catalog/products/${selectedProductId}/clips`).then((cls) => {
      setProductClips(cls || []);
      if (cls?.length && !cls.some((c) => c.id === selectedClipId)) {
        setSelectedClipId(cls[0].id);
      }
    }).catch(() => {});
  }, [selectedProductId, products, generateSeoSubtitle]);

  // Exact WYSIWYG layout sync from backend compiler
  useEffect(() => {
    if (!spec) return;
    const handle = window.setTimeout(() => {
      api.post<{ layers: LaidOutLayer[] }>('/api/styles/layout', {
        spec,
        title: sampleTitle,
        subtitle: sampleSubtitle,
        product: sampleTitle,
        price: samplePrice,
        total_duration: planPreview?.total_duration || 15,
      })
        .then((res) => setLayoutLayers(res.layers || []))
        .catch(() => {});
    }, 150);
    return () => window.clearTimeout(handle);
  }, [spec, sampleTitle, sampleSubtitle, samplePrice, planPreview?.total_duration]);

  // Deterministic timeline / beat-cut sync
  useEffect(() => {
    if (!spec) return;
    const handle = window.setTimeout(() => {
      api.post<PlanPreviewResponse>('/api/styles/plan-preview', {
        spec,
        track_id: selectedTrackId,
        product_id: selectedProductId,
      })
        .then((res) => setPlanPreview(res))
        .catch(() => {});
    }, 220);
    return () => window.clearTimeout(handle);
  }, [spec?.cut_logic, spec?.clip_rules, selectedTrackId, selectedProductId]);

  const handleAutoSyncToBeat = useCallback(
    async (overrideTrackId?: number, forceReanalyze = true) => {
      const targetId = overrideTrackId ?? selectedTrackId;
      setAutoBeatSync(true);
      setCurrentTime(0);

      let bpmHint: number | null = null;
      if (targetId && forceReanalyze) {
        setSyncingBeats(true);
        try {
          const res = await api.post<{ ok: boolean; track: { id: number; title: string; bpm: number } }>(
            `/api/music/${targetId}/analyze`
          );
          bpmHint = res?.track?.bpm || null;
          await refreshTracks();
        } catch {
          // Preview endpoint also analyzes lazily if needed
        } finally {
          setSyncingBeats(false);
        }
      }

      if (spec) {
        updateSpec((prev) => ({
          ...prev,
          cut_logic: {
            ...prev.cut_logic,
            mode: 'beat_synced',
            beats_per_cut: null,
            hook_hold_sec: null,
            end_hold_sec: null,
          },
          transitions: prev.transitions.enabled
            ? prev.transitions
            : {
                enabled: true,
                mode: 'xfade',
                transitions: [{ type: 'dissolve', duration: 0.2, weight: 2 }],
              },
        }));
      }

      const tr = tracks.find((t) => t.id === targetId);
      const displayBpm = bpmHint || tr?.bpm;
      push(
        displayBpm
          ? `Auto-synced cuts to beat (${Math.round(displayBpm)} BPM)`
          : 'Auto-synced cuts to music beat',
        'success'
      );
    },
    [selectedTrackId, spec, tracks, refreshTracks, updateSpec, push]
  );

  const handleQuickMusicUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    setUploadingMusic(true);
    try {
      const fd = new FormData();
      fd.append('file', file);
      fd.append('safe_to_use', 'true');
      const res = await api.post<{ track: { id: number; title: string; bpm: number } }>('/api/music/upload', fd);
      await refreshTracks();
      if (res?.track?.id) {
        setSelectedTrackId(res.track.id);
        setMusicMuted(false);
        setCurrentTime(0);
        await handleAutoSyncToBeat(res.track.id, false);
        push(`Loaded "${res.track.title}" (${Math.round(res.track.bpm)} BPM) & synced to beat!`, 'success');
      }
    } catch (err: any) {
      push(err?.message || 'Music upload failed', 'error');
    } finally {
      setUploadingMusic(false);
    }
  };

  const applySelectStyle = (id: string) => {
    const found = styles.find((s) => s.id === id);
    if (!found?.spec) return;
    setIsPlaying(false);
    setSelectedId(id);
    setSelectedLayer({ kind: 'text', index: 0 });
    setCurrentTime(0);
    loadSpec(found.spec);
    if (found.spec.music_selection?.mode === 'fixed' && found.spec.music_selection.track_id) {
      setSelectedTrackId(found.spec.music_selection.track_id);
    }
    setRecoverableDraft(checkRecoverableDraft(id));
  };

  const selectStyle = (id: string) => {
    if (dirty && id !== selectedId) {
      setPendingSwitchStyleId(id);
      return;
    }
    applySelectStyle(id);
  };

  const handleSave = async () => {
    if (!spec) return;
    setSaving(true);
    try {
      const res = await api.put(`/api/styles/${spec.id}`, { spec });
      markSaved(res.spec || spec);
      push(`Saved "${spec.name}"`, 'success');
      await loadStylesCatalog(spec.id);
    } catch (err: any) {
      push(err?.message || 'Save failed', 'error');
    } finally {
      setSaving(false);
    }
  };

  const handleReset = () => {
    if (!spec) return;
    setConfirmResetOpen(true);
  };

  const confirmAndReset = async () => {
    if (!spec) return;
    setDialogBusy(true);
    try {
      const res = await api.post(`/api/styles/${spec.id}/reset`);
      loadSpec(res.spec);
      discardRecoveredDraft(spec.id);
      setRecoverableDraft(null);
      setConfirmResetOpen(false);
      push('Restored factory default', 'info');
      await loadStylesCatalog(spec.id);
    } catch (err: any) {
      push(err?.message || 'Only built-in styles have factory defaults', 'error');
    } finally {
      setDialogBusy(false);
    }
  };

  const handleSetDefault = async () => {
    if (!spec) return;
    try {
      await api.post(`/api/styles/${spec.id}/set-default`);
      push(`Set "${spec.name}" as global default`, 'success');
      await loadStylesCatalog(spec.id);
    } catch (err: any) {
      push(err?.message || 'Failed setting default', 'error');
    }
  };

  const handleDuplicate = async (id: string) => {
    try {
      const res = await api.post(`/api/styles/${id}/duplicate`);
      push(`Duplicated to "${res.name}"`, 'success');
      await loadStylesCatalog(res.id);
    } catch (err: any) {
      push(err?.message || 'Duplicate failed', 'error');
    }
  };

  const handleDelete = (id: string) => {
    setConfirmDeleteStyleId(id);
  };

  const confirmAndDeleteStyle = async () => {
    if (!confirmDeleteStyleId) return;
    const targetId = confirmDeleteStyleId;
    setDialogBusy(true);
    try {
      await api.delete(`/api/styles/${targetId}`);
      setConfirmDeleteStyleId(null);
      push(`Deleted "${targetId}"`, 'info');
      await loadStylesCatalog();
    } catch (err: any) {
      push(err?.message || 'Delete failed', 'error');
    } finally {
      setDialogBusy(false);
    }
  };

  const handleToggleFavorite = async (s: StyleSummary) => {
    if (!s.spec) return;
    const nextSpec: StyleSpec = {
      ...s.spec,
      meta: { ...(s.spec.meta || { niche: [], tags: [], author: 'system', preview_text: '', auto_rotate: true }), favorite: !s.favorite },
    };
    await api.put(`/api/styles/${s.id}`, { spec: nextSpec });
    if (spec?.id === s.id) {
      updateSpec(() => nextSpec, false);
      markSaved(nextSpec);
    }
    await loadStylesCatalog(selectedId || undefined);
  };

  const handleCreateNew = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newStyleName.trim()) return;
    setCreatingStyle(true);
    try {
      const res = await api.post('/api/styles/create-custom', {
        name: newStyleName.trim(),
        base_style_id: spec?.id || 'punchy_zoom',
      });
      setCreateOpen(false);
      setNewStyleName('');
      push(`Created "${res.name}"`, 'success');
      await loadStylesCatalog(res.id);
    } catch (err: any) {
      push(err?.message || 'Create failed', 'error');
    } finally {
      setCreatingStyle(false);
    }
  };

  const handleRenderPreview = async () => {
    if (!spec) return;
    setRenderingPreview(true);
    try {
      const res = await api.post('/api/styles/preview', {
        style_id: spec.id,
        product_id: selectedProductId,
        clip_ids: selectedClipId ? [selectedClipId] : undefined,
        title: sampleTitle,
        subtitle: sampleSubtitle,
        price: samplePrice,
        sample_duration: 6.0,
        music_track: selectedTrack?.filename || 'random',
        quality: previewQuality,
        spec,
      });
      setPreviewModalUrl(res.preview_url);
      push(`Rendered ${res.quality} preview (${res.music_used})`, 'success');
    } catch (err: any) {
      push(err?.message || 'Preview render failed', 'error');
    } finally {
      setRenderingPreview(false);
    }
  };

  const selectedTrack = useMemo(
    () => tracks.find((t) => t.id === selectedTrackId) || null,
    [tracks, selectedTrackId]
  );

  const selectedClip = useMemo(
    () => productClips.find((c) => c.id === selectedClipId) || productClips[0] || null,
    [productClips, selectedClipId]
  );

  const segmentBoundaries = useMemo(
    () => (planPreview?.segments?.length ? planPreview.segments.map((s) => s.start) : [0]),
    [planPreview?.segments]
  );

  const activeBackdropClip = useMemo(() => {
    if (planPreview?.segments?.length && productClips.length > 0) {
      const seg = planPreview.segments.find((s) => currentTime >= s.start && currentTime <= s.end);
      if (seg?.clip_id) {
        const matched = productClips.find((c) => c.id === seg.clip_id);
        if (matched) return matched;
      }
    }
    return selectedClip;
  }, [planPreview?.segments, currentTime, productClips, selectedClip]);

  const handleDuplicateSelected = useCallback(() => {
    if (!selectedLayer || !spec) return;
    if (selectedLayer.kind === 'text') {
      const src = spec.text_layers[selectedLayer.index];
      if (!src) return;
      const nextIdx = spec.text_layers.length;
      updateSpec((prev) => ({
        ...prev,
        text_layers: [
          ...prev.text_layers,
          { ...src, id: `txt_${Date.now()}`, name: `${src.name}_copy`, position_y: Math.min(1700, src.position_y + 90) },
        ],
      }));
      setSelectedLayer({ kind: 'text', index: nextIdx });
    } else {
      const src = spec.graphics[selectedLayer.index];
      if (!src) return;
      const nextIdx = spec.graphics.length;
      updateSpec((prev) => ({
        ...prev,
        graphics: [
          ...prev.graphics,
          { ...src, id: `gfx_${Date.now()}`, name: `${src.name}_copy`, y: typeof src.y === 'number' ? Math.min(1700, src.y + 80) : 320 },
        ],
      }));
      setSelectedLayer({ kind: 'graphic', index: nextIdx });
    }
  }, [selectedLayer, spec, updateSpec]);

  const handleDeleteSelected = useCallback(() => {
    if (!selectedLayer || !spec) return;
    if (selectedLayer.kind === 'text') {
      if (spec.text_layers[selectedLayer.index]?.locked) return;
      updateSpec((prev) => ({
        ...prev,
        text_layers: prev.text_layers.filter((_, i) => i !== selectedLayer.index),
      }));
    } else {
      updateSpec((prev) => ({
        ...prev,
        graphics: prev.graphics.filter((_, i) => i !== selectedLayer.index),
      }));
    }
    setSelectedLayer(null);
  }, [selectedLayer, spec, updateSpec]);

  const currentSummary = styles.find((s) => s.id === selectedId);

  return (
    <div className="flex flex-col gap-2 lg:h-[calc(100vh-6.75rem)] lg:overflow-hidden">
      <ToastContainer toasts={toasts} onDismiss={dismiss} />

      {/* CapCut Studio Top Header Bar */}
      <div className="flex flex-col xl:flex-row xl:items-center justify-between gap-2 shrink-0">
        <div className="flex items-center gap-2 min-w-0">
          <h1 className="text-base font-bold tracking-tight truncate">Style Studio</h1>
          {spec && <Badge variant="neutral">{spec.name}</Badge>}
          {dirty && <Badge variant="warning">Unsaved</Badge>}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <Button size="sm" variant="secondary" onClick={undo} disabled={!canUndo} title="Undo (Ctrl+Z)">
            <Undo2 className="w-3.5 h-3.5" />
          </Button>
          <Button size="sm" variant="secondary" onClick={redo} disabled={!canRedo} title="Redo (Ctrl+Y)">
            <Redo2 className="w-3.5 h-3.5" />
          </Button>

          {spec && (
            <>
              {!currentSummary?.is_custom && (
                <Button size="sm" variant="secondary" onClick={handleReset} title="Restore built-in factory default">
                  <RotateCcw className="w-3.5 h-3.5" /> Reset
                </Button>
              )}
              <a href={`/api/styles/${spec.id}/export`} download={`${spec.id}.style.json`}>
                <Button size="sm" variant="secondary" type="button">
                  <Download className="w-3.5 h-3.5" /> Export
                </Button>
              </a>
              <Button size="sm" variant="secondary" onClick={handleSetDefault}>
                <Check className="w-3.5 h-3.5" /> Default
              </Button>
              <Button size="sm" variant="secondary" onClick={handleSave} disabled={saving}>
                {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
                Save
              </Button>
              <select
                value={previewQuality}
                onChange={(e) => setPreviewQuality(e.target.value as any)}
                className="h-8 px-2 text-xs rounded-control hairline-border bg-white dark:bg-[#0A0A0A]"
              >
                <option value="draft">Draft 540p</option>
                <option value="full">Full 1080p</option>
              </select>
              <Button size="sm" onClick={handleRenderPreview} disabled={renderingPreview}>
                {renderingPreview ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
                Render MP4
              </Button>
            </>
          )}
        </div>
      </div>

      {/* Recoverable Local Draft Banner */}
      {recoverableDraft && spec && (
        <div className="p-1.5 px-2.5 rounded-control bg-amber-500/15 border border-amber-500/40 text-xs flex items-center justify-between shrink-0">
          <span>Found an unsaved local draft for <strong>{spec.name}</strong> from your last session.</span>
          <div className="flex gap-2">
            <Button
              size="sm"
              onClick={() => {
                updateSpec(() => recoverableDraft);
                setRecoverableDraft(null);
              }}
            >
              Restore
            </Button>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                discardRecoveredDraft(spec.id);
                setRecoverableDraft(null);
              }}
            >
              Discard
            </Button>
          </div>
        </div>
      )}

      {/* Sample Simulation Context Controls */}
      <div className="grid grid-cols-2 lg:grid-cols-7 gap-1.5 text-xs shrink-0">
        <select
          value={selectedProductId ?? ''}
          onChange={(e) => setSelectedProductId(e.target.value ? Number(e.target.value) : null)}
          className="h-7 px-2 rounded-control hairline-border bg-white dark:bg-[#0A0A0A] truncate"
        >
          <option value="">Product...</option>
          {products.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>

        <select
          value={selectedClipId ?? ''}
          onChange={(e) => setSelectedClipId(e.target.value ? Number(e.target.value) : null)}
          className="h-7 px-2 rounded-control hairline-border bg-white dark:bg-[#0A0A0A] truncate"
        >
          <option value="">Clip ({productClips.length})...</option>
          {productClips.map((c) => (
            <option key={c.id} value={c.id}>
              {c.filename}
            </option>
          ))}
        </select>

        <div className="col-span-2 flex items-center gap-1 min-w-0">
          <select
            value={selectedTrackId ?? ''}
            onChange={(e) => {
              const nextId = e.target.value ? Number(e.target.value) : null;
              setSelectedTrackId(nextId);
              setCurrentTime(0);
              if (nextId && autoBeatSync && spec) {
                updateSpec((prev) => ({
                  ...prev,
                  cut_logic: {
                    ...prev.cut_logic,
                    mode: 'beat_synced',
                    beats_per_cut: null,
                  },
                }));
              }
            }}
            className="flex-1 min-w-0 h-7 px-2 rounded-lg hairline-border bg-neutral-100/80 dark:bg-[#19191F] truncate"
          >
            <option value="">Music ({tracks.length})...</option>
            {tracks.map((t) => (
              <option key={t.id} value={t.id}>
                {t.title} ({Math.round(t.bpm)} BPM) {t.safe_to_use ? '(Safe)' : '(Caution)'}
              </option>
            ))}
          </select>

          <input
            ref={musicUploadRef}
            type="file"
            accept=".mp3,.wav,.m4a,.aac,.ogg,.flac,audio/*"
            className="hidden"
            onChange={handleQuickMusicUpload}
          />
          <button
            type="button"
            disabled={uploadingMusic}
            onClick={() => musicUploadRef.current?.click()}
            title="Upload any MP3 / WAV / M4A and auto-sync cuts to its beat"
            className="h-7 px-2 rounded-control hairline-border bg-white dark:bg-[#0A0A0A] hover:bg-black/5 dark:hover:bg-white/10 inline-flex items-center gap-1 shrink-0 text-[11px] font-medium"
          >
            {uploadingMusic ? <Loader2 className="w-3 h-3 animate-spin" /> : <Upload className="w-3 h-3" />}
            <span>Audio</span>
          </button>

          <button
            type="button"
            disabled={syncingBeats}
            onClick={() => handleAutoSyncToBeat()}
            title="Auto-detect BPM & beat drops and sync cuts on the beat"
            className={`h-7 px-2 rounded-control border inline-flex items-center gap-1 shrink-0 text-[11px] font-semibold transition-colors ${
              autoBeatSync && spec?.cut_logic.mode !== 'fixed'
                ? 'bg-amber-500/20 border-amber-400/60 text-amber-300'
                : 'hairline-border bg-white dark:bg-[#0A0A0A] text-neutral-400 hover:text-amber-300'
            }`}
          >
            {syncingBeats ? <Loader2 className="w-3 h-3 animate-spin" /> : <Zap className="w-3 h-3" />}
            <span>Auto Sync</span>
          </button>
        </div>

        <Input className="h-7 py-0.5 text-xs" value={sampleTitle} onChange={(e) => setSampleTitle(e.target.value)} placeholder="{title}" />
        <div className="flex items-center gap-1 min-w-0">
          <Input className="h-7 py-0.5 text-xs flex-1 min-w-0" value={sampleSubtitle} onChange={(e) => setSampleSubtitle(e.target.value)} placeholder="{subtitle} (AI SEO Hook)" />
          <button
            type="button"
            disabled={!selectedProductId || generatingSeo}
            onClick={() => selectedProductId && generateSeoSubtitle(selectedProductId, [sampleSubtitle])}
            title="Generate AI SEO research hook subtitle for selected product"
            className="h-7 px-1.5 rounded-control border border-indigo-400/40 bg-indigo-500/15 text-indigo-300 hover:bg-indigo-500/25 inline-flex items-center gap-1 shrink-0 text-[10px] font-semibold disabled:opacity-40"
          >
            {generatingSeo ? <Loader2 className="w-3 h-3 animate-spin" /> : <Sparkles className="w-3 h-3" />}
            <span>AI</span>
          </button>
        </div>
        <Input className="h-7 py-0.5 text-xs" value={samplePrice} onChange={(e) => setSamplePrice(e.target.value)} placeholder="{price}" />
      </div>

      {/* Mobile Workspace Mode Switcher (phone & tablet < lg) */}
      <div className="flex lg:hidden items-center justify-between p-1 bg-neutral-100 dark:bg-neutral-900 border hairline-border rounded-control shrink-0 gap-1">
        <button
          type="button"
          onClick={() => setMobileStudioTab('canvas')}
          className={cn(
            'flex-1 py-1.5 text-xs font-semibold rounded-sm transition-all flex items-center justify-center gap-1.5',
            mobileStudioTab === 'canvas'
              ? 'bg-white dark:bg-black text-black dark:text-white shadow-sm'
              : 'text-neutral-500 hover:text-black dark:hover:text-white'
          )}
        >
          <Play className="w-3.5 h-3.5" />
          <span>Preview</span>
        </button>
        <button
          type="button"
          onClick={() => setMobileStudioTab('drawer')}
          className={cn(
            'flex-1 py-1.5 text-xs font-semibold rounded-sm transition-all flex items-center justify-center gap-1.5',
            mobileStudioTab === 'drawer'
              ? 'bg-white dark:bg-black text-black dark:text-white shadow-sm'
              : 'text-neutral-500 hover:text-black dark:hover:text-white'
          )}
        >
          <Sparkles className="w-3.5 h-3.5" />
          <span>Templates</span>
        </button>
        <button
          type="button"
          onClick={() => setMobileStudioTab('inspector')}
          className={cn(
            'flex-1 py-1.5 text-xs font-semibold rounded-sm transition-all flex items-center justify-center gap-1.5',
            mobileStudioTab === 'inspector'
              ? 'bg-white dark:bg-black text-black dark:text-white shadow-sm'
              : 'text-neutral-500 hover:text-black dark:hover:text-white'
          )}
        >
          <Sliders className="w-3.5 h-3.5" />
          <span>Inspector</span>
        </button>
      </div>

      {/* 3-Column CapCut Workspace (Tabs on mobile, 3 columns on desktop) */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-2.5 lg:flex-1 lg:min-h-0">
        <div className={cn('lg:col-span-3 lg:h-full lg:min-h-0', mobileStudioTab !== 'drawer' && 'hidden lg:block')}>
          <CapCutDrawer
            spec={spec}
            styles={styles}
            selectedStyleId={selectedId}
            selectedLayer={selectedLayer}
            availableAssets={assets}
            onSelectStyle={selectStyle}
            onDuplicateStyle={handleDuplicate}
            onDeleteStyle={handleDelete}
            onToggleFavorite={handleToggleFavorite}
            onOpenImport={() => setImportOpen(true)}
            onCreateNew={() => setCreateOpen(true)}
            onSelectLayer={setSelectedLayer}
            onUpdateSpec={updateSpec}
            onAssetUploaded={refreshAssets}
            onNotify={push}
          />
        </div>

        <div className={cn('lg:col-span-5 lg:h-full lg:min-h-0 flex flex-col', mobileStudioTab !== 'canvas' && 'hidden lg:flex')}>
          {spec ? (
            <CanvasStage
              spec={spec}
              layoutLayers={layoutLayers}
              selected={selectedLayer}
              onSelect={setSelectedLayer}
              onUpdateSpec={updateSpec}
              currentTime={currentTime}
              totalDuration={Math.max(1, planPreview?.total_duration || 12)}
              isPlaying={isPlaying}
              loop={loop}
              onTogglePlay={() => setIsPlaying((p) => !p)}
              onSeek={setCurrentTime}
              onToggleLoop={() => setLoop((l) => !l)}
              onDuplicateSelected={handleDuplicateSelected}
              onDeleteSelected={handleDeleteSelected}
              segmentBoundaries={segmentBoundaries}
              clipsPool={productClips}
              segments={planPreview?.segments || []}
              musicMuted={musicMuted}
              onToggleMusicMute={() => setMusicMuted((m) => !m)}
              clipMuted={clipMuted}
              onToggleClipMute={() => setClipMuted((m) => !m)}
              backdropClipUrl={activeBackdropClip?.stream_url || null}
              backdropThumbUrl={activeBackdropClip?.thumbnail_url || null}
              availableFonts={fonts}
              availableAssets={assets}
              sampleTexts={{
                title: sampleTitle,
                subtitle: sampleSubtitle,
                product: sampleTitle,
                price: samplePrice,
              }}
            />
          ) : (
            <div className="h-full min-h-[260px] flex flex-col items-center justify-center rounded-card hairline-border text-neutral-500">
              <Sparkles className="w-8 h-8 mb-2 opacity-50" />
              Select a template on the left to open Style Studio
            </div>
          )}
        </div>

        <div className={cn('lg:col-span-4 lg:h-full lg:min-h-0', mobileStudioTab !== 'inspector' && 'hidden lg:block')}>
          {spec && (
            <InspectorPanel
              spec={spec}
              selected={selectedLayer}
              onUpdateSpec={updateSpec}
              availableFonts={fonts}
              availableAssets={assets}
              requestedTab={inspectorTabRequest}
              beatMarkers={planPreview?.beat_markers || []}
              currentBpm={planPreview?.bpm}
              autoBeatSync={autoBeatSync && spec.cut_logic.mode !== 'fixed'}
              onAutoSyncBeats={() => handleAutoSyncToBeat()}
              musicTracks={tracks}
              onPreviewTrackSelect={(tid) => {
                setSelectedTrackId(tid);
                setCurrentTime(0);
              }}
            />
          )}
        </div>
      </div>

      {/* Full-Width Bottom Multi-Track CapCut Timeline */}
      {spec && (
        <TimelineStrip
          plan={planPreview}
          spec={spec}
          track={selectedTrack}
          currentTime={currentTime}
          isPlaying={isPlaying}
          loop={loop}
          musicMuted={musicMuted}
          selected={selectedLayer}
          onSelect={setSelectedLayer}
          onUpdateSpec={updateSpec}
          onSeek={setCurrentTime}
          onPlayingChange={setIsPlaying}
          onOpenCutsTab={() => setInspectorTabRequest({ tab: 'cuts', nonce: Date.now() })}
          onAutoSyncBeats={() => handleAutoSyncToBeat()}
          onError={handleTimelineError}
        />
      )}

      {/* Modals */}
      <ImportDialog
        open={importOpen}
        onClose={() => setImportOpen(false)}
        onImported={(id) => {
          push('Style template imported!', 'success');
          loadStylesCatalog(id);
        }}
      />

      <Modal open={createOpen} onClose={() => setCreateOpen(false)} title="Create Custom Style">
        <form onSubmit={handleCreateNew} className="space-y-3 text-xs">
          <div>
            <label className="block font-medium mb-1">Style Name</label>
            <Input
              value={newStyleName}
              onChange={(e) => setNewStyleName(e.target.value)}
              placeholder="e.g. Viral Skincare Clean"
              required
            />
          </div>
          <p className="text-neutral-500">
            Clones settings from <strong>{spec?.name || 'Punchy Zoom'}</strong> into <code>data/styles/</code>.
          </p>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="secondary" size="sm" onClick={() => setCreateOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" size="sm" disabled={creatingStyle}>
              {creatingStyle ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : 'Create Style'}
            </Button>
          </div>
        </form>
      </Modal>

      <Modal open={!!previewModalUrl} onClose={() => setPreviewModalUrl(null)} title="Rendered FFmpeg Preview">
        {previewModalUrl && (
          <div className="space-y-3">
            <div className="aspect-[9/16] max-h-[70vh] mx-auto bg-black rounded-card overflow-hidden">
              <video src={previewModalUrl} controls autoPlay loop className="w-full h-full object-contain" />
            </div>
            <div className="flex justify-end">
              <a href={previewModalUrl} download>
                <Button size="sm" variant="secondary">
                  <Download className="w-3.5 h-3.5" /> Download Preview MP4
                </Button>
              </a>
            </div>
          </div>
        )}
      </Modal>

      <ConfirmDialog
        open={Boolean(pendingSwitchStyleId)}
        onClose={() => setPendingSwitchStyleId(null)}
        onConfirm={() => {
          const nextId = pendingSwitchStyleId;
          setPendingSwitchStyleId(null);
          if (nextId) applySelectStyle(nextId);
        }}
        title="Discard Unsaved Edits?"
        description="You have unsaved edits on the current style. Switch styles anyway?"
        confirmLabel="Switch Style"
        variant="danger"
      />

      <ConfirmDialog
        open={confirmResetOpen}
        onClose={() => !dialogBusy && setConfirmResetOpen(false)}
        onConfirm={confirmAndReset}
        title="Restore Factory Defaults"
        description={`Restore "${spec?.name || 'style'}" back to factory defaults?`}
        confirmLabel="Restore Defaults"
        variant="danger"
        loading={dialogBusy}
      />

      <ConfirmDialog
        open={Boolean(confirmDeleteStyleId)}
        onClose={() => !dialogBusy && setConfirmDeleteStyleId(null)}
        onConfirm={confirmAndDeleteStyle}
        title="Delete Custom Style"
        description={`Delete custom style "${confirmDeleteStyleId || ''}"?`}
        confirmLabel="Delete Style"
        variant="danger"
        loading={dialogBusy}
      />
    </div>
  );
};

export const StyleStudioPage = StyleStudio;
