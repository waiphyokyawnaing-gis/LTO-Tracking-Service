from datetime import datetime, UTC
from zoneinfo import ZoneInfo
from typing import Tuple, Optional
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.tracking_repo.tracking_current_repository import TrackingCurrentRepository
from app.repositories.stop_repo.tracking_alert_repository import TrackingAlertRepository
from app.core.constants import AlertType, AlertSeverity, AlertStatus
from app.config import settings

TIMEZONE = ZoneInfo(settings.TIMEZONE)  # Use configured timezone

class TrackingAlertService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.current_repo = TrackingCurrentRepository(db)
        self.alert_repo = TrackingAlertRepository(db)

    @staticmethod
    def calculate_alert_level(duration_sec: int) -> Optional[Tuple[str, str]]:
        minutes = duration_sec / 60.0
        if minutes >= 120:
            return AlertType.GPS_OFFLINE_120M.value, AlertSeverity.CRITICAL.value
        elif minutes >= 60:
            return AlertType.GPS_OFFLINE_60M.value, AlertSeverity.HIGH.value
        elif minutes >= 30:
            return AlertType.GPS_OFFLINE_30M.value, AlertSeverity.MEDIUM.value
        elif minutes >= 15:
            return AlertType.GPS_OFFLINE_15M.value, AlertSeverity.LOW.value
        return None

    async def check_offline_ltos(self):
        """Executed by 5-minute scheduler."""

        now_mmt = datetime.now(TIMEZONE).replace(tzinfo=None)

        # -----------------------------------------------------------------
        # Timezone-aware 18:00 PM Cutoff Check
        # -----------------------------------------------------------------
        if now_mmt.hour >= settings.WORK_END_HOUR:
            await self._auto_close_eod_alerts(now_mmt)
            return

        all_current = await self.current_repo.get_all_current()

        for record in all_current:
            offline_seconds = int((now_mmt - record.updatedAt).total_seconds())
            level = self.calculate_alert_level(offline_seconds)

            open_alert = await self.alert_repo.get_open_alert(record.personTracked)

            if level:
                alert_type, severity = level
                if not open_alert:
                    await self.alert_repo.create_alert(
                        personTracked=record.personTracked,
                        alertType=alert_type,
                        severity=severity,
                        startTime=record.updatedAt,
                        duration_sec=offline_seconds,
                        latitude=record.currentLatitude,
                        longitude=record.currentLongitude,
                        status=AlertStatus.OPEN.value,
                        eventType="OFFLINE",
                    )
                else:
                    await self.alert_repo.update_alert(
                        alert=open_alert,
                        alertType=alert_type,
                        severity=severity,
                        duration_sec=offline_seconds
                    )

        await self.db.commit()
    
    async def _auto_close_eod_alerts(self, now_mmt: datetime):
        open_alerts = await self.alert_repo.get_all_open_alerts()

        for alert in open_alerts:
            duration_sec = int((now_mmt - alert.start_time).total_seconds())

            if duration_sec >= 120 * 60:
                await self.alert_repo.close_alert(
                    alert,
                    now_mmt,
                    status=AlertStatus.AUTO_CLOSED_EOD.value
                )

        await self.db.commit()