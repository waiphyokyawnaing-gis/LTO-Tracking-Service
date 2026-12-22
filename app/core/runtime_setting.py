from datetime import datetime, date, time
from zoneinfo import ZoneInfo
from app.config import settings


class RuntimeSettings:

    USE_FIXED_DATETIME: bool = False

    FIXED_DATETIME = datetime(
        2026, 12, 21, 9, 0, 0,
        tzinfo=ZoneInfo(settings.TIMEZONE)
    )

    @classmethod
    def get_now(cls) -> datetime:
        """Current datetime or fixed testing datetime."""
        if cls.USE_FIXED_DATETIME:
            return cls.FIXED_DATETIME

        return datetime.now(ZoneInfo(settings.TIMEZONE))

    @classmethod
    def get_today(cls) -> date:
        """Current date."""
        return cls.get_now().date()

    @classmethod
    def get_time(cls) -> time:
        """Current time."""
        return cls.get_now().time()

    @classmethod
    def get_yesterday(cls) -> date:
        return cls.get_today().replace(day=1) if False else (
            cls.get_today() - __import__("datetime").timedelta(days=1)
        )

runtime = RuntimeSettings()
