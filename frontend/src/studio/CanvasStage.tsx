import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlignCenterHorizontal,
  ArrowDownToLine,
  ArrowUpToLine,
  Copy,
  Eye,
  EyeOff,
  Film,
  Grid3x3,
  Magnet,
  Music,
  Pause,
  Play,
  Repeat,
  SkipBack,
  Trash2,
  VolumeX,
} from 'lucide-react';
import {
  LaidOutLayer,
  StyleSpec,
  TimelineSegment,
  computeCanvasScale,
  ffmpegColorToCss,
} from './types';

export type SelectedLayerRef =
  | { kind: 'text'; index: number }
  | { kind: 'graphic'; index: number }
  | null;

export interface StudioClipPoolItem {
  id: number;
  filename: string;
  thumbnail_url: string;
  stream_url: string;
}

interface CanvasStageProps {
  spec: StyleSpec;
  layoutLayers: LaidOutLayer[];
  selected: SelectedLayerRef;
  onSelect: (ref: SelectedLayerRef) => void;
  onUpdateSpec: (updater: (prev: StyleSpec) => StyleSpec, recordHistory?: boolean) => void;
  currentTime: number;
  totalDuration?: number;
  isPlaying?: boolean;
  loop?: boolean;
  onTogglePlay?: () => void;
  onSeek?: (time: number) => void;
  onToggleLoop?: () => void;
  onDuplicateSelected?: () => void;
  onDeleteSelected?: () => void;
  segmentBoundaries?: number[];
  clipsPool?: StudioClipPoolItem[];
  segments?: TimelineSegment[];
  musicMuted?: boolean;
  onToggleMusicMute?: () => void;
  clipMuted?: boolean;
  onToggleClipMute?: () => void;
  backdropClipUrl?: string | null;
  backdropThumbUrl?: string | null;
  availableFonts: Array<{ id: string; name: string; label: string; url: string }>;
  availableAssets: Array<{ id: string; url: string; label: string }>;
  sampleTexts: { title: string; subtitle: string; product: string; price: string };
}

function formatTimecode(sec: number): string {
  const s = Math.max(0, sec);
  const mins = Math.floor(s / 60);
  const rem = s - mins * 60;
  return `${String(mins).padStart(2, '0')}:${rem < 10 ? '0' : ''}${rem.toFixed(1)}s`;
}

function computeLayerAnimationStyle(
  animation: string | undefined,
  currentTime: number,
  start: number,
  isPlaying: boolean
): { opacity: number; transform: string } {
  if (!animation || animation === 'none') {
    return { opacity: 1, transform: 'none' };
  }
  const elapsed = Math.max(0, currentTime - start);
  if (!isPlaying && currentTime === 0) {
    return { opacity: 1, transform: 'none' };
  }

  if (animation === 'pop') {
    const sc = elapsed < 0.18 ? 0.72 + 0.28 * (elapsed / 0.18) : 1;
    const op = Math.min(1, Math.max(0.15, elapsed / 0.12));
    return { opacity: op, transform: `scale(${sc.toFixed(3)})` };
  }
  if (animation === 'slide_up') {
    const dy = elapsed < 0.25 ? 36 * (1 - elapsed / 0.25) : 0;
    const op = Math.min(1, Math.max(0.1, elapsed / 0.22));
    return { opacity: op, transform: `translateY(${dy.toFixed(1)}px)` };
  }
  if (animation === 'fade_in') {
    const op = Math.min(1, Math.max(0.08, elapsed / 0.28));
    return { opacity: op, transform: 'none' };
  }
  if (animation === 'fade_out_2s') {
    const op =
      elapsed < 2.0
        ? Math.min(1, Math.max(0.1, elapsed / 0.25))
        : Math.max(0, 1 - (elapsed - 2.0) / 0.35);
    return { opacity: op, transform: 'none' };
  }
  if (animation === 'pulse') {
    const sc = 1 + 0.04 * Math.sin(currentTime * 5);
    const op = 0.88 + 0.12 * Math.sin(currentTime * 5);
    return { opacity: op, transform: `scale(${sc.toFixed(3)})` };
  }
  return { opacity: 1, transform: 'none' };
}

function computeMotionTransform(
  motionType: string,
  intensity: number,
  currentTime: number,
  boundaries: number[]
): string {
  if (!motionType || motionType === 'none' || intensity <= 0) {
    return 'none';
  }
  let segStart = 0;
  for (const b of boundaries) {
    if (b <= currentTime) segStart = b;
    else break;
  }
  const elapsedSeg = Math.max(0, currentTime - segStart);
  const k = Math.max(0.1, Math.min(2, intensity));

  if (motionType === 'zoom_punch') {
    const sc = 1 + 0.08 * k * Math.exp(-elapsedSeg * 6);
    return `scale(${sc.toFixed(4)})`;
  }
  if (motionType === 'shake_hit') {
    const decay = Math.exp(-elapsedSeg * 11) * k;
    const sx = elapsedSeg < 0.35 ? Math.sin(elapsedSeg * 95) * 14 * decay : 0;
    const sy = elapsedSeg < 0.35 ? Math.cos(elapsedSeg * 115) * 10 * decay : 0;
    const sc = 1 + 0.04 * decay;
    return `translate(${sx.toFixed(1)}px, ${sy.toFixed(1)}px) scale(${sc.toFixed(4)})`;
  }
  if (motionType === 'slow_zoom') {
    const sc = 1 + 0.08 * k * Math.min(1, currentTime / 12);
    return `scale(${sc.toFixed(4)})`;
  }
  if (motionType === 'ken_burns') {
    const p = Math.min(1, currentTime / 12);
    const sc = 1.03 + 0.08 * k * p;
    const tx = -16 * k * p;
    const ty = -10 * k * p;
    return `scale(${sc.toFixed(4)}) translate(${tx.toFixed(1)}px, ${ty.toFixed(1)}px)`;
  }
  if (motionType === 'float_drift' || motionType === 'continuous_drift') {
    const tx = Math.sin(currentTime * 1.1) * 12 * k;
    const ty = Math.cos(currentTime * 0.85) * 8 * k;
    return `scale(${(1.04 + 0.02 * k).toFixed(4)}) translate(${tx.toFixed(1)}px, ${ty.toFixed(1)}px)`;
  }
  if (motionType === 'macro_focus') {
    const sc = 1.05 + 0.03 * k * Math.sin(currentTime * 1.5);
    return `scale(${sc.toFixed(4)})`;
  }
  return 'none';
}

