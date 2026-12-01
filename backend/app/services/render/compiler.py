from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from PIL import ImageFont

from backend.app.core.config import settings
from backend.app.services.render.spec import StyleSpec, TextLayerConfig


def ffmpeg_escape_path(p: Path) -> str:
    s = str(p).replace("\\", "/")
    if len(s) >= 2 and s[1] == ":":
        s = s[0] + "\\:" + s[2:]
    return s.replace("'", "\\'")


def escape_drawtext(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("'", "'\\''")
        .replace(":", "\\:")
        .replace("%", "\\%")
    )


def resolve_font_path(font_file: str) -> str:
    name = Path(font_file or "Anton-Regular.ttf").name
    candidates = [
        settings.FONTS_DIR / name,
        settings.STYLES_ASSETS_DIR / "fonts" / name,
        Path("fonts") / name,
        Path("/app/fonts") / name,
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        settings.FONTS_DIR / "Anton-Regular.ttf",
    ]
    for c in candidates:
        try:
            if c.exists() and c.is_file():
                return str(c.resolve())
        except Exception:
            pass
    return "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def list_available_fonts() -> List[Dict[str, str]]:
    fonts: List[Dict[str, str]] = []
    seen = set()
    for folder in (settings.FONTS_DIR, settings.STYLES_ASSETS_DIR / "fonts"):
        if folder.exists():
            for f in sorted(folder.glob("*.ttf")) + sorted(folder.glob("*.otf")):
                if f.name in seen:
                    continue
                seen.add(f.name)
                label = f.stem.replace("-", " ")
                fonts.append({
                    "id": f"fonts/{f.name}",
                    "name": f.name,
                    "label": label,
                    "url": f"/api/styles/fonts/{f.name}",
                })
    return fonts


def get_text_width(text: str, font_path: str, size: int) -> float:
    try:
        font = ImageFont.truetype(font_path, size)
        return float(font.getlength(text))
    except Exception:
        return float(len(text) * size * 0.58)


def fit_font_size(lines: List[str], max_w: int, start_size: int, font_path: str, minimum: int = 32) -> int:
    if not lines:
        return start_size
    size = max(minimum, start_size)
    while size > minimum and max(get_text_width(t, font_path, size) for t in lines) > max_w:
        size -= 2
    return size


def _apply_case(text: str, case_mode: str) -> str:
    if case_mode == "upper":
        return text.upper()
    if case_mode == "lower":
        return text.lower()
    if case_mode == "title":
        return text.title()
    return text


def _wrap_text_to_width(text: str, max_w: int, font_path: str, start_size: int, min_size: int) -> Tuple[List[str], int]:
    """Splits long text across up to 2 balanced lines if needed so it fits cleanly inside max_w."""
    explicit_lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    if len(explicit_lines) > 1:
        size = fit_font_size(explicit_lines, max_w, start_size, font_path, minimum=min_size)
        return explicit_lines, size

    single = explicit_lines[0] if explicit_lines else ""
    if not single:
        return [], start_size

    single_size = fit_font_size([single], max_w, start_size, font_path, minimum=min_size)
    words = single.split()
    if len(words) >= 3 and single_size < int(start_size * 0.72):
        best_idx = min(
            range(1, len(words)),
            key=lambda i: abs(len(" ".join(words[:i])) - len(" ".join(words[i:]))),
        )
        two_lines = [" ".join(words[:best_idx]), " ".join(words[best_idx:])]
        two_size = fit_font_size(two_lines, max_w, start_size, font_path, minimum=min_size)
        if two_size > single_size:
            return two_lines, two_size

    return [single], single_size


def _format_layer_text(
    layer: TextLayerConfig,
    variables: Dict[str, str],
) -> str:
    raw = layer.text
    if raw is None or raw == "":
        if layer.name == "title":
            raw = "{title}"
        elif layer.name == "subtitle":
            raw = "{subtitle}"
        elif layer.name == "cta":
            raw = "{cta}"
        elif layer.name == "clip_caption":
            raw = "{clip_caption}"
        else:
            raw = ""

    out = raw
    for k, v in variables.items():
        out = out.replace("{" + k + "}", v or "")
    return _apply_case(out.strip(), getattr(layer, "case", "upper"))


def _normalize_color(val: str) -> str:
    s = (val or "white").strip()
    if s.startswith("#"):
        return "0x" + s[1:]
    return s


