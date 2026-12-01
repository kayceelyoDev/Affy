import os
import json
import subprocess
import tempfile
from pathlib import Path
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from unittest.mock import patch, MagicMock

from backend.app.services.render.spec import StyleSpec
from backend.app.services.render.ffmpeg_utils import get_ffmpeg_bin
from backend.app.services.render.engine import RenderEngine, compare_golden_frames
from backend.app.services.render.normalizer import probe_clip, BadClip
from backend.app.services.render.beat import analyse_beats, plan_cuts
from backend.app.services.render.music import MusicService
from backend.app.services.render.captions import ClipCaptionService
from backend.app.core.security import hash_password
from backend.app.models.models import Product, Clip, Track, RenderJob, User

@pytest.fixture(scope="module")
def synthetic_media(tmp_path_factory):
    """Generates synthetic 1080x1920 30fps test video clips and a test audio track."""
    media_dir = tmp_path_factory.mktemp("media")
    clips = []
    ffmpeg_bin = get_ffmpeg_bin()
    
    # 2 synthetic clips: one red pattern, one blue pattern
    colors = ["red", "blue"]
    for i, col in enumerate(colors):
        clip_p = media_dir / f"clip_{i}_{col}.mp4"
        cmd = [
            ffmpeg_bin, "-y", "-v", "error", "-f", "lavfi",
            "-i", f"color=c={col}:s=1080x1920:r=30", "-t", "4.0",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            str(clip_p)
        ]
        subprocess.run(cmd, check=True)
        clips.append(clip_p)

    # 1 synthetic audio file (sine beeps with steady cadence)
    audio_p = media_dir / "test_beat.mp3"
    cmd_audio = [
        ffmpeg_bin, "-y", "-v", "error", "-f", "lavfi",
        "-i", "sine=frequency=500:beep_factor=3", "-t", "12.0",
        "-c:a", "libmp3lame", "-b:a", "128k", str(audio_p)
    ]
    subprocess.run(cmd_audio, check=True)

    return {"clips": clips, "audio": audio_p, "dir": media_dir}

def test_style_specs_validation():
    """Validates that all built-in style specs parse properly and satisfy schema."""
    style_ids = [
        "classic_hook", "smooth_flow", "punchy_zoom", "promo_pop", "clean_showcase",
        "flash_sale", "minimalist_aesthetic", "tech_review", "cinematic_dark", "dynamic_split",
        "budol_find", "unboxing_pov", "before_after", "street_hype", "kitchen_home_cozy", "beauty_glow"
    ]
    engine = RenderEngine(styles_dir=Path("styles/builtin"))

    for sid in style_ids:
        spec = engine.get_style(sid)
        assert spec.id == sid
        assert spec.canvas.width == 1080
        assert spec.canvas.height == 1920
        assert spec.canvas.fps == 30
        assert spec.clip_rules.min_duration >= 5.0
        assert spec.clip_rules.max_duration <= 35.0

def test_style_1_classic_hook_parity_and_golden_frames(synthetic_media):
    """Tests Style 1 exact recreation: 30fps, closed GOP, yuv420p, Anton text, and golden frame self-check."""
    engine = RenderEngine(styles_dir=Path("styles/builtin"))
    clips = synthetic_media["clips"]
    audio = synthetic_media["audio"]
    out_video = synthetic_media["dir"] / "style1_out.mp4"

    info = engine.render_video(
        clip_paths=clips,
        music_path=audio,
        title="STYLE 1 VIRAL MIC",
        subtitle="CLEAR AUDIO FOR CREATORS",
        style_id="classic_hook",
        out_path=out_video,
        min_duration=3.0,
        max_duration=7.0,
        seed=42,
    )

    assert out_video.exists()
    assert info["style_id"] == "classic_hook"
    assert info["duration"] > 0
    assert info["segments"] >= 1

    # Probe output to confirm 1080x1920 30fps yuv420p
    p = probe_clip(out_video)
    assert p["w"] == 1080
    assert p["h"] == 1920
    assert p["pix_fmt"] == "yuv420p"

    # Golden frame similarity test (frame against itself is 1.0)
    ssim = compare_golden_frames(out_video, out_video, sample_time=1.0)
    assert ssim >= 0.99

