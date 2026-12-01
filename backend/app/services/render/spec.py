import re
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple, Union
from pydantic import BaseModel, Field, field_validator, model_validator


FORBIDDEN_FILTER_PATTERNS = [
    r"\bmovie\s*=",
    r"\bamovie\s*=",
    r"\blavfi\b",
    r"\bsubtitles\s*=",
    r"\bass\s*=",
    r"\bsendcmd\b",
    r"\bzmq\b",
    r"\btextfile\s*=",
    r"\bload\b",
]


def _normalize_hex_color(val: str) -> str:
    s = (val or "").strip()
    if s.startswith("#") and len(s) in (7, 9):
        return "0x" + s[1:]
    return s


def validate_safe_filter_expr(expr: Optional[str], field_name: str) -> Optional[str]:
    if not expr:
        return None
    cleaned = expr.strip()
    if len(cleaned) > 1000:
        raise ValueError(f"{field_name} exceeds maximum length (1000 chars)")
    for pat in FORBIDDEN_FILTER_PATTERNS:
        if re.search(pat, cleaned, flags=re.IGNORECASE):
            raise ValueError(f"{field_name} contains disallowed FFmpeg filter/directive matching '{pat}'")
    if any(ch in cleaned for ch in ("\n", "\r", "`", "$(")):
        raise ValueError(f"{field_name} contains forbidden control characters")
    return cleaned


def validate_safe_asset_ref(ref: str, kind: str = "asset") -> str:
    s = (ref or "").strip()
    if not s:
        return s
    if s.startswith("builtin:"):
        slug = s.split(":", 1)[1]
        if not re.match(r"^[a-zA-Z0-9_-]+$", slug):
            raise ValueError(f"Invalid builtin {kind} identifier '{s}'")
        return s
    if ".." in Path(s).parts or s.startswith("/") or re.match(r"^[A-Za-z]:", s):
        raise ValueError(f"Absolute or parent-traversal paths are not allowed for {kind}: '{s}'")
    return s.replace("\\", "/")


class StyleMeta(BaseModel):
    niche: List[str] = Field(default_factory=list)
    tags: List[str] = Field(default_factory=list)
    author: str = "system"
    preview_text: str = ""
    auto_rotate: bool = True
    favorite: bool = False


class CanvasConfig(BaseModel):
    width: int = Field(default=1080, ge=240, le=2160)
    height: int = Field(default=1920, ge=240, le=3840)
    fps: int = Field(default=30, ge=15, le=60)
    crf: int = Field(default=20, ge=10, le=35)
    preset: Literal["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow"] = "veryfast"
    pixel_format: str = "yuv420p"


class LayoutConfig(BaseModel):
    type: Literal["full", "split_v", "split_h"] = "full"
    safe_zone: Literal["tiktok", "none"] = "tiktok"
    split_gap: int = Field(default=8, ge=0, le=64)
    split_bg_color: str = "#000000"


class ClipRules(BaseModel):
    min_count: int = Field(default=2, ge=1, le=30)
    max_count: int = Field(default=15, ge=1, le=40)
    target_seg: float = Field(default=2.2, ge=0.4, le=12.0)
    min_duration: float = Field(default=6.0, ge=2.0, le=60.0)
    max_duration: float = Field(default=28.0, ge=3.0, le=90.0)
    crop_mode: Literal["auto", "smart", "adaptive", "cover", "contain_blur"] = "auto"
    order: Literal["random", "chronological", "longest_first"] = "random"
    hook_clip: Literal["first", "most_motion", "longest"] = "first"
    max_reuse: int = Field(default=1, ge=1, le=5)


class CutLogic(BaseModel):
    mode: Literal["beat_synced", "fixed", "pattern"] = "beat_synced"
    fixed_duration: float = Field(default=2.0, ge=0.4, le=12.0)
    beats_per_cut: Optional[int] = Field(default=None, ge=1, le=32)
    pattern: List[int] = Field(default_factory=list)
    hook_hold_sec: Optional[float] = Field(default=None, ge=0.4, le=8.0)
    end_hold_sec: Optional[float] = Field(default=None, ge=0.4, le=8.0)

    @field_validator("pattern")
    @classmethod
    def check_pattern(cls, v: List[int]) -> List[int]:
        return [max(1, min(32, int(x))) for x in v]


class TransitionItem(BaseModel):
    type: Literal[
        "none", "snap_zoom", "snapzoom", "zoomin",
        "whip_left", "whipleft", "slideleft", "smoothleft",
        "whip_right", "whipright", "slideright", "smoothright",
        "swish_up", "swishup", "slideup", "smoothup",
        "slidedown", "smoothdown",
        "dissolve", "fade", "wipeleft", "wiperight", "circleopen", "circleclose"
    ] = "none"
    duration: float = Field(default=0.25, ge=0.0, le=1.5)
    weight: float = Field(default=1.0, ge=0.0, le=10.0)


