import React from 'react';
import {
  ArrowDown,
  ArrowUp,
  Copy,
  Eye,
  EyeOff,
  ImagePlus,
  Lock,
  Trash2,
  Type,
  Unlock,
} from 'lucide-react';
import { Button, Card } from '../components/ui';
import { SelectedLayerRef } from './CanvasStage';
import { StyleSpec } from './types';

interface LayerPanelProps {
  spec: StyleSpec;
  selected: SelectedLayerRef;
  onSelect: (ref: SelectedLayerRef) => void;
  onUpdateSpec: (updater: (prev: StyleSpec) => StyleSpec) => void;
  availableAssets: Array<{ id: string; url: string; label: string }>;
}

export const LayerPanel: React.FC<LayerPanelProps> = ({
  spec,
  selected,
  onSelect,
  onUpdateSpec,
  availableAssets,
}) => {
  const addTextLayer = (preset: 'title' | 'subtitle' | 'cta') => {
    onUpdateSpec((prev) => ({
      ...prev,
      text_layers: [
        ...prev.text_layers,
        {
          id: `txt_${Date.now()}`,
          name: preset,
          text: preset === 'title' ? '{title}' : preset === 'cta' ? 'CHECK YELLOW BASKET!' : '{subtitle}',
          font_file: preset === 'cta' ? 'fonts/Poppins-Bold.ttf' : 'fonts/Montserrat-Black.ttf',
          color: preset === 'cta' ? '#111827' : '#FFFFFF',
          stroke_color: '#000000',
          stroke_width: preset === 'cta' ? 0 : 5,
          x: 'center',
          position_y: preset === 'title' ? 240 : preset === 'cta' ? 1400 : 1220,
          max_size: preset === 'title' ? 92 : 44,
          min_size: 28,
          width_ratio: 0.8,
          align: 'center',
          case: 'upper',
          box: preset === 'cta',
          box_color: '#FACC15@0.95',
          box_border_w: 16,
          animation: preset === 'cta' ? 'pulse' : 'pop',
          shadow_color: 'black@0.8',
          shadow_x: 3,
          shadow_y: 4,
          start: 0,
          end: null,
          visible: true,
          locked: false,
        },
      ],
    }));
    onSelect({ kind: 'text', index: spec.text_layers.length });
  };

  const addGraphicLayer = (assetId: string, label: string) => {
    onUpdateSpec((prev) => ({
      ...prev,
      graphics: [
        ...(prev.graphics || []),
        {
          id: `gfx_${Date.now()}`,
          name: label,
          asset_path: assetId,
          x: 780,
          y: 180,
          width: 200,
          opacity: 0.96,
          start_time: 0,
          end_time: 20,
          animation: 'pop',
          visible: true,
        },
      ],
    }));
    onSelect({ kind: 'graphic', index: (spec.graphics || []).length });
  };

  const moveText = (idx: number, dir: -1 | 1) => {
    const target = idx + dir;
    if (target < 0 || target >= spec.text_layers.length) return;
    onUpdateSpec((prev) => {
      const next = [...prev.text_layers];
      const [item] = next.splice(idx, 1);
      next.splice(target, 0, item);
      return { ...prev, text_layers: next };
    });
    onSelect({ kind: 'text', index: target });
  };

  return (
    <Card className="p-2.5 flex flex-col gap-2.5 h-[380px] lg:h-full lg:min-h-0 overflow-hidden">
      <div className="flex items-center justify-between shrink-0">
        <span className="text-xs font-semibold uppercase tracking-wider text-neutral-500">Layers</span>
        <div className="flex items-center gap-1">
          <Button size="sm" variant="secondary" onClick={() => addTextLayer('cta')}>
            <Type className="w-3 h-3" /> + Text
          </Button>
          {availableAssets.length > 0 && (
            <select
              value=""
              onChange={(e) => {
                const chosen = availableAssets.find((a) => a.id === e.target.value);
                if (chosen) addGraphicLayer(chosen.id, chosen.label);
              }}
              className="h-8 px-2 text-xs rounded-control hairline-border bg-white dark:bg-[#0A0A0A] max-w-[120px]"
            >
              <option value="">+ Sticker</option>
              {availableAssets.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.label}
                </option>
              ))}
            </select>
          )}
        </div>
      </div>

      <div className="space-y-1.5 flex-1 min-h-0 overflow-y-auto pr-1">
        {spec.text_layers.map((tl, idx) => {
          const isSel = selected?.kind === 'text' && selected.index === idx;
          return (
            <div
              key={tl.id || `tl-${idx}`}
              onClick={() => onSelect({ kind: 'text', index: idx })}
              className={`px-2.5 py-1.5 rounded-control hairline-border text-xs flex items-center justify-between gap-2 cursor-pointer ${
                isSel ? 'bg-indigo-600/15 border-indigo-500/50' : 'hover:bg-black/5 dark:hover:bg-white/5'
              }`}
            >
              <div className="flex items-center gap-2 min-w-0">
                <Type className="w-3.5 h-3.5 text-indigo-400 shrink-0" />
                <span className="font-medium truncate">{tl.name}</span>
                <span className="text-[10px] text-neutral-500 truncate">{tl.text || `{${tl.name}}`}</span>
              </div>
              <div className="flex items-center gap-0.5 shrink-0" onClick={(e) => e.stopPropagation()}>
                <button onClick={() => moveText(idx, -1)} className="p-1 hover:bg-black/10 rounded cursor-pointer" title="Move up">
                  <ArrowUp className="w-3 h-3" />
                </button>
                <button onClick={() => moveText(idx, 1)} className="p-1 hover:bg-black/10 rounded cursor-pointer" title="Move down">
                  <ArrowDown className="w-3 h-3" />
                </button>
                <button
                  onClick={() =>
                    onUpdateSpec((p) => {
                      const arr = [...p.text_layers];
                      arr[idx] = { ...arr[idx], visible: arr[idx].visible === false };
                      return { ...p, text_layers: arr };
                    })
                  }
                  className="p-1 hover:bg-black/10 rounded cursor-pointer"
                  title="Toggle visibility"
                >
                  {tl.visible === false ? <EyeOff className="w-3 h-3 text-neutral-500" /> : <Eye className="w-3 h-3" />}
                </button>
                <button
                  onClick={() =>
                    onUpdateSpec((p) => {
                      const arr = [...p.text_layers];
                      arr[idx] = { ...arr[idx], locked: !arr[idx].locked };
                      return { ...p, text_layers: arr };
                    })
                  }
                  className="p-1 hover:bg-black/10 rounded cursor-pointer"
                  title="Toggle lock"
                >
                  {tl.locked ? <Lock className="w-3 h-3 text-amber-400" /> : <Unlock className="w-3 h-3 text-neutral-400" />}
                </button>
                <button
                  onClick={() =>
                    onUpdateSpec((p) => ({
                      ...p,
                      text_layers: [
                        ...p.text_layers,
                        { ...tl, id: `txt_${Date.now()}`, position_y: Math.min(1700, tl.position_y + 90), name: `${tl.name}_copy` },
                      ],
                    }))
                  }
                  className="p-1 hover:bg-black/10 rounded cursor-pointer"
                  title="Duplicate layer"
                >
                  <Copy className="w-3 h-3" />
                </button>
                <button
                  onClick={() => {
                    onUpdateSpec((p) => ({ ...p, text_layers: p.text_layers.filter((_, i) => i !== idx) }));
                    onSelect(null);
                  }}
                  className="p-1 hover:bg-red-500/15 text-red-400 rounded cursor-pointer"
                  title="Remove layer"
                >
                  <Trash2 className="w-3 h-3" />
                </button>
              </div>
            </div>
          );
        })}

        {(spec.graphics || []).map((g, idx) => {
          const isSel = selected?.kind === 'graphic' && selected.index === idx;
          return (
            <div
              key={g.id || `gfx-${idx}`}
              onClick={() => onSelect({ kind: 'graphic', index: idx })}
              className={`px-2.5 py-1.5 rounded-control hairline-border text-xs flex items-center justify-between gap-2 cursor-pointer ${
                isSel ? 'bg-cyan-500/15 border-cyan-500/50' : 'hover:bg-black/5 dark:hover:bg-white/5'
              }`}
            >
              <div className="flex items-center gap-2 min-w-0">
                <ImagePlus className="w-3.5 h-3.5 text-cyan-400 shrink-0" />
                <span className="font-medium truncate">{g.name}</span>
                <span className="text-[10px] text-neutral-500 truncate">{g.asset_path}</span>
              </div>
              <div className="flex items-center gap-0.5 shrink-0" onClick={(e) => e.stopPropagation()}>
                <button
                  onClick={() =>
                    onUpdateSpec((p) => {
                      const arr = [...p.graphics];
                      arr[idx] = { ...arr[idx], visible: !arr[idx].visible };
                      return { ...p, graphics: arr };
                    })
                  }
                  className="p-1 hover:bg-black/10 rounded cursor-pointer"
                >
                  {g.visible ? <Eye className="w-3 h-3" /> : <EyeOff className="w-3 h-3 text-neutral-500" />}
                </button>
                <button
                  onClick={() => {
                    onUpdateSpec((p) => ({ ...p, graphics: p.graphics.filter((_, i) => i !== idx) }));
                    onSelect(null);
                  }}
                  className="p-1 hover:bg-red-500/15 text-red-400 rounded cursor-pointer"
                >
                  <Trash2 className="w-3 h-3" />
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </Card>
  );
};
