import subprocess
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.security import hash_password
from backend.app.models.models import User
from backend.app.services.render.ffmpeg_utils import get_ffmpeg_bin
from backend.app.services.render.spec import StyleSpec, validate_style_payload
from backend.app.services.render.style_repo import STYLE_ALIASES, StyleRepository


EXPECTED_16_STYLES = [
    "classic_hook",
    "clean_showcase",
    "promo_pop",
    "punchy_zoom",
    "smooth_flow",
    "flash_sale",
    "minimalist_aesthetic",
    "tech_review",
    "cinematic_dark",
    "dynamic_split",
    "budol_find",
    "unboxing_pov",
    "before_after",
    "street_hype",
    "kitchen_home_cozy",
    "beauty_glow",
]


async def _ensure_admin(db: AsyncSession) -> None:
    existing = (await db.execute(select(User).where(User.username == "admin"))).scalar_one_or_none()
    if not existing:
        db.add(User(username="admin", password_hash=hash_password("admin123")))
        await db.commit()


def test_all_16_builtin_styles_validate_and_parse(tmp_path: Path):
    repo = StyleRepository(
        builtin_dir=Path("styles/builtin"),
        user_dir=tmp_path / "user_styles",
        defaults_dir=Path("styles/defaults"),
    )
    items = repo.list_all()
    ids = {i["id"] for i in items}
    for sid in EXPECTED_16_STYLES:
        assert sid in ids, f"Missing builtin style: {sid}"
        spec = repo.get(sid)
        assert isinstance(spec, StyleSpec)
        report = validate_style_payload(spec.model_dump())
        assert report["ok"] is True, f"{sid} failed validation: {report['errors']}"

    # Tech review preserves crisp macro profile
    tech = repo.get("tech_review")
    assert tech.motion.type == "macro_focus"
    assert tech.color_grade.sharpness >= 0.8


def test_style_aliases_resolve_cleanly(tmp_path: Path):
    repo = StyleRepository(
        builtin_dir=Path("styles/builtin"),
        user_dir=tmp_path / "user_styles",
        defaults_dir=Path("styles/defaults"),
    )
    for alias, target in STYLE_ALIASES.items():
        spec = repo.get(alias)
        assert spec.id == target


@pytest.mark.asyncio
async def test_layout_and_plan_preview_endpoints(client: AsyncClient, db_session: AsyncSession):
    await _ensure_admin(db_session)
    csrf = {"X-CSRF-Token": "test-csrf"}
    cookies = {"csrf_token": "test-csrf"}

    spec_resp = await client.get("/api/styles/budol_find")
    assert spec_resp.status_code == 200
    spec_data = spec_resp.json()

    # Exact Pillow layout metrics
    layout_resp = await client.post(
        "/api/styles/layout",
        json={
            "spec": spec_data,
            "title": "SWAK SA BUDGET ORGANIZER",
            "subtitle": "BUY 1 TAKE 1 TODAY",
            "price": "₱149",
            "total_duration": 15.0,
        },
        headers=csrf,
        cookies=cookies,
    )
    assert layout_resp.status_code == 200
    ld = layout_resp.json()
    assert ld["canvas"]["width"] == 1080
    assert ld["canvas"]["height"] == 1920
    assert len(ld["layers"]) >= 1
    assert ld["layers"][0]["font_size"] > 0
    assert len(ld["layers"][0]["lines"]) >= 1

    # Cut plan preview
    plan_resp = await client.post(
        "/api/styles/plan-preview",
        json={"spec": spec_data},
        headers=csrf,
        cookies=cookies,
    )
    assert plan_resp.status_code == 200
    pd = plan_resp.json()
    assert pd["total_duration"] > 0
    assert len(pd["segments"]) >= 1


