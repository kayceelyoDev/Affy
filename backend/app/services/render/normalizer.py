import subprocess
from pathlib import Path
from typing import Any, Dict, Optional, Union

from backend.app.services.render.ffmpeg_utils import get_ffmpeg_bin, probe_media


class BadClip(Exception):
    def __init__(self, clip_path: Union[str, Path], msg: str = ""):
        super().__init__(f"{clip_path}: {msg}" if msg else str(clip_path))
        self.clip_path = str(clip_path)


_FILTERS_CACHE: Optional[str] = None


def has_filter(name: str) -> bool:
    global _FILTERS_CACHE
    if _FILTERS_CACHE is None:
        try:
            r = subprocess.run([get_ffmpeg_bin(), "-hide_banner", "-filters"], capture_output=True, text=True)
            _FILTERS_CACHE = r.stdout
        except Exception:
            _FILTERS_CACHE = ""
    return f" {name} " in _FILTERS_CACHE


def probe_clip(path: Union[str, Path]) -> Dict[str, Any]:
    """Probes video clip with rotation compensation, extracting duration, display dimensions, and HDR markers."""
    meta = probe_media(path)
    dur = float(meta.get("duration") or 0.0)
    if dur < 0.3:
        raise BadClip(path, f"Clip duration too short ({dur}s)")

    return {
        "path": str(path),
        "dur": dur,
        "hdr": bool(meta.get("is_hdr")),
        "w": int(meta.get("width") or 1080),
        "h": int(meta.get("height") or 1920),
        "pix_fmt": meta.get("pix_fmt") or "yuv420p",
        "rotation": int(meta.get("rotation") or 0),
    }


def _zoompan(
    z_expr: str,
    x_expr: str,
    y_expr: str,
    width: int,
    height: int,
    fps: int,
    smooth: bool,
) -> str:
    prefix = f"scale={width * 2}:{height * 2}:flags=bicubic," if smooth else ""
    return (
        f"{prefix}zoompan=z='{z_expr}':d=1:"
        f"x='{x_expr}':y='{y_expr}':s={width}x{height}:fps={fps}"
    )


