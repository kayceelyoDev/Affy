import pytest
import pytest_asyncio
import tempfile
import subprocess
import json
from pathlib import Path
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from backend.app.main import app
from backend.app.core.database import AsyncSessionLocal
from backend.app.models.models import Setting, SecretVault, Product, Post, RenderJob, PlanSlot, Plan, User
from backend.app.core.security import hash_password

@pytest_asyncio.fixture
async def auth_client():
    async with AsyncSessionLocal() as db:
        admin = User(username="admin", password_hash=hash_password("admin123"))
        db.add(admin)
        s = Setting(key="TEST_SETTING", value="preserved_val")
        db.add(s)
        await db.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac

@pytest.mark.asyncio
async def test_universal_styles_list(auth_client: AsyncClient):
    """Verifies that all 10 universal styles are available via /api/styles."""
    res = await auth_client.get("/api/styles")
    assert res.status_code == 200
    styles = res.json()
    assert len(styles) >= 10
    
    style_ids = [s["id"] for s in styles]
    assert "classic_hook" in style_ids
    assert "punchy_zoom" in style_ids
    assert "smooth_flow" in style_ids
    assert "clean_showcase" in style_ids
    assert "promo_pop" in style_ids
    assert "flash_sale" in style_ids
    assert "minimalist_aesthetic" in style_ids
    assert "tech_review" in style_ids
    assert "cinematic_dark" in style_ids
    assert "dynamic_split" in style_ids

    # Verify color grade and spec presence
    tech = next(s for s in styles if s["id"] == "tech_review")
    assert tech["spec"]["motion"]["type"] == "macro_focus"
    assert "color_grade" in tech["spec"]
    assert tech["spec"]["color_grade"]["sharpness"] >= 0.8

@pytest.mark.asyncio
async def test_style_import_and_export_lifecycle(auth_client: AsyncClient):
    """Verifies importing custom editing style JSON, exporting it, modifying it, and deleting it."""
    custom_style_json = {
        "id": "custom_neon_pulse",
        "name": "Custom Neon Pulse",
        "version": "1.0",
        "description": "Imported high-energy creator style with neon typography",
        "canvas": {
            "width": 1080,
            "height": 1920,
            "fps": 30,
            "crf": 20,
            "preset": "veryfast",
            "pixel_format": "yuv420p"
        },
        "clip_rules": {
            "min_count": 2,
            "max_count": 10,
            "target_seg": 1.5,
            "min_duration": 10.0,
            "max_duration": 25.0,
            "crop_mode": "auto"
        },
        "cut_logic": {
            "mode": "beat_synced",
            "fixed_duration": 1.5,
            "beats_per_cut": 2
        },
        "transitions": {
            "enabled": True,
            "transitions": [{"type": "snap_zoom", "duration": 0.15, "weight": 2.0}]
        },
        "text_layers": [
            {
                "name": "title",
                "font_file": "fonts/Anton-Regular.ttf",
                "color": "0x00F0FF",
                "stroke_color": "black@0.95",
                "stroke_width": 4,
                "position_y": 240,
                "max_size": 125,
                "width_ratio": 0.82,
                "box": True,
                "box_color": "black@0.7",
                "box_border_w": 10,
                "animation": "none"
            }
        ],
        "graphics": [],
        "motion": {"type": "zoom_punch", "intensity": 1.2},
        "color_grade": {
            "contrast": 1.10,
            "saturation": 1.25,
            "brightness": 0.02,
            "gamma": 1.0,
            "sharpness": 0.8,
            "vignette": False
        },
        "audio": {
            "target_lufs": -14.0,
            "fade_out_sec": 1.2,
            "ducking": False,
            "normalize": True
        }
    }

    # 1. Import Style via POST /api/styles/import
    res_import = await auth_client.post("/api/styles/import", data={"spec_json": json.dumps(custom_style_json)})
    assert res_import.status_code == 200
    data = res_import.json()
    assert data["ok"] is True
    sid = data["id"]
    assert "neon_pulse" in sid

    # 2. Verify imported style is in /api/styles
    res_list = await auth_client.get("/api/styles")
    assert res_list.status_code == 200
    all_styles = res_list.json()
    assert any(s["id"] == sid for s in all_styles)

    # 3. Export style via GET /api/styles/{sid}/export
    res_export = await auth_client.get(f"/api/styles/{sid}/export")
    assert res_export.status_code == 200
    exported_spec = res_export.json()
    assert exported_spec["name"] == "Custom Neon Pulse"
    assert exported_spec["color_grade"]["saturation"] == 1.25

    # 4. Modify style via PUT /api/styles/{sid}
    exported_spec["description"] = "Modified description for unit test"
    res_update = await auth_client.put(f"/api/styles/{sid}", json={"spec": exported_spec})
    assert res_update.status_code == 200
    assert res_update.json()["ok"] is True

    # 5. Delete custom style
    res_del = await auth_client.delete(f"/api/styles/{sid}")
    assert res_del.status_code == 200
    assert res_del.json()["ok"] is True

    # 6. Import Style via JSON payload (frontend client format: {"spec_json": string})
    custom_style_json["id"] = "neon_pulse_json_test"
    custom_style_json["name"] = "JSON Payload Style"
    res_json_import = await auth_client.post(
        "/api/styles/import",
        json={"spec_json": json.dumps(custom_style_json)},
    )
    assert res_json_import.status_code == 200
    assert res_json_import.json()["ok"] is True
    sid_json = res_json_import.json()["id"]

    # 7. Import Style via direct style object JSON payload
    custom_style_json["id"] = "neon_pulse_direct_test"
    custom_style_json["name"] = "Direct Style Object"
    res_direct_import = await auth_client.post(
        "/api/styles/import",
        json=custom_style_json,
    )
    assert res_direct_import.status_code == 200
    assert res_direct_import.json()["ok"] is True
    sid_direct = res_direct_import.json()["id"]

    # Clean up test styles
    await auth_client.delete(f"/api/styles/{sid_json}")
    await auth_client.delete(f"/api/styles/{sid_direct}")

