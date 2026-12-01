import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.database import AsyncSessionLocal
from app.services.tracking_service.tracking_route import RouteService

logger = logging.getLogger(__name__)

MYANMAR_TZ = ZoneInfo("Asia/Yangon")


async def run_route_generator():

    plan_date = datetime.strptime(
        "2026-11-11",
        "%Y-%m-%d"
    ).date()

    logger.info("========== ROUTE GENERATOR START ==========")
    logger.info("Testing plan date: %s", plan_date)
    

    async with AsyncSessionLocal() as db:
        try:
            service = RouteService(db)

            result = await service.generate_all_current_routes(
                planDate=plan_date
            )

            logger.info("ROUTE GENERATION RESULT: %s", result)

        except Exception:
            logger.exception("ROUTE GENERATOR FAILED")
            await db.rollback()

    logger.info("========== ROUTE GENERATOR END ==========")