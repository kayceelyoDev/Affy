import math
import random
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union
import librosa
import numpy as np


CLIP_TAIL_MARGIN_SEC = 0.14


def _safe_clip_dur(clip: Dict[str, Any]) -> float:
    """Maximum usable segment duration from clip before hitting EOF freeze."""
    raw = float(clip.get("dur") or 0.0)
    if raw <= 0.0:
        return 10.0
    return max(0.35, raw - CLIP_TAIL_MARGIN_SEC)


def _prefer_long_hook_clip(
    used_clips: List[Dict[str, Any]],
    hook_hold_sec: Optional[float],
    clip_order: str,
    deterministic: bool,
) -> None:
    """Promote a longer clip to slot 0 when hook_hold_sec is set so the opening clip doesn't freeze."""
    if not hook_hold_sec or clip_order != "random" or deterministic or len(used_clips) < 2:
        return
    need = float(hook_hold_sec)
    cur_dur = _safe_clip_dur(used_clips[0])
    if cur_dur >= need:
        return
    best_idx = 0
    best_dur = cur_dur
    for j in range(1, len(used_clips)):
        d_j = _safe_clip_dur(used_clips[j])
        if d_j >= need:
            used_clips[0], used_clips[j] = used_clips[j], used_clips[0]
            return
        if d_j > best_dur:
            best_dur = d_j
            best_idx = j
    if best_idx > 0:
        used_clips[0], used_clips[best_idx] = used_clips[best_idx], used_clips[0]


def _normalize_tempo_and_beats(tempo_val: float, beats: List[float]) -> Tuple[float, List[float]]:
    """Normalizes tempo into 85-170 BPM range while scaling beat list proportionally."""
    t = float(tempo_val or 120.0)
    b = sorted(float(x) for x in beats)
    if t <= 0:
        t = 120.0
    while t < 85 and len(b) >= 2:
        mids = [(x + y) / 2.0 for x, y in zip(b, b[1:])]
        b = sorted(b + mids)
        t *= 2.0
    while t > 170 and len(b) >= 4:
        b = b[::2]
        t /= 2.0
    return float(round(t, 2)), b


def _onset_fallback_beats(y: np.ndarray, sr: int, dur: float, raw_tempo: float) -> Tuple[float, List[float], bool]:
    """Derives phase-locked beat grid from acoustic onset transients when beat_track yields too few beats."""
    onset_env = librosa.onset.onset_strength(y=y, sr=sr)
    if onset_env.size == 0 or float(np.max(onset_env)) <= 1e-6:
        step = 0.5
        return 120.0, [round(i * step, 3) for i in range(int(dur / step))], False

    wait_frames = max(1, int(round(0.22 * sr / 512)))
    onset_frames = librosa.onset.onset_detect(
        onset_envelope=onset_env,
        sr=sr,
        units="frames",
        wait=wait_frames,
        backtrack=False,
    )
    onset_times = [float(t) for t in librosa.frames_to_time(onset_frames, sr=sr)]

    est_tempo = float(raw_tempo) if 50.0 <= float(raw_tempo or 0.0) <= 200.0 else 0.0
    if len(onset_times) >= 3:
        iois = np.diff(onset_times)
        valid_iois = iois[(iois >= 0.25) & (iois <= 1.25)]
        if valid_iois.size >= 2:
            med_ioi = float(np.median(valid_iois))
            ioi_bpm = 60.0 / max(med_ioi, 0.25)
            est_tempo = ioi_bpm if est_tempo <= 0 else (0.5 * est_tempo + 0.5 * ioi_bpm)

    if est_tempo <= 0:
        est_tempo = 120.0
    while est_tempo < 85.0:
        est_tempo *= 2.0
    while est_tempo > 170.0:
        est_tempo /= 2.0

    beat_dur = 60.0 / est_tempo
    # Anchor grid phase to strongest detected onset peak so beat 1 lands on the hit
    anchor = 0.0
    if len(onset_frames) > 0:
        best_frame = max(onset_frames, key=lambda fr: float(onset_env[min(int(fr), len(onset_env) - 1)]))
        anchor = float(librosa.frames_to_time(best_frame, sr=sr)) % beat_dur

    grid: List[float] = []
    t = anchor
    while t < dur - 0.05:
        grid.append(round(t, 4))
        t += beat_dur

    ok = len(onset_times) >= 3 and dur >= 2.0
    return float(round(est_tempo, 2)), grid, ok