class TransitionConfig(BaseModel):
    enabled: bool = False
    mode: Literal["baked", "xfade"] = "baked"
    transitions: List[TransitionItem] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def accept_items_alias(cls, data: Any) -> Any:
        if isinstance(data, dict) and "items" in data and not data.get("transitions"):
            data = {**data, "transitions": data["items"]}
        return data


class TextLayerConfig(BaseModel):
    id: Optional[str] = None
    name: str = "title"
    text: Optional[str] = None
    font_file: str = "fonts/Anton-Regular.ttf"
    color: str = "0xEFD34C"
    stroke_color: str = "black@0.9"
    stroke_width: int = Field(default=3, ge=0, le=20)
    x: Union[int, str] = "center"
    position_y: int = Field(default=230, ge=0, le=3840)
    max_size: int = Field(default=125, ge=16, le=320)
    min_size: int = Field(default=36, ge=14, le=200)
    width_ratio: float = Field(default=0.80, ge=0.2, le=0.98)
    align: Literal["left", "center", "right"] = "center"
    case: Literal["upper", "lower", "title", "none"] = "upper"
    box: bool = False
    box_color: str = "black@0.55"
    box_border_w: int = Field(default=12, ge=0, le=60)
    animation: Literal["none", "fade_out_2s", "fade_in", "pop", "slide_up", "pulse"] = "none"
    shadow_color: str = "black@0.85"
    shadow_x: int = Field(default=3, ge=-20, le=20)
    shadow_y: int = Field(default=4, ge=-20, le=20)
    start: float = Field(default=0.0, ge=0.0)
    end: Optional[float] = Field(default=None, ge=0.0)
    start_from_end: Optional[float] = Field(default=None, ge=0.1)
    visible: bool = True
    locked: bool = False

    @field_validator("font_file")
    @classmethod
    def check_font(cls, v: str) -> str:
        return validate_safe_asset_ref(v, kind="font_file")

    @field_validator("color", "stroke_color", "box_color", "shadow_color")
    @classmethod
    def normalize_colors(cls, v: str) -> str:
        return _normalize_hex_color(v) if v else v


class GraphicConfig(BaseModel):
    id: Optional[str] = None
    name: str
    asset_path: str = ""
    x: Union[int, str] = "(W-w)/2"
    y: Union[int, str] = "240"
    width: Optional[int] = Field(default=None, ge=16, le=2160)
    opacity: float = Field(default=1.0, ge=0.0, le=1.0)
    start_time: float = Field(default=0.0, ge=0.0)
    end_time: float = Field(default=999.0, ge=0.0)
    animation: Literal["none", "pop", "fade_in", "pulse"] = "none"
    visible: bool = True

    @model_validator(mode="before")
    @classmethod
    def accept_aliases(cls, data: Any) -> Any:
        if isinstance(data, dict):
            d = dict(data)
            if "asset" in d and not d.get("asset_path"):
                d["asset_path"] = d["asset"]
            if "start" in d and "start_time" not in d:
                d["start_time"] = d["start"]
            if "end" in d and "end_time" not in d:
                d["end_time"] = d["end"]
            return d
        return data

    @field_validator("asset_path")
    @classmethod
    def check_asset(cls, v: str) -> str:
        return validate_safe_asset_ref(v, kind="graphic asset")


class MotionConfig(BaseModel):
    type: Literal[
        "none", "zoom_punch", "punchy", "snap_zoom",
        "macro_focus", "macro", "overview", "reveal",
        "float_drift", "smooth_flow", "smooth_drift", "continuous_drift",
        "slow_zoom", "ken_burns", "shake_hit"
    ] = "none"
    intensity: float = Field(default=1.0, ge=0.0, le=3.0)
    smooth: bool = True


class ColorGradeConfig(BaseModel):
    contrast: float = Field(default=1.05, ge=0.5, le=2.0)
    saturation: float = Field(default=1.10, ge=0.0, le=2.5)
    brightness: float = Field(default=0.01, ge=-0.5, le=0.5)
    gamma: float = Field(default=1.0, ge=0.3, le=2.5)
    sharpness: float = Field(default=0.6, ge=0.0, le=2.5)
    vignette: bool = False
    grain: float = Field(default=0.0, ge=0.0, le=25.0)
    warmth: float = Field(default=0.0, ge=-1.0, le=1.0)
    custom_vf: Optional[str] = None
    custom_af: Optional[str] = None

    @field_validator("custom_vf")
    @classmethod
    def check_custom_vf(cls, v: Optional[str]) -> Optional[str]:
        return validate_safe_filter_expr(v, "color_grade.custom_vf")

    @field_validator("custom_af")
    @classmethod
    def check_custom_af(cls, v: Optional[str]) -> Optional[str]:
        return validate_safe_filter_expr(v, "color_grade.custom_af")


class AudioConfig(BaseModel):
    target_lufs: float = Field(default=-14.0, ge=-24.0, le=-8.0)
    fade_out_sec: float = Field(default=1.2, ge=0.0, le=5.0)
    ducking: bool = False
    normalize: bool = True