@pytest.mark.asyncio
async def test_fonts_assets_and_draft_preview_render(client: AsyncClient, db_session: AsyncSession, tmp_path: Path):
    await _ensure_admin(db_session)
    csrf = {"X-CSRF-Token": "test-csrf"}
    cookies = {"csrf_token": "test-csrf"}

    fonts_resp = await client.get("/api/styles/fonts")
    assert fonts_resp.status_code == 200
    fonts = fonts_resp.json()
    assert len(fonts) >= 10

    assets_resp = await client.get("/api/styles/assets")
    assert assets_resp.status_code == 200
    assert len(assets_resp.json()["builtin"]) >= 6

    # Draft preview with spec override using real synthetic clip passed or fallback testsrc
    preview_resp = await client.post(
        "/api/styles/preview",
        json={
            "style_id": "classic_hook",
            "title": "PREVIEW SMOKE",
            "subtitle": "FAST DRAFT MODE",
            "sample_duration": 3.0,
            "quality": "draft",
        },
        headers=csrf,
        cookies=cookies,
    )
    assert preview_resp.status_code == 200
    body = preview_resp.json()
    assert body["quality"] == "draft"
    assert body["preview_url"].startswith("/api/styles/preview-video/")

    vid_resp = await client.get(body["preview_url"])
    assert vid_resp.status_code == 200
    assert len(vid_resp.content) > 1000
    # Clean up generated preview artifact
    fname = body["preview_url"].rsplit("/", 1)[-1]
    from backend.app.core.config import settings
    (settings.PREVIEWS_DIR / fname).unlink(missing_ok=True)


def test_layout_text_avoids_title_subtitle_collision_and_tightens_gap(tmp_path: Path):
    from backend.app.services.render.compiler import layout_text

    repo = StyleRepository(
        builtin_dir=Path("styles/builtin"),
        user_dir=tmp_path / "user_styles",
        defaults_dir=Path("styles/defaults"),
    )
    spec = repo.get("punchy_zoom").model_copy(deep=True)
    # Match user production style positions: large header at y=190, subtitle right below at y=385
    spec.text_layers[0].position_y = 190
    spec.text_layers[0].max_size = 114
    spec.text_layers[0].width_ratio = 0.84
    spec.text_layers[1].position_y = 385
    spec.text_layers[1].max_size = 60

    # Long title wrapping onto 2 lines must push subtitle down with clear margin
    laid_long = layout_text(
        spec=spec,
        title="POPCORN BASS X9 PRO - IN EAR MONITOR",
        subtitle="NOISE-ISOLATING CRISP SOUND FOR MUSIC & GAMES!",
    )
    assert laid_long[0]["index"] == 0
    assert laid_long[1]["index"] == 1
    assert len(laid_long[0]["lines"]) >= 2
    title_bottom = laid_long[0]["lines"][-1]["y"] + laid_long[0]["lines"][-1]["height"]
    sub_top = laid_long[1]["lines"][0]["y"]
    assert sub_top >= title_bottom + 12, f"Collision: sub_top={sub_top} vs title_bottom={title_bottom}"

    # Short 1-line title must keep tight visual spacing under header instead of a ~100px gap
    laid_short = layout_text(
        spec=spec,
        title="SPEAKER PRO",
        subtitle="UPGRADE LAPTOP SOUND TO MINI CINEMA VIBES!",
    )
    assert len(laid_short[0]["lines"]) == 1
    short_title_bottom = laid_short[0]["lines"][-1]["y"] + laid_short[0]["lines"][-1]["height"]
    short_sub_top = laid_short[1]["lines"][0]["y"]
    gap = short_sub_top - short_title_bottom
    assert 12 <= gap <= 48, f"Expected tight spacing after 1-line title, got gap={gap}"


def test_compile_text_filters_uses_constant_fontsize_across_all_16_styles(tmp_path: Path):
    """Ensure drawtext emits constant integer fontsize values (prevents HarfBuzz/FFmpeg 6.1+ SIGSEGV)."""
    import re
    from backend.app.services.render.compiler import compile_text_filters

    repo = StyleRepository(
        builtin_dir=Path("styles/builtin"),
        user_dir=tmp_path / "user_styles",
        defaults_dir=Path("styles/defaults"),
    )
    for sid in EXPECTED_16_STYLES:
        spec = repo.get(sid)
        filt = compile_text_filters(
            spec=spec,
            title="TEST PRODUCT TITLE",
            subtitle="CLEAN SUBTITLE",
            workdir=tmp_path,
            clip_caption="CLIP CAPTION",
            total_duration=12.0,
            product="TEST PRODUCT TITLE",
            category="Tech",
            price="199",
        )
        matches = re.findall(r"fontsize=([^:]+)", filt)
        assert matches, f"No drawtext fontsize found for style {sid}"
        for val in matches:
            assert val.isdigit() and int(val) > 0, f"Style {sid} emitted non-constant fontsize={val!r}"
