from datetime import datetime, UTC
from zoneinfo import ZoneInfo
from typing import Tuple, Optional
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.tracking_repo.tracking_current_repository import TrackingCurrentRepository
from app.repositories.stop_repo.tracking_alert_repository import TrackingAlertRepository
from app.core.constants import AlertType, AlertSeverity, AlertStatus
from app.config import settings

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
        now_utc = datetime.now(UTC)
        now_mmt = now_utc.astimezone(ZoneInfo("Asia/Yangon"))

        # -----------------------------------------------------------------
        # Timezone-aware 18:00 PM Cutoff Check
        # -----------------------------------------------------------------
        if now_mmt.hour >= settings.WORK_END_HOUR:
            await self._auto_close_eod_alerts(now_utc)
            return

        all_current = await self.current_repo.get_all_current()

        for record in all_current:
            offline_seconds = int((now_utc - record.updated_at).total_seconds())
            level = self.calculate_alert_level(offline_seconds)

            open_alert = await self.alert_repo.get_open_alert(record.lto_id)

            if level:
                alert_type, severity = level
                if not open_alert:
                    await self.alert_repo.create_alert(
                        lto_id=record.lto_id,
                        alert_type=alert_type,
                        severity=severity,
                        start_time=record.updated_at,
                        duration_sec=offline_seconds,
                        lat=record.current_latitude,
                        lon=record.current_longitude
                    )
                else:
                    await self.alert_repo.update_alert(
                        alert=open_alert,
                        alert_type=alert_type,
                        severity=severity,
                        duration_sec=offline_seconds
                    )

        await self.db.commit()

    # async def _auto_close_eod_alerts(self, now_utc: datetime):
    #     open_alerts = await self.alert_repo.get_all_open_alerts()
    #     for alert in open_alerts:
    #         await self.alert_repo.close_alert(alert, now_utc, status=AlertStatus.AUTO_CLOSED_EOD.value)
    #     if open_alerts:
    #         await self.db.commit()
    
    async def _auto_close_eod_alerts(self, now_utc: datetime):
        open_alerts = await self.alert_repo.get_all_open_alerts()

        for alert in open_alerts:
            duration_sec = int((now_utc - alert.start_time).total_seconds())

            if duration_sec >= 120 * 60:
                await self.alert_repo.close_alert(
                    alert,
                    now_utc,
                    status=AlertStatus.AUTO_CLOSED_EOD.value
                )

        await self.db.commit()