function getTransitionLayerStyles(
  transType: string,
  progress: number
): { outgoing: React.CSSProperties; incoming: React.CSSProperties } {
  const p = progress < 0.5 ? 2 * progress * progress : 1 - Math.pow(-2 * progress + 2, 2) / 2;
  const t = transType.toLowerCase().replace(/-/g, '_');

  if (t === 'slideleft' || t === 'smoothleft' || t === 'whip_left' || t === 'whipleft') {
    return {
      outgoing: { opacity: 1, zIndex: 1, transform: `translateX(${(-p * 100).toFixed(2)}%)` },
      incoming: { opacity: 1, zIndex: 2, transform: `translateX(${((1 - p) * 100).toFixed(2)}%)` },
    };
  }
  if (t === 'slideright' || t === 'smoothright' || t === 'whip_right' || t === 'whipright') {
    return {
      outgoing: { opacity: 1, zIndex: 1, transform: `translateX(${(p * 100).toFixed(2)}%)` },
      incoming: { opacity: 1, zIndex: 2, transform: `translateX(${(-(1 - p) * 100).toFixed(2)}%)` },
    };
  }
  if (t === 'slideup' || t === 'smoothup' || t === 'swish_up' || t === 'swishup') {
    return {
      outgoing: { opacity: 1, zIndex: 1, transform: `translateY(${(-p * 100).toFixed(2)}%)` },
      incoming: { opacity: 1, zIndex: 2, transform: `translateY(${((1 - p) * 100).toFixed(2)}%)` },
    };
  }
  if (t === 'slidedown' || t === 'smoothdown') {
    return {
      outgoing: { opacity: 1, zIndex: 1, transform: `translateY(${(p * 100).toFixed(2)}%)` },
      incoming: { opacity: 1, zIndex: 2, transform: `translateY(${(-(1 - p) * 100).toFixed(2)}%)` },
    };
  }
  if (t === 'wipeleft') {
    return {
      outgoing: { opacity: 1, zIndex: 1 },
      incoming: { opacity: 1, zIndex: 2, clipPath: `inset(0 ${((1 - p) * 100).toFixed(1)}% 0 0)` },
    };
  }
  if (t === 'wiperight') {
    return {
      outgoing: { opacity: 1, zIndex: 1 },
      incoming: { opacity: 1, zIndex: 2, clipPath: `inset(0 0 0 ${((1 - p) * 100).toFixed(1)}%)` },
    };
  }
  if (t === 'circleopen' || t === 'circleclose') {
    return {
      outgoing: { opacity: 1, zIndex: 1 },
      incoming: { opacity: 1, zIndex: 2, clipPath: `circle(${(p * 115).toFixed(1)}% at 50% 50%)` },
    };
  }
  if (t === 'zoomin' || t === 'snap_zoom' || t === 'snapzoom') {
    return {
      outgoing: { opacity: 1, zIndex: 1, transform: `scale(${(1 + 0.22 * p).toFixed(3)})` },
      incoming: { opacity: p, zIndex: 2, transform: `scale(${(0.86 + 0.14 * p).toFixed(3)})` },
    };
  }
  // Default CapCut cross dissolve / fade (never dips to black)
  return {
    outgoing: { opacity: 1, zIndex: 1 },
    incoming: { opacity: p, zIndex: 2 },
  };
}