def layout_text(
    spec: StyleSpec,
    title: str,
    subtitle: str = "",
    product: str = "",
    category: str = "",
    price: str = "",
    cta: str = "TAP YELLOW BASKET TO ORDER",
    clip_caption: str = "",
    total_duration: float = 15.0,
) -> List[Dict[str, Any]]:
    """
    Pure layout calculator shared by FFmpeg compiler and the Style Studio WYSIWYG canvas.
    Returns exact pixel bounding coordinates for every visible text layer on the canvas.
    """
    w = spec.canvas.width
    h = spec.canvas.height
    variables = {
        "title": title or "",
        "subtitle": subtitle or "",
        "product": product or title or "",
        "category": category or "",
        "price": price or "199",
        "cta": cta or "TAP YELLOW BASKET TO ORDER",
        "clip_caption": clip_caption or "",
    }

    laid_out: List[Dict[str, Any]] = []
    upper_zone_limit = int(h * 0.48)
    upper_layers_laid: List[Dict[str, Any]] = []
    for idx, layer in enumerate(spec.text_layers):
        if not getattr(layer, "visible", True):
            continue

        resolved_text = _format_layer_text(layer, variables)
        if not resolved_text:
            continue

        font_path = resolve_font_path(layer.font_file)
        max_w = max(120, int(w * float(layer.width_ratio or 0.80)))
        min_sz = int(getattr(layer, "min_size", 32) or 32)
        lines, size = _wrap_text_to_width(resolved_text, max_w, font_path, layer.max_size, min_sz)
        if not lines:
            continue

        cap_h = int(size * 0.90)
        line_gap = max(8, int(size * 0.24))
        stroke_w = int(layer.stroke_width or 0)

        # Compute time window
        st = max(0.0, float(getattr(layer, "start", 0.0) or 0.0))
        if getattr(layer, "start_from_end", None):
            st = max(0.0, total_duration - float(layer.start_from_end))
        en = getattr(layer, "end", None)
        if en is None:
            en = total_duration + 1.0

        # Resolve horizontal anchor & bounds
        raw_x = getattr(layer, "x", "center")
        align = getattr(layer, "align", "center")
        if isinstance(raw_x, (int, float)):
            lx_start = int(raw_x)
        elif isinstance(raw_x, str) and raw_x.isdigit():
            lx_start = int(raw_x)
        else:
            lx_start = int((w - max_w) / 2)
        lx_end = min(w, lx_start + max_w)

        orig_y = int(layer.position_y)
        start_y = orig_y

        # Prevent upper-zone header/subtitle collisions and tighten oversized empty gaps when header fits on 1 line
        if orig_y < upper_zone_limit and upper_layers_laid:
            overlapping = [
                prev for prev in upper_layers_laid
                if prev["x_end"] > lx_start and prev["x_start"] < lx_end and prev["orig_y"] <= orig_y
            ]
            if overlapping:
                prev = max(overlapping, key=lambda item: item["bottom_y"])
                min_pad = max(16, int(size * 0.30) + int(prev["stroke_w"]) + stroke_w)
                safe_min_y = prev["bottom_y"] + min_pad
                if start_y < safe_min_y:
                    start_y = safe_min_y
                elif (orig_y - prev["orig_y"]) <= 260 and start_y > prev["bottom_y"] + max(46, int(size * 0.78)):
                    ideal_pad = max(20, int(size * 0.36) + int(prev["stroke_w"]) + stroke_w)
                    start_y = prev["bottom_y"] + ideal_pad

        line_items: List[Dict[str, Any]] = []
        y = start_y
        for line_txt in lines:
            tw = get_text_width(line_txt, font_path, size)
            if isinstance(raw_x, (int, float)):
                px = int(raw_x)
            elif isinstance(raw_x, str) and raw_x.isdigit():
                px = int(raw_x)
            elif raw_x == "left" or align == "left":
                px = int((w - max_w) / 2)
            elif raw_x == "right" or align == "right":
                px = int(w - (w - max_w) / 2 - tw)
            else:
                px = int((w - tw) / 2)

            line_items.append({
                "text": line_txt,
                "x": px,
                "y": y,
                "width": round(tw, 1),
                "height": cap_h,
            })
            y += cap_h + line_gap

        bottom_y = line_items[-1]["y"] + cap_h
        if orig_y < upper_zone_limit:
            upper_layers_laid.append({
                "orig_y": orig_y,
                "start_y": start_y,
                "bottom_y": bottom_y,
                "stroke_w": stroke_w,
                "x_start": lx_start,
                "x_end": lx_end,
            })

        laid_out.append({
            "index": idx,
            "id": layer.id or f"{layer.name}_{idx}",
            "name": layer.name,
            "font_file": layer.font_file,
            "font_path": font_path,
            "font_size": size,
            "color": _normalize_color(layer.color),
            "stroke_color": _normalize_color(layer.stroke_color),
            "stroke_width": stroke_w,
            "shadow_color": _normalize_color(getattr(layer, "shadow_color", "black@0.85")),
            "shadow_x": int(getattr(layer, "shadow_x", 3)),
            "shadow_y": int(getattr(layer, "shadow_y", 4)),
            "box": bool(layer.box),
            "box_color": _normalize_color(layer.box_color or "black@0.55"),
            "box_border_w": int(layer.box_border_w or 12),
            "animation": layer.animation or "none",
            "align": align,
            "x_anchor": raw_x,
            "position_y": start_y,
            "base_position_y": orig_y,
            "start": round(st, 3),
            "end": round(float(en), 3),
            "lines": line_items,
        })

    return laid_out


