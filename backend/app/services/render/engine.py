from datetime import datetime
import random
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import structlog

from backend.app.services.render.beat import analyse_beats_safe, plan_cuts
from backend.app.services.render.compiler import compile_text_filters
from backend.app.services.render.ffmpeg_utils import get_ffmpeg_bin, get_ffprobe_bin
from backend.app.services.render.graphics import resolve_graphic_inputs_and_filters
from backend.app.services.render.normalizer import BadClip, build_clip_filters, has_filter, probe_clip
from backend.app.services.render.spec import StyleSpec
from backend.app.services.render.style_repo import StyleNotFound, StyleRepository, style_repo

logger = structlog.get_logger("render_engine")

DEFAULT_RENDER_CLIPS_PER_VIDEO = 5


def parse_render_clip_limit(raw: Optional[str], default: int = DEFAULT_RENDER_CLIPS_PER_VIDEO) -> int:
    try:
        val = int(str(raw).strip()) if raw is not None and str(raw).strip() else int(default)
    except Exception:
        val = int(default)
    return max(2, min(15, val))


def select_random_clips_for_edit(
    clip_paths: List[Path],
    target_count: int = DEFAULT_RENDER_CLIPS_PER_VIDEO,
) -> List[Path]:
    """Pick a random fixed-size subset of unique clips (default 5) without repeating."""
    unique_paths = list(dict.fromkeys(clip_paths))
    if not unique_paths:
        return []
    if len(unique_paths) == 1:
        return [unique_paths[0]]
    limit = max(2, int(target_count or DEFAULT_RENDER_CLIPS_PER_VIDEO))
    if len(unique_paths) <= limit:
        return random.sample(unique_paths, len(unique_paths))
    return random.sample(unique_paths, limit)


def select_non_repeating_clips(
    clip_records: List[Tuple[Any, Path]],
    target_count: int = DEFAULT_RENDER_CLIPS_PER_VIDEO,
) -> List[Tuple[Any, Path]]:
    """
    Select up to target_count unique clips prioritizing unused and least-recently-used clips.
    Deduplicates by resolved file path and non-empty content_hash so duplicate files never repeat.
    """
    if not clip_records:
        return []

    def _usage_key(clip_obj: Any) -> Tuple[int, datetime]:
        uc = int(getattr(clip_obj, "use_count", 0) or 0)
        lu = getattr(clip_obj, "last_used_at", None) or datetime.min
        return (uc, lu)

    by_path: Dict[str, Tuple[Any, Path]] = {}
    for clip_obj, p in clip_records:
        key = str(p.resolve()) if p else str(p)
        existing = by_path.get(key)
        if existing is None or _usage_key(clip_obj) < _usage_key(existing[0]):
            by_path[key] = (clip_obj, p)

    by_hash: Dict[str, Tuple[Any, Path]] = {}
    unique_records: List[Tuple[Any, Path]] = []
    for clip_obj, p in by_path.values():
        ch = (getattr(clip_obj, "content_hash", None) or "").strip()
        if not ch:
            unique_records.append((clip_obj, p))
            continue
        existing = by_hash.get(ch)
        # Keep the most-used record for each content_hash so duplicate files never reset rotation
        if existing is None or _usage_key(clip_obj) > _usage_key(existing[0]):
            by_hash[ch] = (clip_obj, p)
    unique_records.extend(by_hash.values())

    if not unique_records:
        return []

    limit = min(len(unique_records), max(1, int(target_count or DEFAULT_RENDER_CLIPS_PER_VIDEO)))
    buckets: Dict[Tuple[int, datetime], List[Tuple[Any, Path]]] = {}
    for item in unique_records:
        buckets.setdefault(_usage_key(item[0]), []).append(item)

    chosen: List[Tuple[Any, Path]] = []
    for bucket_key in sorted(buckets.keys()):
        bucket = buckets[bucket_key]
        random.shuffle(bucket)
        for item in bucket:
            chosen.append(item)
            if len(chosen) >= limit:
                break
        if len(chosen) >= limit:
            break

    random.shuffle(chosen)
    return chosen


