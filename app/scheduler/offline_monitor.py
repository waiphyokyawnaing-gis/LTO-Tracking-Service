import logging
from app.database import AsyncSessionLocal
from app.services.stop_detection.tracking_alert_service import TrackingAlertService

logger = logging.getLogger(__name__)

async def run_offline_monitor():
    logger.info("Executing periodic Offline Monitor...")
    async with AsyncSessionLocal() as db:
        try:
            service = TrackingAlertService(db)
            await service.check_offline_ltos()
            pass
        except Exception as e:
            logger.error(f"Error executing Offline Monitor: {e}")
            await db.rollback()