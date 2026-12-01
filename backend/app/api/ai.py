from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.accounts import get_active_account_id
from backend.app.core.database import get_db
from backend.app.services.ai.gateway import AIGateway, get_db_quota_stats

router = APIRouter(prefix="/api/ai", tags=["AI Gateway"])


@router.get("/quota")
async def get_ai_quota(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Return RPM and RPD quota meter stats for Gemini and configured models."""
    return await get_db_quota_stats(db, account_id=account_id)


@router.post("/test")
async def test_ai_connectivity(
    account_id: int = Depends(get_active_account_id),
    db: AsyncSession = Depends(get_db),
):
    """Test live Gemini AI Gateway connectivity using encrypted Secrets Vault key."""
    gw = await AIGateway.from_db(db, account_id=account_id)
    dummy_jpg = (
        b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00`\x00`\x00\x00\xff\xdb\x00C\x00"
        b"\xff\xc0\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00\xff\xc4\x00\x1f\x00\x00"
        b"\x01\x05\x01\x01\x01\x01\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x01\x02\x03"
        b"\x04\x05\x06\x07\x08\t\n\x0b\xff\xda\x00\x08\x01\x01\x00\x00?\x00\xbf\x00\xff\xd9"
    )
    try:
        res = await gw.extract_orders_from_batch([dummy_jpg], db=db)
        await db.commit()
        return {
            "status": "connected",
            "account_id": account_id,
            "model_used": gw.last_model_used,
            "models": gw.task_routing,
            "sample_extraction_results": len(res.results),
        }
    except Exception as e:
        return {
            "status": "error",
            "account_id": account_id,
            "error": str(e),
            "models": gw.task_routing,
        }