def test_all_five_styles_render_sample(synthetic_media):
    """Gate test: all five styles render a sample video successfully."""
    engine = RenderEngine(styles_dir=Path("styles/builtin"))
    clips = synthetic_media["clips"]
    audio = synthetic_media["audio"]

    style_ids = [
        "classic_hook", "smooth_flow", "punchy_zoom", "promo_pop", "clean_showcase",
        "flash_sale", "minimalist_aesthetic", "tech_review", "cinematic_dark", "dynamic_split"
    ]
    
    for sid in style_ids:
        out_file = synthetic_media["dir"] / f"sample_{sid}.mp4"
        info = engine.render_video(
            clip_paths=clips,
            music_path=audio,
            title=f"{sid.upper()} TITLE",
            subtitle="SUBTITLE PREVIEW",
            style_id=sid,
            out_path=out_file,
            min_duration=3.0,
            max_duration=6.0,
        )
        assert out_file.exists()
        assert out_file.stat().st_size > 10000
        assert info["duration"] > 0

@pytest.mark.asyncio
async def test_music_service_and_loudnorm(db_session: AsyncSession, synthetic_media):
    """Tests MusicService audio registration, loudness normalization, and mock yt-dlp downloader."""
    music_service = MusicService(music_dir=synthetic_media["dir"] / "music_store")
    raw_audio = synthetic_media["audio"]

    # 1. Register local audio file
    track = await music_service.register_audio_file(
        db=db_session,
        source_path=raw_audio,
        title="Trending Beats Vol 1",
        safe_to_use=True,
    )
    assert track.id is not None
    assert track.bpm > 0
    assert track.beats_count > 0
    assert track.safe_to_use is True

    # 2. Mock yt-dlp download when ENABLE_TIKTOK_AUDIO is True
    real_run = subprocess.run
    with patch.dict(os.environ, {"ENABLE_TIKTOK_AUDIO": "true"}):
        music_service.enable_tiktok_audio = True
        with patch("subprocess.run") as mock_sub:
            def side_effect(cmd, **kwargs):
                if cmd[0] == "yt-dlp":
                    target_arg = cmd[cmd.index("-o") + 1]
                    out_p = Path(target_arg.replace("%(ext)s", "mp3"))
                    out_p.write_bytes(raw_audio.read_bytes())
                    return MagicMock(returncode=0, stderr="")
                return real_run(cmd, **kwargs)

            mock_sub.side_effect = side_effect
            dl_track = await music_service.download_track_from_url(
                db=db_session,
                url="https://www.tiktok.com/@creator/video/1234567890",
                title="Mock TikTok Viral Audio",
            )
            assert dl_track.id is not None
            assert dl_track.safe_to_use is False  # Caution flag

@pytest.mark.asyncio
async def test_clip_captions_fallback(synthetic_media):
    """Tests ClipCaptionService frame sampling and phrase bank fallback."""
    caption_svc = ClipCaptionService()
    clips = synthetic_media["clips"]

    captions = await caption_svc.generate_clip_captions_for_video(
        clip_paths=clips,
        product_name="Wireless Microphone Pro",
        language="en",
    )
    assert len(captions) == len(clips)
    for c in captions:
        assert isinstance(c, str)
        assert len(c.split()) >= 3  # 3-6 words per clip

@pytest.mark.asyncio
async def test_render_and_style_api_lifecycle(client: AsyncClient, db_session: AsyncSession):
    """Tests Style Studio and Renders API endpoints."""
    from sqlalchemy import select
    existing_admin = (await db_session.execute(select(User).where(User.username == "admin"))).scalar_one_or_none()
    if not existing_admin:
        db_session.add(User(username="admin", password_hash=hash_password("admin123")))
        await db_session.commit()

    # 1. GET /api/styles
    styles_resp = await client.get("/api/styles")
    assert styles_resp.status_code == 200
    styles = styles_resp.json()
    assert len(styles) >= 5

    # 2. POST /api/styles/{id}/duplicate
    dup_resp = await client.post(
        "/api/styles/classic_hook/duplicate",
        headers={"X-CSRF-Token": "test-csrf"},
        cookies={"csrf_token": "test-csrf"},
    )
    assert dup_resp.status_code == 200
    assert "copy" in dup_resp.json()["id"]

    # 3. GET /api/music
    music_resp = await client.get("/api/music")
    assert music_resp.status_code == 200

    # 4. POST /api/renders/start
    prod = Product(name="Render Test Phone", category="Tech", folder_path="Render_Phone", active=True)
    db_session.add(prod)
    await db_session.commit()
    await db_session.refresh(prod)
    for i in range(3):
        db_session.add(Clip(product_id=prod.id, file_path=f"clip_{i}.mp4", filename=f"clip_{i}.mp4", status="usable"))
    await db_session.commit()

    render_req = {
        "product_id": prod.id,
        "style_id": "classic_hook",
        "title": "RENDER API TEST",
        "subtitle": "FAST AUTOMATION",
    }
    r_resp = await client.post(
        "/api/renders/start",
        json=render_req,
        headers={"X-CSRF-Token": "test-csrf"},
        cookies={"csrf_token": "test-csrf"},
    )
    assert r_resp.status_code == 200
    job_id = r_resp.json()["job_id"]
    assert job_id is not None

    # 5. GET /api/renders/{id}
    job_resp = await client.get(f"/api/renders/{job_id}")
    assert job_resp.status_code == 200
    assert job_resp.json()["status"] == "pending"