def build_clip_filters(
    clip: Dict[str, Any],
    n_frames: int,
    text_filter: str = "",
    crop_mode: str = "auto",
    motion_type: str = "none",
    transition_type: str = "none",
    motion_intensity: float = 1.0,
    motion_smooth: bool = True,
    fps: int = 30,
    width: int = 1080,
    height: int = 1920,
    seg_idx: int = 0,
    total_segs: int = 1,
    style_id: str = "classic_hook",
    color_grade: Optional[Any] = None,
    transition_mode: str = "baked",
    clip_start: float = 0.0,
) -> str:
    """Builds glitch-defended FFmpeg video filter chain governed strictly by StyleSpec JSON."""
    f = []

    # 1. HDR to SDR Tonemapping
    if clip.get("hdr") and has_filter("zscale") and has_filter("tonemap"):
        f.append(
            "zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
            "tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv"
        )

    # 2. Geometry & Aspect Ratio Normalization (with accurate rotated display dimensions)
    clip_w = int(clip.get("w") or 1080)
    clip_h = int(clip.get("h") or 1920)
    is_horizontal = clip_w > clip_h

    effective_crop = crop_mode
    if crop_mode in ("auto", "smart", "adaptive"):
        effective_crop = "contain_blur" if is_horizontal else "cover"

    if effective_crop == "contain_blur":
        bg_scale = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=bicubic,"
            f"crop={width}:{height},boxblur=26:5,eq=brightness=-0.14:contrast=1.06"
        )
        fg_scale = (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=bicubic,"
            f"unsharp=3:3:0.6:3:3:0.0"
        )
        f.append(
            f"split=2[fg][bg];[bg]{bg_scale}[bg_blur];[fg]{fg_scale}[fg_scaled];"
            f"[bg_blur][fg_scaled]overlay=(W-w)/2:(H-h)/2"
        )
    else:
        f.append(
            f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=bicubic:"
            f"out_range=tv:out_color_matrix=bt709"
        )
        f.append(f"crop={width}:{height}")

    # Normalize FPS and gently stretch ultra-short clips BEFORE zoompan to avoid VFR shrinkage or EOF freezes
    seg_dur = n_frames / max(1, fps)
    clip_dur = float(clip.get("dur") or 0.0)
    clip_avail = max(0.0, clip_dur - max(0.0, float(clip_start or 0.0)))
    if clip_dur > 0.0 and clip_avail > 0.1 and clip_avail < seg_dur + 0.08:
        stretch = min(1.6, (seg_dur + 0.10) / max(0.15, clip_avail))
        f.append(f"setpts=(PTS-STARTPTS)*{stretch:.4f}")
    f.append(f"fps={fps}:round=near")

    # 3. Motion & Baked Transitions (purely governed by spec, scaled by intensity)
    frames_den = max(1, n_frames)
    intensity = max(0.1, min(3.0, float(motion_intensity if motion_intensity is not None else 1.0)))

    trans = (transition_type or "none").lower().replace("-", "_")
    motion = (motion_type or "none").lower().replace("-", "_")

    applied_zoompan = False
    if transition_mode == "baked":
        if trans in ("snap_zoom", "snapzoom", "zoomin"):
            z_delta = 0.16 * intensity
            step = z_delta / 7.0
            f.append(_zoompan(f"if(lte(on,7),{1.0 + z_delta:.3f}-{step:.4f}*on,1.0)", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)", width, height, fps, motion_smooth))
            applied_zoompan = True
        elif trans in ("whip_left", "whipleft", "slideleft"):
            shift = int(7 * intensity)
            f.append(_zoompan("if(lte(on,6),1.10-0.016*on,1.0)", f"if(lte(on,6),iw/2-(iw/zoom/2)+(6-on)*{shift},iw/2-(iw/zoom/2))", "ih/2-(ih/zoom/2)", width, height, fps, motion_smooth))
            applied_zoompan = True
        elif trans in ("whip_right", "whipright", "slideright"):
            shift = int(7 * intensity)
            f.append(_zoompan("if(lte(on,6),1.10-0.016*on,1.0)", f"if(lte(on,6),iw/2-(iw/zoom/2)-(6-on)*{shift},iw/2-(iw/zoom/2))", "ih/2-(ih/zoom/2)", width, height, fps, motion_smooth))
            applied_zoompan = True
        elif trans in ("swish_up", "swishup", "slideup"):
            shift = int(9 * intensity)
            f.append(_zoompan("if(lte(on,6),1.10-0.016*on,1.0)", "iw/2-(iw/zoom/2)", f"if(lte(on,6),ih/2-(ih/zoom/2)+(6-on)*{shift},ih/2-(ih/zoom/2))", width, height, fps, motion_smooth))
            applied_zoompan = True

    if not applied_zoompan and motion != "none":
        z_amp = round(0.10 * intensity, 3)
        pan_px = int(20 * intensity)
        if motion in ("zoom_punch", "punchy", "snap_zoom"):
            mode_idx = seg_idx % 5
            if mode_idx == 0:
                z_d = 0.16 * intensity
                f.append(_zoompan(f"if(lte(on,7),{1.0+z_d:.3f}-{z_d/7:.4f}*on,1.0)", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)", width, height, fps, motion_smooth))
            elif mode_idx == 1:
                sh = int(7 * intensity)
                f.append(_zoompan("if(lte(on,6),1.10-0.016*on,1.0)", f"if(lte(on,6),iw/2-(iw/zoom/2)+(6-on)*{sh},iw/2-(iw/zoom/2))", "ih/2-(ih/zoom/2)", width, height, fps, motion_smooth))
            elif mode_idx == 2:
                f.append(_zoompan(f"min({1.02+z_amp:.3f},1.02+({z_amp:.3f}/{frames_den})*on)", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)", width, height, fps, motion_smooth))
            elif mode_idx == 3:
                sh = int(7 * intensity)
                f.append(_zoompan("if(lte(on,6),1.10-0.016*on,1.0)", f"if(lte(on,6),iw/2-(iw/zoom/2)-(6-on)*{sh},iw/2-(iw/zoom/2))", "ih/2-(ih/zoom/2)", width, height, fps, motion_smooth))
            else:
                f.append(_zoompan(f"max(1.0,{1.02+z_amp:.3f}-({z_amp:.3f}/{frames_den})*on)", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)", width, height, fps, motion_smooth))
        elif motion in ("macro_focus", "macro"):
            z_m = round(0.12 * intensity, 3)
            f.append(_zoompan(f"min({1.02+z_m:.3f},1.02+({z_m:.3f}/{frames_den})*on)", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)", width, height, fps, motion_smooth))
        elif motion in ("overview", "reveal"):
            z_m = round(0.13 * intensity, 3)
            f.append(_zoompan(f"max(1.0,{1.0+z_m:.3f}-({z_m:.3f}/{frames_den})*on)", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)", width, height, fps, motion_smooth))
        elif motion in ("float_drift", "smooth_flow", "smooth_drift", "continuous_drift"):
            z_d = round(0.07 * intensity, 3)
            mode_idx = seg_idx % 4
            if mode_idx == 0:
                f.append(_zoompan(f"min({1.0+z_d:.3f},1.0+({z_d:.3f}/{frames_den})*on)", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)", width, height, fps, motion_smooth))
            elif mode_idx == 1:
                f.append(_zoompan(f"{1.0+z_d:.3f}", f"max(0,min(iw-iw/zoom,iw/2-(iw/zoom/2)-(on/{frames_den})*{pan_px}))", "ih/2-(ih/zoom/2)", width, height, fps, motion_smooth))
            elif mode_idx == 2:
                f.append(_zoompan(f"max(1.0,{1.0+z_d:.3f}-({z_d:.3f}/{frames_den})*on)", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)", width, height, fps, motion_smooth))
            else:
                f.append(_zoompan(f"{1.0+z_d:.3f}", f"max(0,min(iw-iw/zoom,iw/2-(iw/zoom/2)+(on/{frames_den})*{pan_px}))", "ih/2-(ih/zoom/2)", width, height, fps, motion_smooth))
        elif motion in ("slow_zoom", "ken_burns"):
            z_s = round(0.08 * intensity, 3)
            f.append(_zoompan(f"min({1.0+z_s:.3f},1.0+({z_s:.3f}/{frames_den})*on)", "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)", width, height, fps, motion_smooth))
        elif motion == "shake_hit":
            amp = max(4, int(10 * intensity))
            f.append(_zoompan("if(lte(on,5),1.12,1.03)", f"if(lte(on,5),iw/2-(iw/zoom/2)+sin(on*3)*{amp},iw/2-(iw/zoom/2))", f"if(lte(on,5),ih/2-(ih/zoom/2)+cos(on*3)*{amp},ih/2-(ih/zoom/2))", width, height, fps, motion_smooth))

    # 4. Color Grading, Unsharp Mask, Warmth, Grain, Vignette & Custom Filters
    cg_contrast = 1.05
    cg_saturation = 1.10
    cg_brightness = 0.01
    cg_gamma = 1.0
    cg_sharpness = 0.6
    cg_vignette = False
    cg_grain = 0.0
    cg_warmth = 0.0
    custom_vf = None

    if color_grade:
        getv = color_grade.get if isinstance(color_grade, dict) else lambda k, d=None: getattr(color_grade, k, d)
        cg_contrast = float(getv("contrast", cg_contrast))
        cg_saturation = float(getv("saturation", cg_saturation))
        cg_brightness = float(getv("brightness", cg_brightness))
        cg_gamma = float(getv("gamma", cg_gamma))
        cg_sharpness = float(getv("sharpness", cg_sharpness))
        cg_vignette = bool(getv("vignette", cg_vignette))
        cg_grain = float(getv("grain", 0.0) or 0.0)
        cg_warmth = float(getv("warmth", 0.0) or 0.0)
        custom_vf = getv("custom_vf", None)

    f.append(f"eq=contrast={cg_contrast:.2f}:saturation={cg_saturation:.2f}:brightness={cg_brightness:.2f}:gamma={cg_gamma:.2f}")

    if abs(cg_warmth) > 0.02:
        rs = max(-0.3, min(0.3, cg_warmth * 0.14))
        bs = -rs
        f.append(f"colorbalance=rm={rs:.3f}:bm={bs:.3f}")

    if cg_sharpness > 0:
        f.append(f"unsharp=3:3:{cg_sharpness:.2f}:3:3:0.0")

    if cg_grain > 0.5:
        f.append(f"noise=alls={int(min(25, cg_grain))}:allf=t+u")

    if cg_vignette:
        f.append("vignette=PI/5")

    if custom_vf:
        f.append(str(custom_vf).strip())

    # 5. Deterministic Frame Timing & Padding Glitch Defense
    f.extend([
        "setsar=1",
        f"fps={fps}:round=near",
        "tpad=stop_mode=clone:stop=-1",
        f"trim=end_frame={n_frames}",
        "setpts=PTS-STARTPTS",
    ])

    if text_filter:
        f.append(text_filter)

    f.append("format=yuv420p")
    return ",".join(f)
