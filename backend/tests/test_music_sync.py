import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.security import hash_password
from backend.app.models.models import Track, User
from backend.app.services.render.ffmpeg_utils import get_ffmpeg_bin
from backend.app.services.render.music import MusicService
from backend.app.services.render.spec import StyleSpec


def _make_sine_mp3(dest: Path, freq: int = 440, duration: float = 3.0) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            get_ffmpeg_bin(),
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={freq}:beep_factor=3",
            "-t",
            str(duration),
            "-c:a",
            "libmp3lame",
            "-b:a",
            "128k",
            str(dest),
        ],
        check=True,
    )
    return dest


async def _ensure_admin(db: AsyncSession) -> None:
    existing = (await db.execute(select(User).where(User.username == "admin"))).scalar_one_or_none()
    if not existing:
        db.add(User(username="admin", password_hash=hash_password("admin123")))
        await db.commit()


@pytest.mark.asyncio
async def test_music_disk_sync_idempotency_and_sha1_dedupe(tmp_path: Path, db_session: AsyncSession):
    music_dir = tmp_path / "music"
    music_dir.mkdir(parents=True)

    f1 = _make_sine_mp3(music_dir / "track_one.mp3", freq=440)
    f2 = music_dir / "track_one_copy.mp3"
    f2.write_bytes(f1.read_bytes())  # Exact SHA-1 duplicate on disk
    _make_sine_mp3(music_dir / "track_two.mp3", freq=660)

    svc = MusicService(music_dir=music_dir)

    res1 = await svc.sync_from_disk(db_session)
    assert res1["ok"] is True
    assert res1["imported"] == 2
    assert res1["total_tracks"] == 2

    tracks = list((await db_session.execute(select(Track))).scalars().all())
    assert len(tracks) == 2
    assert all(t.safe_to_use is False for t in tracks)  # Conservative safe_to_use=False on disk scan
    assert all(t.source_kind == "disk" for t in tracks)
    assert all(t.peaks_json for t in tracks)

    # Second run is completely idempotent
    res2 = await svc.sync_from_disk(db_session)
    assert res2["ok"] is True
    assert res2["imported"] == 0
    assert res2["total_tracks"] == 2


@pytest.mark.asyncio
async def test_music_resolve_track_falls_back_to_random(tmp_path: Path, db_session: AsyncSession):
    music_dir = tmp_path / "music"
    music_dir.mkdir(parents=True)
    _make_sine_mp3(music_dir / "alpha_beat.mp3", freq=500)

    svc = MusicService(music_dir=music_dir)
    await svc.sync_from_disk(db_session)

    tracks = list((await db_session.execute(select(Track))).scalars().all())
    assert len(tracks) == 1

    # Exact track_id via spec.music_selection and explicit filename via override
    spec_exact = StyleSpec(id="t1", name="T1")
    spec_exact.music_selection.mode = "fixed"
    spec_exact.music_selection.track_id = tracks[0].id
    resolved = await svc.resolve_track(db_session, None, spec_exact)
    assert resolved is not None
    assert resolved.filename == "alpha_beat.mp3"

    # Explicit filename override
    resolved_by_name = await svc.resolve_track(db_session, "alpha_beat.mp3", StyleSpec(id="t1b", name="T1b"))
    assert resolved_by_name is not None
    assert resolved_by_name.filename == "alpha_beat.mp3"

    # Missing track override falls back cleanly rather than returning None
    fallback = await svc.resolve_track(db_session, "still_missing.mp3", StyleSpec(id="t2", name="T2"))
    assert fallback is not None
    assert fallback.filename == "alpha_beat.mp3"