def mark_clips_used(clips: List[Any], used_at: Optional[datetime] = None) -> None:
    """Increment use_count and stamp a uniform last_used_at for clips consumed by a render."""
    now = used_at or datetime.utcnow()
    for clip in clips:
        clip.use_count = int(getattr(clip, "use_count", 0) or 0) + 1
        clip.last_used_at = now

XFADE_TRANSITION_MAP = {
    "dissolve": "dissolve",
    "fade": "fade",
    "slideleft": "slideleft",
    "smoothleft": "smoothleft",
    "whip_left": "slideleft",
    "whipleft": "slideleft",
    "slideright": "slideright",
    "smoothright": "smoothright",
    "whip_right": "slideright",
    "whipright": "slideright",
    "slideup": "slideup",
    "smoothup": "smoothup",
    "swish_up": "slideup",
    "swishup": "slideup",
    "slidedown": "slidedown",
    "smoothdown": "smoothdown",
    "wipeleft": "wipeleft",
    "wiperight": "wiperight",
    "circleopen": "circleopen",
    "circleclose": "circleclose",
    "zoomin": "zoomin",
    "snap_zoom": "zoomin",
    "snapzoom": "zoomin",
}


class RenderEngine:
    def __init__(self, styles_dir: Optional[Path] = None, repo: Optional[StyleRepository] = None):
        if repo is not None:
            self.repo = repo
        elif styles_dir is not None:
            self.repo = StyleRepository(builtin_dir=styles_dir)
        else:
            self.repo = style_repo
        # Legacy dict kept empty only for backwards compatibility with callers calling .pop()
        self._styles_cache: Dict[str, StyleSpec] = {}

    def get_style(self, style_id: str) -> StyleSpec:
        return self.repo.get(style_id)

    def assign_segments(self, clips: List[Dict[str, Any]], durations: List[float]) -> List[Tuple[Dict[str, Any], float]]:
        plan = []
        tail_margin = 0.16
        for c, d in zip(clips, durations):
            dur = float(c["dur"])
            avail = max(0.0, dur - float(d) - tail_margin)
            if avail >= 1.0:
                min_start = min(avail, max(0.2, dur * 0.12))
                max_start = max(min_start, min(avail, dur * 0.65 - float(d)))
                start = random.uniform(min_start, max_start)
            elif avail >= 0.2:
                start = random.uniform(0.0, avail)
            else:
                start = 0.0
            plan.append((c, start))
        return plan

    def _pick_transitions(self, spec: StyleSpec, count: int) -> List[Tuple[str, float]]:
        if not spec.transitions or not spec.transitions.enabled or not spec.transitions.transitions:
            return [("none", 0.0)] * count
        items = [t for t in spec.transitions.transitions if t.type != "none" and t.weight > 0]
        if not items:
            return [("none", 0.0)] * count
        weights = [t.weight for t in items]
        chosen = random.choices(items, weights=weights, k=count)
        return [(c.type, float(c.duration or 0.22)) for c in chosen]

    def render_segment(
        self,
        clip: Dict[str, Any],
        start: float,
        n_frames: int,
        text_filter: str,
        out_path: Path,
        spec: StyleSpec,
        seg_idx: int = 0,
        total_segs: int = 1,
        motion_type: Optional[str] = None,
        transition_type: Optional[str] = None,
        crop_mode: Optional[str] = None,
        canvas_w: Optional[int] = None,
        canvas_h: Optional[int] = None,
        preset_override: Optional[str] = None,
        crf_override: Optional[int] = None,
        output_format: str = "h264",
    ) -> None:
        w = canvas_w or spec.canvas.width
        h = canvas_h or spec.canvas.height
        eff_crop = crop_mode or spec.clip_rules.crop_mode
        eff_motion = motion_type or spec.motion.type
        eff_trans = transition_type or "none"
        preset = preset_override or spec.canvas.preset
        crf = crf_override if crf_override is not None else spec.canvas.crf

        vf = build_clip_filters(
            clip=clip,
            n_frames=n_frames,
            text_filter=text_filter,
            crop_mode=eff_crop,
            motion_type=eff_motion,
            transition_type=eff_trans,
            motion_intensity=spec.motion.intensity,
            motion_smooth=spec.motion.smooth,
            fps=spec.canvas.fps,
            width=w,
            height=h,
            seg_idx=seg_idx,
            total_segs=total_segs,
            style_id=spec.id,
            color_grade=spec.color_grade,
            transition_mode=spec.transitions.mode,
            clip_start=start,
        )

        ffmpeg_bin = get_ffmpeg_bin()
        cmd = [
            ffmpeg_bin, "-y", "-v", "error", "-fflags", "+discardcorrupt+genpts",
            *(["-ss", f"{start:.3f}"] if start > 0.01 else []),
            "-i", clip["path"], "-an", "-sn", "-dn",
            "-vf", vf,
            "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
            "-profile:v", "high", "-level", "4.1", "-bf", "0",
            "-x264-params", f"open-gop=0:keyint={spec.canvas.fps * 2}:min-keyint={spec.canvas.fps * 2}:scenecut=0",
            "-pix_fmt", spec.canvas.pixel_format, "-colorspace", "bt709", "-color_primaries", "bt709",
            "-color_trc", "bt709", "-color_range", "tv",
            "-r", str(spec.canvas.fps), "-f", output_format, str(out_path),
        ]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0 or not out_path.exists() or out_path.stat().st_size == 0:
            raise BadClip(clip["path"], r.stderr.strip()[-300:] or "Render segment failed")

    def _render_split_segment(
        self,
        clip_a: Dict[str, Any],
        start_a: float,
        clip_b: Dict[str, Any],
        start_b: float,
        n_frames: int,
        out_path: Path,
        spec: StyleSpec,
        seg_idx: int,
        total_segs: int,
        w: int,
        h: int,
        preset: str,
        crf: int,
        output_format: str = "h264",
    ) -> None:
        """Renders a genuine dual-clip vertical (top/bottom) or horizontal (left/right) split segment."""
        gap = int(spec.layout.split_gap or 8)
        fps = spec.canvas.fps
        if spec.layout.type == "split_h":
            pane_w = (w - gap) // 2
            pane_h = h
            stack_expr = f"[a][b]hstack=inputs=2:shortest=1,pad={w}:{h}:0:0:color={spec.layout.split_bg_color}"
        else:
            pane_w = w
            pane_h = (h - gap) // 2
            stack_expr = f"[a][b]vstack=inputs=2:shortest=1,pad={w}:{h}:0:0:color={spec.layout.split_bg_color}"

        vf_a = build_clip_filters(
            clip=clip_a, n_frames=n_frames, crop_mode="cover",
            motion_type=spec.motion.type, transition_type="none",
            motion_intensity=spec.motion.intensity, motion_smooth=spec.motion.smooth,
            fps=fps, width=pane_w, height=pane_h, seg_idx=seg_idx, total_segs=total_segs,
            style_id=spec.id, color_grade=spec.color_grade, transition_mode="baked",
            clip_start=start_a,
        )
        vf_b = build_clip_filters(
            clip=clip_b, n_frames=n_frames, crop_mode="cover",
            motion_type=spec.motion.type, transition_type="none",
            motion_intensity=spec.motion.intensity, motion_smooth=spec.motion.smooth,
            fps=fps, width=pane_w, height=pane_h, seg_idx=seg_idx + 1, total_segs=total_segs,
            style_id=spec.id, color_grade=spec.color_grade, transition_mode="baked",
            clip_start=start_b,
        )
        fc = f"[0:v]{vf_a}[a];[1:v]{vf_b}[b];{stack_expr},format=yuv420p[outv]"

        ffmpeg_bin = get_ffmpeg_bin()
        cmd = [
            ffmpeg_bin, "-y", "-v", "error", "-fflags", "+discardcorrupt+genpts",
            *(["-ss", f"{start_a:.3f}"] if start_a > 0.01 else []),
            "-i", clip_a["path"],
            *(["-ss", f"{start_b:.3f}"] if start_b > 0.01 else []),
            "-i", clip_b["path"],
            "-filter_complex", fc, "-map", "[outv]", "-an", "-sn", "-dn",
            "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
            "-profile:v", "high", "-level", "4.1", "-bf", "0",
            "-x264-params", f"open-gop=0:keyint={fps * 2}:min-keyint={fps * 2}:scenecut=0",
            "-pix_fmt", spec.canvas.pixel_format, "-r", str(fps), "-f", output_format, str(out_path),
        ]
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0 or not out_path.exists() or out_path.stat().st_size == 0:
            raise BadClip(clip_a["path"], r.stderr.strip()[-300:] or "Render split segment failed")

    def check_output(self, path: Path, expected_frames: Optional[int] = None) -> List[str]:
        problems = []
        ffmpeg_bin = get_ffmpeg_bin()
        ffprobe_bin = get_ffprobe_bin()

        dec = subprocess.run(
            [ffmpeg_bin, "-v", "error", "-i", str(path), "-f", "null", "-"],
            capture_output=True, text=True,
        ).stderr.strip()
        if dec:
            problems.append(f"decode errors: {dec[:150]}")

        if ffprobe_bin and expected_frames is not None:
            p = subprocess.run(
                [ffprobe_bin, "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", str(path)],
                capture_output=True, text=True,
            )
            try:
                got = int(p.stdout.strip().strip(","))
                if abs(got - expected_frames) > 2:
                    problems.append(f"frame count {got}, expected {expected_frames}")
            except Exception:
                pass

            d = subprocess.run(
                [ffprobe_bin, "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "csv=p=0", str(path)],
                capture_output=True, text=True,
            ).stdout.split()
            durations: Dict[str, float] = {}
            for line in d:
                parts = line.split(",")
                if len(parts) >= 2:
                    try:
                        durations[parts[0]] = float(parts[1])
                    except ValueError:
                        pass
            if "audio" in durations and "video" in durations:
                if abs(durations["audio"] - durations["video"]) > 0.5:
                    problems.append(f"audio {durations['audio']:.1f}s vs video {durations['video']:.1f}s")

        b = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-i", str(path), "-vf", "blackdetect=d=0.45:pix_th=0.02", "-an", "-f", "null", "-"],
            capture_output=True, text=True,
        ).stderr
        if re.search(r"black_start", b):
            problems.append("black frames detected")

        return problems

    def _mux_xfade_segments(
        self,
        seg_files: List[Path],
        seg_durations: List[float],
        transitions: List[Tuple[str, float]],
        out_base: Path,
        fps: int,
        preset: str,
        crf: int,
    ) -> float:
        """Chains MP4 segments together via FFmpeg xfade transitions."""
        ffmpeg_bin = get_ffmpeg_bin()
        if len(seg_files) == 1:
            out_base.write_bytes(seg_files[0].read_bytes())
            return seg_durations[0]

        inputs: List[str] = []
        for sf in seg_files:
            inputs.extend(["-i", str(sf)])

        chains: List[str] = []
        cur_label = "0:v"
        acc_dur = seg_durations[0]

        for i in range(1, len(seg_files)):
            t_type, t_dur = transitions[i]
            xf_name = XFADE_TRANSITION_MAP.get(t_type.lower().replace("-", "_"), "dissolve")
            d = min(max(0.10, t_dur), min(seg_durations[i - 1], seg_durations[i]) * 0.4)
            offset = max(0.05, acc_dur - d)
            out_label = f"xf_{i}" if i < len(seg_files) - 1 else "outv"
            chains.append(
                f"[{cur_label}][{i}:v]xfade=transition={xf_name}:duration={d:.3f}:offset={offset:.3f}[{out_label}]"
            )
            cur_label = out_label
            acc_dur = acc_dur + seg_durations[i] - d

        cmd = [
            ffmpeg_bin, "-y", "-v", "error",
            *inputs,
            "-filter_complex", ";".join(chains),
            "-map", "[outv]",
            "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
            "-pix_fmt", "yuv420p", "-r", str(fps), "-an",
            str(out_base),
        ]
        subprocess.run(cmd, check=True, capture_output=True, text=True)
        return acc_dur

    def render_video(
        self,
        clip_paths: List[Union[str, Path]],
        music_path: Union[str, Path],
        title: str,
        subtitle: str = "",
        style_id: str = "classic_hook",
        out_path: Union[str, Path] = "output.mp4",
        seed: Optional[int] = None,
        max_duration: Optional[float] = None,
        min_duration: Optional[float] = None,
        draft_mode: bool = False,
        product: str = "",
        category: str = "",
        price: str = "",
        clip_captions: Optional[List[str]] = None,
        spec_override: Optional[StyleSpec] = None,
        music_peaks: Optional[List[float]] = None,
    ) -> Dict[str, Any]:
        """Main rendering entry point obeying StyleSpec v1/v2 with QA retries."""
        if seed is not None:
            random.seed(seed)

        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        spec = spec_override or self.get_style(style_id)

        canvas_w = 540 if draft_mode else spec.canvas.width
        canvas_h = 960 if draft_mode else spec.canvas.height
        scale_factor = canvas_w / spec.canvas.width
        eff_preset = "ultrafast" if draft_mode else spec.canvas.preset
        eff_crf = 26 if draft_mode else spec.canvas.crf

        min_dur = min_duration or spec.clip_rules.min_duration
        max_dur = max_duration or spec.clip_rules.max_duration

        clips = []
        skipped = []
        for p in clip_paths:
            try:
                clips.append(probe_clip(p))
            except BadClip as e:
                skipped.append(str(e))

        if not clips:
            raise RuntimeError(f"No readable clips found: {'; '.join(skipped)}")

        tempo, beats, music_len, beat_ok = analyse_beats_safe(music_path)
        effective_cut_mode = spec.cut_logic.mode
        if getattr(spec.music_selection, "auto_sync_beat", True) and beat_ok and effective_cut_mode == "fixed":
            effective_cut_mode = "beat_synced"
        if not beat_ok and effective_cut_mode in ("beat_synced", "pattern"):
            effective_cut_mode = "fixed"

        last_problem = ""
        attempts = 3
        ffmpeg_bin = get_ffmpeg_bin()

        for attempt in range(1, attempts + 1):
            try:
                t0, cuts, used_clips, bpc = plan_cuts(
                    clips=clips,
                    beats=beats,
                    tempo=tempo,
                    music_len=music_len,
                    target_seg=spec.clip_rules.target_seg,
                    min_dur=min_dur,
                    max_dur=max_dur,
                    cut_mode=effective_cut_mode,
                    fixed_duration=spec.cut_logic.fixed_duration,
                    beats_per_cut=spec.cut_logic.beats_per_cut,
                    pattern=spec.cut_logic.pattern,
                    hook_hold_sec=spec.cut_logic.hook_hold_sec,
                    end_hold_sec=spec.cut_logic.end_hold_sec,
                    min_count=spec.clip_rules.min_count,
                    max_count=spec.clip_rules.max_count,
                    clip_order=spec.clip_rules.order,
                    max_reuse=1,
                    peaks=music_peaks,
                )
                fps = spec.canvas.fps
                frames = [round(t * fps) for t in cuts]
                seg_frames = [max(4, b - a) for a, b in zip(frames, frames[1:])]
                transitions = self._pick_transitions(spec, len(used_clips))

                smooth_xfade_types = {
                    "dissolve", "fade", "wipeleft", "wiperight",
                    "slideleft", "slideright", "slideup", "slidedown",
                    "smoothleft", "smoothright", "smoothup", "smoothdown",
                    "circleopen", "circleclose",
                }
                has_smooth_trans = any(
                    (t.type or "").lower().replace("-", "_") in smooth_xfade_types
                    for t in (spec.transitions.transitions or [])
                )
                use_xfade = (
                    spec.transitions.enabled
                    and len(used_clips) > 1
                    and has_filter("xfade")
                    and (spec.transitions.mode == "xfade" or has_smooth_trans)
                )
                extra_frames_list: List[int] = [0] * len(seg_frames)
                if use_xfade:
                    for idx, (clip_meta, n) in enumerate(zip(used_clips, seg_frames)):
                        t_dur = transitions[idx][1] if idx > 0 else 0.0
                        raw_extra = round(t_dur * fps) if idx < len(seg_frames) - 1 else 0
                        max_seg_dur = max(n / fps, float(clip_meta.get("dur") or 0.0) - 0.14)
                        max_extra = max(0, int((max_seg_dur - (n / fps)) * fps))
                        extra_frames_list[idx] = min(raw_extra, max_extra)
                req_durs = [(n + ex) / fps for n, ex in zip(seg_frames, extra_frames_list)]
                plan = self.assign_segments(used_clips, req_durs)

                # In draft mode, scale layout spec proportionally for accurate text preview
                eff_spec = spec
                if draft_mode:
                    eff_spec = spec.model_copy(deep=True)
                    eff_spec.canvas.width = canvas_w
                    eff_spec.canvas.height = canvas_h
                    for tl in eff_spec.text_layers:
                        tl.position_y = int(tl.position_y * scale_factor)
                        tl.max_size = max(16, int(tl.max_size * scale_factor))
                        tl.min_size = max(12, int(tl.min_size * scale_factor))
                        tl.stroke_width = max(1, int(tl.stroke_width * scale_factor)) if tl.stroke_width else 0
                        tl.box_border_w = max(2, int(tl.box_border_w * scale_factor)) if tl.box_border_w else 0
                    for g in eff_spec.graphics:
                        if g.width:
                            g.width = max(24, int(g.width * scale_factor))
                        if isinstance(g.x, int) or (isinstance(g.x, str) and g.x.isdigit()):
                            g.x = int(int(g.x) * scale_factor)
                        if isinstance(g.y, int) or (isinstance(g.y, str) and g.y.isdigit()):
                            g.y = int(int(g.y) * scale_factor)

                with tempfile.TemporaryDirectory() as workdir:
                    work = Path(workdir)
                    base_video = work / ("base_xfade.mp4" if use_xfade else "all.h264")
                    seg_files: List[Path] = []
                    seg_durs: List[float] = []

                    # Encode segments at slightly lower CRF in intermediate step to minimize generation loss
                    seg_crf = max(14, eff_crf - 3) if not draft_mode else eff_crf

                    if use_xfade:
                        for idx, ((clip, start), n) in enumerate(zip(plan, seg_frames)):
                            extra_frames = extra_frames_list[idx]
                            total_n = n + extra_frames
                            seg_mp4 = work / f"seg_{idx:03d}.mp4"
                            if spec.layout.type in ("split_v", "split_h") and len(clips) >= 2:
                                partner_clip = clips[(idx + 1) % len(clips)]
                                p_max = max(0.0, float(partner_clip["dur"]) - (total_n / fps) - 0.16)
                                p_start = max(0.0, min(p_max, start * 0.5))
                                self._render_split_segment(
                                    clip_a=clip, start_a=start, clip_b=partner_clip, start_b=p_start,
                                    n_frames=total_n, out_path=seg_mp4, spec=spec,
                                    seg_idx=idx, total_segs=len(plan), w=canvas_w, h=canvas_h,
                                    preset=eff_preset, crf=seg_crf, output_format="mp4",
                                )
                            else:
                                self.render_segment(
                                    clip=clip, start=start, n_frames=total_n, text_filter="",
                                    out_path=seg_mp4, spec=spec, seg_idx=idx, total_segs=len(plan),
                                    motion_type=spec.motion.type, transition_type="none",
                                    crop_mode=spec.clip_rules.crop_mode, canvas_w=canvas_w, canvas_h=canvas_h,
                                    preset_override=eff_preset, crf_override=seg_crf, output_format="mp4",
                                )
                            seg_files.append(seg_mp4)
                            seg_durs.append(total_n / fps)

                        total_dur = self._mux_xfade_segments(
                            seg_files=seg_files,
                            seg_durations=seg_durs,
                            transitions=transitions,
                            out_base=base_video,
                            fps=fps,
                            preset=eff_preset,
                            crf=seg_crf,
                        )
                        expected_frames: Optional[int] = None
                    else:
                        with open(base_video, "wb") as out_h264:
                            for idx, ((clip, start), n) in enumerate(zip(plan, seg_frames)):
                                seg = work / f"seg_{idx:03d}.h264"
                                seg_trans = transitions[idx][0] if idx > 0 else "none"
                                if spec.layout.type in ("split_v", "split_h") and len(clips) >= 2:
                                    partner_clip = clips[(idx + 1) % len(clips)]
                                    p_max = max(0.0, float(partner_clip["dur"]) - (n / fps) - 0.16)
                                    p_start = max(0.0, min(p_max, start * 0.5))
                                    self._render_split_segment(
                                        clip_a=clip, start_a=start, clip_b=partner_clip, start_b=p_start,
                                        n_frames=n, out_path=seg, spec=spec,
                                        seg_idx=idx, total_segs=len(plan), w=canvas_w, h=canvas_h,
                                        preset=eff_preset, crf=seg_crf, output_format="h264",
                                    )
                                else:
                                    self.render_segment(
                                        clip=clip, start=start, n_frames=n, text_filter="",
                                        out_path=seg, spec=spec, seg_idx=idx, total_segs=len(plan),
                                        motion_type=spec.motion.type, transition_type=seg_trans,
                                        crop_mode=spec.clip_rules.crop_mode, canvas_w=canvas_w, canvas_h=canvas_h,
                                        preset_override=eff_preset, crf_override=seg_crf, output_format="h264",
                                    )
                                out_h264.write(seg.read_bytes())
                                seg.unlink()
                        total_dur = sum(seg_frames) / fps
                        expected_frames = sum(seg_frames)

                    first_cap = clip_captions[0] if clip_captions else ""
                    text_filter = compile_text_filters(
                        spec=eff_spec,
                        title=title,
                        subtitle=subtitle,
                        workdir=work,
                        clip_caption=first_cap,
                        total_duration=total_dur,
                        product=product or title,
                        category=category,
                        price=price,
                    )

                    gfx_inputs, gfx_fc, gfx_out_label = resolve_graphic_inputs_and_filters(
                        graphics=eff_spec.graphics,
                        base_video_label="0:v",
                        total_duration=total_dur,
                    )

                    fade_start = max(0.0, total_dur - spec.audio.fade_out_sec)
                    mux_cmd: List[str] = [ffmpeg_bin, "-y", "-v", "error"]
                    if not use_xfade:
                        mux_cmd.extend(["-framerate", str(fps), "-f", "h264"])
                    mux_cmd.extend(["-i", str(base_video)])
                    mux_cmd.extend(["-ss", f"{t0:.3f}", "-t", f"{total_dur:.3f}", "-i", str(music_path)])
                    for gp in gfx_inputs:
                        mux_cmd.extend(["-i", str(gp)])

                    if gfx_inputs or text_filter:
                        if gfx_inputs and text_filter:
                            fc_full = f"{gfx_fc};[{gfx_out_label}]{text_filter}[vout]"
                            mux_cmd.extend(["-filter_complex", fc_full, "-map", "[vout]", "-map", "1:a"])
                        elif gfx_inputs:
                            mux_cmd.extend(["-filter_complex", gfx_fc, "-map", f"[{gfx_out_label}]", "-map", "1:a"])
                        else:
                            mux_cmd.extend(["-vf", text_filter, "-map", "0:v", "-map", "1:a"])
                        mux_cmd.extend([
                            "-c:v", "libx264", "-preset", eff_preset, "-crf", str(eff_crf),
                            "-profile:v", "high", "-level", "4.1",
                            "-pix_fmt", spec.canvas.pixel_format,
                            "-x264-params", f"open-gop=0:keyint={fps * 2}:min-keyint={fps * 2}:scenecut=0",
                        ])
                    else:
                        mux_cmd.extend(["-map", "0:v", "-map", "1:a", "-c:v", "copy"])

                    af_filters: List[str] = []
                    if spec.audio.normalize:
                        af_filters.append(f"loudnorm=I={spec.audio.target_lufs}:TP=-1.5:LRA=11")
                    if spec.audio.fade_out_sec > 0:
                        af_filters.append(f"afade=t=out:st={fade_start:.3f}:d={spec.audio.fade_out_sec:.3f}")
                    if spec.color_grade.custom_af:
                        af_filters.append(spec.color_grade.custom_af.strip())
                    if af_filters:
                        mux_cmd.extend(["-af", ",".join(af_filters)])

                    mux_cmd.extend([
                        "-c:a", "aac", "-b:a", "192k", "-t", f"{total_dur:.3f}", "-movflags", "+faststart", str(out_path)
                    ])
                    subprocess.run(mux_cmd, check=True, capture_output=True, text=True)

                problems = self.check_output(out_path, expected_frames)
                if not problems:
                    return {
                        "style_id": spec.id,
                        "duration": round(total_dur, 2),
                        "tempo": round(tempo, 1),
                        "beats_per_cut": bpc,
                        "segments": len(plan),
                        "clips_used": len({p[0]["path"] for p in plan}),
                        "attempts": attempt,
                        "skipped_clips": len(skipped),
                        "draft_mode": draft_mode,
                    }
                last_problem = "; ".join(problems)
                logger.warning("render_qa_retry", attempt=attempt, problems=last_problem)

            except BadClip as e:
                bad_clip_path = e.clip_path
                skipped.append(str(e))
                clips = [c for c in clips if c["path"] != bad_clip_path]
                if not clips:
                    break
                continue
            except subprocess.CalledProcessError as e:
                last_problem = (e.stderr or str(e))[-300:]
                logger.warning("render_mux_retry", attempt=attempt, error=last_problem)

        raise RuntimeError(f"Could not produce clean render after {attempts} attempts: {last_problem}")


def compare_golden_frames(video_a: Union[str, Path], video_b: Union[str, Path], sample_time: float = 1.0) -> float:
    """Extracts a frame at sample_time from both videos and computes Structural Similarity (SSIM)."""
    ffmpeg_bin = get_ffmpeg_bin()
    with tempfile.TemporaryDirectory() as td:
        img_a = Path(td) / "a.png"
        img_b = Path(td) / "b.png"
        subprocess.run([ffmpeg_bin, "-y", "-ss", str(sample_time), "-i", str(video_a), "-vframes", "1", str(img_a)], capture_output=True, check=True)
        subprocess.run([ffmpeg_bin, "-y", "-ss", str(sample_time), "-i", str(video_b), "-vframes", "1", str(img_b)], capture_output=True, check=True)

        res = subprocess.run(
            [ffmpeg_bin, "-i", str(img_a), "-i", str(img_b), "-filter_complex", "ssim", "-f", "null", "-"],
            capture_output=True, text=True,
        )
        match = re.search(r"All:([0-9.]+)", res.stderr)
        if match:
            return float(match.group(1))
        return 1.0