class MusicSelectionConfig(BaseModel):
    mode: Literal["any", "fixed", "tag"] = "any"
    track_id: Optional[int] = None
    bpm_range: Optional[List[float]] = None
    tags: List[str] = Field(default_factory=list)
    safe_only: bool = False
    auto_sync_beat: bool = True


class StyleSpec(BaseModel):
    id: str
    name: str
    version: str = "2.0"
    description: str = ""
    meta: StyleMeta = Field(default_factory=StyleMeta)
    canvas: CanvasConfig = Field(default_factory=CanvasConfig)
    layout: LayoutConfig = Field(default_factory=LayoutConfig)
    clip_rules: ClipRules = Field(default_factory=ClipRules)
    cut_logic: CutLogic = Field(default_factory=CutLogic)
    transitions: TransitionConfig = Field(default_factory=TransitionConfig)
    text_layers: List[TextLayerConfig] = Field(default_factory=list)
    graphics: List[GraphicConfig] = Field(default_factory=list)
    motion: MotionConfig = Field(default_factory=MotionConfig)
    color_grade: ColorGradeConfig = Field(default_factory=ColorGradeConfig)
    audio: AudioConfig = Field(default_factory=AudioConfig)
    music_selection: MusicSelectionConfig = Field(default_factory=MusicSelectionConfig)


def _find_unknown_keys(raw: Any, model_cls: type[BaseModel], prefix: str = "") -> List[Dict[str, str]]:
    warnings: List[Dict[str, str]] = []
    if not isinstance(raw, dict):
        return warnings
    known = set(model_cls.model_fields.keys())
    # Accepted aliases
    aliases = {"items"} if model_cls is TransitionConfig else ({"asset", "start", "end"} if model_cls is GraphicConfig else set())
    for k, v in raw.items():
        if k in ("is_custom", "is_default"):
            continue
        path = f"{prefix}.{k}" if prefix else k
        if k not in known and k not in aliases:
            warnings.append({"path": path, "message": f"Unknown key '{path}' is not part of StyleSpec v2 and will be ignored."})
            continue
        field_info = model_cls.model_fields.get(k)
        if not field_info:
            continue
        ann = field_info.annotation
        # Unwrap Optional
        origin = getattr(ann, "__origin__", None)
        args = getattr(ann, "__args__", ())
        sub_model = None
        if isinstance(ann, type) and issubclass(ann, BaseModel):
            sub_model = ann
        elif origin is Union and args:
            for a in args:
                if isinstance(a, type) and issubclass(a, BaseModel):
                    sub_model = a
                    break
        elif origin in (list, List) and args and isinstance(args[0], type) and issubclass(args[0], BaseModel):
            if isinstance(v, list):
                for idx, item in enumerate(v):
                    warnings.extend(_find_unknown_keys(item, args[0], f"{path}[{idx}]"))
            continue
        if sub_model and isinstance(v, dict):
            warnings.extend(_find_unknown_keys(v, sub_model, path))
    return warnings


def validate_style_payload(raw: Dict[str, Any]) -> Dict[str, Any]:
    """
    Validates a raw style JSON dict, returning structured errors, warnings
    (unknown keys, safe-zone alerts, unsupported notes), and the normalized spec.
    """
    errors: List[Dict[str, str]] = []
    warnings: List[Dict[str, str]] = []
    unsupported: List[str] = []

    if not isinstance(raw, dict) or not raw:
        return {
            "ok": False,
            "errors": [{"path": "", "message": "Expected a non-empty JSON object."}],
            "warnings": [],
            "unsupported": [],
            "normalized_spec": None,
        }

    warnings.extend(_find_unknown_keys(raw, StyleSpec))

    try:
        spec = StyleSpec.model_validate(raw)
    except Exception as exc:
        from pydantic import ValidationError
        if isinstance(exc, ValidationError):
            for err in exc.errors():
                loc = ".".join(str(x) for x in err.get("loc", []))
                errors.append({"path": loc, "message": err.get("msg", "Invalid value")})
        else:
            errors.append({"path": "", "message": str(exc)})
        return {
            "ok": False,
            "errors": errors,
            "warnings": warnings,
            "unsupported": unsupported,
            "normalized_spec": None,
        }

    # Safe-zone and semantic checks
    if spec.layout.safe_zone == "tiktok":
        for idx, layer in enumerate(spec.text_layers):
            if layer.visible and layer.position_y < 110:
                warnings.append({
                    "path": f"text_layers[{idx}].position_y",
                    "message": f"Layer '{layer.name}' at y={layer.position_y} may overlap TikTok top status bar (<110px).",
                })
            if layer.visible and layer.position_y > 1480:
                warnings.append({
                    "path": f"text_layers[{idx}].position_y",
                    "message": f"Layer '{layer.name}' at y={layer.position_y} is inside TikTok bottom caption/basket zone (>1480px).",
                })

    if spec.audio.ducking:
        unsupported.append("audio.ducking: original clip audio is muted during montage; ducking only applies if clip audio is enabled in future.")

    return {
        "ok": True,
        "errors": [],
        "warnings": warnings,
        "unsupported": unsupported,
        "normalized_spec": spec.model_dump(),
    }
