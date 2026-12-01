import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.app.core.config import settings
from backend.app.core.logging import configure_logging, logger
from backend.app.core.database import engine, Base, AsyncSessionLocal
from backend.app.core.migrations import ensure_schema
from backend.app.core.security import verify_csrf, verify_host_header, verify_origin
from backend.app.services.render.graphics import ensure_builtin_graphics
from backend.app.services.render.music import music_service
from backend.app.services.scheduler import app_scheduler
from backend.app.api.accounts import router as accounts_router
from backend.app.api.auth import router as auth_router
from backend.app.api.settings import router as settings_router
from backend.app.api.schedules import router as schedules_router
from backend.app.api.runs import router as runs_router
from backend.app.api.storage import router as storage_router
from backend.app.api.catalog import router as catalog_router
from backend.app.api.ingest import router as ingest_router
from backend.app.api.ai import router as ai_router
from backend.app.api.orders import router as orders_router
from backend.app.api.analytics import router as analytics_router
from backend.app.api.planner import router as planner_router
from backend.app.api.styles import router as styles_router
from backend.app.api.music import router as music_router
from backend.app.api.renders import router as renders_router
from backend.app.api.posts import router as posts_router
from backend.app.api.media import router as media_router
from backend.app.api.demo import router as demo_router
from backend.app.api.notifications import router as notifications_router
from backend.app.api.withdrawals import router as withdrawals_router
from backend.app.api.exports import router as exports_router
from backend.app.services.demo import DemoSeeder

configure_logging(debug=settings.DEBUG)


def _resolve_frontend_dist() -> Optional[Path]:
    candidates = []
    if settings.STATIC_UI_DIR:
        candidates.append(Path(settings.STATIC_UI_DIR))
    env_dir = os.environ.get("AFFY_FRONTEND_DIR")
    if env_dir:
        candidates.append(Path(env_dir))
    candidates.append(settings.BASE_DIR / "affy" / "static")
    candidates.append(settings.BASE_DIR / "frontend" / "dist")
    for cand in candidates:
        try:
            resolved = cand.resolve()
            if (resolved / "index.html").is_file():
                return resolved
        except Exception:
            continue
    return None


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Starting Affiliate Autopilot backend...", version=settings.PROJECT_VERSION)

    # Initialize database tables and apply additive migrations
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await ensure_schema(engine)
    logger.info("Database schema initialized.")

    try:
        ensure_builtin_graphics()
    except Exception as exc:
        logger.warning("Failed to generate built-in graphic overlays", error=str(exc))

    # Initialize default admin user if none exists
    async with AsyncSessionLocal() as init_sess:
        from sqlalchemy import select
        from backend.app.models.models import User
        from backend.app.core.security import hash_password

        user_stmt = select(User).where(User.username == "admin")
        admin_user = (await init_sess.execute(user_stmt)).scalar_one_or_none()
        if not admin_user:
            default_pwd = os.getenv("ADMIN_PASSWORD", "admin123")
            admin_user = User(username="admin", password_hash=hash_password(default_pwd))
            init_sess.add(admin_user)
            await init_sess.commit()
            logger.info("Default admin user initialized.", username="admin")

    if settings.DEMO_MODE:
        logger.info("DEMO_MODE active: seeding synthetic creator dataset...")
        async with AsyncSessionLocal() as demo_sess:
            await DemoSeeder.seed_demo_data(demo_sess)
        logger.info("Synthetic demo dataset ready.")

    if settings.ENVIRONMENT != "testing":
        try:
            from sqlalchemy import select
            from backend.app.models.models import Account

            async with AsyncSessionLocal() as sync_sess:
                acct_rows = (
                    await sync_sess.execute(
                        select(Account).where(Account.is_active == True).order_by(Account.id.asc())
                    )
                ).scalars().all()
                acct_ids = [a.id for a in acct_rows] if acct_rows else [1]
                for aid in acct_ids:
                    report = await music_service.sync_from_disk(sync_sess, account_id=aid)
                    logger.info("Startup music sync complete", **report)
        except Exception as exc:
            logger.warning("Startup music sync failed", error=str(exc))

    # Initialize and start scheduler
    await app_scheduler.init_schedules()
    app_scheduler.start()

    yield

    # Shutdown
    app_scheduler.shutdown()
    await engine.dispose()
    logger.info("Affiliate Autopilot backend shutdown complete.")


app = FastAPI(
    title=settings.PROJECT_NAME,
    version=settings.PROJECT_VERSION,
    lifespan=lifespan,
)

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.effective_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# Request logging, Host validation, Origin/CSRF verification, and security headers
@app.middleware("http")
async def request_middleware(request: Request, call_next):
    start_time = time.time()

    try:
        verify_host_header(request)
    except HTTPException as e:
        return JSONResponse(status_code=e.status_code, content={"detail": e.detail})

    # Always verify Origin on mutating API calls; verify double-submit CSRF on non-auth API calls
    if request.url.path.startswith("/api/"):
        try:
            if request.url.path.startswith("/api/auth/"):
                verify_origin(request)
            else:
                verify_csrf(request)
        except HTTPException as e:
            return JSONResponse(status_code=e.status_code, content={"detail": e.detail})
        except Exception as e:
            return JSONResponse(status_code=403, content={"detail": str(e)})

    response = await call_next(request)

    # Ensure CSRF token cookie is present for the frontend
    if not request.cookies.get("csrf_token"):
        from backend.app.core.security import generate_csrf_token
        new_csrf = generate_csrf_token()
        response.set_cookie(
            key="csrf_token",
            value=new_csrf,
            max_age=settings.SESSION_MAX_AGE_SECONDS,
            httponly=False,
            samesite="lax",
            secure=False,
        )

    # Hardened security headers
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")

    duration = time.time() - start_time

    if not request.url.path.startswith("/api/runs") and "stream" not in request.url.path:
        logger.info(
            "HTTP request",
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            duration_ms=round(duration * 1000, 2),
        )
    return response


# Register API Routers
app.include_router(accounts_router)
app.include_router(auth_router, prefix="/api")
app.include_router(settings_router, prefix="/api")
app.include_router(schedules_router, prefix="/api")
app.include_router(runs_router, prefix="/api")
app.include_router(storage_router, prefix="/api")
app.include_router(catalog_router, prefix="/api")
app.include_router(ingest_router)
app.include_router(ai_router)
app.include_router(orders_router)
app.include_router(analytics_router)
app.include_router(planner_router)
app.include_router(styles_router)
app.include_router(music_router)
app.include_router(renders_router)
app.include_router(posts_router, prefix="/api")
app.include_router(media_router, prefix="/api")
app.include_router(demo_router)
app.include_router(notifications_router)
app.include_router(withdrawals_router, prefix="/api")
app.include_router(exports_router, prefix="/api")


@app.get("/health")
async def health():
    return {
        "ok": True,
        "name": settings.PROJECT_NAME,
        "version": settings.PROJECT_VERSION,
        "environment": settings.ENVIRONMENT,
    }


def _mount_static_ui(application: FastAPI, dist_dir: Optional[Path] = None) -> bool:
    resolved = dist_dir.resolve() if dist_dir else _resolve_frontend_dist()
    if not resolved or not (resolved / "index.html").is_file():
        return False

    assets_dir = resolved / "assets"
    if assets_dir.is_dir():
        application.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    @application.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        if full_path:
            candidate = (resolved / full_path).resolve()
            if candidate.is_relative_to(resolved) and candidate.is_file():
                return FileResponse(candidate)
        return FileResponse(resolved / "index.html")

    return True


_mount_static_ui(app)
