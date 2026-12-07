import hashlib
import secrets
from zoneinfo import ZoneInfo
from datetime import datetime

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models.api_key import ApiKey

KEY_PREFIX = "trk_live_"
TIMEZONE = ZoneInfo(settings.TIMEZONE)

# HTTP header names are case-insensitive; clients may send x-api-key or X-API-Key.
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def _is_env_api_key(raw_key: str) -> bool:
    """Accept the static API_KEY from settings/.env."""
    expected = (settings.API_KEY or "").strip()
    if not expected:
        return False
    return secrets.compare_digest(raw_key.strip(), expected)


async def verify_api_key(
    raw_key: str | None = Security(api_key_header),
    db: AsyncSession = Depends(get_db),
) -> ApiKey | dict:
    if not raw_key or not raw_key.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing X-API-Key header",
        )

    raw_key = raw_key.strip()

    # 1) Static key from .env / compose (most common client setup)
    if _is_env_api_key(raw_key):
        return {"name": "env-api-key", "source": "settings.API_KEY"}

    # 2) DB-backed keys (trk_live_... hashed in api_keys)
    stmt = select(ApiKey).where(
        ApiKey.key_hash == hash_api_key(raw_key),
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


def generate_api_key() -> tuple[str, str, str]:
    """Returns (raw_key, display_prefix, sha256_hash)."""
    token = secrets.token_urlsafe(32)
    raw_key = f"{KEY_PREFIX}{token}"
    display_prefix = raw_key[:16]
    key_hash = hash_api_key(raw_key)
    return raw_key, display_prefix, key_hash
