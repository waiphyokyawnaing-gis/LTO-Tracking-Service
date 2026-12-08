import pytz
from datetime import datetime, timezone, timedelta, time, date
from zoneinfo import ZoneInfo
from app.config import settings

YANGON_TZ = pytz.timezone(settings.TIMEZONE)  # Use configured timezone


def normalize_datetime(
    dt: datetime | None,
) -> datetime | None:
    if dt is None:
        return None

    if dt.tzinfo is not None:
        dt = dt.replace(tzinfo=None)

    return dt

def seconds_to_hours(seconds: float) -> float:
    return round(seconds / 3600.0, 2)

def meters_to_km(meters: float) -> float:
    return round(meters / 1000.0, 2)

def parse_and_convert_to_utc(dt_str: str) -> datetime:
    """Parses an ISO format string and ensures it is converted to UTC timezone-aware."""
    dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        # Assume naive datetimes are Myanmar time (Yangon) based on your context
        dt = YANGON_TZ.localize(dt)
    return dt.astimezone(pytz.utc)

def calculate_elapsed_seconds(start_dt: datetime, end_dt: datetime) -> int:
    """Returns elapsed seconds between two timezone-aware datetimes."""
    return int((end_dt - start_dt).total_seconds())

# =========================================================
# TIMEZONE
# =========================================================

def get_myanmar_tz() -> ZoneInfo:
        """
        Return configured Myanmar timezone.
        """

        return ZoneInfo(settings.TIMEZONE)

def to_utc(dt: datetime | None) -> datetime | None:
        """
        Convert datetime to UTC.

        If datetime is timezone-naive, it is assumed
        to be Myanmar time (Asia/Yangon).

        Examples:

        2026-09-01 09:26:23         ->        2026-09-01 02:56:23+00:00

        2026-09-01 09:26:23+06:30   ->        2026-09-01 02:56:23+00:00

        2026-09-01 02:56:23+00:00   ->        2026-09-01 02:56:23+00:00
        """

        if dt is None:
            return None

        if dt.tzinfo is None:
            dt = dt.replace(
                tzinfo=get_myanmar_tz()
            )

        return dt.astimezone(timezone.utc)

def to_myanmar(dt: datetime | None) -> datetime | None:
        """
        Convert UTC datetime to Myanmar time.

        Example:

        2026-09-01 02:56:23+00:00
            ->
        2026-09-01 09:26:23+06:30
        """

        if dt is None:
            return None

        if dt.tzinfo is None:
            # DB values should normally be timezone-aware.
            # This fallback assumes naive DB values are UTC.
            dt = dt.replace(tzinfo=timezone.utc)

        return dt.astimezone(
            get_myanmar_tz()
        )

def now_myanmar() -> datetime:
    """Return Myanmar local time without timezone information."""
    return datetime.now(get_myanmar_tz()).replace(tzinfo=None)

def to_myanmar_naive(dt: datetime) -> datetime:
    """Normalize datetime to Myanmar local time without timezone."""

    tz = get_myanmar_tz()

    if isinstance(dt, str):
        # Support trailing Z from clients / JSON payloads
        dt = datetime.fromisoformat(dt.replace("Z", "+00:00"))

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=tz)

    return dt.astimezone(tz).replace(tzinfo=None)

def get_myanmar_day_range(
    target_date: date | None = None,
) -> tuple[datetime, datetime]:

    if target_date is None:
        target_date = now_myanmar().date()

    day_start = datetime.combine(
        target_date,
        time.min,
    )

    day_end = day_start + timedelta(days=1)

    return day_start, day_end