import logging
from app.database import AsyncSessionLocal
from app.services.stop_detection.stop_detection_service import StopDetectionService

logger = logging.getLogger(__name__)

async def run_stop_monitor():
    logger.info("Executing periodic Stop Monitor...")
    async with AsyncSessionLocal() as db:
        try:
            service = StopDetectionService(db)
            await service.detect_active_stops()
            pass
        except Exception as e:
            logger.error(f"Error executing Stop Monitor: {e}")
            await db.rollback()