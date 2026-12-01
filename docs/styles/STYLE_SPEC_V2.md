# StyleSpec v2 Specification

Affiliate Autopilot uses declarative **StyleSpec v2** (`.style.json` or `.zip` bundle) manifests to drive both the **Style Studio v2** 9:16 canvas and the **FFmpeg video compiler**.

Export an example from Style Studio (**Export ZIP** / **Download JSON**), query `GET /api/styles/schema` for the JSON Schema, or validate a draft via `POST /api/styles/validate`.

---

## Top-Level Structure

```json
{
  "id": "my_custom_style",
  "name": "My Custom Style",
  "version": "2.0",
  "description": "High-contrast TikTok affiliate hook layout",
  "meta": {
    "niche": ["tech", "universal"],
    "tags": ["fast", "bold"],
    "author": "creator",
    "preview_text": "Must-have desk upgrade!",
    "auto_rotate": true,
    "favorite": false
  },
  "canvas": { "width": 1080, "height": 1920, "fps": 30, "crf": 20, "preset": "veryfast", "pixel_format": "yuv420p" },
  "layout": { "type": "full", "safe_zone": "tiktok", "split_gap": 8, "split_bg_color": "#000000" },
  "clip_rules": {
    "min_count": 3, "max_count": 10, "target_seg": 1.6,
    "min_duration": 10, "max_duration": 22,
    "crop_mode": "cover", "order": "random", "hook_clip": "first", "max_reuse": 2
  },
  "cut_logic": {
    "mode": "beat_synced", "fixed_duration": 1.6, "beats_per_cut": 2,
    "pattern": [2, 1, 2], "hook_hold_sec": 1.8, "end_hold_sec": 2.0
  },
  "transitions": {
    "enabled": true, "mode": "xfade",
    "transitions": [{ "type": "fade", "duration": 0.2, "weight": 2 }]
  },
  "motion": { "type": "zoom_punch", "intensity": 1.0, "smooth": true },
  "color_grade": { "contrast": 1.08, "saturation": 1.15, "brightness": 0.02, "gamma": 1.0, "sharpness": 0.7, "vignette": false, "grain": 0.0, "warmth": 0.05 },
  "audio": { "music_track": "random", "music_volume": 0.28, "clip_audio_volume": 0.0, "fade_in_sec": 0.3, "fade_out_sec": 0.8 },
  "text_layers": [],
  "graphics": []
}
```

---

## Text Layers (`text_layers`)

Each entry renders through both `layout_text()` (matching word wrapping & font auto-sizing in Style Studio) and FFmpeg `drawtext`.

### Template Variables
- `{title}` — Product hook / headline
- `{subtitle}` — Supporting line or benefit
- `{price}` — Formatted price badge (e.g. `₱299`)
- `{cta}` — Call-to-action pill text
- `{tag}` — Badge / deal tag

### Bundled Fonts (10 Static OFL TTFs)
- `fonts/Anton-Regular.ttf`
- `fonts/BebasNeue-Regular.ttf`
- `fonts/DMSerifDisplay-Regular.ttf`
- `fonts/Inter-Medium.ttf`
- `fonts/Inter-SemiBold.ttf`
- `fonts/Inter-Bold.ttf`
- `fonts/Montserrat-ExtraBold.ttf`
- `fonts/Montserrat-Black.ttf`
- `fonts/Oswald-Bold.ttf`
- `fonts/Poppins-Bold.ttf`

### Animations & Timing
- `animation`: `none` | `fade_out_2s` | `fade_in` | `pop` | `slide_up` | `pulse`
- `start`: start time in seconds (`0` for immediate hook)
- `end`: optional end time in seconds (`null` keeps visible until video end)
- `start_from_end`: optional seconds before end to reveal (e.g. `4.0` for closing CTA)
- `box`: `true` draws a colored pill behind wrapped text (`box_color` supports FFmpeg alpha suffix like `#FACC15@0.95`, `box_border_w` sets padding)

---

## Cut Logic (`cut_logic`)

- `beat_synced`: Cuts align to detected music beats (`beats_per_cut` integer or list cycling beats).
- `fixed`: Uniform segment length (`fixed_duration` seconds).
- `pattern`: Repeats normalized beat/step weights from `pattern` (e.g. `[2, 1, 2]`), with optional `hook_hold_sec` for the opening clip and `end_hold_sec` for the closer.

Preview exact computed timestamps without rendering via `POST /api/styles/plan-preview`.

---

## Built-in Vector/PNG Graphics (`graphics`)

Use `builtin:<name>` in `asset_path` or bundle PNG/WebP assets inside a `.zip` under `assets/`:
- `builtin:flash_sale_badge`
- `builtin:yellow_basket_arrow`
- `builtin:cod_badge`
- `builtin:free_shipping_tag`
- `builtin:rating_stars_5`
- `builtin:top_pick_ribbon`

---

## Importing & Security Rules

- Custom files may be uploaded via Style Studio (**Import JSON / ZIP**) or `POST /api/styles/import` with conflict policies (`rename`, `overwrite`, `skip`) and `dry_run=true` validation.
- All paths (`font_file`, `asset_path`, ZIP members) are confined to `fonts/`, `assets/`, or `styles/assets/`; path traversal (`..`), symlinks, non-RGBA/RGB assets, and arbitrary shell/filter expressions in `custom_vf` are rejected on validation.
