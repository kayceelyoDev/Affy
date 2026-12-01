export interface StyleMeta {
  niche: string[];
  tags: string[];
  author: string;
  preview_text: string;
  auto_rotate: boolean;
  favorite: boolean;
}

export interface CanvasConfig {
  width: number;
  height: number;
  fps: number;
  crf: number;
  preset: string;
  pixel_format: string;
}

export interface LayoutConfig {
  type: 'full' | 'split_v' | 'split_h';
  safe_zone: 'tiktok' | 'none';
  split_gap: number;
  split_bg_color: string;
}

export interface ClipRules {
  min_count: number;
  max_count: number;
  target_seg: number;
  min_duration: number;
  max_duration: number;
  crop_mode: 'auto' | 'smart' | 'adaptive' | 'cover' | 'contain_blur';
  order: 'random' | 'chronological' | 'longest_first';
  hook_clip: 'first' | 'most_motion' | 'longest';
  max_reuse: number;
}

export interface CutLogic {
  mode: 'beat_synced' | 'fixed' | 'pattern';
  fixed_duration: number;
  beats_per_cut?: number | null;
  pattern: number[];
  hook_hold_sec?: number | null;
  end_hold_sec?: number | null;
}

export interface TransitionItem {
  type: string;
  duration: number;
  weight: number;
}

export interface TransitionConfig {
  enabled: boolean;
  mode: 'baked' | 'xfade';
  transitions: TransitionItem[];
}

export interface TextLayerConfig {
  id?: string | null;
  name: string;
  text?: string | null;
  font_file: string;
  color: string;
  stroke_color: string;
  stroke_width: number;
  x: number | string;
  position_y: number;
  max_size: number;
  min_size: number;
  width_ratio: number;
  align: 'left' | 'center' | 'right';
  case: 'upper' | 'lower' | 'title' | 'none';
  box: boolean;
  box_color: string;
  box_border_w: number;
  animation: 'none' | 'fade_out_2s' | 'fade_in' | 'pop' | 'slide_up' | 'pulse';
  shadow_color: string;
  shadow_x: number;
  shadow_y: number;
  start: number;
  end?: number | null;
  start_from_end?: number | null;
  visible: boolean;
  locked: boolean;
}

export interface GraphicConfig {
  id?: string | null;
  name: string;
  asset_path: string;
  x: number | string;
  y: number | string;
  width?: number | null;
  opacity: number;
  start_time: number;
  end_time: number;
  animation: 'none' | 'pop' | 'fade_in' | 'pulse';
  visible: boolean;
}

export interface MotionConfig {
  type: string;
  intensity: number;
  smooth: boolean;
}

export interface ColorGradeConfig {
  contrast: number;
  saturation: number;
  brightness: number;
  gamma: number;
  sharpness: number;
  vignette: boolean;
  grain: number;
  warmth: number;
  custom_vf?: string | null;
  custom_af?: string | null;
}

export interface AudioConfig {
  target_lufs: number;
  fade_out_sec: number;
  ducking: boolean;
  normalize: boolean;
}

export interface MusicSelectionConfig {
  mode: 'any' | 'fixed' | 'tag';
  track_id?: number | null;
  bpm_range?: number[] | null;
  tags: string[];
  safe_only: boolean;
  auto_sync_beat?: boolean;
}

export interface StyleSpec {
  id: string;
  name: string;
  version: string;
  description: string;
  meta: StyleMeta;
  canvas: CanvasConfig;
  layout: LayoutConfig;
  clip_rules: ClipRules;
  cut_logic: CutLogic;
  transitions: TransitionConfig;
  text_layers: TextLayerConfig[];
  graphics: GraphicConfig[];
  motion: MotionConfig;
  color_grade: ColorGradeConfig;
  audio: AudioConfig;
  music_selection?: MusicSelectionConfig;
}

export interface StyleSummary {
  id: string;
  name: string;
  description: string;
  crop_mode: string;
  cut_mode: string;
  transitions_enabled: boolean;
  is_default: boolean;
  is_custom: boolean;
  has_override?: boolean;
  invalid?: boolean;
  error?: string;
  poster_url?: string;
  niche?: string;
  favorite?: boolean;
  spec: StyleSpec | null;
}

export interface LaidOutLine {
  text: string;
  width: number;
  x: number;
  y: number;
}

export interface LaidOutLayer {
  index: number;
  name: string;
  font_file: string;
  font_size: number;
  color: string;
  stroke_color: string;
  stroke_width: number;
  box: boolean;
  box_color: string;
  box_border_w: number;
  align: 'left' | 'center' | 'right';
  x_anchor: number | string;
  position_y: number;
  base_position_y?: number;
  start: number;
  end: number;
  lines: LaidOutLine[];
}

export interface ValidationReport {
  ok: boolean;
  errors: Array<{ path: string; message: string }>;
  warnings: Array<{ path: string; message: string }>;
  unsupported: Array<{ path: string; message: string }>;
  normalized_spec: StyleSpec | null;
}