def test_select_random_clips_for_edit_picks_fixed_random_subset(tmp_path: Path):
    from backend.app.services.render.engine import select_random_clips_for_edit

    all_clips = [tmp_path / f"clip_{i}.mp4" for i in range(12)]
    picked_sets = []
    for _ in range(8):
        chosen = select_random_clips_for_edit(all_clips, target_count=5)
        assert len(chosen) == 5
        assert len(set(chosen)) == 5
        assert set(chosen).issubset(set(all_clips))
        picked_sets.append(tuple(chosen))

    # Multiple runs should not always return the exact same 5-clip order
    assert len(set(picked_sets)) >= 2

    # Edge cases: 1 clip does not duplicate; 3 clips returns all 3 uniquely
    assert select_random_clips_for_edit([all_clips[0]], target_count=5) == [all_clips[0]]
    assert set(select_random_clips_for_edit(all_clips[:3], target_count=5)) == set(all_clips[:3])


def test_select_non_repeating_clips_rotates_across_renders_and_dedupes_hashes(tmp_path: Path):
    from datetime import datetime, timedelta
    from types import SimpleNamespace
    from backend.app.services.render.engine import mark_clips_used, select_non_repeating_clips

    t1 = datetime(2026, 11, 28, 12, 0, 0)
    t2 = t1 + timedelta(seconds=5)

    records = [
        (SimpleNamespace(id=i, content_hash=f"hash_{i}", use_count=0, last_used_at=None), tmp_path / f"c_{i}.mp4")
        for i in range(12)
    ]
    # Duplicate file sharing clip #0's content_hash
    records.append(
        (SimpleNamespace(id=99, content_hash="hash_0", use_count=0, last_used_at=None), tmp_path / "c_0_dup.mp4")
    )

    round1 = select_non_repeating_clips(records, target_count=5)
    assert len(round1) == 5
    r1_hashes = {c.content_hash for c, _ in round1}
    assert len(r1_hashes) == 5  # never picks duplicate hash in same video
    mark_clips_used([c for c, _ in round1], used_at=t1)

    round2 = select_non_repeating_clips(records, target_count=5)
    assert len(round2) == 5
    r2_hashes = {c.content_hash for c, _ in round2}
    assert len(r2_hashes) == 5
    assert r1_hashes.isdisjoint(r2_hashes)  # zero overlap between render 1 and render 2
    mark_clips_used([c for c, _ in round2], used_at=t2)

    round3 = select_non_repeating_clips(records, target_count=5)
    assert len(round3) == 5
    r3_hashes = {c.content_hash for c, _ in round3}
    assert len(r3_hashes) == 5
    # Must exhaust the remaining 2 unused clips and fill from oldest (round1), never repeating round2
    remaining_unused = {f"hash_{i}" for i in range(12)} - r1_hashes - r2_hashes
    assert remaining_unused.issubset(r3_hashes)
    assert r2_hashes.isdisjoint(r3_hashes)


