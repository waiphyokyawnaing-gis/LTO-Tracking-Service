import hashlib
import secrets
from zoneinfo import ZoneInfo
from datetime import datetime

from fastapi import Depends, HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models.api_key import ApiKey

KEY_PREFIX = "trk_live_"
TIMEZONE = ZoneInfo(settings.TIMEZONE)

# Shown in /docs Authorize dialog. Clients may still send x-api-key (case-insensitive).
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False, scheme_name="APIKey")


def hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def _is_env_api_key(raw_key: str) -> bool:
    expected = (settings.API_KEY or "").strip()
    if not expected:
        return False
    return secrets.compare_digest(raw_key.strip(), expected)


def _extract_api_key(request: Request, header_value: str | None) -> str | None:
    """Resolve API key from several common client/proxy styles."""
    candidates: list[str] = []

    if header_value:
        candidates.append(header_value)

    # Explicit header aliases (some gateways/proxies rename headers)
    for name in ("x-api-key", "X-API-Key", "api-key", "Api-Key"):
        value = request.headers.get(name)
        if value:
            candidates.append(value)

    auth = request.headers.get("authorization") or request.headers.get("Authorization")
    if auth:
        parts = auth.split(" ", 1)
        if len(parts) == 2 and parts[0].lower() in {"bearer", "apikey", "api-key"}:
            candidates.append(parts[1])
        elif len(parts) == 1:
            candidates.append(parts[0])

    # Useful for quick /docs or curl checks if header is blocked
    query_key = request.query_params.get("api_key")
    if query_key:
        candidates.append(query_key)

    for value in candidates:
        cleaned = value.strip().strip('"').strip("'")
        if cleaned:
            return cleaned
    return None


async def verify_api_key(
    request: Request,
    raw_key: str | None = Security(api_key_header),
    db: AsyncSession = Depends(get_db),
) -> ApiKey | dict:
    resolved = _extract_api_key(request, raw_key)
    if not resolved:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=(
                "Missing API key. Send header X-API-Key, or Authorization: Bearer <key>. "
                "In /docs click Authorize and paste only the key value."
            ),
            headers={"WWW-Authenticate": "ApiKey"},
        )

    # 1) Static key from .env / compose
    if _is_env_api_key(resolved):
        return {"name": "env-api-key", "source": "settings.API_KEY"}

    # 2) DB-backed keys
    stmt = select(ApiKey).where(
        ApiKey.key_hash == hash_api_key(resolved),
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
