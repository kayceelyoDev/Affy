import React, { useRef, useState } from 'react';
import {
  Film,
  Layers,
  Loader2,
  Plus,
  Sparkles,
  Sticker,
  Type,
  Upload,
} from 'lucide-react';
import { api } from '../api/client';
import { Button, Card } from '../components/ui';
import { SelectedLayerRef } from './CanvasStage';
import { LayerPanel } from './LayerPanel';
import { StyleList } from './StyleList';
import {
  CAPCUT_LOOK_PRESETS,
  CAPCUT_TEXT_PRESETS,
  CapCutLookPreset,
  CapCutTextPreset,
} from './capcutPresets';
import { StyleSpec, StyleSummary, ffmpegColorToCss } from './types';

export type DrawerTab = 'templates' | 'text' | 'stickers' | 'effects' | 'layers';

interface CapCutDrawerProps {
  spec: StyleSpec | null;
  styles: StyleSummary[];
  selectedStyleId: string | null;
  selectedLayer: SelectedLayerRef;
  availableAssets: Array<{ id: string; label: string; url: string }>;
  onSelectStyle: (id: string) => void;
  onDuplicateStyle: (id: string) => void;
  onDeleteStyle: (id: string) => void;
  onToggleFavorite: (style: StyleSummary) => void;
  onOpenImport: () => void;
  onCreateNew: () => void;
  onSelectLayer: (ref: SelectedLayerRef) => void;
  onUpdateSpec: (updater: (prev: StyleSpec) => StyleSpec, recordHistory?: boolean) => void;
  onAssetUploaded: () => void;
  onNotify: (msg: string, tone?: 'info' | 'success' | 'error') => void;
}

const TRANSITION_PRESETS = [
  { type: 'dissolve', label: 'Cross Dissolve' },
  { type: 'smoothleft', label: 'Pull Left' },
  { type: 'smoothright', label: 'Pull Right' },
  { type: 'smoothup', label: 'Pull Up' },
  { type: 'wipeleft', label: 'Wipe Left' },
  { type: 'zoomin', label: 'Zoom In' },
  { type: 'circleopen', label: 'Circle Open' },
  { type: 'fade', label: 'Smooth Fade' },
];