export const CanvasStage: React.FC<CanvasStageProps> = ({
  spec,
  layoutLayers,
  selected,
  onSelect,
  onUpdateSpec,
  currentTime,
  totalDuration = 15,
  isPlaying = false,
  loop = true,
  onTogglePlay,
  onSeek,
  onToggleLoop,
  onDuplicateSelected,
  onDeleteSelected,
  segmentBoundaries = [0],
  clipsPool = [],
  segments = [],
  musicMuted = false,
  onToggleMusicMute,
  clipMuted = true,
  onToggleClipMute,
  backdropClipUrl,
  backdropThumbUrl,
  availableFonts,
  availableAssets,
  sampleTexts,
}) => {
  const outerRef = useRef<HTMLDivElement | null>(null);
  const videoRefs = useRef<Record<number, HTMLVideoElement | null>>({});
  const [scale, setScale] = useState(0.28);
  const [showSafeZone, setShowSafeZone] = useState(true);
  const [showThirds, setShowThirds] = useState(false);
  const [snapEnabled, setSnapEnabled] = useState(true);
  const [snapGuides, setSnapGuides] = useState<{ vx: number | null; hy: number | null }>({ vx: null, hy: null });
  const loadedFontsRef = useRef<Set<string>>(new Set());

  const canvasW = spec.canvas.width || 1080;
  const canvasH = spec.canvas.height || 1920;

  // Build deduplicated preloaded video deck from active product clips / timeline segments
  const deckClips = useMemo<StudioClipPoolItem[]>(() => {
    const map = new Map<number, StudioClipPoolItem>();
    for (const seg of segments) {
      if (seg.clip_id && seg.clip_id > 0) {
        const found = clipsPool.find((c) => c.id === seg.clip_id);
        if (found && !map.has(found.id)) map.set(found.id, found);
      }
    }
    if (map.size === 0 && clipsPool.length > 0) {
      for (const c of clipsPool.slice(0, 8)) {
        map.set(c.id, c);
      }
    }
    if (map.size === 0 && backdropClipUrl) {
      map.set(-1, {
        id: -1,
        filename: 'preview',
        stream_url: backdropClipUrl,
        thumbnail_url: backdropThumbUrl || '',
      });
    }
    return Array.from(map.values());
  }, [clipsPool, segments, backdropClipUrl, backdropThumbUrl]);

  // Determine current segment, previous segment, and active CapCut transition progress
  const playbackSeg = useMemo(() => {
    if (!segments.length) {
      return { activeSegIdx: 0, activeClipId: deckClips[0]?.id ?? null, prevClipId: null as number | null, inTransition: false, progress: 1, transType: 'dissolve' };
    }
    let idx = segments.findIndex((s) => currentTime >= s.start && currentTime < s.end);
    if (idx === -1) {
      idx = currentTime >= segments[segments.length - 1].start ? segments.length - 1 : 0;
    }
    const curSeg = segments[idx];
    const prevSeg = idx > 0 ? segments[idx - 1] : null;
    const rawActiveId = curSeg?.clip_id && deckClips.some((c) => c.id === curSeg.clip_id) ? curSeg.clip_id : (deckClips[idx % Math.max(1, deckClips.length)]?.id ?? null);
    const rawPrevId = prevSeg
      ? (prevSeg.clip_id && deckClips.some((c) => c.id === prevSeg.clip_id) ? prevSeg.clip_id : (deckClips[(idx - 1) % Math.max(1, deckClips.length)]?.id ?? null))
      : null;

    const transItems = spec.transitions.transitions || [];
    const primaryTrans = transItems[idx % Math.max(1, transItems.length)] || transItems[0];
    const transType = primaryTrans?.type || 'dissolve';
    const transDur = Math.min(0.5, Math.max(0.18, primaryTrans?.duration || 0.25));
    const elapsedInSeg = Math.max(0, currentTime - (curSeg?.start || 0));
    const activeTrans =
      Boolean(spec.transitions.enabled) &&
      idx > 0 &&
      rawPrevId !== null &&
      rawActiveId !== null &&
      rawPrevId !== rawActiveId &&
      elapsedInSeg < transDur;

    return {
      activeSegIdx: idx,
      activeClipId: rawActiveId,
      prevClipId: rawPrevId,
      inTransition: activeTrans,
      progress: activeTrans ? Math.max(0, Math.min(1, elapsedInSeg / transDur)) : 1,
      transType,
    };
  }, [segments, currentTime, deckClips, spec.transitions]);

  // Dynamic ResizeObserver exact scaling
  useEffect(() => {
    const el = outerRef.current;
    if (!el) return;
    const measure = () => {
      const rect = el.getBoundingClientRect();
      setScale(computeCanvasScale(Math.max(120, rect.width - 16), Math.max(180, rect.height - 16), canvasW, canvasH));
    };
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [canvasW, canvasH]);

  // Register custom TTF fonts via FontFace API
  useEffect(() => {
    availableFonts.forEach(async (f) => {
      const fam = f.name.replace(/\.[^.]+$/, '');
      if (loadedFontsRef.current.has(fam)) return;
      loadedFontsRef.current.add(fam);
      try {
        const ff = new FontFace(fam, `url(${f.url})`);
        const loaded = await ff.load();
        (document.fonts as any).add(loaded);
      } catch {
        /* fallback gracefully */
      }
    });
  }, [availableFonts]);

  // Sync play/pause & mute state across preloaded multi-clip deck
  useEffect(() => {
    for (const clip of deckClips) {
      const vid = videoRefs.current[clip.id];
      if (!vid) continue;
      vid.muted = clipMuted;
      const shouldRun = isPlaying && (clip.id === playbackSeg.activeClipId || (playbackSeg.inTransition && clip.id === playbackSeg.prevClipId));
      if (shouldRun) {
        if (vid.paused) vid.play().catch(() => {});
      } else {
        if (!vid.paused) vid.pause();
      }
    }
  }, [isPlaying, playbackSeg.activeClipId, playbackSeg.prevClipId, playbackSeg.inTransition, deckClips, clipMuted]);

  // Scrub active deck frame smoothly only when paused (so scrubbing shows exact frames without playback stutter)
  useEffect(() => {
    if (isPlaying || playbackSeg.activeClipId === null) return;
    const vid = videoRefs.current[playbackSeg.activeClipId];
    if (vid && vid.readyState >= 1 && Number.isFinite(vid.duration) && vid.duration > 0) {
      vid.currentTime = currentTime % vid.duration;
    }
  }, [currentTime, isPlaying, playbackSeg.activeClipId]);

  // Keyboard shortcuts: Spacebar (Play/Pause), Delete/Backspace (Remove), Arrow keys (Nudge)
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName?.toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return;

      if (e.code === 'Space' && onTogglePlay) {
        e.preventDefault();
        onTogglePlay();
        return;
      }

      if (!selected) return;

      if ((e.key === 'Delete' || e.key === 'Backspace') && onDeleteSelected) {
        if (selected.kind === 'text' && spec.text_layers[selected.index]?.locked) return;
        e.preventDefault();
        onDeleteSelected();
        return;
      }

      const step = e.shiftKey ? 10 : 2;
      let dx = 0;
      let dy = 0;
      if (e.key === 'ArrowLeft') dx = -step;
      else if (e.key === 'ArrowRight') dx = step;
      else if (e.key === 'ArrowUp') dy = -step;
      else if (e.key === 'ArrowDown') dy = step;
      else return;
      e.preventDefault();

      if (selected.kind === 'text') {
        const tl = spec.text_layers[selected.index];
        if (!tl || tl.locked) return;
        onUpdateSpec((prev) => {
          const layers = [...prev.text_layers];
          const cur = { ...layers[selected.index] };
          const curX = typeof cur.x === 'number' ? cur.x : Math.round(canvasW / 2 - (canvasW * cur.width_ratio) / 2);
          cur.x = dx !== 0 ? Math.max(0, Math.min(canvasW - 40, curX + dx)) : cur.x;
          cur.position_y = Math.max(0, Math.min(canvasH - 40, cur.position_y + dy));
          layers[selected.index] = cur;
          return { ...prev, text_layers: layers };
        });
      } else {
        onUpdateSpec((prev) => {
          const gfxs = [...prev.graphics];
          const cur = { ...gfxs[selected.index] };
          const gx = typeof cur.x === 'number' ? cur.x : Math.round(canvasW / 2 - (cur.width || 160) / 2);
          const gy = typeof cur.y === 'number' ? cur.y : 240;
          cur.x = Math.max(0, Math.min(canvasW - 30, gx + dx));
          cur.y = Math.max(0, Math.min(canvasH - 30, gy + dy));
          gfxs[selected.index] = cur;
          return { ...prev, graphics: gfxs };
        });
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [selected, spec.text_layers, canvasW, canvasH, onUpdateSpec, onTogglePlay, onDeleteSelected]);

  const startDrag = (e: React.PointerEvent, target: SelectedLayerRef, mode: 'move' | 'resize' = 'move') => {
    e.stopPropagation();
    onSelect(target);
    if (!target) return;

    const startClientX = e.clientX;
    const startClientY = e.clientY;
    const initialText = target.kind === 'text' ? spec.text_layers[target.index] : null;
    const initialGfx = target.kind === 'graphic' ? spec.graphics[target.index] : null;
    if (initialText?.locked) return;

    const initX =
      target.kind === 'text'
        ? typeof initialText?.x === 'number'
          ? initialText.x
          : Math.round(canvasW / 2)
        : typeof initialGfx?.x === 'number'
          ? initialGfx.x
          : Math.round(canvasW / 2);
    const initY = target.kind === 'text' ? initialText?.position_y || 240 : typeof initialGfx?.y === 'number' ? initialGfx.y : 240;
    const initWidthRatio = initialText?.width_ratio || 0.8;
    const initGfxW = initialGfx?.width || 180;

    const onMove = (ev: PointerEvent) => {
      const dx = Math.round((ev.clientX - startClientX) / scale);
      const dy = Math.round((ev.clientY - startClientY) / scale);

      if (mode === 'resize') {
        if (target.kind === 'text') {
          const nextRatio = Math.max(0.25, Math.min(0.96, +(initWidthRatio + dx / canvasW).toFixed(2)));
          onUpdateSpec((prev) => {
            const layers = [...prev.text_layers];
            layers[target.index] = { ...layers[target.index], width_ratio: nextRatio };
            return { ...prev, text_layers: layers };
          }, false);
        } else {
          const nextW = Math.max(40, Math.min(900, initGfxW + dx));
          onUpdateSpec((prev) => {
            const gfxs = [...prev.graphics];
            gfxs[target.index] = { ...gfxs[target.index], width: nextW };
            return { ...prev, graphics: gfxs };
          }, false);
        }
        return;
      }

      let nx = initX + dx;
      let ny = initY + dy;
      let guideX: number | null = null;
      let guideY: number | null = null;

      if (snapEnabled) {
        if (Math.abs(nx - canvasW / 2) < 28) {
          nx = Math.round(canvasW / 2);
          guideX = canvasW / 2;
        }
        for (const anchor of [240, Math.round(canvasH / 3), Math.round(canvasH / 2), Math.round((canvasH * 2) / 3), 1410]) {
          if (Math.abs(ny - anchor) < 24) {
            ny = anchor;
            guideY = anchor;
            break;
          }
        }
      }
      setSnapGuides({ vx: guideX, hy: guideY });

      if (target.kind === 'text') {
        const useCenterX = target.kind === 'text' && guideX === canvasW / 2;
        onUpdateSpec((prev) => {
          const layers = [...prev.text_layers];
          layers[target.index] = {
            ...layers[target.index],
            x: useCenterX ? 'center' : Math.max(20, Math.min(canvasW - 40, nx)),
            position_y: Math.max(40, Math.min(canvasH - 80, ny)),
          };
          return { ...prev, text_layers: layers };
        }, false);
      } else {
        onUpdateSpec((prev) => {
          const gfxs = [...prev.graphics];
          gfxs[target.index] = {
            ...gfxs[target.index],
            x: Math.max(0, Math.min(canvasW - 40, nx)),
            y: Math.max(0, Math.min(canvasH - 40, ny)),
          };
          return { ...prev, graphics: gfxs };
        }, false);
      }
    };

    const onUp = () => {
      setSnapGuides({ vx: null, hy: null });
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onUp);
    };
    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onUp);
  };

  const quickAlignSelected = (action: 'center_x' | 'hook_top' | 'basket_cta') => {
    if (!selected) return;
    if (selected.kind === 'text') {
      const tl = spec.text_layers[selected.index];
      if (!tl || tl.locked) return;
      onUpdateSpec((prev) => {
        const layers = [...prev.text_layers];
        const cur = { ...layers[selected.index] };
        if (action === 'center_x') {
          cur.x = 'center';
          cur.align = 'center';
        } else if (action === 'hook_top') {
          cur.position_y = 220;
        } else if (action === 'basket_cta') {
          cur.position_y = 1420;
        }
        layers[selected.index] = cur;
        return { ...prev, text_layers: layers };
      });
    } else {
      onUpdateSpec((prev) => {
        const gfxs = [...prev.graphics];
        const cur = { ...gfxs[selected.index] };
        const gw = cur.width || 180;
        if (action === 'center_x') {
          cur.x = Math.round(canvasW / 2 - gw / 2);
        } else if (action === 'hook_top') {
          cur.y = 200;
        } else if (action === 'basket_cta') {
          cur.y = 1360;
        }
        gfxs[selected.index] = cur;
        return { ...prev, graphics: gfxs };
      });
    }
  };

  const colorFilterCss = useMemo(() => {
    const cg = spec.color_grade;
    const warmHue = cg.warmth > 0 ? `sepia(${Math.min(0.35, cg.warmth * 0.45).toFixed(2)})` : '';
    const bright = 1 + (cg.brightness || 0);
    return `contrast(${cg.contrast}) saturate(${cg.saturation}) brightness(${bright}) ${warmHue}`.trim();
  }, [spec.color_grade]);

  const motionTransformCss = useMemo(() => {
    return computeMotionTransform(
      spec.motion.type,
      spec.motion.intensity ?? 1,
      currentTime,
      segmentBoundaries
    );
  }, [spec.motion.type, spec.motion.intensity, currentTime, segmentBoundaries]);

  const transitionPairStyles = useMemo(() => {
    if (!playbackSeg.inTransition) return null;
    return getTransitionLayerStyles(playbackSeg.transType, playbackSeg.progress);
  }, [playbackSeg.inTransition, playbackSeg.transType, playbackSeg.progress]);

  const assetUrlLookup = (ref: string) => {
    const found = availableAssets.find((a) => a.id === ref);
    if (found) return found.url;
    if (ref.startsWith('builtin:')) return `/api/styles/assets/builtin/${ref.slice(8)}.png`;
    if (ref) return `/api/styles/assets/${ref}`;
    return '';
  };

  const formatFallbackText = (tpl: string | null | undefined, name: string) => {
    const base = tpl || (name === 'title' ? '{title}' : name === 'subtitle' ? '{subtitle}' : name === 'cta' ? 'TAP YELLOW BASKET TO ORDER' : '');
    return base
      .replace('{title}', sampleTexts.title)
      .replace('{subtitle}', sampleTexts.subtitle)
      .replace('{product}', sampleTexts.product)
      .replace('{price}', sampleTexts.price)
      .replace('{cta}', 'TAP YELLOW BASKET TO ORDER');
  };

  const activeDeckClip = deckClips.find((c) => c.id === playbackSeg.activeClipId) || deckClips[0] || null;
  const selText = selected?.kind === 'text' ? spec.text_layers[selected.index] : null;
  const selGfx = selected?.kind === 'graphic' ? spec.graphics[selected.index] : null;
  const selLabel = selText ? selText.name : selGfx ? selGfx.name : null;
  const selCoords = selText
    ? `${typeof selText.x === 'number' ? selText.x : 'C'}, ${selText.position_y}`
    : selGfx
      ? `${typeof selGfx.x === 'number' ? selGfx.x : 'C'}, ${typeof selGfx.y === 'number' ? selGfx.y : 'C'}`
      : '';

  return (
    <div className="flex flex-col h-full min-h-0 gap-1.5">
      {/* Top Canvas Toolbar */}
      <div className="flex items-center justify-between text-xs px-1 shrink-0">
        <div className="flex items-center gap-2 text-neutral-500">
          <span className="font-mono">{canvasW}×{canvasH}</span>
          <span>• {Math.round(scale * 100)}%</span>
          {spec.layout.type !== 'full' && (
            <span className="px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-400 font-medium">
              {spec.layout.type === 'split_v' ? 'Split Vertical' : 'Split Horizontal'}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={() => setShowThirds((v) => !v)}
            className={`px-2 py-1 rounded-control hairline-border inline-flex items-center gap-1 cursor-pointer ${
              showThirds ? 'bg-cyan-500/15 text-cyan-400 border-cyan-500/40' : 'text-neutral-500'
            }`}
            title="Toggle Rule of Thirds Grid"
          >
            <Grid3x3 className="w-3 h-3" /> Grid
          </button>
          <button
            type="button"
            onClick={() => setSnapEnabled((v) => !v)}
            className={`px-2 py-1 rounded-control hairline-border inline-flex items-center gap-1 cursor-pointer ${
              snapEnabled ? 'bg-indigo-500/15 text-indigo-400 border-indigo-500/40' : 'text-neutral-500'
            }`}
            title="Toggle Magnetic Snap Guides"
          >
            <Magnet className="w-3 h-3" /> Snap
          </button>
          <button
            type="button"
            onClick={() => setShowSafeZone((v) => !v)}
            className={`px-2 py-1 rounded-control hairline-border inline-flex items-center gap-1 cursor-pointer ${
              showSafeZone ? 'bg-amber-500/15 text-amber-400 border-amber-500/40' : 'text-neutral-500'
            }`}
            title="Toggle TikTok UI Safe-Zone Guides"
          >
            {showSafeZone ? <Eye className="w-3 h-3" /> : <EyeOff className="w-3 h-3" />} Safe Zone
          </button>
        </div>
      </div>

      {/* Floating CapCut Stage + Selection HUD */}
      <div
        ref={outerRef}
        onClick={() => onSelect(null)}
        className="relative flex-1 min-h-[200px] h-full rounded-card hairline-border bg-[#07070A] flex items-center justify-center overflow-hidden p-2"
      >
        {selected && selLabel && (
          <div
            onClick={(e) => e.stopPropagation()}
            className="absolute top-2 left-1/2 -translate-x-1/2 z-40 px-2 py-1 rounded-full bg-neutral-900/90 border border-white/15 shadow-lg backdrop-blur flex items-center gap-1 text-[11px] text-neutral-200 whitespace-nowrap"
          >
            <span className="px-1.5 py-0.5 rounded-full bg-indigo-600/30 text-indigo-300 font-semibold max-w-[90px] truncate">
              {selLabel}
            </span>
            <span className="font-mono text-[10px] text-neutral-400 pr-1">{selCoords}</span>
            <button
              type="button"
              onClick={() => quickAlignSelected('center_x')}
              className="p-1 rounded hover:bg-white/15 cursor-pointer"
              title="Center Horizontally"
            >
              <AlignCenterHorizontal className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              onClick={() => quickAlignSelected('hook_top')}
              className="p-1 rounded hover:bg-white/15 cursor-pointer"
              title="Snap to Top Hook Zone"
            >
              <ArrowUpToLine className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              onClick={() => quickAlignSelected('basket_cta')}
              className="p-1 rounded hover:bg-white/15 cursor-pointer"
              title="Snap Above Yellow Basket"
            >
              <ArrowDownToLine className="w-3.5 h-3.5" />
            </button>
            {onDuplicateSelected && (
              <button
                type="button"
                onClick={onDuplicateSelected}
                className="p-1 rounded hover:bg-white/15 cursor-pointer"
                title="Duplicate Selected Layer"
              >
                <Copy className="w-3.5 h-3.5" />
              </button>
            )}
            {onDeleteSelected && (
              <button
                type="button"
                onClick={onDeleteSelected}
                className="p-1 rounded hover:bg-red-500/25 text-red-400 cursor-pointer"
                title="Delete Layer (Del)"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        )}

        <div
          style={{
            width: Math.round(canvasW * scale),
            height: Math.round(canvasH * scale),
          }}
          className="relative shadow-2xl rounded-lg overflow-hidden ring-1 ring-white/15 shrink-0"
        >
          {/* Exact 1080x1920 Logical Surface */}
          <div
            style={{
              width: canvasW,
              height: canvasH,
              transform: `scale(${scale})`,
              transformOrigin: 'top left',
            }}
            className="relative bg-gradient-to-b from-slate-900 via-slate-800 to-black select-none overflow-hidden"
          >
            {/* Preloaded Multi-Clip Video Deck + CapCut Transition Compositor + Camera Motion + Color Grade */}
            <div
              style={{
                filter: colorFilterCss,
                transform: motionTransformCss,
                transition: isPlaying ? 'none' : 'transform 120ms ease-out',
              }}
              className="absolute inset-0 bg-black"
            >
              {/* Persistent Thumbnail Cushion underneath video stack (eliminates black flash while buffering) */}
              {(activeDeckClip?.thumbnail_url || backdropThumbUrl) && (
                <img
                  src={activeDeckClip?.thumbnail_url || backdropThumbUrl || ''}
                  alt=""
                  className="absolute inset-0 w-full h-full object-cover opacity-80 pointer-events-none"
                />
              )}

              {deckClips.length > 0 ? (
                deckClips.map((clip) => {
                  const isActive = clip.id === playbackSeg.activeClipId;
                  const isOutgoing = Boolean(transitionPairStyles && clip.id === playbackSeg.prevClipId);
                  let layerStyle: React.CSSProperties = {
                    opacity: 0,
                    zIndex: 0,
                    pointerEvents: 'none',
                  };

                  if (transitionPairStyles) {
                    if (isActive) {
                      layerStyle = transitionPairStyles.incoming;
                    } else if (isOutgoing) {
                      layerStyle = transitionPairStyles.outgoing;
                    }
                  } else if (isActive) {
                    layerStyle = { opacity: 1, zIndex: 2 };
                  }

                  return (
                    <div key={clip.id} style={layerStyle} className="absolute inset-0 overflow-hidden">
                      <video
                        ref={(el) => {
                          videoRefs.current[clip.id] = el;
                        }}
                        src={clip.stream_url}
                        poster={clip.thumbnail_url || undefined}
                        preload="auto"
                        muted={clipMuted}
                        loop
                        playsInline
                        className="w-full h-full object-cover"
                      />
                    </div>
                  );
                })
              ) : (
                <div className="w-full h-full bg-gradient-to-br from-indigo-950 via-slate-900 to-rose-950 flex items-center justify-center">
                  <Grid3x3 className="w-24 h-24 text-white/10" />
                </div>
              )}

              {/* Split Screen divider visual */}
              {spec.layout.type === 'split_v' && (
                <div
                  style={{ height: spec.layout.split_gap || 10, backgroundColor: spec.layout.split_bg_color || '#000' }}
                  className="absolute left-0 right-0 top-1/2 -translate-y-1/2 z-10"
                />
              )}
              {spec.layout.type === 'split_h' && (
                <div
                  style={{ width: spec.layout.split_gap || 10, backgroundColor: spec.layout.split_bg_color || '#000' }}
                  className="absolute top-0 bottom-0 left-1/2 -translate-x-1/2 z-10"
                />
              )}
            </div>

            {spec.color_grade.vignette && (
              <div
                style={{ boxShadow: 'inset 0 0 220px rgba(0,0,0,0.75)' }}
                className="absolute inset-0 pointer-events-none"
              />
            )}

            {/* Rule of Thirds Grid Overlay */}
            {showThirds && (
              <div className="absolute inset-0 pointer-events-none z-25">
                <div className="absolute top-0 bottom-0 left-1/3 w-[2px] bg-white/25" />
                <div className="absolute top-0 bottom-0 left-2/3 w-[2px] bg-white/25" />
                <div className="absolute left-0 right-0 top-1/3 h-[2px] bg-white/25" />
                <div className="absolute left-0 right-0 top-2/3 h-[2px] bg-white/25" />
              </div>
            )}

            {/* Magnetic Snap Guide Lines */}
            {snapGuides.vx !== null && (
              <div style={{ left: snapGuides.vx }} className="absolute top-0 bottom-0 w-[3px] bg-cyan-400/90 z-30 pointer-events-none" />
            )}
            {snapGuides.hy !== null && (
              <div style={{ top: snapGuides.hy }} className="absolute left-0 right-0 h-[3px] bg-cyan-400/90 z-30 pointer-events-none" />
            )}

            {/* Graphic Overlays */}
            {(spec.graphics || []).map((g, idx) => {
              if (!g.visible) return null;
              if (currentTime > 0 && (currentTime < g.start_time || currentTime > g.end_time)) return null;
              const isSel = selected?.kind === 'graphic' && selected.index === idx;
              const gw = g.width || 180;
              const gx = typeof g.x === 'number' ? g.x : Math.round(canvasW / 2 - gw / 2);
              const gy = typeof g.y === 'number' ? g.y : 240;
              const animStyle = computeLayerAnimationStyle(g.animation, currentTime, g.start_time || 0, isPlaying);

              return (
                <div
                  key={g.id || `gfx-${idx}`}
                  onPointerDown={(e) => startDrag(e, { kind: 'graphic', index: idx }, 'move')}
                  style={{
                    left: gx,
                    top: gy,
                    width: gw,
                    opacity: (g.opacity ?? 1) * animStyle.opacity,
                    transform: animStyle.transform,
                  }}
                  className={`absolute z-20 cursor-move ${isSel ? 'ring-4 ring-cyan-400 rounded-md' : 'hover:ring-2 hover:ring-white/60 rounded-md'}`}
                >
                  <img src={assetUrlLookup(g.asset_path)} alt={g.name} className="w-full h-auto pointer-events-none select-none" />
                  {isSel && (
                    <div
                      onPointerDown={(e) => startDrag(e, { kind: 'graphic', index: idx }, 'resize')}
                      className="absolute -right-4 -bottom-4 w-8 h-8 rounded-full bg-cyan-400 border-4 border-white cursor-nwse-resize"
                      title="Drag to resize overlay"
                    />
                  )}
                </div>
              );
            })}

            {/* Text Layers */}
            {spec.text_layers.map((tl, idx) => {
              if (tl.visible === false) return null;
              const st = tl.start || 0;
              const en = tl.end ?? totalDuration;
              if (currentTime > 0 && (currentTime < st || currentTime > en)) return null;

              const serverLayer = layoutLayers.find((l) => l.index === idx);
              const isSel = selected?.kind === 'text' && selected.index === idx;
              const fontFamily = (tl.font_file || 'Anton-Regular.ttf').split('/').pop()?.replace(/\.[^.]+$/, '') || 'sans-serif';
              const fontSize = serverLayer?.font_size || Math.round(tl.max_size * 0.85);
              const colorCss = ffmpegColorToCss(tl.color, '#FFFFFF');
              const strokeCss = ffmpegColorToCss(tl.stroke_color, '#000000');
              const boxCss = ffmpegColorToCss(tl.box_color, 'rgba(0,0,0,0.55)');
              const boxWidthPx = Math.round(canvasW * (tl.width_ratio || 0.8));

              const leftPx =
                typeof tl.x === 'number'
                  ? tl.x
                  : Math.round((canvasW - boxWidthPx) / 2);

              const linesToRender = serverLayer?.lines?.length
                ? serverLayer.lines.map((l) => l.text)
                : [formatFallbackText(tl.text, tl.name)];

              const isSyncedLayout =
                serverLayer &&
                (typeof serverLayer.base_position_y !== 'number' ||
                  serverLayer.base_position_y === Math.round(tl.position_y));
              const effectiveTop =
                isSyncedLayout && serverLayer?.lines?.length
                  ? serverLayer.lines[0].y
                  : tl.position_y;
              const lineStepPx =
                isSyncedLayout && serverLayer?.lines && serverLayer.lines.length > 1
                  ? Math.max(10, serverLayer.lines[1].y - serverLayer.lines[0].y)
                  : Math.max(10, Math.round(fontSize * 0.90) + Math.max(8, Math.round(fontSize * 0.24)));
              const cssLineHeightPx = tl.box
                ? Math.round(fontSize * 1.04)
                : Math.round(fontSize * 0.90);
              const rowGapPx = Math.max(4, lineStepPx - cssLineHeightPx);

              const animStyle = computeLayerAnimationStyle(tl.animation, currentTime, st, isPlaying);

              return (
                <div
                  key={tl.id || `txt-${idx}`}
                  onPointerDown={(e) => startDrag(e, { kind: 'text', index: idx }, 'move')}
                  style={{
                    left: leftPx,
                    top: effectiveTop - 8,
                    width: boxWidthPx,
                    textAlign: tl.align || 'center',
                    opacity: animStyle.opacity,
                    transform: animStyle.transform,
                  }}
                  className={`absolute z-20 cursor-move p-2 rounded-lg transition-shadow ${
                    isSel ? 'ring-4 ring-indigo-400 bg-indigo-500/10' : 'hover:ring-2 hover:ring-white/50'
                  }`}
                >
                  <div
                    className="flex flex-col"
                    style={{
                      rowGap: rowGapPx,
                      alignItems: tl.align === 'left' ? 'flex-start' : tl.align === 'right' ? 'flex-end' : 'center',
                    }}
                  >
                    {linesToRender.map((txt, li) => (
                      <div
                        key={li}
                        style={{
                          fontFamily: `"${fontFamily}", sans-serif`,
                          fontSize,
                          lineHeight: `${cssLineHeightPx}px`,
                          color: colorCss,
                          WebkitTextStroke: tl.stroke_width ? `${Math.max(1, tl.stroke_width * 0.8)}px ${strokeCss}` : undefined,
                          textShadow: `${tl.shadow_x ?? 2}px ${tl.shadow_y ?? 3}px 8px rgba(0,0,0,0.75)`,
                          backgroundColor: tl.box ? boxCss : 'transparent',
                          padding: tl.box ? `${Math.max(6, Math.round((tl.box_border_w || 12) * 0.7))}px ${Math.max(12, Math.round((tl.box_border_w || 12) * 1.15))}px` : 0,
                          borderRadius: tl.box ? 14 : 0,
                        }}
                        className="font-bold whitespace-pre-wrap break-words max-w-full"
                      >
                        {txt}
                      </div>
                    ))}
                  </div>

                  {isSel && !tl.locked && (
                    <div
                      onPointerDown={(e) => startDrag(e, { kind: 'text', index: idx }, 'resize')}
                      className="absolute right-0 top-1/2 -translate-y-1/2 translate-x-1/2 w-7 h-14 rounded-full bg-indigo-500 border-4 border-white cursor-ew-resize"
                      title="Drag horizontally to adjust width_ratio"
                    />
                  )}
                </div>
              );
            })}

            {/* TikTok UI Safe-Zone Guides */}
            {showSafeZone && (
              <div className="absolute inset-0 pointer-events-none z-30">
                <div className="absolute top-0 left-0 right-0 h-[120px] bg-red-500/15 border-b-2 border-dashed border-red-400/70 flex items-end justify-center pb-2">
                  <span className="text-[22px] font-mono text-red-200 bg-black/50 px-3 py-0.5 rounded">
                    TOP SAFE MARGIN (120px)
                  </span>
                </div>
                <div className="absolute right-0 top-[760px] bottom-[360px] w-[140px] bg-red-500/15 border-l-2 border-dashed border-red-400/70 flex flex-col items-center justify-around py-12">
                  <div className="w-16 h-16 rounded-full border-2 border-white/40 bg-black/30" />
                  <div className="w-16 h-16 rounded-full border-2 border-white/40 bg-black/30" />
                  <div className="w-16 h-16 rounded-full border-2 border-white/40 bg-black/30" />
                </div>
                <div className="absolute bottom-0 left-0 right-0 h-[360px] bg-red-500/15 border-t-2 border-dashed border-red-400/70 p-6 flex flex-col justify-end gap-3">
                  <div className="w-72 h-14 rounded-lg bg-amber-400/30 border-2 border-amber-300/70 flex items-center justify-center text-[24px] font-bold text-amber-100">
                    YELLOW BASKET
                  </div>
                  <div className="text-[22px] font-mono text-red-200">BOTTOM CAPTION / MUSIC SAFE ZONE (360px)</div>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Integrated CapCut Transport Bar */}
      <div className="flex items-center justify-between px-2 py-1 rounded-control hairline-border bg-black/[0.04] dark:bg-white/[0.04] text-xs shrink-0">
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => onSeek?.(0)}
            className="p-1 rounded hover:bg-black/10 dark:hover:bg-white/10 text-neutral-500 hover:text-current cursor-pointer"
            title="Jump to 0.0s"
          >
            <SkipBack className="w-3.5 h-3.5" />
          </button>
          <button
            type="button"
            onClick={() => onTogglePlay?.()}
            className="w-7 h-7 rounded-full bg-indigo-600 hover:bg-indigo-500 text-white flex items-center justify-center cursor-pointer shadow-sm"
            title={isPlaying ? 'Pause (Space)' : 'Play Preview (Space)'}
          >
            {isPlaying ? <Pause className="w-3.5 h-3.5" /> : <Play className="w-3.5 h-3.5 ml-0.5" />}
          </button>
          <button
            type="button"
            onClick={() => onToggleLoop?.()}
            className={`p-1 rounded cursor-pointer transition-colors ${
              loop ? 'bg-indigo-500/20 text-indigo-400' : 'text-neutral-500 hover:text-current'
            }`}
            title="Toggle Loop Playback"
          >
            <Repeat className="w-3.5 h-3.5" />
          </button>
        </div>

        <div className="font-mono text-[11px] flex items-center gap-1">
          <span className="font-semibold text-indigo-400">{formatTimecode(currentTime)}</span>
          <span className="text-neutral-500">/</span>
          <span className="text-neutral-400">{formatTimecode(totalDuration)}</span>
        </div>

        <div className="flex items-center gap-1">
          {onToggleMusicMute && (
            <button
              type="button"
              onClick={onToggleMusicMute}
              className={`px-1.5 py-0.5 rounded hairline-border inline-flex items-center gap-1 text-[10px] font-medium cursor-pointer ${
                musicMuted ? 'text-neutral-500 opacity-70' : 'bg-amber-500/15 text-amber-400 border-amber-500/40'
              }`}
              title={musicMuted ? 'Unmute Studio Music / Beat Synth' : 'Mute Studio Music'}
            >
              {musicMuted ? <VolumeX className="w-3 h-3" /> : <Music className="w-3 h-3" />}
              <span>Music</span>
            </button>
          )}
          {onToggleClipMute && (
            <button
              type="button"
              onClick={onToggleClipMute}
              className={`px-1.5 py-0.5 rounded hairline-border inline-flex items-center gap-1 text-[10px] font-medium cursor-pointer ${
                clipMuted ? 'text-neutral-500 opacity-70' : 'bg-emerald-500/15 text-emerald-400 border-emerald-500/40'
              }`}
              title={clipMuted ? 'Unmute Clip Audio' : 'Mute Clip Audio'}
            >
              {clipMuted ? <VolumeX className="w-3 h-3" /> : <Film className="w-3 h-3" />}
              <span>Clip</span>
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
