import React, { useEffect, useState } from 'react';
import { AlertCircle, AlertTriangle, Check, CheckCircle2, Code2, Sparkles } from 'lucide-react';
import { api } from '../api/client';
import { Badge, Button, Card, Input, Slider, Tabs } from '../components/ui';
import { MusicTrack } from '../hooks/useMusicTracks';
import { SelectedLayerRef } from './CanvasStage';
import { SAFE_ZONE_ANCHORS, VIRAL_COLOR_SWATCHES } from './capcutPresets';
import { StyleSpec, ValidationReport, ffmpegColorToCss } from './types';

export type InspectorTabId = 'layer' | 'cuts' | 'look' | 'audio' | 'json';

interface InspectorPanelProps {
  spec: StyleSpec;
  selected: SelectedLayerRef;
  onUpdateSpec: (updater: (prev: StyleSpec) => StyleSpec) => void;
  availableFonts: Array<{ id: string; name: string; label: string }>;
  availableAssets: Array<{ id: string; label: string }>;
  requestedTab?: { tab: InspectorTabId; nonce: number } | null;
  beatMarkers?: number[];
  currentBpm?: number;
  autoBeatSync?: boolean;
  onAutoSyncBeats?: () => void;
  musicTracks?: MusicTrack[];
  onPreviewTrackSelect?: (trackId: number) => void;
}

const VARIABLES = ['{title}', '{subtitle}', '{product}', '{price}', '{cta}'];

const TEXT_ANIMATIONS: Array<{ id: StyleSpec['text_layers'][number]['animation']; label: string }> = [
  { id: 'none', label: 'None' },
  { id: 'pop', label: 'Pop' },
  { id: 'slide_up', label: 'Slide Up' },
  { id: 'fade_in', label: 'Fade In' },
  { id: 'fade_out_2s', label: 'Fade Out 2s' },
  { id: 'pulse', label: 'Pulse' },
];

const GRAPHIC_ANIMATIONS: Array<{ id: StyleSpec['graphics'][number]['animation']; label: string }> = [
  { id: 'none', label: 'None' },
  { id: 'pop', label: 'Pop' },
  { id: 'fade_in', label: 'Fade In' },
  { id: 'pulse', label: 'Pulse' },
];

export const InspectorPanel: React.FC<InspectorPanelProps> = ({
  spec,
  selected,
  onUpdateSpec,
  availableFonts,
  availableAssets,
  requestedTab,
  beatMarkers = [],
  currentBpm,
  autoBeatSync = false,
  onAutoSyncBeats,
  musicTracks = [],
  onPreviewTrackSelect,
}) => {
  const [tab, setTab] = useState<InspectorTabId>('layer');
  const [jsonText, setJsonText] = useState('');
  const [jsonError, setJsonError] = useState<string | null>(null);
  const [report, setReport] = useState<ValidationReport | null>(null);

  useEffect(() => {
    setJsonText(JSON.stringify(spec, null, 2));
  }, [spec]);

  useEffect(() => {
    if (requestedTab?.tab) {
      setTab(requestedTab.tab);
    }
  }, [requestedTab]);

  useEffect(() => {
    if (selected) {
      setTab('layer');
    }
  }, [selected?.kind, selected?.index]);

  const selectedText = selected?.kind === 'text' ? spec.text_layers[selected.index] : null;
  const selectedGraphic = selected?.kind === 'graphic' ? spec.graphics[selected.index] : null;

  const updateSelectedText = (patch: Partial<StyleSpec['text_layers'][number]>) => {
    if (selected?.kind !== 'text') return;
    const idx = selected.index;
    onUpdateSpec((prev) => {
      const next = [...prev.text_layers];
      next[idx] = { ...next[idx], ...patch };
      return { ...prev, text_layers: next };
    });
  };

  const updateSelectedGraphic = (patch: Partial<StyleSpec['graphics'][number]>) => {
    if (selected?.kind !== 'graphic') return;
    const idx = selected.index;
    onUpdateSpec((prev) => {
      const next = [...prev.graphics];
      next[idx] = { ...next[idx], ...patch };
      return { ...prev, graphics: next };
    });
  };

  const validateAndApplyJson = async (apply: boolean) => {
    setJsonError(null);
    try {
      const parsed = JSON.parse(jsonText);
      const rep = await api.post<ValidationReport>('/api/styles/validate', { spec: parsed });
      setReport(rep);
      if (apply && rep.ok && rep.normalized_spec) {
        onUpdateSpec(() => rep.normalized_spec!);
      }
    } catch (err: any) {
      setJsonError(err?.message || 'Invalid JSON syntax');
    }
  };

  return (
    <Card className="p-2.5 flex flex-col gap-2.5 lg:h-full lg:min-h-0 overflow-y-auto">
      <Tabs
        value={tab}
        onChange={(v) => setTab(v as any)}
        items={[
          { id: 'layer', label: 'Layer' },
          { id: 'cuts', label: 'Cuts' },
          { id: 'look', label: 'Look' },
          { id: 'audio', label: 'Audio' },
          { id: 'json', label: 'JSON' },
        ]}
        className="w-full justify-between"
      />

      {tab === 'layer' && (
        <div className="space-y-3 text-xs">
          {selectedText ? (
            <>
              <div className="flex items-center justify-between">
                <span className="font-semibold">Text Layer: {selectedText.name}</span>
                <Badge variant="neutral">{selectedText.align}</Badge>
              </div>

              <div>
                <label className="block text-[11px] text-neutral-500 mb-1">Text / Template</label>
                <Input
                  value={selectedText.text ?? ''}
                  onChange={(e) => updateSelectedText({ text: e.target.value })}
                  placeholder={`{${selectedText.name}}`}
                />
                <div className="flex flex-wrap gap-1 mt-1.5">
                  {VARIABLES.map((v) => (
                    <button
                      key={v}
                      type="button"
                      onClick={() => updateSelectedText({ text: `${selectedText.text || ''} ${v}`.trim() })}
                      className="px-1.5 py-0.5 text-[10px] font-mono rounded bg-black/5 dark:bg-white/10 hover:bg-indigo-500/20 cursor-pointer"
                    >
                      {v}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <label className="block text-[11px] text-neutral-500 mb-1">Font Family</label>
                <select
                  value={selectedText.font_file}
                  onChange={(e) => updateSelectedText({ font_file: e.target.value })}
                  className="w-full h-9 px-2 rounded-control hairline-border bg-white dark:bg-[#0A0A0A]"
                >
                  {availableFonts.map((f) => (
                    <option key={f.id} value={f.id}>
                      {f.label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block text-[11px] text-neutral-500 mb-1">Text Color</label>
                  <div className="flex gap-1.5 items-center">
                    <input
                      type="color"
                      value={ffmpegColorToCss(selectedText.color, '#FFFFFF').slice(0, 7)}
                      onChange={(e) => updateSelectedText({ color: e.target.value.toUpperCase() })}
                      className="w-8 h-7 rounded cursor-pointer border-0 bg-transparent shrink-0"
                    />
                    <Input
                      value={selectedText.color}
                      onChange={(e) => updateSelectedText({ color: e.target.value })}
                      className="h-7 font-mono text-[11px]"
                    />
                  </div>
                  <div className="flex flex-wrap gap-1 mt-1.5">
                    {VIRAL_COLOR_SWATCHES.map((sw) => (
                      <button
                        key={sw}
                        type="button"
                        onClick={() => updateSelectedText({ color: sw })}
                        style={{ backgroundColor: sw }}
                        className={`w-4 h-4 rounded-full border cursor-pointer ${
                          selectedText.color.toUpperCase() === sw ? 'ring-2 ring-indigo-500 border-white' : 'border-white/25'
                        }`}
                        title={`Set text color ${sw}`}
                      />
                    ))}
                  </div>
                </div>
                <div>
                  <label className="block text-[11px] text-neutral-500 mb-1">Stroke Color</label>
                  <div className="flex gap-1.5 items-center">
                    <input
                      type="color"
                      value={ffmpegColorToCss(selectedText.stroke_color, '#000000').slice(0, 7)}
                      onChange={(e) => updateSelectedText({ stroke_color: e.target.value.toUpperCase() })}
                      className="w-8 h-7 rounded cursor-pointer border-0 bg-transparent shrink-0"
                    />
                    <Input
                      value={selectedText.stroke_color}
                      onChange={(e) => updateSelectedText({ stroke_color: e.target.value })}
                      className="h-7 font-mono text-[11px]"
                    />
                  </div>
                  <div className="flex flex-wrap gap-1 mt-1.5">
                    {VIRAL_COLOR_SWATCHES.map((sw) => (
                      <button
                        key={sw}
                        type="button"
                        onClick={() => updateSelectedText({ stroke_color: sw })}
                        style={{ backgroundColor: sw }}
                        className={`w-4 h-4 rounded-full border cursor-pointer ${
                          selectedText.stroke_color.toUpperCase() === sw ? 'ring-2 ring-indigo-500 border-white' : 'border-white/25'
                        }`}
                        title={`Set stroke color ${sw}`}
                      />
                    ))}
                  </div>
                </div>
              </div>

              <Slider
                label="Max Font Size"
                value={selectedText.max_size}
                min={28}
                max={200}
                step={2}
                suffix="px"
                onChange={(v) => updateSelectedText({ max_size: v })}
              />
              <Slider
                label="Width Ratio"
                value={Math.round((selectedText.width_ratio || 0.8) * 100)}
                min={30}
                max={96}
                step={2}
                suffix="%"
                onChange={(v) => updateSelectedText({ width_ratio: +(v / 100).toFixed(2) })}
              />
              <Slider
                label="Stroke Width"
                value={selectedText.stroke_width}
                min={0}
                max={14}
                step={1}
                suffix="px"
                onChange={(v) => updateSelectedText({ stroke_width: v })}
              />

              {/* Quick Safe-Zone 9-Point Anchor Grid */}
              <div>
                <label className="block text-[11px] text-neutral-500 mb-1">TikTok Safe-Zone Position</label>
                <div className="grid grid-cols-3 gap-1">
                  {SAFE_ZONE_ANCHORS.map((a) => {
                    const active = Math.abs(selectedText.position_y - a.y) < 18 && selectedText.align === a.align;
                    return (
                      <button
                        key={a.id}
                        type="button"
                        onClick={() => updateSelectedText({ x: a.x, position_y: a.y, align: a.align })}
                        className={`py-1 px-1.5 rounded-control hairline-border text-[10px] font-medium cursor-pointer transition-colors ${
                          active ? 'bg-indigo-600 text-white border-indigo-500' : 'hover:bg-black/5 dark:hover:bg-white/5 text-neutral-400'
                        }`}
                      >
                        {a.label}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block text-[11px] text-neutral-500 mb-1">Align</label>
                  <select
                    value={selectedText.align}
                    onChange={(e) => updateSelectedText({ align: e.target.value as any })}
                    className="w-full h-8 px-2 rounded-control hairline-border bg-white dark:bg-[#0A0A0A]"
                  >
                    <option value="left">Left</option>
                    <option value="center">Center</option>
                    <option value="right">Right</option>
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] text-neutral-500 mb-1">Case</label>
                  <select
                    value={selectedText.case}
                    onChange={(e) => updateSelectedText({ case: e.target.value as any })}
                    className="w-full h-8 px-2 rounded-control hairline-border bg-white dark:bg-[#0A0A0A]"
                  >
                    <option value="upper">UPPER</option>
                    <option value="title">Title</option>
                    <option value="lower">lower</option>
                    <option value="none">As Typed</option>
                  </select>
                </div>
              </div>

              {/* Visual Animation Tiles */}
              <div>
                <label className="block text-[11px] text-neutral-500 mb-1">Animation</label>
                <div className="grid grid-cols-3 gap-1">
                  {TEXT_ANIMATIONS.map((anim) => (
                    <button
                      key={anim.id}
                      type="button"
                      onClick={() => updateSelectedText({ animation: anim.id })}
                      className={`py-1 px-1.5 rounded-control hairline-border text-[10px] font-medium cursor-pointer transition-colors ${
                        selectedText.animation === anim.id
                          ? 'bg-indigo-600 text-white border-indigo-500'
                          : 'text-neutral-400 hover:bg-black/5 dark:hover:bg-white/5'
                      }`}
                    >
                      {anim.label}
                    </button>
                  ))}
                </div>
              </div>

              {/* Box Pill */}
              <div className="p-2.5 rounded-control hairline-border space-y-2">
                <label className="flex items-center justify-between font-medium cursor-pointer">
                  <span>Background Pill Box</span>
                  <input
                    type="checkbox"
                    checked={selectedText.box}
                    onChange={(e) => updateSelectedText({ box: e.target.checked })}
                  />
                </label>
                {selectedText.box && (
                  <>
                    <div className="grid grid-cols-2 gap-2">
                      <Input
                        value={selectedText.box_color}
                        onChange={(e) => updateSelectedText({ box_color: e.target.value })}
                        placeholder="#FACC15@0.95"
                        className="h-8 font-mono text-[11px]"
                      />
                      <Input
                        type="number"
                        value={selectedText.box_border_w}
                        onChange={(e) => updateSelectedText({ box_border_w: Number(e.target.value) })}
                        min={0}
                        max={40}
                        className="h-8 text-[11px]"
                      />
                    </div>
                    <div className="flex flex-wrap gap-1">
                      {VIRAL_COLOR_SWATCHES.map((sw) => (
                        <button
                          key={sw}
                          type="button"
                          onClick={() => updateSelectedText({ box_color: `${sw}@0.92` })}
                          style={{ backgroundColor: sw }}
                          className="w-4 h-4 rounded-full border border-white/25 cursor-pointer"
                          title={`Set pill color ${sw}`}
                        />
                      ))}
                    </div>
                  </>
                )}
              </div>

              {/* Layer Timing */}
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block text-[11px] text-neutral-500 mb-1">Start (sec)</label>
                  <Input
                    type="number"
                    step={0.1}
                    value={selectedText.start}
                    onChange={(e) => updateSelectedText({ start: Number(e.target.value) })}
                    className="h-8"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-neutral-500 mb-1">End (blank=full)</label>
                  <Input
                    type="number"
                    step={0.1}
                    value={selectedText.end ?? ''}
                    onChange={(e) => updateSelectedText({ end: e.target.value ? Number(e.target.value) : null })}
                    className="h-8"
                  />
                </div>
              </div>
            </>
          ) : selectedGraphic ? (
            <>
              <div className="font-semibold">Sticker Overlay: {selectedGraphic.name}</div>
              <div>
                <label className="block text-[11px] text-neutral-500 mb-1">Sticker Asset</label>
                <select
                  value={selectedGraphic.asset_path}
                  onChange={(e) => updateSelectedGraphic({ asset_path: e.target.value })}
                  className="w-full h-9 px-2 rounded-control hairline-border bg-white dark:bg-[#0A0A0A]"
                >
                  {availableAssets.map((a) => (
                    <option key={a.id} value={a.id}>
                      {a.label}
                    </option>
                  ))}
                </select>
              </div>
              <Slider
                label="Width"
                value={selectedGraphic.width || 180}
                min={60}
                max={720}
                step={10}
                suffix="px"
                onChange={(v) => updateSelectedGraphic({ width: v })}
              />
              <Slider
                label="Opacity"
                value={Math.round((selectedGraphic.opacity ?? 1) * 100)}
                min={10}
                max={100}
                step={5}
                suffix="%"
                onChange={(v) => updateSelectedGraphic({ opacity: +(v / 100).toFixed(2) })}
              />
              <div>
                <label className="block text-[11px] text-neutral-500 mb-1">Quick Safe-Zone Anchor</label>
                <div className="grid grid-cols-3 gap-1">
                  {SAFE_ZONE_ANCHORS.map((a) => {
                    const cw = spec.canvas.width || 1080;
                    const gw = selectedGraphic.width || 180;
                    const targetX = a.align === 'left' ? 72 : a.align === 'right' ? Math.max(40, cw - gw - 72) : Math.round((cw - gw) / 2);
                    return (
                      <button
                        key={a.id}
                        type="button"
                        onClick={() => updateSelectedGraphic({ x: targetX, y: a.y })}
                        className="py-1 px-1.5 rounded-control hairline-border text-[10px] font-medium cursor-pointer text-neutral-400 hover:bg-black/5 dark:hover:bg-white/5"
                      >
                        {a.label}
                      </button>
                    );
                  })}
                </div>
              </div>
              <div>
                <label className="block text-[11px] text-neutral-500 mb-1">Animation</label>
                <div className="grid grid-cols-4 gap-1">
                  {GRAPHIC_ANIMATIONS.map((anim) => (
                    <button
                      key={anim.id}
                      type="button"
                      onClick={() => updateSelectedGraphic({ animation: anim.id })}
                      className={`py-1 px-1.5 rounded-control hairline-border text-[10px] font-medium cursor-pointer transition-colors ${
                        selectedGraphic.animation === anim.id
                          ? 'bg-cyan-600 text-white border-cyan-500'
                          : 'text-neutral-400 hover:bg-black/5 dark:hover:bg-white/5'
                      }`}
                    >
                      {anim.label}
                    </button>
                  ))}
                </div>
              </div>
              <div className="grid grid-cols-2 gap-2">
                <div>
                  <label className="block text-[11px] text-neutral-500 mb-1">Start (s)</label>
                  <Input
                    type="number"
                    step={0.1}
                    value={selectedGraphic.start_time}
                    onChange={(e) => updateSelectedGraphic({ start_time: Number(e.target.value) })}
                    className="h-8"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-neutral-500 mb-1">End (s)</label>
                  <Input
                    type="number"
                    step={0.1}
                    value={selectedGraphic.end_time}
                    onChange={(e) => updateSelectedGraphic({ end_time: Number(e.target.value) })}
                    className="h-8"
                  />
                </div>
              </div>
            </>
          ) : (
            <div className="py-12 text-center text-neutral-500 space-y-2">
              <Sparkles className="w-6 h-6 mx-auto opacity-50" />
              <div className="font-medium text-current">Select any layer on the canvas or Layer panel</div>
              <p className="text-[11px]">Drag X/Y, resize width, use arrow keys to nudge, or edit styling here.</p>
            </div>
          )}
        </div>
      )}

      {tab === 'cuts' && (
        <div className="space-y-3 text-xs">
          {/* Auto Sync to Any Music Card */}
          <div className="p-2.5 rounded-control hairline-border bg-amber-500/5 border-amber-500/25 space-y-2">
            <div className="flex items-center justify-between gap-2">
              <div>
                <div className="font-semibold text-[11px] flex items-center gap-1.5">
                  Auto Beat Sync
                  {currentBpm ? (
                    <Badge variant={autoBeatSync ? 'default' : 'neutral'} className="text-[9px] px-1.5 py-0">
                      {Math.round(currentBpm)} BPM
                    </Badge>
                  ) : null}
                </div>
                <p className="text-[10px] text-neutral-500">
                  Locks cuts & transitions to the drop and beats of any track.
                </p>
              </div>
              {onAutoSyncBeats && (
                <Button size="sm" variant={autoBeatSync ? 'primary' : 'secondary'} onClick={onAutoSyncBeats}>
                  {autoBeatSync ? (
                    <span className="inline-flex items-center gap-1">
                      <Check className="w-3.5 h-3.5" /> Synced
                    </span>
                  ) : (
                    'Auto Sync'
                  )}
                </Button>
              )}
            </div>

            {beatMarkers.length > 0 && (
              <Button
                size="sm"
                variant="secondary"
                className="w-full"
                onClick={() => {
                  const snap = (t: number) => {
                    let best = t;
                    let dist = Infinity;
                    for (const b of beatMarkers) {
                      const d = Math.abs(b - t);
                      if (d < dist) {
                        dist = d;
                        best = b;
                      }
                    }
                    return +best.toFixed(2);
                  };
                  onUpdateSpec((p) => ({
                    ...p,
                    text_layers: p.text_layers.map((l) =>
                      l.locked || l.start <= 0.05 ? l : { ...l, start: snap(l.start) }
                    ),
                    graphics: p.graphics.map((g) =>
                      g.start_time <= 0.05 ? g : { ...g, start_time: snap(g.start_time) }
                    ),
                  }));
                }}
              >
                Snap Overlays to Nearest Beats ({beatMarkers.length})
              </Button>
            )}
          </div>

          <div>
            <label className="block text-[11px] text-neutral-500 mb-1">Cut Mode</label>
            <select
              value={spec.cut_logic.mode}
              onChange={(e) => onUpdateSpec((p) => ({ ...p, cut_logic: { ...p.cut_logic, mode: e.target.value as any } }))}
              className="w-full h-9 px-2 rounded-control hairline-border bg-white dark:bg-[#0A0A0A]"
            >
              <option value="beat_synced">Beat Synced (Auto BPM)</option>
              <option value="pattern">Beat Pattern Cycle (e.g. 2,1,2)</option>
              <option value="fixed">Fixed Interval</option>
            </select>
          </div>

          {spec.cut_logic.mode === 'pattern' && (
            <div>
              <label className="block text-[11px] text-neutral-500 mb-1">Beat Pattern (comma separated)</label>
              <Input
                value={(spec.cut_logic.pattern || []).join(', ')}
                onChange={(e) => {
                  const nums = e.target.value
                    .split(',')
                    .map((x) => parseInt(x.trim(), 10))
                    .filter((n) => !Number.isNaN(n) && n >= 1);
                  onUpdateSpec((p) => ({ ...p, cut_logic: { ...p.cut_logic, pattern: nums.length ? nums : [2] } }));
                }}
                placeholder="2, 2, 1, 2"
              />
            </div>
          )}

          {spec.cut_logic.mode === 'beat_synced' && (
            <div className="space-y-2">
              <div className="grid grid-cols-4 gap-1">
                {[
                  { label: 'Auto', val: null },
                  { label: '1 Beat', val: 1 },
                  { label: '2 Beats', val: 2 },
                  { label: '4 Beats', val: 4 },
                ].map((preset) => {
                  const active = (spec.cut_logic.beats_per_cut ?? null) === preset.val;
                  return (
                    <button
                      key={preset.label}
                      type="button"
                      onClick={() =>
                        onUpdateSpec((p) => ({
                          ...p,
                          cut_logic: { ...p.cut_logic, beats_per_cut: preset.val },
                        }))
                      }
                      className={`h-7 rounded-control text-[10px] font-medium border transition-colors ${
                        active
                          ? 'bg-accent text-white border-accent'
                          : 'hairline-border hover:bg-black/5 dark:hover:bg-white/5'
                      }`}
                    >
                      {preset.label}
                    </button>
                  );
                })}
              </div>
              <Slider
                label={spec.cut_logic.beats_per_cut == null ? 'Beats Per Cut (Auto BPM)' : 'Beats Per Cut'}
                value={spec.cut_logic.beats_per_cut || 2}
                min={1}
                max={8}
                step={1}
                onChange={(v) => onUpdateSpec((p) => ({ ...p, cut_logic: { ...p.cut_logic, beats_per_cut: v } }))}
              />
            </div>
          )}

          <Slider
            label="Fixed / Target Segment"
            value={spec.cut_logic.fixed_duration}
            min={0.6}
            max={6.0}
            step={0.1}
            suffix="s"
            onChange={(v) => onUpdateSpec((p) => ({ ...p, cut_logic: { ...p.cut_logic, fixed_duration: v } }))}
          />

          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="block text-[11px] text-neutral-500 mb-1">Hook Hold (s)</label>
              <Input
                type="number"
                step={0.1}
                value={spec.cut_logic.hook_hold_sec ?? ''}
                onChange={(e) =>
                  onUpdateSpec((p) => ({
                    ...p,
                    cut_logic: { ...p.cut_logic, hook_hold_sec: e.target.value ? Number(e.target.value) : null },
                  }))
                }
              />
            </div>
            <div>
              <label className="block text-[11px] text-neutral-500 mb-1">Clip Order</label>
              <select
                value={spec.clip_rules.order}
                onChange={(e) => onUpdateSpec((p) => ({ ...p, clip_rules: { ...p.clip_rules, order: e.target.value as any } }))}
                className="w-full h-9 px-2 rounded-control hairline-border bg-white dark:bg-[#0A0A0A]"
              >
                <option value="random">Random Shuffle</option>
                <option value="longest_first">Longest First</option>
                <option value="chronological">Chronological</option>
              </select>
            </div>
          </div>

          <div className="p-2.5 rounded-control hairline-border space-y-2">
            <label className="flex items-center justify-between font-medium cursor-pointer">
              <span>Enable Transitions</span>
              <input
                type="checkbox"
                checked={spec.transitions.enabled}
                onChange={(e) => onUpdateSpec((p) => ({ ...p, transitions: { ...p.transitions, enabled: e.target.checked } }))}
              />
            </label>
            {spec.transitions.enabled && (
              <div className="space-y-2">
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block text-[11px] text-neutral-500 mb-1">Mode</label>
                    <select
                      value={spec.transitions.mode}
                      onChange={(e) => onUpdateSpec((p) => ({ ...p, transitions: { ...p.transitions, mode: e.target.value as any } }))}
                      className="w-full h-8 px-2 rounded-control hairline-border bg-white dark:bg-[#0A0A0A]"
                    >
                      <option value="xfade">CapCut Smooth xfade</option>
                      <option value="baked">Baked Motion Punch</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] text-neutral-500 mb-1">Primary Effect</label>
                    <select
                      value={spec.transitions.transitions[0]?.type || 'dissolve'}
                      onChange={(e) =>
                        onUpdateSpec((p) => ({
                          ...p,
                          transitions: {
                            ...p.transitions,
                            transitions: [{ type: e.target.value, duration: p.transitions.transitions[0]?.duration ?? 0.25, weight: 2 }],
                          },
                        }))
                      }
                      className="w-full h-8 px-2 rounded-control hairline-border bg-white dark:bg-[#0A0A0A]"
                    >
                      <option value="dissolve">Cross Dissolve</option>
                      <option value="fade">Smooth Fade</option>
                      <option value="smoothleft">Pull Left</option>
                      <option value="smoothright">Pull Right</option>
                      <option value="smoothup">Pull Up</option>
                      <option value="smoothdown">Pull Down</option>
                      <option value="slideleft">Slide Left</option>
                      <option value="slideright">Slide Right</option>
                      <option value="slideup">Slide Up</option>
                      <option value="wipeleft">Wipe Left</option>
                      <option value="wiperight">Wipe Right</option>
                      <option value="circleopen">Circle Open</option>
                      <option value="circleclose">Circle Close</option>
                      <option value="zoomin">Zoom In</option>
                      <option value="snap_zoom">Snap Zoom</option>
                    </select>
                  </div>
                </div>
                <div>
                  <label className="block text-[11px] text-neutral-500 mb-1">Quick Transition Presets</label>
                  <div className="grid grid-cols-3 gap-1">
                    {[
                      { type: 'dissolve', label: 'Dissolve' },
                      { type: 'smoothleft', label: 'Pull Left' },
                      { type: 'smoothup', label: 'Pull Up' },
                      { type: 'wipeleft', label: 'Wipe' },
                      { type: 'circleopen', label: 'Circle' },
                      { type: 'zoomin', label: 'Zoom In' },
                    ].map((tr) => {
                      const active = spec.transitions.transitions[0]?.type === tr.type;
                      return (
                        <button
                          key={tr.type}
                          type="button"
                          onClick={() =>
                            onUpdateSpec((p) => ({
                              ...p,
                              transitions: {
                                enabled: true,
                                mode: 'xfade',
                                transitions: [{ type: tr.type, duration: p.transitions.transitions[0]?.duration ?? 0.25, weight: 2 }],
                              },
                            }))
                          }
                          className={`py-1 px-1.5 rounded-control hairline-border text-[10px] font-medium cursor-pointer transition-colors ${
                            active
                              ? 'bg-indigo-600 text-white border-indigo-500'
                              : 'text-neutral-400 hover:bg-black/5 dark:hover:bg-white/5'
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
          </div>
        </div>
      )}

      {tab === 'look' && (
        <div className="space-y-3 text-xs">
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="block text-[11px] text-neutral-500 mb-1">Layout Mode</label>
              <select
                value={spec.layout.type}
                onChange={(e) => onUpdateSpec((p) => ({ ...p, layout: { ...p.layout, type: e.target.value as any } }))}
                className="w-full h-9 px-2 rounded-control hairline-border bg-white dark:bg-[#0A0A0A]"
              >
                <option value="full">Fullscreen 9:16</option>
                <option value="split_v">Split Top / Bottom</option>
                <option value="split_h">Split Left / Right</option>
              </select>
            </div>
            <div>
              <label className="block text-[11px] text-neutral-500 mb-1">Camera Motion</label>
              <select
                value={spec.motion.type}
                onChange={(e) => onUpdateSpec((p) => ({ ...p, motion: { ...p.motion, type: e.target.value } }))}
                className="w-full h-9 px-2 rounded-control hairline-border bg-white dark:bg-[#0A0A0A]"
              >
                <option value="none">Static</option>
                <option value="zoom_punch">Zoom Punch</option>
                <option value="slow_zoom">Slow Zoom</option>
                <option value="ken_burns">Ken Burns</option>
                <option value="float_drift">Float Drift</option>
                <option value="macro_focus">Macro Focus</option>
                <option value="continuous_drift">Continuous Drift</option>
                <option value="shake_hit">Shake Hit</option>
              </select>
            </div>
          </div>

          <Slider
            label="Motion Intensity"
            value={spec.motion.intensity}
            min={0}
            max={2.0}
            step={0.05}
            suffix="x"
            onChange={(v) => onUpdateSpec((p) => ({ ...p, motion: { ...p.motion, intensity: v } }))}
          />
          <Slider
            label="Contrast"
            value={spec.color_grade.contrast}
            min={0.7}
            max={1.5}
            step={0.02}
            onChange={(v) => onUpdateSpec((p) => ({ ...p, color_grade: { ...p.color_grade, contrast: v } }))}
          />
          <Slider
            label="Saturation"
            value={spec.color_grade.saturation}
            min={0.5}
            max={1.6}
            step={0.02}
            onChange={(v) => onUpdateSpec((p) => ({ ...p, color_grade: { ...p.color_grade, saturation: v } }))}
          />
          <Slider
            label="Warmth"
            value={spec.color_grade.warmth}
            min={-0.5}
            max={0.5}
            step={0.02}
            onChange={(v) => onUpdateSpec((p) => ({ ...p, color_grade: { ...p.color_grade, warmth: v } }))}
          />
          <Slider
            label="Sharpness"
            value={spec.color_grade.sharpness}
            min={0}
            max={2.0}
            step={0.05}
            onChange={(v) => onUpdateSpec((p) => ({ ...p, color_grade: { ...p.color_grade, sharpness: v } }))}
          />
          <Slider
            label="Film Grain"
            value={spec.color_grade.grain}
            min={0}
            max={15}
            step={0.5}
            onChange={(v) => onUpdateSpec((p) => ({ ...p, color_grade: { ...p.color_grade, grain: v } }))}
          />
          <label className="flex items-center justify-between pt-1 cursor-pointer">
            <span>Subtle Vignette</span>
            <input
              type="checkbox"
              checked={spec.color_grade.vignette}
              onChange={(e) => onUpdateSpec((p) => ({ ...p, color_grade: { ...p.color_grade, vignette: e.target.checked } }))}
            />
          </label>
        </div>
      )}

      {tab === 'audio' && (
        <div className="space-y-3 text-xs">
          {/* Style Auto-Render Music Rule */}
          <div className="p-2.5 rounded-control hairline-border bg-black/[0.02] dark:bg-white/[0.02] space-y-2.5">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-[11px]">Auto-Render Music Rule</span>
              <Badge variant={(spec.music_selection?.mode || 'any') === 'fixed' ? 'default' : 'neutral'} className="text-[9px] px-1.5 py-0">
                {(spec.music_selection?.mode || 'any') === 'fixed'
                  ? 'Fixed Track'
                  : (spec.music_selection?.mode || 'any') === 'tag'
                    ? 'Tag / BPM Pool'
                    : 'Random Pool'}
              </Badge>
            </div>
            <div className="grid grid-cols-3 gap-1">
              {[
                { id: 'any', label: 'Random Any' },
                { id: 'fixed', label: 'Only Track' },
                { id: 'tag', label: 'Tags / BPM' },
              ].map((m) => {
                const active = (spec.music_selection?.mode || 'any') === m.id;
                return (
                  <button
                    key={m.id}
                    type="button"
                    onClick={() =>
                      onUpdateSpec((p) => {
                        const prevMs = p.music_selection || {
                          mode: 'any',
                          track_id: null,
                          bpm_range: null,
                          tags: [],
                          safe_only: false,
                          auto_sync_beat: true,
                        };
                        const nextTrackId =
                          m.id === 'fixed' ? prevMs.track_id || musicTracks[0]?.id || null : null;
                        if (m.id === 'fixed' && nextTrackId) onPreviewTrackSelect?.(nextTrackId);
                        return {
                          ...p,
                          music_selection: {
                            ...prevMs,
                            mode: m.id as 'any' | 'fixed' | 'tag',
                            track_id: nextTrackId,
                          },
                        };
                      })
                    }
                    className={`h-7 rounded-control text-[10px] font-medium border transition-colors ${
                      active
                        ? 'bg-accent text-white border-accent'
                        : 'hairline-border hover:bg-black/5 dark:hover:bg-white/5'
                    }`}
                  >
                    {m.label}
                  </button>
                );
              })}
            </div>
            <p className="text-[10px] text-neutral-500">
              {(spec.music_selection?.mode || 'any') === 'fixed'
                ? 'This style will ONLY use the selected music track during auto-generation.'
                : (spec.music_selection?.mode || 'any') === 'tag'
                  ? 'Auto-generation picks randomly from library tracks matching these tags or BPM.'
                  : 'Default: auto-generation randomly rotates across your Music Library & auto-syncs to beats.'}
            </p>

            {(spec.music_selection?.mode || 'any') === 'fixed' && (
              <div>
                <label className="block text-[11px] text-neutral-500 mb-1">Pinned Style Track</label>
                <select
                  value={spec.music_selection?.track_id ?? ''}
                  onChange={(e) => {
                    const tid = e.target.value ? Number(e.target.value) : null;
                    onUpdateSpec((p) => ({
                      ...p,
                      music_selection: {
                        ...(p.music_selection || { mode: 'fixed', tags: [], safe_only: false, auto_sync_beat: true }),
                        mode: 'fixed',
                        track_id: tid,
                      },
                    }));
                    if (tid) onPreviewTrackSelect?.(tid);
                  }}
                  className="w-full h-8 px-2 rounded-control hairline-border bg-white dark:bg-[#0A0A0A]"
                >
                  <option value="">Select track...</option>
                  {musicTracks.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.title} ({Math.round(t.bpm)} BPM)
                    </option>
                  ))}
                </select>
              </div>
            )}

            {(spec.music_selection?.mode || 'any') === 'tag' && (
              <div className="space-y-2">
                <div>
                  <label className="block text-[11px] text-neutral-500 mb-1">Tags (comma separated)</label>
                  <Input
                    value={(spec.music_selection?.tags || []).join(', ')}
                    onChange={(e) => {
                      const tags = e.target.value
                        .split(',')
                        .map((x) => x.trim())
                        .filter(Boolean);
                      onUpdateSpec((p) => ({
                        ...p,
                        music_selection: {
                          ...(p.music_selection || { mode: 'tag', tags: [], safe_only: false, auto_sync_beat: true }),
                          mode: 'tag',
                          tags,
                        },
                      }));
                    }}
                    placeholder="hype, phonk, tech, viral"
                  />
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block text-[10px] text-neutral-500 mb-1">Min BPM</label>
                    <Input
                      type="number"
                      value={spec.music_selection?.bpm_range?.[0] ?? ''}
                      onChange={(e) => {
                        const lo = e.target.value ? Number(e.target.value) : 80;
                        const hi = spec.music_selection?.bpm_range?.[1] ?? 170;
                        onUpdateSpec((p) => ({
                          ...p,
                          music_selection: {
                            ...(p.music_selection || { mode: 'tag', tags: [], safe_only: false, auto_sync_beat: true }),
                            bpm_range: e.target.value ? [lo, hi] : null,
                          },
                        }));
                      }}
                      placeholder="95"
                    />
                  </div>
                  <div>
                    <label className="block text-[10px] text-neutral-500 mb-1">Max BPM</label>
                    <Input
                      type="number"
                      value={spec.music_selection?.bpm_range?.[1] ?? ''}
                      onChange={(e) => {
                        const lo = spec.music_selection?.bpm_range?.[0] ?? 80;
                        const hi = e.target.value ? Number(e.target.value) : 170;
                        onUpdateSpec((p) => ({
                          ...p,
                          music_selection: {
                            ...(p.music_selection || { mode: 'tag', tags: [], safe_only: false, auto_sync_beat: true }),
                            bpm_range: e.target.value ? [lo, hi] : null,
                          },
                        }));
                      }}
                      placeholder="150"
                    />
                  </div>
                </div>
              </div>
            )}

            <label className="flex items-center justify-between cursor-pointer pt-1">
              <span>Auto-Sync Cuts to Music Beats</span>
              <input
                type="checkbox"
                checked={spec.music_selection?.auto_sync_beat ?? true}
                onChange={(e) =>
                  onUpdateSpec((p) => ({
                    ...p,
                    music_selection: {
                      ...(p.music_selection || { mode: 'any', tags: [], safe_only: false }),
                      auto_sync_beat: e.target.checked,
                    },
                  }))
                }
              />
            </label>

            <label className="flex items-center justify-between cursor-pointer">
              <span>Only Use Green &ldquo;Safe&rdquo; Tracks</span>
              <input
                type="checkbox"
                checked={spec.music_selection?.safe_only ?? false}
                onChange={(e) =>
                  onUpdateSpec((p) => ({
                    ...p,
                    music_selection: {
                      ...(p.music_selection || { mode: 'any', tags: [], auto_sync_beat: true }),
                      safe_only: e.target.checked,
                    },
                  }))
                }
              />
            </label>
          </div>

          <Slider
            label="Loudness Target"
            value={spec.audio.target_lufs}
            min={-20}
            max={-9}
            step={0.5}
            suffix=" LUFS"
            onChange={(v) => onUpdateSpec((p) => ({ ...p, audio: { ...p.audio, target_lufs: v } }))}
          />
          <Slider
            label="Fade Out Tail"
            value={spec.audio.fade_out_sec}
            min={0}
            max={4}
            step={0.1}
            suffix="s"
            onChange={(v) => onUpdateSpec((p) => ({ ...p, audio: { ...p.audio, fade_out_sec: v } }))}
          />
          <label className="flex items-center justify-between cursor-pointer">
            <span>Normalize Audio Volume</span>
            <input
              type="checkbox"
              checked={spec.audio.normalize}
              onChange={(e) => onUpdateSpec((p) => ({ ...p, audio: { ...p.audio, normalize: e.target.checked } }))}
            />
          </label>
          <label className="flex items-center justify-between cursor-pointer">
            <span>Auto Rotate in Daily Planner</span>
            <input
              type="checkbox"
              checked={spec.meta?.auto_rotate ?? true}
              onChange={(e) => onUpdateSpec((p) => ({ ...p, meta: { ...p.meta, auto_rotate: e.target.checked } }))}
            />
          </label>
        </div>
      )}

      {tab === 'json' && (
        <div className="space-y-2.5 flex-1 flex flex-col min-h-0">
          <div className="flex items-center justify-between gap-2">
            <Button size="sm" variant="secondary" onClick={() => validateAndApplyJson(false)}>
              <Code2 className="w-3.5 h-3.5" /> Validate JSON
            </Button>
            <Button size="sm" onClick={() => validateAndApplyJson(true)}>
              Apply JSON to Canvas
            </Button>
          </div>

          {jsonError && (
            <div className="p-2 rounded bg-red-500/15 text-red-400 text-[11px] flex items-center gap-1.5">
              <AlertCircle className="w-3.5 h-3.5 shrink-0" /> {jsonError}
            </div>
          )}

          {report && (
            <div
              className={`p-2 rounded text-[11px] space-y-1 ${
                report.ok ? 'bg-emerald-500/15 text-emerald-400' : 'bg-red-500/15 text-red-400'
              }`}
            >
              <div className="flex items-center gap-1.5 font-semibold">
                {report.ok ? <CheckCircle2 className="w-3.5 h-3.5" /> : <AlertCircle className="w-3.5 h-3.5" />}
                {report.ok ? 'Valid StyleSpec v2 JSON' : `${report.errors.length} validation error(s)`}
              </div>
              {report.errors.map((e, i) => (
                <div key={i}>• {e.path}: {e.message}</div>
              ))}
              {report.warnings.map((w, i) => (
                <div key={i} className="text-amber-400 flex items-center gap-1.5">
                  <AlertTriangle className="w-3.5 h-3.5 shrink-0" />
                  <span>{w.path}: {w.message}</span>
                </div>
              ))}
              {report.unsupported.map((u, i) => (
                <div key={i} className="text-neutral-400">Ignored key: {u.path}</div>
              ))}
            </div>
          )}

          <textarea
            value={jsonText}
            onChange={(e) => setJsonText(e.target.value)}
            spellCheck={false}
            className="w-full flex-1 min-h-[280px] p-2.5 rounded-control hairline-border bg-black/5 dark:bg-black/40 font-mono text-[11px] leading-relaxed focus:outline-none"
          />
        </div>
      )}
    </Card>
  );
};