@pytest.mark.asyncio
async def test_music_api_crud_bulk_and_peaks(
    client: AsyncClient, db_session: AsyncSession, tmp_path: Path
):
    await _ensure_admin(db_session)
    music_dir = tmp_path / "api_music"
    music_dir.mkdir(parents=True)
    audio_path = _make_sine_mp3(music_dir / "api_song.mp3", freq=520)

    svc = MusicService(music_dir=music_dir)
    csrf_headers = {"X-CSRF-Token": "test-csrf"}
    cookies = {"csrf_token": "test-csrf"}

    with patch("backend.app.api.music.music_service", svc):
        # Sync via endpoint
        sync_resp = await client.post("/api/music/sync", headers=csrf_headers, cookies=cookies)
        assert sync_resp.status_code == 200
        assert sync_resp.json()["imported"] == 1

        list_resp = await client.get("/api/music")
        assert list_resp.status_code == 200
        items = list_resp.json()
        assert len(items) == 1
        tid = items[0]["id"]
        assert items[0]["safe_to_use"] is False

        # Patch title, safe_to_use, favorite, tags
        patch_resp = await client.patch(
            f"/api/music/{tid}",
            json={"title": "Edited Banger", "safe_to_use": True, "favorite": True, "tags": "hype,tech"},
            headers=csrf_headers,
            cookies=cookies,
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["track"]["title"] == "Edited Banger"
        assert patch_resp.json()["track"]["safe_to_use"] is True
        assert patch_resp.json()["track"]["favorite"] is True

        # Peaks endpoint
        peaks_resp = await client.get(f"/api/music/{tid}/peaks")
        assert peaks_resp.status_code == 200
        assert isinstance(peaks_resp.json()["peaks"], list)
        assert len(peaks_resp.json()["peaks"]) > 0

        # Audio stream supports HTTP 206 Range
        range_resp = await client.get(f"/api/music/{tid}/audio", headers={"Range": "bytes=0-127"})
        assert range_resp.status_code == 206
        assert range_resp.headers.get("accept-ranges") == "bytes"
        assert len(range_resp.content) == 128

        # Bulk mark caution
        bulk_resp = await client.post(
            "/api/music/bulk",
            json={"track_ids": [tid], "action": "mark_caution"},
            headers=csrf_headers,
            cookies=cookies,
        )
        assert bulk_resp.status_code == 200
        assert bulk_resp.json()["updated"] == 1

        # Delete DB entry (keep or delete file)
        del_resp = await client.delete(
            f"/api/music/{tid}?delete_file=false",
            headers=csrf_headers,
            cookies=cookies,
        )
        assert del_resp.status_code == 200
        assert audio_path.exists()


@pytest.mark.asyncio
async def test_auto_beat_analyze_and_plan_preview_music_offset(
    client: AsyncClient, db_session: AsyncSession, tmp_path: Path
):
    await _ensure_admin(db_session)
    music_dir = tmp_path / "beat_sync_music"
    music_dir.mkdir(parents=True)
    # 12s pulsing audio so librosa beat_track / onset fallback produces clean multi-bar beats
    _make_sine_mp3(music_dir / "pulse_hook.mp3", freq=480, duration=14.0)

    svc = MusicService(music_dir=music_dir)
    csrf_headers = {"X-CSRF-Token": "test-csrf"}
    cookies = {"csrf_token": "test-csrf"}

    with (
        patch("backend.app.api.music.music_service", svc),
        patch("backend.app.api.styles.music_service", svc),
    ):
        sync_resp = await client.post("/api/music/sync", headers=csrf_headers, cookies=cookies)
        assert sync_resp.status_code == 200
        tracks = (await client.get("/api/music")).json()
        assert len(tracks) == 1
        tid = tracks[0]["id"]

        # Wipe beats_json on DB row to verify lazy auto-analysis in /analyze & /plan-preview
        row = await db_session.get(Track, tid)
        assert row is not None
        row.beats_json = "[]"
        row.beat_ok = False
        await db_session.commit()

        analyze_resp = await client.post(
            f"/api/music/{tid}/analyze",
            headers=csrf_headers,
            cookies=cookies,
        )
        assert analyze_resp.status_code == 200
        analyzed = analyze_resp.json()["track"]
        assert analyzed["beats_count"] >= 4
        assert analyzed["bpm"] >= 85.0

        # Request style plan-preview with Auto BPM beats_per_cut=None
        spec = StyleSpec(id="auto_sync_test", name="Auto Sync Test")
        spec.cut_logic.mode = "beat_synced"
        spec.cut_logic.beats_per_cut = None
        spec.clip_rules.min_duration = 5.0
        spec.clip_rules.max_duration = 8.0

        prev_resp = await client.post(
            "/api/styles/plan-preview",
            json={"spec": spec.model_dump(), "track_id": tid},
            headers=csrf_headers,
            cookies=cookies,
        )
        assert prev_resp.status_code == 200
        preview = prev_resp.json()
        assert "music_offset" in preview
        assert preview["music_offset"] >= 0.0
        assert preview["total_duration"] > 0.0
        assert len(preview["beat_markers"]) >= 4
        assert preview["beat_markers"][-1] <= preview["total_duration"] + 0.1


@pytest.mark.asyncio
async def test_random_music_rotation_across_imported_tracks_and_fixed_pinning(
    tmp_path: Path, db_session: AsyncSession
):
    music_dir = tmp_path / "rotate_music"
    music_dir.mkdir(parents=True)
    for idx, freq in enumerate((400, 520, 660, 780)):
        _make_sine_mp3(music_dir / f"beat_{idx}.mp3", freq=freq, duration=3.0)

    svc = MusicService(music_dir=music_dir)
    await svc.sync_from_disk(db_session)
    tracks = list((await db_session.execute(select(Track))).scalars().all())
    assert len(tracks) == 4
    # Mark only 1 track as safe_to_use=True (mirroring real disk-import state)
    tracks[0].safe_to_use = True
    for t in tracks[1:]:
        t.safe_to_use = False
    await db_session.commit()

    # Default mode="any" & safe_only=False rotates across ALL 4 tracks instead of sticking to 1
    spec_any = StyleSpec(id="any_test", name="Any Music Test")
    picked_ids = set()
    for _ in range(8):
        tr = await svc.resolve_track(db_session, None, spec_any)
        assert tr is not None
        picked_ids.add(tr.id)
    assert len(picked_ids) >= 3

    # Fixed mode="fixed" strictly picks ONLY the pinned track_id
    pinned_id = tracks[2].id
    spec_fixed = StyleSpec(id="fixed_test", name="Fixed Music Test")
    spec_fixed.music_selection.mode = "fixed"
    spec_fixed.music_selection.track_id = pinned_id
    for _ in range(4):
        tr = await svc.resolve_track(db_session, None, spec_fixed)
        assert tr is not None and tr.id == pinned_id


@pytest.mark.asyncio
async def test_auto_edit_seo_hook_generation_and_endpoint(
    client: AsyncClient, db_session: AsyncSession
):
    from backend.app.models.models import Clip, Product, RenderJob
    from backend.app.services.ai.seo_hooks import is_generic_subtitle

    await _ensure_admin(db_session)
    csrf_headers = {"X-CSRF-Token": "test-csrf"}
    cookies = {"csrf_token": "test-csrf"}

    prod = Product(
        name="20000MAH POWERBANK - TRANYO",
        category="Electronics",
        folder_path="tranyo_powerbank",
        active=True,
    )
    db_session.add(prod)
    await db_session.commit()
    await db_session.refresh(prod)

    db_session.add(Clip(product_id=prod.id, file_path="pb_1.mp4", filename="pb_1.mp4", status="usable"))
    db_session.add(Clip(product_id=prod.id, file_path="pb_2.mp4", filename="pb_2.mp4", status="usable"))
    await db_session.commit()

    # 1. Style Studio /api/styles/seo-hook endpoint returns product-tailored hook & caption
    seo_resp = await client.post(
        "/api/styles/seo-hook",
        json={"product_id": prod.id},
        headers=csrf_headers,
        cookies=cookies,
    )
    assert seo_resp.status_code == 200
    seo_data = seo_resp.json()
    assert seo_data["title"] == prod.name
    assert not is_generic_subtitle(seo_data["subtitle"])
    assert len(seo_data["subtitle"].split()) >= 3
    assert len(seo_data["keywords"]) >= 1

    # 2. Auto-Edit queues RenderJob with product name as title & AI SEO hook as subtitle
    auto_resp = await client.post(
        "/api/renders/auto-edit",
        json={"product_id": prod.id, "style_id": "punchy_zoom"},
        headers=csrf_headers,
        cookies=cookies,
    )
    assert auto_resp.status_code == 200
    job_id = auto_resp.json()["job_id"]
    job = await db_session.get(RenderJob, job_id)
    assert job is not None
    assert job.title == prod.name
    assert not is_generic_subtitle(job.subtitle)


@pytest.mark.asyncio
async def test_per_account_music_sources_and_catalog_isolation(
    client: AsyncClient, db_session: AsyncSession, tmp_path: Path, monkeypatch
):
    from backend.app.models.models import Account, AccountCredentialLink
    from backend.app.services.vault import vault_service

    await _ensure_admin(db_session)
    acct2 = Account(name="Second Audio Brand", slug="second-audio-brand", is_active=True)
    db_session.add(acct2)
    await db_session.commit()
    await db_session.refresh(acct2)
    acct2_id = acct2.id

    base_music = tmp_path / "isolated_music"
    svc = MusicService(music_dir=base_music)
    dir1 = svc.music_dir_for_account(1)
    dir2 = svc.music_dir_for_account(acct2_id)
    assert dir1 != dir2

    _make_sine_mp3(dir1 / "acct1_anthem.mp3", freq=440)
    _make_sine_mp3(dir2 / "acct2_jingle.mp3", freq=660)

    csrf_headers = {"X-CSRF-Token": "test-csrf"}
    cookies = {"csrf_token": "test-csrf"}
    h1 = {**csrf_headers, "X-Account-Id": "1"}
    h2 = {**csrf_headers, "X-Account-Id": str(acct2_id)}

    with patch("backend.app.api.music.music_service", svc), patch("backend.app.api.styles.music_service", svc):
        # Sync Account #1 and Account #2 separately
        s1 = await client.post("/api/music/sync", headers=h1, cookies=cookies)
        s2 = await client.post("/api/music/sync", headers=h2, cookies=cookies)
        assert s1.status_code == 200 and s1.json()["imported"] == 1
        assert s2.status_code == 200 and s2.json()["imported"] == 1

        list1 = (await client.get("/api/music", headers={"X-Account-Id": "1"})).json()
        list2 = (await client.get("/api/music", headers={"X-Account-Id": str(acct2_id)})).json()
        assert [t["filename"] for t in list1] == ["acct1_anthem.mp3"]
        assert [t["filename"] for t in list2] == ["acct2_jingle.mp3"]

        # Style Studio music-tracks also isolated
        st1 = (await client.get("/api/styles/music-tracks", headers={"X-Account-Id": "1"})).json()
        st2 = (await client.get("/api/styles/music-tracks", headers={"X-Account-Id": str(acct2_id)})).json()
        assert [t["filename"] for t in st1] == ["acct1_anthem.mp3"]
        assert [t["filename"] for t in st2] == ["acct2_jingle.mp3"]

        # Cross-account access to Account #1's track ID must return 404 for Account #2
        t1_id = list1[0]["id"]
        assert (await client.patch(f"/api/music/{t1_id}", json={"title": "Hacked"}, headers=h2, cookies=cookies)).status_code == 404
        assert (await client.delete(f"/api/music/{t1_id}", headers=h2, cookies=cookies)).status_code == 404
        assert (await client.get(f"/api/music/{t1_id}/audio", headers={"X-Account-Id": str(acct2_id)})).status_code == 404
        assert (await client.get(f"/api/music/{t1_id}/peaks", headers={"X-Account-Id": str(acct2_id)})).status_code == 404

        # resolve_track picks only from target account's library
        chosen2 = await svc.resolve_track(db_session, None, StyleSpec(id="s2", name="S2"), account_id=acct2_id)
        assert chosen2 is not None and chosen2.filename == "acct2_jingle.mp3"

        # Per-account TikTok URL audio setting isolation
        await client.post("/api/music/settings/tiktok-audio?enabled=false", headers=h1, cookies=cookies)
        await client.post("/api/music/settings/tiktok-audio?enabled=true", headers=h2, cookies=cookies)
        assert (await client.get("/api/music/settings/tiktok-audio", headers={"X-Account-Id": "1"})).json()["enabled"] is False
        assert (await client.get("/api/music/settings/tiktok-audio", headers={"X-Account-Id": str(acct2_id)})).json()["enabled"] is True

        # Shared Google Drive credential + per-account GOOGLE_DRIVE_MUSIC_FOLDER_ID isolation
        await vault_service.set_secret(
            db_session,
            "GOOGLE_DRIVE_SERVICE_ACCOUNT",
            '{"client_email":"shared-music@proj.iam.gserviceaccount.com","private_key":"k"}',
            account_id=1,
        )
        db_session.add(AccountCredentialLink(account_id=acct2_id, service="google_drive", source_account_id=1))
        await db_session.commit()

        await client.put(
            "/api/music/settings/source",
            json={"drive_music_folder_id": "https://drive.google.com/drive/folders/MUSIC_FOLDER_1"},
            headers=h1,
            cookies=cookies,
        )
        await client.put(
            "/api/music/settings/source",
            json={"drive_music_folder_id": "https://drive.google.com/drive/folders/MUSIC_FOLDER_2"},
            headers=h2,
            cookies=cookies,
        )

        src1 = (await client.get("/api/music/settings/source", headers={"X-Account-Id": "1"})).json()
        src2 = (await client.get("/api/music/settings/source", headers={"X-Account-Id": str(acct2_id)})).json()
        assert src1["drive_music_folder_id"] == "MUSIC_FOLDER_1"
        assert src2["drive_music_folder_id"] == "MUSIC_FOLDER_2"
        assert src1["local_music_dir"] == "data/music"
        assert src2["local_music_dir"] == f"data/accounts/{acct2_id}/music"

        seen_music_folders: list[str] = []

        async def fake_list_audio(sa_info, root_folder_id):
            seen_music_folders.append(root_folder_id)
            return [{"id": f"aud_{root_folder_id}", "name": f"drive_{root_folder_id}.mp3"}]

        async def fake_dl_audio(sa_info, file_id, dest_path: Path):
            return _make_sine_mp3(dest_path, freq=720)

        monkeypatch.setattr("backend.app.services.storage.drive_api.list_drive_audio_files", fake_list_audio)
        monkeypatch.setattr("backend.app.services.storage.drive_api.download_file_from_drive", fake_dl_audio)

        sync2 = await client.post("/api/music/sync", headers=h2, cookies=cookies)
        assert sync2.status_code == 200
        assert sync2.json()["drive_downloaded"] == 1
        assert seen_music_folders == ["MUSIC_FOLDER_2"]
        assert (dir2 / "drive_MUSIC_FOLDER_2.mp3").exists()
        assert not (dir1 / "drive_MUSIC_FOLDER_2.mp3").exists()
