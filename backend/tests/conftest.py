import os
import tempfile
from pathlib import Path

# Direct all test database and storage operations to an isolated temporary directory
_test_temp_dir = tempfile.TemporaryDirectory()
os.environ["DATA_DIR"] = _test_temp_dir.name
os.environ["ENVIRONMENT"] = "testing"

import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from backend.app.core.database import Base, engine, AsyncSessionLocal
from backend.app.core.migrations import ensure_default_account
from backend.app.core.security import _login_attempts
from backend.app.services.scheduler import app_scheduler
from backend.app.main import app

@pytest_asyncio.fixture(autouse=True)
async def init_test_db():
    _login_attempts.clear()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await ensure_default_account(engine)
    await app_scheduler.init_schedules()
    yield
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)

@pytest_asyncio.fixture
async def db_session():
    async with AsyncSessionLocal() as session:
        yield session

@pytest_asyncio.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac
