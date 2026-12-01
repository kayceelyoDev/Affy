import { ColorGradeConfig, MotionConfig, TextLayerConfig } from './types';

export interface CapCutTextPreset {
  id: string;
  label: string;
  tag: string;
  defaultText: string;
  style: Pick<
    TextLayerConfig,
    | 'font_file'
    | 'color'
    | 'stroke_color'
    | 'stroke_width'
    | 'box'
    | 'box_color'
    | 'box_border_w'
    | 'animation'
    | 'case'
    | 'shadow_color'
    | 'shadow_x'
    | 'shadow_y'
  >;
}

export const CAPCUT_TEXT_PRESETS: CapCutTextPreset[] = [
  {
    id: 'hormozi_yellow',
    label: 'Hormozi Impact',
    tag: 'Hook',
    defaultText: '{title}',
    style: {
      font_file: 'fonts/Montserrat-Black.ttf',
      color: '#FACC15',
      stroke_color: '#000000',
      stroke_width: 7,
      box: false,
      box_color: 'black@0.55',
      box_border_w: 14,
      animation: 'pop',
      case: 'upper',
      shadow_color: 'black@0.9',
      shadow_x: 4,
      shadow_y: 4,
    },
  },
  {
    id: 'tiktok_pill_cta',
    label: 'TikTok Yellow Pill',
    tag: 'CTA',
    defaultText: 'TAP YELLOW BASKET!',
    style: {
      font_file: 'fonts/Poppins-Bold.ttf',
      color: '#111827',
      stroke_color: '#000000',
      stroke_width: 0,
      box: true,
      box_color: '#FACC15@0.96',
      box_border_w: 16,
      animation: 'pulse',
      case: 'upper',
      shadow_color: 'black@0.35',
      shadow_x: 0,
      shadow_y: 2,
    },
  },
  {
    id: 'red_flash_deal',
    label: 'Flash Sale Alert',
    tag: 'Promo',
    defaultText: 'LIMITED OFFER {price}',
    style: {
      font_file: 'fonts/BebasNeue-Regular.ttf',
      color: '#FFFFFF',
      stroke_color: '#000000',
      stroke_width: 2,
      box: true,
      box_color: '#DC2626@0.95',
      box_border_w: 16,
      animation: 'pop',
      case: 'upper',
      shadow_color: 'black@0.75',
      shadow_x: 2,
      shadow_y: 3,
    },
  },
  {
    id: 'neon_cyber',
    label: 'Neon Tech Pop',
    tag: 'Tech',
    defaultText: '{subtitle}',
    style: {
      font_file: 'fonts/Oswald-Bold.ttf',
      color: '#38BDF8',
      stroke_color: '#0F172A',
      stroke_width: 5,
      box: false,
      box_color: '#0F172A@0.75',
      box_border_w: 12,
      animation: 'slide_up',
      case: 'upper',
      shadow_color: '#0284C7@0.95',
      shadow_x: 3,
      shadow_y: 4,
    },
  },
  {
    id: 'clean_minimal',
    label: 'Minimal Dark Pill',
    tag: 'Clean',
    defaultText: '{subtitle}',
    style: {
      font_file: 'fonts/Inter-Bold.ttf',
      color: '#FFFFFF',
      stroke_color: '#000000',
      stroke_width: 0,
      box: true,
      box_color: '#09090B@0.78',
      box_border_w: 14,
      animation: 'fade_in',
      case: 'title',
      shadow_color: 'black@0.4',
      shadow_x: 0,
      shadow_y: 2,
    },
  },
  {
    id: 'budol_gold',
    label: 'PH Budol Gold',
    tag: 'Viral',
    defaultText: '{title}',
    style: {
      font_file: 'fonts/Anton-Regular.ttf',
      color: '#FDE047',
      stroke_color: '#713F12',
      stroke_width: 6,
      box: false,
      box_color: 'black@0.55',
      box_border_w: 12,
      animation: 'pop',
      case: 'upper',
      shadow_color: 'black@0.9',
      shadow_x: 4,
      shadow_y: 5,
    },
  },
  {
    id: 'beauty_editorial',
    label: 'Soft Editorial',
    tag: 'Beauty',
    defaultText: '{title}',
    style: {
      font_file: 'fonts/DMSerifDisplay-Regular.ttf',
      color: '#FFF1F2',
      stroke_color: '#881337',
      stroke_width: 2,
      box: true,
      box_color: '#FB7185@0.75',
      box_border_w: 14,
      animation: 'fade_in',
      case: 'title',
      shadow_color: 'black@0.5',
      shadow_x: 1,
      shadow_y: 2,
    },
  },
  {
    id: 'emerald_verified',
    label: 'Verified Deal Tag',
    tag: 'Trust',
    defaultText: 'SULIT CHECKED {price}',
    style: {
      font_file: 'fonts/Montserrat-ExtraBold.ttf',
      color: '#FFFFFF',
      stroke_color: '#064E3B',
      stroke_width: 0,
      box: true,
      box_color: '#059669@0.92',
      box_border_w: 14,
      animation: 'slide_up',
      case: 'upper',
      shadow_color: 'black@0.45',
      shadow_x: 1,
      shadow_y: 2,
    },
  },
];

export interface CapCutLookPreset {
  id: string;
  label: string;
  subtitle: string;
  previewGradient: string;
  color_grade: Partial<ColorGradeConfig>;
  motion: Partial<MotionConfig>;
}

