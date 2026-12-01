import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from PIL import Image, ImageDraw, ImageFont

from backend.app.core.config import settings
from backend.app.services.render.spec import GraphicConfig


BUILTIN_ASSET_CATALOG: Dict[str, Dict[str, str]] = {
    "burst_red": {"label": "Hot Deal Burst", "filename": "burst_red.png"},
    "limited_pill": {"label": "Limited Stock Pill", "filename": "limited_pill.png"},
    "flash_badge": {"label": "Flash Sale Tag", "filename": "flash_badge.png"},
    "yellow_basket_arrow": {"label": "Yellow Basket Arrow", "filename": "yellow_basket_arrow.png"},
    "top_ribbon": {"label": "Top Deal Ribbon", "filename": "top_ribbon.png"},
    "verified_tag": {"label": "Creator Pick Badge", "filename": "verified_tag.png"},
    "price_tag": {"label": "Price Drop Badge", "filename": "price_tag.png"},
    "corner_frame": {"label": "Studio Corner Frame", "filename": "corner_frame.png"},
}


def _load_font(size: int) -> ImageFont.ImageFont:
    for name in ("BebasNeue-Regular.ttf", "Anton-Regular.ttf", "Inter-Bold.ttf"):
        p = settings.FONTS_DIR / name
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size)
            except Exception:
                pass
    return ImageFont.load_default()


def _draw_centered_text(draw: ImageDraw.ImageDraw, cx: int, cy: int, text: str, font: ImageFont.ImageFont, fill: Tuple[int, int, int, int]) -> None:
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    draw.text((cx - tw / 2 - bbox[0], cy - th / 2 - bbox[1]), text, font=font, fill=fill)


