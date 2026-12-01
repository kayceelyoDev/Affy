import { describe, expect, it } from 'vitest';
import { computeCanvasScale, ffmpegColorToCss, STARTER_V2_TEMPLATE } from '../types';

describe('Style Studio v2 utilities', () => {
  it('computes responsive canvas scale preserving 9:16 aspect ratio', () => {
    // 540x960 fits inside 540x960 at 0.5
    expect(computeCanvasScale(540, 960, 1080, 1920)).toBeCloseTo(0.5);
    // Wide container constrained by height
    expect(computeCanvasScale(1000, 640, 1080, 1920)).toBeCloseTo(640 / 1920);
    // Narrow container constrained by width
    expect(computeCanvasScale(270, 1200, 1080, 1920)).toBeCloseTo(0.25);
    // Invalid / zero container falls back safely
    expect(computeCanvasScale(0, 640)).toBe(0.25);
  });

  it('converts FFmpeg color tokens (@alpha, 0x, named colors) into CSS colors', () => {
    expect(ffmpegColorToCss('#FF0000')).toBe('#FF0000');
    expect(ffmpegColorToCss('0xFACC15')).toBe('#FACC15');
    expect(ffmpegColorToCss('yellow')).toBe('#FACC15');
    expect(ffmpegColorToCss('black@0.55')).toBe('rgba(0, 0, 0, 0.55)');
    expect(ffmpegColorToCss('black@0.0')).toBe('rgba(0, 0, 0, 0)');
    expect(ffmpegColorToCss(undefined, '#123456')).toBe('#123456');
  });

  it('provides a complete valid StyleSpec v2 starter template', () => {
    expect(STARTER_V2_TEMPLATE.version).toBe('2.0');
    expect(STARTER_V2_TEMPLATE.canvas?.width).toBe(1080);
    expect(STARTER_V2_TEMPLATE.canvas?.height).toBe(1920);
    expect(STARTER_V2_TEMPLATE.text_layers?.length).toBeGreaterThanOrEqual(2);
  });
});
