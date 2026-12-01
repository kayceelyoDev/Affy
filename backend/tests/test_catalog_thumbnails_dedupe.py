import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.core.security import hash_password
from backend.app.models.models import Clip, ClipCaption, Product, User
from backend.app.services.catalog.media import ensure_thumbnail, needs_proxy
from backend.app.services.catalog.service import CatalogService
from backend.app.services.render.ffmpeg_utils import get_ffmpeg_bin, probe_media


def _make_test_clip(dest: Path, color: str = "red", rotate: int = 0) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        get_ffmpeg_bin(),
        "-y",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"color=c={color}:s=720x1280:r=30",
        "-t",
        "1.5",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        str(dest),
    ]
    subprocess.run(cmd, check=True)
    return dest


async def _ensure_admin(db: AsyncSession) -> None:
    existing = (await db.execute(select(User).where(User.username == "admin"))).scalar_one_or_none()
    if not existing:
        db.add(User(username="admin", password_hash=hash_password("admin123")))
        await db.commit()


def test_needs_proxy_codec_detection():
    assert needs_proxy("hevc", False) is True
    assert needs_proxy("h265", False) is True
    assert needs_proxy("h264", True) is True
    assert needs_proxy("h264", False) is False


def test_probe_media_dimensions(tmp_path: Path):
    clip_p = _make_test_clip(tmp_path / "portrait.mp4")
    meta = probe_media(clip_p)
    assert meta["width"] == 720
    assert meta["height"] == 1280
    assert meta["height"] > meta["width"]
    assert meta["codec"] == "h264"


@pytest.mark.asyncio
async def test_thumbnail_generation_and_persistent_caption_api(
    client: AsyncClient, db_session: AsyncSession, tmp_path: Path
):
    await _ensure_admin(db_session)
    data_dir = tmp_path / "data"
    thumbs_dir = data_dir / "cache" / "thumbs"
    proxies_dir = data_dir / "cache" / "proxies"
    clips_dir = data_dir / "clips"

    prod = Product(name="RGB Mouse", category="Tech", folder_path="RGB_Mouse", active=True)
    db_session.add(prod)
    await db_session.commit()
    await db_session.refresh(prod)

    clip_file = _make_test_clip(clips_dir / "RGB_Mouse" / "mouse_01.mp4", color="blue")
    clip = Clip(
        product_id=prod.id,
        file_path="clips/RGB_Mouse/mouse_01.mp4",
        filename="mouse_01.mp4",
        duration_seconds=1.5,
        width=720,
        height=1280,
        codec="h264",
        status="usable",
        content_hash="abc123",
    )
    db_session.add(clip)
    await db_session.commit()
    await db_session.refresh(clip)

    csrf = {"X-CSRF-Token": "test-csrf"}
    cookies = {"csrf_token": "test-csrf"}

    with (
        patch.object(settings, "DATA_DIR", data_dir),
        patch.object(settings, "THUMBS_DIR", thumbs_dir),
        patch.object(settings, "PROXIES_DIR", proxies_dir),
    ):
        thumb_path = await ensure_thumbnail(clip, force=True)
        assert thumb_path is not None
        assert thumb_path.exists() and thumb_path.stat().st_size > 0
        clip.thumbnail_path = str(thumb_path)
        await db_session.commit()

        # Thumbnail endpoint returns image/jpeg
        t_resp = await client.get(f"/api/catalog/clips/{clip.id}/thumbnail")
        assert t_resp.status_code == 200
        assert t_resp.headers["content-type"].startswith("image/jpeg")

        # Persistent ClipCaption GET & PUT
        put_cap = await client.put(
            f"/api/catalog/clips/{clip.id}/caption",
            json={"caption_text": "Ultra light gaming mouse", "language": "en"},
            headers=csrf,
            cookies=cookies,
        )
        assert put_cap.status_code == 200
        assert put_cap.json()["caption_text"] == "Ultra light gaming mouse"

        get_cap = await client.get(f"/api/catalog/clips/{clip.id}/caption")
        assert get_cap.status_code == 200
        assert get_cap.json()["caption_text"] == "Ultra light gaming mouse"

        row_cnt = len((await db_session.execute(select(ClipCaption).where(ClipCaption.clip_id == clip.id))).scalars().all())
        assert row_cnt == 1

        # Range request on stream endpoint
        s_resp = await client.get(
            f"/api/catalog/clips/{clip.id}/stream",
            headers={"Range": "bytes=0-255"},
        )
        assert s_resp.status_code == 206
        assert len(s_resp.content) == 256


@pytest.mark.asyncio
async def test_duplicate_clip_detection_and_resolution(db_session: AsyncSession, tmp_path: Path):
    data_dir = tmp_path / "dup_data"
    clips_dir = data_dir / "clips"

    prod = Product(name="USB Hub", category="Tech", folder_path="USB_Hub", active=True)
    db_session.add(prod)
    await db_session.commit()
    await db_session.refresh(prod)

    f1 = _make_test_clip(clips_dir / "USB_Hub" / "clip_a.mp4", color="green")
    f2 = clips_dir / "USB_Hub" / "clip_a_dup.mp4"
    f2.write_bytes(f1.read_bytes())

    c1 = Clip(
        product_id=prod.id,
        file_path="clips/USB_Hub/clip_a.mp4",
        filename="clip_a.mp4",
        content_hash="deadbeef",
        size_bytes=f1.stat().st_size,
        status="usable",
    )
    c2 = Clip(
        product_id=prod.id,
        file_path="clips/USB_Hub/clip_a_dup.mp4",
        filename="clip_a_dup.mp4",
        content_hash="deadbeef",
        size_bytes=f2.stat().st_size,
        status="usable",
    )
    db_session.add_all([c1, c2])
    await db_session.commit()

    with patch.object(settings, "DATA_DIR", data_dir):
        svc = CatalogService()
        groups = await svc.find_duplicate_clips(db_session)
        assert len(groups) == 1
        assert len(groups[0]["duplicates"]) == 1
        assert groups[0]["keep"]["id"] in (c1.id, c2.id)

        res = await svc.resolve_duplicate_clips(db_session, delete_files=True)
        assert res["removed_rows"] == 1
        assert res["removed_files"] == 1

        remaining = list((await db_session.execute(select(Clip).where(Clip.product_id == prod.id))).scalars().all())
        assert len(remaining) == 1
        assert f1.exists()
        assert not f2.exists()