def ensure_builtin_graphics() -> Path:
    """Generates clean, copyright-free PNG graphic overlays in data/styles/assets/builtin/."""
    out_dir = settings.STYLES_ASSETS_DIR / "builtin"
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. burst_red.png (240x240)
    p = out_dir / "burst_red.png"
    if not p.exists():
        img = Image.new("RGBA", (240, 240), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        pts = []
        cx, cy = 120, 120
        for i in range(28):
            ang = (i * math.pi * 2) / 28
            r = 108 if i % 2 == 0 else 86
            pts.append((cx + r * math.cos(ang), cy + r * math.sin(ang)))
        d.polygon(pts, fill=(239, 59, 48, 245), outline=(255, 255, 255, 255))
        _draw_centered_text(d, 120, 102, "HOT", _load_font(44), (255, 255, 255, 255))
        _draw_centered_text(d, 120, 146, "DEAL", _load_font(44), (255, 232, 76, 255))
        img.save(p)

    # 2. limited_pill.png (420x88)
    p = out_dir / "limited_pill.png"
    if not p.exists():
        img = Image.new("RGBA", (420, 88), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([4, 4, 416, 84], radius=40, fill=(24, 24, 27, 235), outline=(239, 211, 76, 255), width=4)
        _draw_centered_text(d, 210, 44, "LIMITED STOCK", _load_font(42), (239, 211, 76, 255))
        img.save(p)

    # 3. flash_badge.png (380x96)
    p = out_dir / "flash_badge.png"
    if not p.exists():
        img = Image.new("RGBA", (380, 96), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([4, 6, 376, 90], radius=16, fill=(220, 38, 38, 245), outline=(255, 255, 255, 240), width=4)
        _draw_centered_text(d, 190, 48, "FLASH SALE", _load_font(50), (255, 255, 255, 255))
        img.save(p)

    # 4. yellow_basket_arrow.png (180x220) pointing down-left toward TikTok yellow basket
    p = out_dir / "yellow_basket_arrow.png"
    if not p.exists():
        img = Image.new("RGBA", (180, 220), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([68, 16, 112, 138], radius=14, fill=(250, 204, 21, 250), outline=(0, 0, 0, 220), width=4)
        d.polygon([(30, 126), (150, 126), (90, 202)], fill=(250, 204, 21, 250), outline=(0, 0, 0, 220))
        img.save(p)

    # 5. top_ribbon.png (1080x90)
    p = out_dir / "top_ribbon.png"
    if not p.exists():
        img = Image.new("RGBA", (1080, 90), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, 1080, 76], fill=(17, 17, 17, 215))
        d.rectangle([0, 74, 1080, 80], fill=(239, 211, 76, 255))
        _draw_centered_text(d, 540, 38, "TIKTOK AFFILIATE PICK", _load_font(38), (255, 255, 255, 255))
        img.save(p)

    # 6. verified_tag.png (340x76)
    p = out_dir / "verified_tag.png"
    if not p.exists():
        img = Image.new("RGBA", (340, 76), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([4, 4, 336, 72], radius=34, fill=(16, 185, 129, 235), outline=(255, 255, 255, 220), width=3)
        _draw_centered_text(d, 170, 38, "SULIT VERIFIED", _load_font(36), (255, 255, 255, 255))
        img.save(p)

    # 7. price_tag.png (320x110)
    p = out_dir / "price_tag.png"
    if not p.exists():
        img = Image.new("RGBA", (320, 110), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([6, 6, 314, 104], radius=22, fill=(250, 204, 21, 245), outline=(0, 0, 0, 240), width=5)
        _draw_centered_text(d, 160, 55, "PRICE DROP", _load_font(48), (15, 15, 15, 255))
        img.save(p)

    # 8. corner_frame.png (1080x1920 minimal studio brackets)
    p = out_dir / "corner_frame.png"
    if not p.exists():
        img = Image.new("RGBA", (1080, 1920), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        col = (255, 255, 255, 175)
        w, m, ln = 6, 48, 90
        # Top-left, Top-right, Bottom-left, Bottom-right inside safe area
        d.line([(m, 140 + ln), (m, 140), (m + ln, 140)], fill=col, width=w)
        d.line([(1080 - m - ln, 140), (1080 - m, 140), (1080 - m, 140 + ln)], fill=col, width=w)
        d.line([(m, 1460 - ln), (m, 1460), (m + ln, 1460)], fill=col, width=w)
        d.line([(1080 - m - ln, 1460), (1080 - m, 1460), (1080 - m, 1460 - ln)], fill=col, width=w)
        img.save(p)

    return out_dir


def resolve_graphic_asset(asset_ref: str) -> Optional[Path]:
    """Resolves builtin:<slug> or user asset under data/styles/assets/."""
    ref = (asset_ref or "").strip()
    if not ref:
        return None
    if ref.startswith("builtin:"):
        slug = ref.split(":", 1)[1]
        info = BUILTIN_ASSET_CATALOG.get(slug)
        if not info:
            return None
        out_dir = ensure_builtin_graphics()
        candidate = out_dir / info["filename"]
        return candidate if candidate.exists() else None

    assets_root = settings.STYLES_ASSETS_DIR.resolve()
    assets_root.mkdir(parents=True, exist_ok=True)
    rel = ref.removeprefix("assets/").removeprefix("styles/assets/")
    candidate = (assets_root / rel).resolve()
    if assets_root in candidate.parents and candidate.exists() and candidate.is_file():
        return candidate
    return None


def list_builtin_assets() -> List[Dict[str, str]]:
    ensure_builtin_graphics()
    return [
        {
            "id": f"builtin:{slug}",
            "slug": slug,
            "label": info["label"],
            "url": f"/api/styles/assets/builtin/{info['filename']}",
        }
        for slug, info in BUILTIN_ASSET_CATALOG.items()
    ]


def resolve_graphic_inputs_and_filters(
    graphics: List[GraphicConfig],
    base_video_label: str,
    total_duration: float,
) -> Tuple[List[Path], str, str]:
    """
    Returns (extra_input_paths, filter_complex_body, output_video_label)
    for overlaying GraphicConfig items onto base_video_label.
    """
    valid: List[Tuple[GraphicConfig, Path]] = []
    for g in graphics or []:
        if not getattr(g, "visible", True):
            continue
        p = resolve_graphic_asset(g.asset_path)
        if p:
            valid.append((g, p))

    if not valid:
        return [], "", base_video_label

    inputs: List[Path] = []
    chains: List[str] = []
    cur_label = base_video_label

    for idx, (g, path) in enumerate(valid):
        inputs.append(path)
        in_idx = idx + 2  # 0 is video, 1 is audio, 2+ are graphic overlays
        g_label = f"gfx_{idx}"
        next_label = f"v_gfx_{idx}"

        prep = [f"[{in_idx}:v]format=rgba"]
        if g.width:
            prep.append(f"scale={g.width}:-1:flags=lanczos")
        if g.opacity < 0.99:
            prep.append(f"colorchannelmixer=aa={g.opacity:.2f}")
        chains.append(",".join(prep) + f"[{g_label}]")

        st = max(0.0, float(g.start_time))
        en = min(total_duration + 1.0, float(g.end_time)) if g.end_time else total_duration + 1.0
        x_expr = str(g.x) if g.x is not None else "(W-w)/2"
        y_expr = str(g.y) if g.y is not None else "240"

        if g.animation == "pop":
            y_expr = f"({y_expr})+if(lt(t-{st:.2f},0.22),20*(1-(t-{st:.2f})/0.22),0)"

        chains.append(
            f"[{cur_label}][{g_label}]overlay=x='{x_expr}':y='{y_expr}':"
            f"enable='between(t,{st:.3f},{en:.3f})'[{next_label}]"
        )
        cur_label = next_label

    return inputs, ";".join(chains), cur_label