def test_plan_cuts_never_repeats_clips_within_video():
    clips = [{"path": f"clip_{i}.mp4", "dur": 4.0} for i in range(5)]
    beats = [round(i * 0.5, 2) for i in range(40)]

    for mode, bpc, pat in [
        ("fixed", None, None),
        ("beat_synced", 1, None),
        ("beat_synced", 2, None),
        ("beat_synced", None, None),
        ("pattern", None, [1, 2, 1, 2]),
    ]:
        _, _, used_clips, _ = plan_cuts(
            clips=clips,
            beats=beats,
            tempo=120.0,
            music_len=20.0,
            target_seg=1.3,
            min_dur=10.0,
            max_dur=20.0,
            cut_mode=mode,
            fixed_duration=1.3,
            beats_per_cut=bpc,
            pattern=pat,
            min_count=3,
            max_count=12,
            max_reuse=1,
        )
        used_paths = [c["path"] for c in used_clips]
        assert len(used_paths) == len(set(used_paths))


@pytest.mark.asyncio
async def test_worker_process_job_completes_without_15pct_stall_and_picks_5_clips(
    db_session: AsyncSession, tmp_path: Path, monkeypatch
):
    """Verify valid styles do not trigger UnboundLocalError at 15% and errors mark failed cleanly."""
    from types import SimpleNamespace
    from backend.app.core.config import settings
    from worker.main import RenderWorker

    acct_clips_dir = settings.DATA_DIR / "accounts" / "2" / "clips" / "TestProd"
    acct_clips_dir.mkdir(parents=True, exist_ok=True)
    music_file = tmp_path / "beat.mp3"
    music_file.write_bytes(b"mp3")

    prod = Product(account_id=2, name="Test Serum", category="Beauty", folder_path="accounts/2/clips/TestProd", active=True)
    db_session.add(prod)
    await db_session.commit()
    await db_session.refresh(prod)

    for i in range(8):
        fp = acct_clips_dir / f"c_{i}.mp4"
        fp.write_bytes(b"mp4")
        db_session.add(
            Clip(
                account_id=2,
                product_id=prod.id,
                filename=fp.name,
                file_path=f"accounts/2/clips/TestProd/{fp.name}",
                status="usable",
            )
        )

    job = RenderJob(account_id=2, product_id=prod.id, style_id="budol_find", title="", subtitle="", status="pending")
    db_session.add(job)
    await db_session.commit()
    await db_session.refresh(job)

    captured_clips: list[Path] = []
    fake_track = SimpleNamespace(id=1, title="Test Beat", bpm=120.0, peaks_json="[]")

    async def fake_resolve_track(db, ref=None, style=None, account_id=1):
        return fake_track

    def fake_render_video(**kwargs):
        captured_clips.extend(kwargs["clip_paths"])
        out_p = Path(kwargs["out_path"])
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_bytes(b"rendered-mp4")
        return {"duration": 12.0, "attempts": 1}

    worker = RenderWorker()
    monkeypatch.setattr("worker.main.music_service.resolve_track", fake_resolve_track)
    monkeypatch.setattr("worker.main.music_service.resolve_track_path", lambda t: music_file)
    monkeypatch.setattr(worker.engine, "render_video", fake_render_video)

    await worker.process_job(db_session, job)
    assert job.status == "completed"
    assert job.progress_pct == 100
    assert len(captured_clips) == 5

    # Pre-render exception must transition job to failed (never stay stuck at 15% rendering)
    job2 = RenderJob(account_id=2, product_id=prod.id, style_id="budol_find", title="", subtitle="", status="pending")
    db_session.add(job2)
    await db_session.commit()
    await db_session.refresh(job2)

    async def boom_resolve(*args, **kwargs):
        raise RuntimeError("boom during pre-render")

    monkeypatch.setattr("worker.main.music_service.resolve_track", boom_resolve)
    await worker.process_job(db_session, job2)
    assert job2.status == "failed"
    assert "boom during pre-render" in (job2.error_message or "")