export const CAPCUT_LOOK_PRESETS: CapCutLookPreset[] = [
  {
    id: 'commercial_pop',
    label: 'Vibrant Commercial',
    subtitle: 'Zoom Punch • Punchy LUT',
    previewGradient: 'linear-gradient(135deg, #f97316, #ec4899)',
    color_grade: { contrast: 1.12, saturation: 1.24, brightness: 0.03, warmth: 0.06, sharpness: 1.25, vignette: false, grain: 0 },
    motion: { type: 'zoom_punch', intensity: 1.1, smooth: true },
  },
  {
    id: 'golden_hour',
    label: 'Golden Hour Glow',
    subtitle: 'Slow Zoom • Warm Skin',
    previewGradient: 'linear-gradient(135deg, #f59e0b, #b45309)',
    color_grade: { contrast: 1.06, saturation: 1.18, brightness: 0.04, warmth: 0.24, sharpness: 0.9, vignette: true, grain: 2 },
    motion: { type: 'slow_zoom', intensity: 0.9, smooth: true },
  },
  {
    id: 'crisp_tech',
    label: 'Crisp Tech Studio',
    subtitle: 'Ken Burns • Cool Sharp',
    previewGradient: 'linear-gradient(135deg, #0ea5e9, #312e81)',
    color_grade: { contrast: 1.18, saturation: 1.05, brightness: 0.0, warmth: -0.14, sharpness: 1.5, vignette: true, grain: 0 },
    motion: { type: 'ken_burns', intensity: 1.0, smooth: true },
  },
  {
    id: 'beauty_soft',
    label: 'Beauty Soft Skin',
    subtitle: 'Float Drift • Pastel Glow',
    previewGradient: 'linear-gradient(135deg, #fbcfe8, #f472b6)',
    color_grade: { contrast: 0.96, saturation: 1.12, brightness: 0.06, warmth: 0.1, sharpness: 0.65, vignette: false, grain: 0 },
    motion: { type: 'float_drift', intensity: 0.75, smooth: true },
  },
  {
    id: 'viral_shake_beat',
    label: 'Viral Shake + Cut',
    subtitle: 'Shake Hit • High Contrast',
    previewGradient: 'linear-gradient(135deg, #ef4444, #9333ea)',
    color_grade: { contrast: 1.16, saturation: 1.28, brightness: 0.02, warmth: 0.04, sharpness: 1.3, vignette: false, grain: 1.5 },
    motion: { type: 'shake_hit', intensity: 1.35, smooth: true },
  },
  {
    id: 'moody_cinema',
    label: 'Cinematic Dark',
    subtitle: 'Slow Zoom • Deep Shadow',
    previewGradient: 'linear-gradient(135deg, #1e293b, #09090b)',
    color_grade: { contrast: 1.24, saturation: 0.88, brightness: -0.04, warmth: -0.08, sharpness: 1.1, vignette: true, grain: 5.5 },
    motion: { type: 'slow_zoom', intensity: 0.85, smooth: true },
  },
  {
    id: 'retro_film',
    label: 'Retro Film Grain',
    subtitle: 'Continuous Drift • Analog',
    previewGradient: 'linear-gradient(135deg, #d97706, #451a03)',
    color_grade: { contrast: 1.08, saturation: 0.94, brightness: 0.01, warmth: 0.18, sharpness: 0.8, vignette: true, grain: 9.0 },
    motion: { type: 'continuous_drift', intensity: 0.8, smooth: true },
  },
  {
    id: 'clean_natural',
    label: 'Natural Reset (1:1)',
    subtitle: 'Static • True Colors',
    previewGradient: 'linear-gradient(135deg, #64748b, #334155)',
    color_grade: { contrast: 1.0, saturation: 1.0, brightness: 0.0, warmth: 0.0, sharpness: 0.8, vignette: false, grain: 0 },
    motion: { type: 'none', intensity: 0.5, smooth: true },
  },
];

export const VIRAL_COLOR_SWATCHES = [
  '#FFFFFF',
  '#FACC15',
  '#EF4444',
  '#10B981',
  '#38BDF8',
  '#A855F7',
  '#F472B6',
  '#111827',
];

export interface SafeZoneAnchor {
  id: string;
  label: string;
  x: number | 'center' | 'left' | 'right';
  y: number;
  align: 'left' | 'center' | 'right';
}

export const SAFE_ZONE_ANCHORS: SafeZoneAnchor[] = [
  { id: 'tl', label: 'TL', x: 72, y: 210, align: 'left' },
  { id: 'tc', label: 'Hook Top', x: 'center', y: 220, align: 'center' },
  { id: 'tr', label: 'TR', x: 'right', y: 210, align: 'right' },
  { id: 'ml', label: 'ML', x: 72, y: 860, align: 'left' },
  { id: 'mc', label: 'Center', x: 'center', y: 860, align: 'center' },
  { id: 'mr', label: 'MR', x: 'right', y: 860, align: 'right' },
  { id: 'bl', label: 'BL', x: 72, y: 1410, align: 'left' },
  { id: 'bc', label: 'Basket CTA', x: 'center', y: 1420, align: 'center' },
  { id: 'br', label: 'BR', x: 'right', y: 1410, align: 'right' },
];