@pytest.mark.asyncio
async def test_connection_health_check_endpoints(auth_client: AsyncClient):
    """Tests health check endpoints for Cloudinary, Telegram, Buffer, and Gemini."""
    # Cloudinary unset check
    res_cld = await auth_client.post("/api/settings/test/cloudinary", json={})
    assert res_cld.status_code == 200
    data_cld = res_cld.json()
    assert data_cld["service"] == "cloudinary"
    assert "not configured" in data_cld["message"] or data_cld["ok"] is True

    # Telegram dummy credential check
    res_tg = await auth_client.post("/api/settings/test/telegram", json={"credential": "123:INVALID_KEY"})
    assert res_tg.status_code == 200
    assert res_tg.json()["service"] == "telegram"
    assert res_tg.json()["ok"] is False

    # Buffer dummy credential check
    res_buf = await auth_client.post("/api/settings/test/buffer", json={"credential": "invalid_buffer_token"})
    assert res_buf.status_code == 200
    assert res_buf.json()["service"] == "buffer"
    assert res_buf.json()["ok"] is False

@pytest.mark.asyncio
async def test_reset_data_endpoint_preserves_secrets_and_settings(auth_client: AsyncClient):
    """Verifies that POST /api/settings/reset-data strictly preserves credentials & settings."""
    async with AsyncSessionLocal() as db:
        setting_cnt = len((await db.execute(select(Setting))).scalars().all())
        assert setting_cnt > 0

    res = await auth_client.post("/api/settings/reset-data")
    assert res.status_code == 200
    assert res.json()["ok"] is True

    async with AsyncSessionLocal() as db:
        posts_cnt = len((await db.execute(select(Post))).scalars().all())
        jobs_cnt = len((await db.execute(select(RenderJob))).scalars().all())
        assert posts_cnt == 0
        assert jobs_cnt == 0

        after_setting_cnt = len((await db.execute(select(Setting))).scalars().all())
        assert after_setting_cnt == setting_cnt

@pytest.mark.asyncio
async def test_universal_style_render_engine():
    """Verifies RenderEngine renders cleanly following style JSON specifications."""
    from backend.app.services.render.engine import RenderEngine
    from backend.app.services.render.ffmpeg_utils import get_ffmpeg_bin

    ffmpeg_bin = get_ffmpeg_bin()
    engine = RenderEngine()
    with tempfile.TemporaryDirectory() as td:
        sample_clip = Path(td) / "clip.mp4"
        subprocess.run([
            ffmpeg_bin, "-y", "-v", "error", "-f", "lavfi",
            "-i", "testsrc=size=1080x1920:rate=30", "-t", "6.0",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(sample_clip)
        ], check=True)

        # Use real track or generated 12s beat
        real_track = Path("data/music/download.mp3")
        if real_track.exists():
            sample_music = real_track
        else:
            sample_music = Path(td) / "music.mp3"
            subprocess.run([
                ffmpeg_bin, "-y", "-v", "error", "-f", "lavfi",
                "-i", "sine=frequency=500:beep_factor=3", "-t", "12.0",
                "-c:a", "libmp3lame", "-b:a", "128k", str(sample_music)
            ], check=True)

        out_mp4 = Path(td) / "test_style_out.mp4"
        info = engine.render_video(
            clip_paths=[sample_clip, sample_clip],
            music_path=sample_music,
            title="KEYBOARD WIRELESS",
            subtitle="GAMING ACCESSORY",
            style_id="tech_review",
            out_path=out_mp4,
            max_duration=6.0,
        )

        assert out_mp4.exists()
        assert out_mp4.stat().st_size > 0
        assert info["style_id"] == "tech_review"
        assert info["duration"] > 0