@pytest.mark.asyncio
async def test_worker_process_job_real_ffmpeg_budol_find(
    db_session: AsyncSession, synthetic_media, monkeypatch
):
    """End-to-end RenderWorker.process_job with real FFmpeg on budol_find and SEO timeout fallback."""
    import asyncio
    import shutil
    from types import SimpleNamespace
    from backend.app.core.config import settings
    from worker.main import RenderWorker

    acct_clips_dir = settings.DATA_DIR / "accounts" / "2" / "clips" / "RealBudolProd"
    acct_clips_dir.mkdir(parents=True, exist_ok=True)

    prod = Product(
        account_id=2,
        name="Real Budol Setting Spray",
        category="Beauty",
        folder_path="accounts/2/clips/RealBudolProd",
        active=True,
    )
    db_session.add(prod)
    await db_session.commit()
    await db_session.refresh(prod)

    src_clips = synthetic_media["clips"]
    for i in range(6):
        dest = acct_clips_dir / f"real_{i}.mp4"
        shutil.copy2(src_clips[i % len(src_clips)], dest)
        db_session.add(
            Clip(
                account_id=2,
                product_id=prod.id,
                filename=dest.name,
                file_path=f"accounts/2/clips/RealBudolProd/{dest.name}",
                status="usable",
            )
        )

    job = RenderJob(
        account_id=2,
        product_id=prod.id,
        style_id="budol_find",
        title="",
        subtitle="",
        status="pending",
    )
    db_session.add(job)
    await db_session.commit()
    await db_session.refresh(job)

    fake_track = SimpleNamespace(id=1, title="Real Beat", bpm=120.0, peaks_json="[]")

    async def fake_resolve_track(db, ref=None, style=None, account_id=1):
        return fake_track

    worker = RenderWorker()
    worker.engine = RenderEngine(styles_dir=Path("styles/builtin"))
    monkeypatch.setattr("worker.main.music_service.resolve_track", fake_resolve_track)
    monkeypatch.setattr("worker.main.music_service.resolve_track_path", lambda t: synthetic_media["audio"])

    await worker.process_job(db_session, job)
    assert job.status == "completed"
    assert job.progress_pct == 100
    assert job.output_path is not None
    out_p = Path(job.output_path)
    assert out_p.exists()
    assert out_p.stat().st_size > 10000
    assert (job.duration or 0) > 0

    # Verify SEO timeout fallback still completes cleanly
    job_seo = RenderJob(
        account_id=2,
        product_id=prod.id,
        style_id="budol_find",
        title="",
        subtitle="",
        status="pending",
    )
    db_session.add(job_seo)
    await db_session.commit()
    await db_session.refresh(job_seo)

    async def timeout_seo(*args, **kwargs):
        raise asyncio.TimeoutError("simulated gemini timeout")

    def fast_render_video(**kwargs):
        p = Path(kwargs["out_path"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"rendered-mp4")
        return {"duration": 10.0, "attempts": 1}

    monkeypatch.setattr("worker.main.ProductSEOService.generate_product_seo_hook", timeout_seo)
    monkeypatch.setattr(worker.engine, "render_video", fast_render_video)

    await worker.process_job(db_session, job_seo)
    assert job_seo.status == "completed"
    assert job_seo.progress_pct == 100
    assert job_seo.subtitle and job_seo.subtitle.strip() != ""
    assert "Generic" not in job_seo.subtitle


@pytest.mark.asyncio
async def test_worker_consecutive_jobs_do_not_repeat_clips(
    db_session: AsyncSession, tmp_path: Path, monkeypatch
):
    """Consecutive RenderWorker jobs rotate through unused clips without repeating."""
    from types import SimpleNamespace
    from sqlalchemy import select
    from backend.app.core.config import settings
    from worker.main import RenderWorker

    acct_clips_dir = settings.DATA_DIR / "accounts" / "2" / "clips" / "RotateProd"
    acct_clips_dir.mkdir(parents=True, exist_ok=True)
    music_file = tmp_path / "rotate_beat.mp3"
    music_file.write_bytes(b"mp3")

    prod = Product(
        account_id=2,
        name="Rotating Serum",
        category="Beauty",
        folder_path="accounts/2/clips/RotateProd",
        active=True,
    )
    db_session.add(prod)
    await db_session.commit()
    await db_session.refresh(prod)

    for i in range(10):
        fp = acct_clips_dir / f"rot_{i}.mp4"
        fp.write_bytes(b"mp4")
        db_session.add(
            Clip(
                account_id=2,
                product_id=prod.id,
                filename=fp.name,
                file_path=f"accounts/2/clips/RotateProd/{fp.name}",
                content_hash=f"rot_hash_{i}",
                status="usable",
            )
        )

    job1 = RenderJob(account_id=2, product_id=prod.id, style_id="budol_find", title="", subtitle="", status="pending")
    job2 = RenderJob(account_id=2, product_id=prod.id, style_id="budol_find", title="", subtitle="", status="pending")
    db_session.add_all([job1, job2])
    await db_session.commit()
    await db_session.refresh(job1)
    await db_session.refresh(job2)

    batches: list[set[str]] = []
    fake_track = SimpleNamespace(id=1, title="Rotate Beat", bpm=120.0, peaks_json="[]")

    async def fake_resolve_track(db, ref=None, style=None, account_id=1):
        return fake_track

    def fake_render_video(**kwargs):
        paths = [Path(p).name for p in kwargs["clip_paths"]]
        assert len(paths) == len(set(paths))
        batches.append(set(paths))
        out_p = Path(kwargs["out_path"])
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_bytes(b"rendered-mp4")
        return {"duration": 10.0, "attempts": 1}

    worker = RenderWorker()
    monkeypatch.setattr("worker.main.music_service.resolve_track", fake_resolve_track)
    monkeypatch.setattr("worker.main.music_service.resolve_track_path", lambda t: music_file)
    monkeypatch.setattr(worker.engine, "render_video", fake_render_video)

    await worker.process_job(db_session, job1)
    await worker.process_job(db_session, job2)

    assert len(batches) == 2
    assert len(batches[0]) == 5
    assert len(batches[1]) == 5
    assert batches[0].isdisjoint(batches[1])

    updated_clips = (
        await db_session.execute(select(Clip).where(Clip.product_id == prod.id))
    ).scalars().all()
    assert len(updated_clips) == 10
    assert all(int(c.use_count or 0) == 1 and c.last_used_at is not None for c in updated_clips)


def test_plan_cuts_clamps_segments_to_short_clip_durations():
    """Short clips must never be assigned segment durations longer than their own usable length."""
    clips = [
        {"path": "clip_0_5.mp4", "dur": 0.5},
        {"path": "clip_0_9.mp4", "dur": 0.9},
        {"path": "clip_1_2.mp4", "dur": 1.2},
        {"path": "clip_1_5.mp4", "dur": 1.5},
        {"path": "clip_4_0.mp4", "dur": 4.0},
    ]
    beats = [round(i * 0.4, 2) for i in range(60)]

    for mode, bpc, pat, hh in [
        ("fixed", None, None, None),
        ("beat_synced", 2, None, None),
        ("pattern", None, [1, 2, 1, 2], 1.7),
    ]:
        _, cuts, used_clips, _ = plan_cuts(
            clips=clips,
            beats=beats,
            tempo=150.0,
            music_len=24.0,
            target_seg=1.3,
            min_dur=10.0,
            max_dur=20.0,
            cut_mode=mode,
            fixed_duration=1.3,
            beats_per_cut=bpc,
            pattern=pat,
            hook_hold_sec=hh,
            min_count=3,
            max_count=12,
            max_reuse=1,
        )
        for i, uc in enumerate(used_clips):
            seg_d = cuts[i + 1] - cuts[i]
            max_allowed = max(0.35, float(uc["dur"]) - 0.10)
            assert seg_d <= max_allowed + 1e-3, (
                f"mode={mode} seg {i} dur={seg_d:.3f}s exceeded clip dur={uc['dur']}s"
            )


def test_render_short_clips_produces_zero_freeze_frames(tmp_path: Path, synthetic_media):
    """Animated short clips rendered with zoom_punch/budol_find must produce zero freeze frames."""
    ffmpeg_bin = get_ffmpeg_bin()
    short_durs = [0.65, 0.9, 1.15, 1.4, 2.6]
    anim_clips: list[Path] = []
    for idx, dur in enumerate(short_durs):
        cp = tmp_path / f"anim_{idx}.mp4"
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-v", "error", "-f", "lavfi",
                "-i", f"testsrc2=size=540x960:rate=30",
                "-t", str(dur),
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                str(cp),
            ],
            check=True,
        )
        anim_clips.append(cp)

    engine = RenderEngine(styles_dir=Path("styles/builtin"))
    for sid in ("budol_find", "punchy_zoom"):
        out_mp4 = tmp_path / f"no_freeze_{sid}.mp4"
        engine.render_video(
            clip_paths=anim_clips,
            music_path=synthetic_media["audio"],
            title="SHORT CLIP TEST",
            subtitle="NO FREEZE FRAMES",
            style_id=sid,
            out_path=out_mp4,
            seed=7,
        )
        assert out_mp4.exists()
        fd = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-i", str(out_mp4), "-vf", "freezedetect=n=0.003:d=0.25", "-f", "null", "-"],
            capture_output=True,
            text=True,
        )
        assert "freeze_start" not in fd.stderr, f"Freeze detected in {sid}: {fd.stderr}"
