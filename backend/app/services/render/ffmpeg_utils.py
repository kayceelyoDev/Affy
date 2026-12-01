import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional, Union


def get_ffmpeg_bin() -> str:
    env_bin = os.environ.get("FFMPEG_BIN")
    if env_bin and Path(env_bin).exists():
        return env_bin
    sys_bin = shutil.which("ffmpeg")
    if sys_bin:
        return sys_bin
    try:
        import static_ffmpeg
        ffmpeg_exe, _ = static_ffmpeg.run.get_or_fetch_platform_executables_else_raise()
        if ffmpeg_exe and Path(ffmpeg_exe).exists():
            return ffmpeg_exe
    except Exception:
        pass
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def get_ffprobe_bin() -> Optional[str]:
    env_bin = os.environ.get("FFPROBE_BIN")
    if env_bin and Path(env_bin).exists():
        return env_bin
    sys_bin = shutil.which("ffprobe")
    if sys_bin:
        return sys_bin
    try:
        import static_ffmpeg
        _, ffprobe_exe = static_ffmpeg.run.get_or_fetch_platform_executables_else_raise()
        if ffprobe_exe and Path(ffprobe_exe).exists():
            return ffprobe_exe
    except Exception:
        pass
    return None


def compute_file_hash(path: Union[str, Path]) -> str:
    """Fast deterministic hash: size + first 1MB + last 1MB (or full file if <=2MB)."""
    p = Path(path)
    size = p.stat().st_size
    h = hashlib.sha1()
    h.update(str(size).encode("utf-8"))
    chunk_size = 1024 * 1024
    with open(p, "rb") as f:
        if size <= chunk_size * 2:
            h.update(f.read())
        else:
            h.update(f.read(chunk_size))
            f.seek(size - chunk_size)
            h.update(f.read(chunk_size))
    return h.hexdigest()


def _parse_rotation_from_stream(stream: Dict[str, Any]) -> int:
    for sd in stream.get("side_data_list", []) or []:
        rot = sd.get("rotation")
        if rot is not None:
            try:
                return int(round(float(rot)))
            except Exception:
                pass
    tag_rot = (stream.get("tags") or {}).get("rotate")
    if tag_rot is not None:
        try:
            return int(round(float(tag_rot)))
        except Exception:
            pass
    return 0


def probe_media(path: Union[str, Path]) -> Dict[str, Any]:
    """
    Probes video/audio file metadata cleanly with rotation compensation.
    Uses ffprobe when present, falling back to ffmpeg -i stderr parsing.
    When abs(rotation) is 90 or 270, width and height reflect display dimensions
    (matching FFmpeg's default autorotate behavior on decode).
    """
    p = Path(path)
    default_meta: Dict[str, Any] = {
        "width": 1080,
        "height": 1920,
        "duration": 0.0,
        "fps": 30.0,
        "codec": "h264",
        "pix_fmt": "yuv420p",
        "is_hdr": False,
        "has_audio": True,
        "is_silent": False,
        "rotation": 0,
    }
    if not p.exists():
        return default_meta

    ffprobe = get_ffprobe_bin()
    if ffprobe:
        cmd = [
            ffprobe,
            "-v", "error",
            "-show_entries",
            "stream=codec_type,width,height,r_frame_rate,codec_name,pix_fmt,color_space,color_transfer,color_range,duration:stream_tags=rotate:stream_side_data=rotation",
            "-show_entries", "format=duration",
            "-of", "json",
            str(p),
        ]
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=12)
            if res.returncode == 0 and res.stdout.strip():
                data = json.loads(res.stdout)
                streams = data.get("streams", [])
                fmt = data.get("format", {})
                v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
                a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

                def _to_float(val: Any) -> Optional[float]:
                    try:
                        return float(val) if val not in (None, "", "N/A") else None
                    except Exception:
                        return None

                fdur = _to_float(fmt.get("duration"))
                sdur = _to_float(v_stream.get("duration") if v_stream else None)
                durs = [x for x in (fdur, sdur) if x and x > 0]
                dur = min(durs) if durs else 0.0

                w = int(v_stream.get("width") or 1080) if v_stream else 0
                h = int(v_stream.get("height") or 1920) if v_stream else 0
                rot = _parse_rotation_from_stream(v_stream) if v_stream else 0
                if abs(rot) % 180 == 90 and w > 0 and h > 0:
                    w, h = h, w

                fps = 30.0
                if v_stream:
                    r_fps = str(v_stream.get("r_frame_rate") or "30/1")
                    if "/" in r_fps:
                        num, den = r_fps.split("/", 1)
                        try:
                            fps = round(float(num) / max(float(den), 1.0), 2)
                        except Exception:
                            fps = 30.0

                trc = str((v_stream or {}).get("color_transfer") or "").lower()
                cspace = str((v_stream or {}).get("color_space") or "").lower()
                is_hdr = ("smpte2084" in trc) or ("arib-std-b67" in trc) or ("bt2020" in cspace)

                return {
                    "width": w,
                    "height": h,
                    "duration": dur,
                    "fps": fps,
                    "codec": (v_stream or {}).get("codec_name", "h264"),
                    "pix_fmt": (v_stream or {}).get("pix_fmt", "yuv420p"),
                    "is_hdr": is_hdr,
                    "has_audio": a_stream is not None,
                    "is_silent": a_stream is None,
                    "rotation": rot,
                }
        except Exception:
            pass

    # Fallback: parse `ffmpeg -hide_banner -i` stderr (works when only ffmpeg binary is present)
    ffmpeg_bin = get_ffmpeg_bin()
    try:
        res = subprocess.run([ffmpeg_bin, "-hide_banner", "-i", str(p)], capture_output=True, text=True, timeout=12)
        err = res.stderr or ""
        dur = 0.0
        dm = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", err)
        if dm:
            dur = int(dm.group(1)) * 3600 + int(dm.group(2)) * 60 + float(dm.group(3))

        vm = re.search(r"Video:\s*([a-zA-Z0-9_]+).*?,\s*([a-zA-Z0-9_]+)(?:\([^)]*\))?,\s*(\d+)x(\d+)", err)
        codec = vm.group(1) if vm else "h264"
        pix_fmt = vm.group(2) if vm else "yuv420p"
        w = int(vm.group(3)) if vm else 1080
        h = int(vm.group(4)) if vm else 1920

        fps_m = re.search(r"(\d+(?:\.\d+)?)\s*fps", err)
        fps = float(fps_m.group(1)) if fps_m else 30.0

        rot_m = re.search(r"rotation of\s*(-?\d+(?:\.\d+)?)\s*degrees", err)
        rot = int(round(float(rot_m.group(1)))) if rot_m else 0
        if abs(rot) % 180 == 90 and w > 0 and h > 0:
            w, h = h, w

        is_hdr = ("arib-std-b67" in err.lower()) or ("smpte2084" in err.lower()) or ("bt2020" in err.lower())
        has_audio = "Audio:" in err

        return {
            "width": w,
            "height": h,
            "duration": dur,
            "fps": fps,
            "codec": codec,
            "pix_fmt": pix_fmt,
            "is_hdr": is_hdr,
            "has_audio": has_audio,
            "is_silent": not has_audio,
            "rotation": rot,
        }
    except Exception:
        return default_meta
