from datetime import datetime
from zoneinfo import ZoneInfo
from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.database import get_db  
from app.models.api_key import ApiKey
from app.core.security import hash_api_key
from app.config import settings

TIMEZONE = ZoneInfo(settings.TIMEZONE)  # Use configured timezone

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

async def verify_api_key(
    raw_key: str | None = Security(api_key_header),
    db: AsyncSession = Depends(get_db),
) -> ApiKey:
    if not raw_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-API-Key header",
        )

    key_hash = hash_api_key(raw_key)
    stmt = select(ApiKey).where(
        ApiKey.key_hash == key_hash,
        ApiKey.is_active.is_(True),
    )
    result = await db.execute(stmt)
    api_key = result.scalar_one_or_none()

    now = datetime.now(TIMEZONE).replace(tzinfo=None)
    if api_key is None or (api_key.expires_at and api_key.expires_at < now):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or expired API key",
        )

    api_key.last_used_at = now
    await db.flush()
    return api_key