export const CapCutDrawer: React.FC<CapCutDrawerProps> = ({
  spec,
  styles,
  selectedStyleId,
  selectedLayer,
  availableAssets,
  onSelectStyle,
  onDuplicateStyle,
  onDeleteStyle,
  onToggleFavorite,
  onOpenImport,
  onCreateNew,
  onSelectLayer,
  onUpdateSpec,
  onAssetUploaded,
  onNotify,
}) => {
  const [tab, setTab] = useState<DrawerTab>('templates');
  const [uploading, setUploading] = useState(false);
  const uploadRef = useRef<HTMLInputElement | null>(null);

  const layerCount = spec ? spec.text_layers.length + (spec.graphics?.length || 0) : 0;

  const applyOrAddTextPreset = (preset: CapCutTextPreset, forceNew = false) => {
    if (!spec) return;
    if (!forceNew && selectedLayer?.kind === 'text' && spec.text_layers[selectedLayer.index]) {
      const idx = selectedLayer.index;
      onUpdateSpec((prev) => {
        const next = [...prev.text_layers];
        next[idx] = { ...next[idx], ...preset.style };
        return { ...prev, text_layers: next };
      });
      onNotify(`Applied "${preset.label}" to layer`, 'success');
      return;
    }

    const posMap: Record<string, number> = {
      Hook: 240,
      Viral: 240,
      CTA: 1410,
      Promo: 1180,
      Trust: 1260,
    };
    const nextIdx = spec.text_layers.length;
    onUpdateSpec((prev) => ({
      ...prev,
      text_layers: [
        ...prev.text_layers,
        {
          id: `txt_${Date.now()}`,
          name: preset.tag.toLowerCase(),
          text: preset.defaultText,
          ...preset.style,
          x: 'center',
          position_y: posMap[preset.tag] ?? 860,
          max_size: preset.tag === 'Hook' || preset.tag === 'Viral' ? 94 : 48,
          min_size: 28,
          width_ratio: 0.82,
          align: 'center',
          start: 0,
          end: null,
          visible: true,
          locked: false,
        },
      ],
    }));
    onSelectLayer({ kind: 'text', index: nextIdx });
    onNotify(`Added "${preset.label}" text layer`, 'success');
  };

  const addQuickTextRole = (role: 'title' | 'subtitle' | 'cta') => {
    if (!spec) return;
    const presetId = role === 'title' ? 'hormozi_yellow' : role === 'cta' ? 'tiktok_pill_cta' : 'clean_minimal';
    const preset = CAPCUT_TEXT_PRESETS.find((p) => p.id === presetId) || CAPCUT_TEXT_PRESETS[0];
    const nextIdx = spec.text_layers.length;
    onUpdateSpec((prev) => ({
      ...prev,
      text_layers: [
        ...prev.text_layers,
        {
          id: `txt_${Date.now()}`,
          name: role,
          text: role === 'title' ? '{title}' : role === 'cta' ? 'CHECK YELLOW BASKET!' : '{subtitle}',
          ...preset.style,
          x: 'center',
          position_y: role === 'title' ? 230 : role === 'cta' ? 1420 : 1220,
          max_size: role === 'title' ? 96 : 46,
          min_size: 28,
          width_ratio: 0.82,
          align: 'center',
          start: 0,
          end: null,
          visible: true,
          locked: false,
        },
      ],
    }));
    onSelectLayer({ kind: 'text', index: nextIdx });
  };

  const addStickerToCanvas = (asset: { id: string; label: string }) => {
    if (!spec) return;
    const nextIdx = (spec.graphics || []).length;
    onUpdateSpec((prev) => ({
      ...prev,
      graphics: [
        ...(prev.graphics || []),
        {
          id: `gfx_${Date.now()}`,
          name: asset.label,
          asset_path: asset.id,
          x: 780,
          y: 220,
          width: 210,
          opacity: 0.96,
          start_time: 0,
          end_time: 20,
          animation: 'pop',
          visible: true,
        },
      ],
    }));
    onSelectLayer({ kind: 'graphic', index: nextIdx });
    onNotify(`Added "${asset.label}" sticker`, 'success');
  };

  const handleStickerUpload = async (file: File) => {
    setUploading(true);
    try {
      const fd = new FormData();
      fd.append('file', file);
      const res = await api.post('/api/styles/assets/upload', fd);
      onAssetUploaded();
      if (res?.id && res.kind === 'image' && spec) {
        addStickerToCanvas({ id: res.id, label: file.name.replace(/\.[^.]+$/, '') });
      }
    } catch (err: any) {
      onNotify(err?.message || 'Sticker upload failed', 'error');
    } finally {
      setUploading(false);
    }
  };

  const applyLookPreset = (preset: CapCutLookPreset) => {
    if (!spec) return;
    onUpdateSpec((prev) => ({
      ...prev,
      color_grade: { ...prev.color_grade, ...preset.color_grade },
      motion: { ...prev.motion, ...preset.motion },
    }));
    onNotify(`Applied "${preset.label}" look`, 'success');
  };

  const navItems: Array<{ id: DrawerTab; label: string; icon: React.ReactNode }> = [
    { id: 'templates', label: `Styles`, icon: <Film className="w-3.5 h-3.5" /> },
    { id: 'text', label: 'Text', icon: <Type className="w-3.5 h-3.5" /> },
    { id: 'stickers', label: 'Stickers', icon: <Sticker className="w-3.5 h-3.5" /> },
    { id: 'effects', label: 'Effects', icon: <Sparkles className="w-3.5 h-3.5" /> },
    { id: 'layers', label: `${layerCount}`, icon: <Layers className="w-3.5 h-3.5" /> },
  ];

  return (
    <Card className="p-2 flex flex-col gap-2 h-[420px] lg:h-full lg:min-h-0 overflow-hidden">
      {/* CapCut Horizontal Icon Dock Bar */}
      <div className="grid grid-cols-5 gap-1 p-1 rounded-control bg-black/[0.04] dark:bg-white/[0.05] hairline-border shrink-0">
        {navItems.map((item) => {
          const active = tab === item.id;
          const disabled = item.id !== 'templates' && !spec;
          return (
            <button
              key={item.id}
              type="button"
              disabled={disabled}
              onClick={() => setTab(item.id)}
              className={`py-1.5 px-1 rounded flex flex-col items-center justify-center gap-0.5 text-[10px] font-medium cursor-pointer transition-colors disabled:opacity-35 ${
                active
                  ? 'bg-indigo-600 text-white shadow-sm'
                  : 'text-neutral-500 hover:text-current hover:bg-black/5 dark:hover:bg-white/5'
              }`}
            >
              {item.icon}
              <span className="truncate max-w-full">{item.label}</span>
            </button>
          );
        })}
      </div>

      {/* Tab Body */}
      <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
        {tab === 'templates' && (
          <div className="flex-1 min-h-0 [&>*]:border-0 [&>*]:shadow-none [&>*]:p-0 [&>*]:h-full [&>*]:bg-transparent">
            <StyleList
              styles={styles}
              selectedId={selectedStyleId}
              onSelect={onSelectStyle}
              onDuplicate={onDuplicateStyle}
              onDelete={onDeleteStyle}
              onToggleFavorite={onToggleFavorite}
              onOpenImport={onOpenImport}
              onCreateNew={onCreateNew}
            />
          </div>
        )}

        {tab === 'text' && spec && (
          <div className="flex-1 min-h-0 overflow-y-auto space-y-2.5 pr-1">
            <div>
              <div className="text-[10px] font-semibold uppercase tracking-wider text-neutral-500 mb-1.5">
                Quick Add Layer
              </div>
              <div className="grid grid-cols-3 gap-1.5">
                <Button size="sm" variant="secondary" className="text-[11px] px-2 h-7" onClick={() => addQuickTextRole('title')}>
                  + Hook
                </Button>
                <Button size="sm" variant="secondary" className="text-[11px] px-2 h-7" onClick={() => addQuickTextRole('subtitle')}>
                  + Sub
                </Button>
                <Button size="sm" variant="secondary" className="text-[11px] px-2 h-7" onClick={() => addQuickTextRole('cta')}>
                  + Basket
                </Button>
              </div>
            </div>

            <div>
              <div className="flex items-center justify-between text-[10px] font-semibold uppercase tracking-wider text-neutral-500 mb-1.5">
                <span>Word-Art Styles</span>
                <span className="font-normal normal-case text-neutral-400">
                  {selectedLayer?.kind === 'text' ? 'Click applies to selected' : 'Click to add'}
                </span>
              </div>
              <div className="grid grid-cols-2 gap-1.5">
                {CAPCUT_TEXT_PRESETS.map((preset) => {
                  const fam = preset.style.font_file.split('/').pop()?.replace(/\.[^.]+$/, '') || 'sans-serif';
                  const textCss = ffmpegColorToCss(preset.style.color, '#FFFFFF');
                  const strokeCss = ffmpegColorToCss(preset.style.stroke_color, '#000000');
                  const boxCss = ffmpegColorToCss(preset.style.box_color, 'rgba(0,0,0,0.65)');
                  return (
                    <div
                      key={preset.id}
                      onClick={() => applyOrAddTextPreset(preset, false)}
                      className="group relative p-2 rounded-control hairline-border bg-neutral-950/90 text-center cursor-pointer hover:border-indigo-500/70 transition-all flex flex-col justify-between min-h-[70px]"
                    >
                      <div className="flex items-center justify-between text-[9px] text-neutral-400 mb-1">
                        <span className="px-1 py-0.2 rounded bg-white/10 text-neutral-300">{preset.tag}</span>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            applyOrAddTextPreset(preset, true);
                          }}
                          className="p-0.5 rounded bg-indigo-600/80 text-white opacity-0 group-hover:opacity-100 transition-opacity cursor-pointer"
                          title="Insert as new text layer"
                        >
                          <Plus className="w-2.5 h-2.5" />
                        </button>
                      </div>
                      <div className="flex items-center justify-center py-0.5 overflow-hidden">
                        <span
                          style={{
                            fontFamily: `"${fam}", sans-serif`,
                            color: textCss,
                            WebkitTextStroke: preset.style.stroke_width
                              ? `${Math.min(1.5, preset.style.stroke_width * 0.25)}px ${strokeCss}`
                              : undefined,
                            backgroundColor: preset.style.box ? boxCss : 'transparent',
                            padding: preset.style.box ? '2px 7px' : 0,
                            borderRadius: preset.style.box ? 6 : 0,
                          }}
                          className="text-xs font-extrabold tracking-wide truncate"
                        >
                          {preset.label}
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        )}

        {tab === 'stickers' && spec && (
          <div className="flex-1 min-h-0 overflow-y-auto space-y-2.5 pr-1">
            <div className="flex items-center justify-between">
              <span className="text-[10px] font-semibold uppercase tracking-wider text-neutral-500">
                Badges & Overlays ({availableAssets.length})
              </span>
              <Button
                size="sm"
                variant="secondary"
                className="h-7 text-[11px] px-2"
                disabled={uploading}
                onClick={() => uploadRef.current?.click()}
              >
                {uploading ? <Loader2 className="w-3 h-3 animate-spin" /> : <Upload className="w-3 h-3" />}
                Upload PNG
              </Button>
              <input
                ref={uploadRef}
                type="file"
                accept=".png,.jpg,.jpeg,.webp"
                className="hidden"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) handleStickerUpload(f);
                  e.target.value = '';
                }}
              />
            </div>

            <div className="grid grid-cols-2 gap-1.5">
              {availableAssets.map((a) => (
                <button
                  key={a.id}
                  type="button"
                  onClick={() => addStickerToCanvas(a)}
                  className="p-2 rounded-control hairline-border bg-black/[0.04] dark:bg-white/[0.03] hover:border-cyan-500/70 flex flex-col items-center gap-1.5 text-center cursor-pointer transition-all"
                >
                  <div className="w-full h-12 rounded bg-neutral-900/90 flex items-center justify-center p-1 overflow-hidden">
                    <img src={a.url} alt={a.label} className="max-h-full max-w-full object-contain" />
                  </div>
                  <span className="text-[10px] font-medium truncate w-full">{a.label}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        {tab === 'effects' && spec && (
          <div className="flex-1 min-h-0 overflow-y-auto space-y-3 pr-1">
            <div>
              <div className="text-[10px] font-semibold uppercase tracking-wider text-neutral-500 mb-1.5">
                Canvas Split Layout
              </div>
              <div className="grid grid-cols-3 gap-1.5">
                {[
                  { id: 'full', label: '9:16 Full' },
                  { id: 'split_v', label: 'Top/Bot' },
                  { id: 'split_h', label: 'Side/Side' },
                ].map((ly) => (
                  <button
                    key={ly.id}
                    type="button"
                    onClick={() =>
                      onUpdateSpec((prev) => ({ ...prev, layout: { ...prev.layout, type: ly.id as any } }))
                    }
                    className={`py-1.5 px-1.5 rounded-control hairline-border text-[11px] font-medium cursor-pointer transition-colors ${
                      spec.layout.type === ly.id
                        ? 'bg-indigo-600 text-white border-indigo-500'
                        : 'hover:bg-black/5 dark:hover:bg-white/5 text-neutral-500'
                    }`}
                  >
                    {ly.label}
                  </button>
                ))}
              </div>
            </div>

            <div>
              <div className="text-[10px] font-semibold uppercase tracking-wider text-neutral-500 mb-1.5">
                1-Click Color LUT + Motion
              </div>
              <div className="grid grid-cols-2 gap-1.5">
                {CAPCUT_LOOK_PRESETS.map((p) => {
                  const isActive = spec.motion.type === p.motion.type && Math.abs((spec.color_grade.contrast ?? 1) - (p.color_grade.contrast ?? 1)) < 0.02;
                  return (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => applyLookPreset(p)}
                      className={`p-1.5 rounded-control hairline-border text-left cursor-pointer transition-all ${
                        isActive ? 'ring-2 ring-indigo-500 border-indigo-500' : 'hover:border-indigo-400/60'
                      }`}
                    >
                      <div style={{ background: p.previewGradient }} className="h-8 rounded-sm mb-1.5" />
                      <div className="text-[11px] font-semibold truncate">{p.label}</div>
                      <div className="text-[9px] text-neutral-500 truncate">{p.subtitle}</div>
                    </button>
                  );
                })}
              </div>
            </div>

            <div>
              <div className="text-[10px] font-semibold uppercase tracking-wider text-neutral-500 mb-1.5">
                Quick Cut Transition
              </div>
              <div className="grid grid-cols-2 gap-1">
                {TRANSITION_PRESETS.map((tr) => {
                  const active = spec.transitions.enabled && spec.transitions.transitions[0]?.type === tr.type;
                  return (
                    <button
                      key={tr.type}
                      type="button"
                      onClick={() =>
                        onUpdateSpec((prev) => ({
                          ...prev,
                          transitions: {
                            enabled: true,
                            mode: 'xfade',
                            transitions: [{ type: tr.type, duration: 0.25, weight: 2 }],
                          },
                        }))
                      }
                      className={`py-1 px-1.5 rounded-control hairline-border text-[10px] font-medium cursor-pointer truncate ${
                        active ? 'bg-indigo-600 text-white border-indigo-500' : 'text-neutral-500 hover:text-current'
                      }`}
                    >
                      {tr.label}
                    </button>
                  );
                })}
              </div>
            </div>
          </div>
        )}

        {tab === 'layers' && spec && (
          <div className="flex-1 min-h-0 [&>*]:border-0 [&>*]:shadow-none [&>*]:p-0 [&>*]:h-full [&>*]:bg-transparent">
            <LayerPanel
              spec={spec}
              selected={selectedLayer}
              onSelect={onSelectLayer}
              onUpdateSpec={onUpdateSpec}
              availableAssets={availableAssets}
            />
          </div>
        )}
      </div>
    </Card>
  );
};