def analyse_beats(music_path: Union[str, Path]) -> Tuple[float, List[float], float]:
    """Analyzes musical beat frames, bpm, and track duration with librosa.
    Applies tempo halving/doubling to stay in optimal 85-170 BPM cadence range.
    """
    y, sr = librosa.load(str(music_path), sr=22050, mono=True)
    onset_env = librosa.onset.onset_strength(y=y, sr=sr)
    tempo, frames = librosa.beat.beat_track(onset_envelope=onset_env, sr=sr, units="frames", tightness=100)
    beats = list(librosa.frames_to_time(frames, sr=sr))
    tempo_val = float(tempo if not hasattr(tempo, "__len__") else tempo[0])
    music_len = float(len(y) / sr) if sr else 0.0

    if len(beats) < 8:
        fb_tempo, fb_beats, fb_ok = _onset_fallback_beats(y, sr, music_len, tempo_val)
        if fb_ok and len(fb_beats) >= 4:
            return fb_tempo, fb_beats, music_len
        raise RuntimeError(f"Could not find a steady beat in {music_path}")

    tempo_val, beats = _normalize_tempo_and_beats(tempo_val, beats)
    return float(tempo_val), beats, float(music_len)


def analyse_beats_safe(music_path: Union[str, Path]) -> Tuple[float, List[float], float, bool]:
    """Like analyse_beats, uses onset-transient phase-locking on tricky tracks before synthetic fallback."""
    try:
        tempo, beats, dur = analyse_beats(music_path)
        return tempo, beats, dur, True
    except Exception:
        try:
            y, sr = librosa.load(str(music_path), sr=22050, mono=True)
            dur = float(len(y) / sr) if sr else 15.0
            fb_tempo, fb_beats, fb_ok = _onset_fallback_beats(y, sr, dur, 120.0)
            if len(fb_beats) >= 4:
                return fb_tempo, fb_beats, dur, fb_ok
        except Exception:
            dur = 15.0
        # Final synthetic 120 BPM grid fallback
        beats = [round(i * 0.5, 3) for i in range(max(8, int(dur / 0.5)))]
        return 120.0, beats, dur, False


def pick_best_start_index(
    valid_starts: List[int],
    beats: List[float],
    peaks: Optional[List[float]] = None,
    music_len: float = 0.0,
    total_beats: int = 0,
) -> int:
    """Chooses the highest-energy 4-beat bar start (music drop/hook) when waveform peaks exist."""
    if not valid_starts:
        return 0
    if not peaks or len(peaks) < 8 or music_len <= 0:
        return valid_starts[0]

    n_peaks = len(peaks)
    best_s = valid_starts[0]
    best_score = -1.0
    for s in valid_starts[:6]:
        b_start = beats[s]
        b_end = beats[min(s + max(4, min(12, total_beats)), len(beats) - 1)]
        idx0 = max(0, min(n_peaks - 1, int((b_start / music_len) * n_peaks)))
        idx1 = max(idx0 + 1, min(n_peaks, int((b_end / music_len) * n_peaks)))
        bar_energy = sum(peaks[idx0:idx1]) / max(1, idx1 - idx0)
        # Slight bias toward earlier drop bars so chorus hooks start fast
        score = bar_energy * (1.0 - 0.04 * (s / 4.0))
        if score > best_score:
            best_score = score
            best_s = s
    return best_s


def _prepare_clip_pool(
    clips: List[Dict[str, Any]],
    min_count: int,
    max_count: int,
    max_reuse: int,
    order: str,
) -> List[Dict[str, Any]]:
    seen_paths = set()
    pool: List[Dict[str, Any]] = []
    for c in clips:
        p = str(c.get("path", ""))
        if p and p in seen_paths:
            continue
        if p:
            seen_paths.add(p)
        pool.append(c)

    if order == "longest_first":
        pool.sort(key=lambda c: float(c.get("dur", 0.0)), reverse=True)
    elif order == "chronological":
        pool.sort(key=lambda c: str(c.get("path", "")))
    else:
        random.shuffle(pool)

    # Expand up to min_count only when max_reuse > 1
    if max_reuse > 1 and len(pool) < min_count and pool:
        expanded = list(pool)
        reuse_round = 1
        while len(expanded) < min_count and reuse_round < max_reuse:
            for item in pool:
                if len(expanded) >= min_count:
                    break
                expanded.append(item)
            reuse_round += 1
        pool = expanded

    return pool[:max_count]


