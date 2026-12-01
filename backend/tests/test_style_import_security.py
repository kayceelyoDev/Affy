import io
import json
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.config import settings
from backend.app.core.security import hash_password
from backend.app.models.models import User
from backend.app.services.render.spec import validate_style_payload
from backend.app.services.render.style_repo import StyleRepository


async def _ensure_admin(db: AsyncSession) -> None:
    existing = (await db.execute(select(User).where(User.username == "admin"))).scalar_one_or_none()
    if not existing:
        db.add(User(username="admin", password_hash=hash_password("admin123")))
        await db.commit()


def test_validate_rejects_traversal_and_unsafe_custom_vf():
    bad_font = {
        "id": "bad_font_style",
        "name": "Bad Font",
        "text_layers": [
            {
                "name": "title",
                "text": "{title}",
                "font_file": "../../etc/passwd",
            }
        ],
    }
    r1 = validate_style_payload(bad_font)
    assert r1["ok"] is False
    assert any(
        "font_file" in str(e.get("path", "")) or "traversal" in str(e.get("message", "")).lower() or "outside" in str(e.get("message", "")).lower()
        for e in r1["errors"]
    )

    bad_vf = {
        "id": "bad_vf_style",
        "name": "Bad VF",
        "color_grade": {
            "custom_vf": "movie=/etc/passwd,eq=contrast=1.1;$(id)",
        },
    }
    r2 = validate_style_payload(bad_vf)
    assert r2["ok"] is False
    assert any("custom_vf" in str(e.get("path", "")) or "custom_vf" in str(e.get("message", "")) for e in r2["errors"])


@pytest.mark.asyncio
async def test_path_traversal_endpoints_blocked(client: AsyncClient, db_session: AsyncSession):
    await _ensure_admin(db_session)

    for url in [
        "/api/styles/assets/..%2F..%2F.env",
        "/api/styles/fonts/..%2F..%2F.env",
        "/api/styles/music-stream/..%2F..%2F.env",
        "/api/styles/preview-video/..%2F..%2F.env",
    ]:
        resp = await client.get(url)
        assert resp.status_code in (400, 404), f"Unexpected status {resp.status_code} for {url}"


@pytest.mark.asyncio
async def test_import_zip_bundle_conflict_policies_and_dry_run(
    client: AsyncClient, db_session: AsyncSession, tmp_path: Path
):
    await _ensure_admin(db_session)
    csrf = {"X-CSRF-Token": "test-csrf"}
    cookies = {"csrf_token": "test-csrf"}

    repo = StyleRepository(
        builtin_dir=Path("styles/builtin"),
        user_dir=tmp_path / "user_styles",
        defaults_dir=Path("styles/defaults"),
    )
    user_assets_dir = tmp_path / "user_assets"

    # Create a PNG sticker asset + valid StyleSpec v2 in an in-memory ZIP
    img_buf = io.BytesIO()
    Image.new("RGBA", (64, 64), (255, 215, 0, 255)).save(img_buf, format="PNG")
    style_obj = {
        "id": "zip_bundle_test",
        "name": "ZIP Bundle Style",
        "version": "2.0",
        "graphics": [
            {
                "name": "Badge",
                "asset_path": "assets/badge.png",
                "x": 100,
                "y": 100,
                "width": 64,
                "opacity": 1.0,
                "start_time": 0.0,
                "end_time": 4.0,
            }
        ],
    }

    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("zip_bundle_test.style.json", json.dumps(style_obj))
        zf.writestr("assets/badge.png", img_buf.getvalue())
    zbuf.seek(0)

    with (
        patch("backend.app.api.styles.style_repo", repo),
        patch.object(settings, "STYLES_ASSETS_DIR", user_assets_dir),
    ):
        # 1. Dry-run does not persist style
        dry_resp = await client.post(
            "/api/styles/import?dry_run=true&conflict_policy=rename",
            files={"file": ("bundle.zip", zbuf.getvalue(), "application/zip")},
            headers=csrf,
            cookies=cookies,
        )
        assert dry_resp.status_code == 200
        assert dry_resp.json()["dry_run"] is True
        assert dry_resp.json()["imported_count"] == 1
        assert not (tmp_path / "user_styles" / "zip_bundle_test.style.json").exists()

        # 2. Real import saves both style and asset
        real_resp = await client.post(
            "/api/styles/import?conflict_policy=rename",
            files={"file": ("bundle.zip", zbuf.getvalue(), "application/zip")},
            headers=csrf,
            cookies=cookies,
        )
        assert real_resp.status_code == 200
        assert real_resp.json()["imported_count"] == 1
        assert (tmp_path / "user_styles" / "zip_bundle_test.style.json").exists()
        assert (tmp_path / "user_styles" / "assets" / "badge.png").exists()

        # 3. Conflict policy = skip avoids duplicating
        skip_resp = await client.post(
            "/api/styles/import?conflict_policy=skip",
            files={"file": ("bundle.zip", zbuf.getvalue(), "application/zip")},
            headers=csrf,
            cookies=cookies,
        )
        assert skip_resp.status_code == 200
        assert skip_resp.json()["imported_count"] == 0
        assert skip_resp.json()["skipped_count"] == 1