export interface TimelineSegment {
  index: number;
  start: number;
  end: number;
  duration: number;
  clip_id: number | null;
  clip_name: string;
  thumbnail_url?: string | null;
}

export interface PlanPreviewResponse {
  total_duration: number;
  music_offset?: number;
  bpm: number;
  beats_per_cut: number | number[];
  beat_markers: number[];
  segments: TimelineSegment[];
  track?: {
    id: number;
    title: string;
    bpm: number;
    duration: number;
    beat_ok?: boolean;
    stream_url?: string;
  } | null;
}

export function computeCanvasScale(
  containerWidth: number,
  containerHeight: number,
  canvasWidth = 1080,
  canvasHeight = 1920
): number {
  if (containerWidth <= 0 || containerHeight <= 0 || canvasWidth <= 0 || canvasHeight <= 0) {
    return 0.25;
  }
  return Math.min(containerWidth / canvasWidth, containerHeight / canvasHeight);
}

export function ffmpegColorToCss(raw?: string, fallback = '#FFFFFF'): string {
  if (!raw) return fallback;
  const s = raw.trim();
  const [col, alphaStr] = s.split('@');
  let hex = col;
  if (col.startsWith('0x') || col.startsWith('0X')) {
    hex = '#' + col.slice(2);
  }
  const named: Record<string, string> = {
    black: '#000000',
    white: '#FFFFFF',
    red: '#EF4444',
    yellow: '#FACC15',
    blue: '#3B82F6',
    green: '#22C55E',
  };
  if (named[hex.toLowerCase()]) hex = named[hex.toLowerCase()];
  if (!alphaStr) return hex;
  const parsed = parseFloat(alphaStr);
  const a = Number.isNaN(parsed) ? 1 : Math.max(0, Math.min(1, parsed));
  const clean = hex.replace('#', '');
  if (clean.length === 6) {
    const r = parseInt(clean.slice(0, 2), 16);
    const g = parseInt(clean.slice(2, 4), 16);
    const b = parseInt(clean.slice(4, 6), 16);
    return `rgba(${r}, ${g}, ${b}, ${a})`;
  }
  return hex;
}

export const STARTER_V2_TEMPLATE: Partial<StyleSpec> = {
  id: 'custom_creator_template',
  name: 'Creator Custom Style',
  version: '2.0',
  description: 'Clean StyleSpec v2 starter template for Affiliate Autopilot',
  meta: { niche: ['universal'], tags: ['custom'], author: 'creator', preview_text: '', auto_rotate: true, favorite: false },
  canvas: { width: 1080, height: 1920, fps: 30, crf: 20, preset: 'veryfast', pixel_format: 'yuv420p' },
  layout: { type: 'full', safe_zone: 'tiktok', split_gap: 8, split_bg_color: '#000000' },
  clip_rules: { min_count: 3, max_count: 10, target_seg: 1.8, min_duration: 10, max_duration: 20, crop_mode: 'cover', order: 'random', hook_clip: 'first', max_reuse: 2 },
  cut_logic: { mode: 'pattern', fixed_duration: 1.8, beats_per_cut: 2, pattern: [2, 1, 2], hook_hold_sec: 1.8, end_hold_sec: 2.0 },
  transitions: { enabled: true, mode: 'xfade', transitions: [{ type: 'fade', duration: 0.2, weight: 2 }] },
  motion: { type: 'zoom_punch', intensity: 1.0, smooth: true },
  color_grade: { contrast: 1.08, saturation: 1.15, brightness: 0.02, gamma: 1.0, sharpness: 0.7, vignette: false, grain: 0.0, warmth: 0.05 },
  text_layers: [
    {
      name: 'title',
      text: '{title}',
      font_file: 'fonts/Montserrat-Black.ttf',
      color: '#FFFFFF',
      stroke_color: '#000000',
      stroke_width: 6,
      x: 'center',
      position_y: 250,
      max_size: 96,
      min_size: 46,
      width_ratio: 0.82,
      align: 'center',
      case: 'upper',
      box: false,
      box_color: 'black@0.55',
      box_border_w: 14,
      animation: 'pop',
      shadow_color: 'black@0.8',
      shadow_x: 3,
      shadow_y: 4,
      start: 0,
      end: 4.0,
      visible: true,
      locked: false,
    },
    {
      name: 'cta',
      text: '{cta}',
      font_file: 'fonts/Poppins-Bold.ttf',
      color: '#111827',
      stroke_color: 'black@0.0',
      stroke_width: 0,
      x: 'center',
      position_y: 1410,
      max_size: 44,
      min_size: 28,
      width_ratio: 0.78,
      align: 'center',
      case: 'upper',
      box: true,
      box_color: '#FACC15@0.95',
      box_border_w: 16,
      animation: 'slide_up',
      shadow_color: 'black@0.3',
      shadow_x: 0,
      shadow_y: 2,
      start: 1.2,
      visible: true,
      locked: false,
    },
  ],
  graphics: [],
  music_selection: { mode: 'any', track_id: null, bpm_range: null, tags: [], safe_only: false, auto_sync_beat: true },
};