def compile_text_filters(
    spec: StyleSpec,
    title: str,
    subtitle: str,
    workdir: Path,
    clip_caption: str = "",
    total_duration: float = 15.0,
    product: str = "",
    category: str = "",
    price: str = "",
) -> str:
    """Compiles typography and overlay layers into FFmpeg drawtext filter string strictly from StyleSpec."""
    laid_out = layout_text(
        spec=spec,
        title=title,
        subtitle=subtitle,
        product=product or title,
        category=category,
        price=price,
        clip_caption=clip_caption,
        total_duration=total_duration,
    )
    filters: List[str] = []

    for l_idx, layer in enumerate(laid_out):
        font_esc = ffmpeg_escape_path(Path(layer["font_path"]))
        st = layer["start"]
        en = layer["end"]
        anim = layer["animation"]

        alpha_expr = ""
        y_anim_offset = ""
        size_val: str = str(layer["font_size"])

        if anim == "fade_out_2s":
            alpha_expr = f":alpha='if(lt(t,{st + 2.0:.2f}),min((t-{st:.2f})/0.25,1),max(0,1-(t-{st + 2.0:.2f})/0.35))'"
        elif anim == "fade_in":
            alpha_expr = f":alpha='min(max(0,(t-{st:.2f})/0.28),1)'"
        elif anim == "pop":
            alpha_expr = f":alpha='min(max(0,(t-{st:.2f})/0.12),1)'"
            # Note: FFmpeg drawtext evaluates fontsize at filter init (t=NaN in HarfBuzz/6.1+ causes SIGSEGV);
            # animate entrance with opacity + vertical spring instead of time-varying fontsize.
            y_anim_offset = f"+if(lt(t-{st:.2f},0.16),24*(1-(t-{st:.2f})/0.16),0)"
        elif anim == "slide_up":
            alpha_expr = f":alpha='min(max(0,(t-{st:.2f})/0.22),1)'"
            y_anim_offset = f"+if(lt(t-{st:.2f},0.25),36*(1-(t-{st:.2f})/0.25),0)"
        elif anim == "pulse":
            alpha_expr = ":alpha='0.88+0.12*sin(t*5)'"

        box_expr = ""
        if layer["box"]:
            box_expr = f":box=1:boxcolor={layer['box_color']}:boxborderw={layer['box_border_w']}"

        enable_expr = ""
        if st > 0.01 or en < total_duration:
            enable_expr = f":enable='between(t,{st:.3f},{en:.3f})'"

        for line_idx, line in enumerate(layer["lines"]):
            t_file = workdir / f"layer_{l_idx}_{line_idx}.txt"
            t_file.write_text(line["text"], encoding="utf-8")

            raw_x = layer["x_anchor"]
            if isinstance(raw_x, (int, float)):
                x_expr = str(int(raw_x))
            elif isinstance(raw_x, str) and raw_x.isdigit():
                x_expr = raw_x
            elif raw_x == "left" or layer["align"] == "left":
                x_expr = str(line["x"])
            elif raw_x == "right" or layer["align"] == "right":
                x_expr = f"w-text_w-{max(20, int((spec.canvas.width - spec.canvas.width * 0.85) / 2))}"
            else:
                x_expr = "(w-text_w)/2"

            y_expr = f"'{line['y']}{y_anim_offset}'" if y_anim_offset else str(line["y"])

            filters.append(
                f"drawtext=fontfile='{font_esc}':"
                f"textfile='{ffmpeg_escape_path(t_file)}':"
                f"fontsize={size_val}:fontcolor={layer['color']}:"
                f"borderw={layer['stroke_width']}:bordercolor={layer['stroke_color']}:"
                f"shadowcolor={layer['shadow_color']}:shadowx={layer['shadow_x']}:shadowy={layer['shadow_y']}:"
                f"x={x_expr}:y={y_expr}{box_expr}{alpha_expr}{enable_expr}"
            )

    return ",".join(filters)