def plan_cuts(
    clips: List[Dict[str, Any]],
    beats: List[float],
    tempo: float,
    music_len: float,
    target_seg: float = 2.2,
    min_dur: float = 10.0,
    max_dur: float = 28.0,
    cut_mode: str = "beat_synced",
    fixed_duration: float = 2.0,
    beats_per_cut: Optional[int] = None,
    pattern: Optional[List[int]] = None,
    hook_hold_sec: Optional[float] = None,
    end_hold_sec: Optional[float] = None,
    min_count: int = 2,
    max_count: int = 15,
    clip_order: str = "random",
    max_reuse: int = 1,
    deterministic: bool = False,
    peaks: Optional[List[float]] = None,
) -> Tuple[float, List[float], List[Dict[str, Any]], Union[int, List[int]]]:
    """
    Plans cut points strictly obeying StyleSpec cut_logic and clip_rules.
    Supports:
      - mode="fixed": cuts strictly every `fixed_duration` seconds (ignoring beats)
      - mode="pattern": cycles through `pattern` (e.g. [2, 2, 4]) beats per segment
      - mode="beat_synced": uses explicit `beats_per_cut` if provided, else auto-picks uniform even beats from `target_seg`
      - `hook_hold_sec`: overrides first segment duration
      - `end_hold_sec`: overrides final segment duration
    """
    if not clips:
        raise RuntimeError("No readable clips provided for render")

    max_avail = min(max_dur, max(2.0, music_len - 0.3))
    min_dur = min(min_dur, max_avail)
    beat_dur = 60.0 / max(tempo, 40.0)

    pool = _prepare_clip_pool(
        clips=clips,
        min_count=min_count,
        max_count=max_count,
        max_reuse=max_reuse,
        order="chronological" if deterministic and clip_order == "random" else clip_order,
    )

    if cut_mode == "fixed":
        seg_d = max(0.4, float(fixed_duration or target_seg or 2.0))
        used_clips = list(pool)
        _prefer_long_hook_clip(used_clips, hook_hold_sec, clip_order, deterministic)
        durs = [min(seg_d, _safe_clip_dur(c)) for c in used_clips]
        # Trim to fit max_avail
        while len(used_clips) > 1 and sum(durs) > max_avail:
            used_clips.pop()
            durs.pop()
        if max_reuse > 1:
            # Expand if shorter than min_dur and reuse allowed
            idx = 0
            while sum(durs) < min_dur and len(used_clips) < max_count and pool:
                next_c = pool[idx % len(pool)]
                used_clips.append(next_c)
                durs.append(min(seg_d, _safe_clip_dur(next_c)))
                idx += 1
        elif sum(durs) < min_dur and used_clips:
            target_total = min(min_dur, max_avail)
            while sum(durs) < target_total - 0.05:
                progressed = False
                for idx in sorted(range(len(used_clips)), key=lambda i: durs[i]):
                    cap = min(3.5, _safe_clip_dur(used_clips[idx]))
                    if durs[idx] + 0.1 < cap and sum(durs) < target_total:
                        step = min(cap - durs[idx], target_total - sum(durs))
                        durs[idx] = round(durs[idx] + step, 3)
                        progressed = True
                        if sum(durs) >= target_total - 0.05:
                            break
                if not progressed:
                    break

        if hook_hold_sec and len(durs) >= 1:
            durs[0] = max(0.35, min(float(hook_hold_sec), _safe_clip_dur(used_clips[0])))
        if end_hold_sec and len(durs) >= 2:
            durs[-1] = max(0.35, min(float(end_hold_sec), _safe_clip_dur(used_clips[-1])))

        # Clamp total to max_avail
        while len(durs) > 1 and sum(durs) > max_avail:
            durs.pop()
            used_clips.pop()

        cuts = [0.0]
        acc = 0.0
        for d in durs:
            acc += d
            cuts.append(round(acc, 4))

        t0 = beats[0] if beats else 0.0
        if t0 + acc > music_len:
            t0 = 0.0
        return t0, cuts, used_clips, 0

    # Beat-synced or pattern mode (fallback to fixed if beats are too sparse)
    if not beats or len(beats) < 4:
        return plan_cuts(
            clips=clips, beats=[0.0], tempo=tempo, music_len=music_len,
            target_seg=target_seg, min_dur=min_dur, max_dur=max_dur,
            cut_mode="fixed", fixed_duration=fixed_duration or target_seg,
            hook_hold_sec=hook_hold_sec, end_hold_sec=end_hold_sec,
            min_count=min_count, max_count=max_count, clip_order=clip_order,
            max_reuse=max_reuse, deterministic=deterministic,
        )

    used_clips = list(pool)
    _prefer_long_hook_clip(used_clips, hook_hold_sec, clip_order, deterministic)

    if cut_mode == "pattern" and pattern:
        pat = [max(1, int(b)) for b in pattern]
        while len(used_clips) > 1 and sum(pat[i % len(pat)] for i in range(len(used_clips))) * beat_dur > max_avail:
            used_clips.pop()
        n = len(used_clips)
        bpc_list = [pat[i % len(pat)] for i in range(n)]
    elif beats_per_cut is not None and beats_per_cut >= 1:
        bpc_val = int(beats_per_cut)
        while len(used_clips) > 1 and len(used_clips) * bpc_val * beat_dur > max_avail:
            used_clips.pop()
        if max_reuse > 1:
            # Expand up to max_count if below min_dur
            idx = 0
            while len(used_clips) * bpc_val * beat_dur < min_dur and len(used_clips) < max_count and pool:
                used_clips.append(pool[idx % len(pool)])
                idx += 1
            n = len(used_clips)
            bpc_list = [bpc_val] * n
        else:
            n = len(used_clips)
            bpc_list = [
                min(bpc_val, max(1, int(math.floor(_safe_clip_dur(used_clips[i]) / beat_dur))))
                for i in range(n)
            ]
            while n > 0 and sum(bpc_list) * beat_dur < min_dur:
                eligible = [
                    i
                    for i in range(n)
                    if (bpc_list[i] + 1) * beat_dur <= min(3.5, _safe_clip_dur(used_clips[i]))
                    and (sum(bpc_list) + 1) * beat_dur <= max_avail
                ]
                if not eligible:
                    break
                pick_i = min(eligible, key=lambda i: bpc_list[i])
                bpc_list[pick_i] += 1
    else:
        min_bpc = 1 if target_seg <= 0.9 else 2
        while len(used_clips) > 1 and len(used_clips) * min_bpc * beat_dur > max_avail:
            used_clips.pop()
        n = len(used_clips)
        ideal_total = max(min_dur, min(max_avail, n * target_seg))
        best_uniform_bpc = None
        best_diff = float("inf")
        bpc_candidates = ([1] if min_bpc == 1 else []) + list(range(2, 22, 2))
        for bpc in bpc_candidates:
            dur = n * bpc * beat_dur
            if min_dur <= dur <= max_avail:
                diff = abs(dur - ideal_total)
                if diff < best_diff:
                    best_diff = diff
                    best_uniform_bpc = bpc
        if best_uniform_bpc is not None:
            bpc_list = [best_uniform_bpc] * n
        else:
            base_bpc = max(min_bpc, int(round(ideal_total / max(n, 1) / beat_dur / 2)) * 2 or min_bpc)
            bpc_list = [base_bpc] * n
            while sum(bpc_list) * beat_dur < min_dur:
                idx = min(range(n), key=lambda i: bpc_list[i])
                bpc_list[idx] += 2
            while sum(bpc_list) * beat_dur > max_avail and any(b > min_bpc for b in bpc_list):
                idx = max(range(n), key=lambda i: bpc_list[i])
                if bpc_list[idx] <= min_bpc:
                    break
                bpc_list[idx] -= 2

    # Apply hook_hold_sec / end_hold_sec expressed in nearest beat counts
    if hook_hold_sec and len(bpc_list) >= 1:
        bpc_list[0] = max(1, int(round(hook_hold_sec / beat_dur)))
    if end_hold_sec and len(bpc_list) >= 2:
        bpc_list[-1] = max(1, int(round(end_hold_sec / beat_dur)))

    # Cap every beat count so no segment exceeds its clip's actual duration
    for idx in range(len(bpc_list)):
        max_bpc_for_clip = max(1, int(math.floor(_safe_clip_dur(used_clips[idx]) / beat_dur)))
        if bpc_list[idx] > max_bpc_for_clip:
            bpc_list[idx] = max_bpc_for_clip

    # Ensure total_beats fits inside available beats array
    while len(bpc_list) > 1 and sum(bpc_list) >= len(beats) - 1:
        bpc_list.pop()
        used_clips.pop()

    total_beats = min(sum(bpc_list), max(1, len(beats) - 2))

    valid_starts = [
        i for i in range(max(1, len(beats) - total_beats))
        if i % 4 == 0 and i + total_beats < len(beats) and beats[i + total_beats] <= music_len - 0.3
    ]
    if not valid_starts:
        valid_starts = [
            i for i in range(max(1, len(beats) - total_beats))
            if i + total_beats < len(beats) and beats[i + total_beats] <= music_len - 0.3
        ]
    if not valid_starts:
        valid_starts = [0]

    if deterministic:
        s = pick_best_start_index(valid_starts, beats, peaks=peaks, music_len=music_len, total_beats=total_beats)
    elif len(valid_starts) <= 2:
        s = valid_starts[0]
    else:
        s = random.choice(valid_starts[:3])
    t0 = beats[s]

    cuts = [0.0]
    curr_beat = s
    for idx, b in enumerate(bpc_list):
        curr_beat += b
        t_val = beats[min(curr_beat, len(beats) - 1)] - t0
        safe_max = _safe_clip_dur(used_clips[idx])
        # Guard strictly monotonic timestamps and prevent exceeding clip length
        if t_val <= cuts[-1] + 0.15:
            t_val = cuts[-1] + min(safe_max, max(0.35, b * beat_dur))
        if t_val - cuts[-1] > safe_max:
            t_val = cuts[-1] + safe_max
        cuts.append(round(t_val, 4))

    bpc_desc: Union[int, List[int]] = bpc_list if len(set(bpc_list)) > 1 else bpc_list[0]
    return t0, cuts, used_clips, bpc_desc
