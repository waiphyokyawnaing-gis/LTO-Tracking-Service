# import logging
# from app.core.runtime_setting import RuntimeSettings
# from app.database import AsyncSessionLocal
# from app.services.tracking_route.tracking_route import RouteService


# logger = logging.getLogger(__name__)


# services_runtime = RuntimeSettings()

# async def run_route_generator():

#     plan_date = services_runtime.get_today()  # Use the current date from RuntimeSettings

#     logger.info("========== ROUTE GENERATOR START ==========")
#     logger.info("Testing plan date: %s", plan_date)
    

#     async with AsyncSessionLocal() as db:
#         try:
#             service = RouteService(db)

#             result = await service.generate_all_current_routes(
#                 planDate=plan_date
#             )

#             logger.info("ROUTE GENERATION RESULT: %s", result)

#         except Exception:
#             logger.exception("ROUTE GENERATOR FAILED")
#             await db.rollback()

#     logger.info("========== ROUTE GENERATOR END ==========")

import asyncio
from datetime import datetime
import logging
from zoneinfo import ZoneInfo

from sqlalchemy import text

from app.config import settings
from app.core.runtime_setting import RuntimeSettings
from app.database import AsyncSessionLocal
from app.services.tracking_route.tracking_route import RouteService

logger = logging.getLogger(__name__)

TIMEZONE = ZoneInfo(settings.TIMEZONE)
ROUTE_SCHEDULER_LOCK_KEY = 904_215_001  # Unique 64-bit PostgreSQL advisory lock ID

services_runtime = RuntimeSettings()
_route_gen_lock = asyncio.Lock()


async def run_route_generator() -> None:
    now_local = datetime.now(TIMEZONE)

    # Preserve operational cutoff check after decoupling from combined_monitor_job
    if now_local.hour >= settings.WORK_END_HOUR:
        logger.debug(
            "Skipping route generator: current hour %s >= WORK_END_HOUR (%s)",
            now_local.hour,
            settings.WORK_END_HOUR,
        )
        return

    if _route_gen_lock.locked():
        logger.warning("Skipping route generator: previous run is still active in this worker.")
        return

    async with _route_gen_lock:
        plan_date = services_runtime.get_today()
        logger.info("========== ROUTE GENERATOR START (planDate=%s) ==========", plan_date)

        async with AsyncSessionLocal() as db:
            acquired = await db.scalar(
                text("SELECT pg_try_advisory_lock(:key)"),
                {"key": ROUTE_SCHEDULER_LOCK_KEY},
            )
            if not acquired:
                logger.warning(
                    "Skipping route generator: advisory lock held by another worker."
                )
                return

            try:
                service = RouteService(db)
                result = await service.generate_all_current_routes(planDate=plan_date)

                logger.info(
                    "ROUTE GENERATION SUMMARY | planDate=%s employees=%s success=%s skipped=%s error=%s",
                    result.get("planDate"),
                    result.get("employeeCount"),
                    result.get("successCount"),
                    result.get("skippedCount"),
                    result.get("errorCount"),
                )
            except Exception:
                await db.rollback()
                logger.exception("ROUTE GENERATOR FAILED | planDate=%s", plan_date)
            finally:
                try:
                    await db.execute(
                        text("SELECT pg_advisory_unlock(:key)"),
                        {"key": ROUTE_SCHEDULER_LOCK_KEY},
                    )
                    await db.commit()
                except Exception:
                    await db.rollback()
                    logger.exception("Failed to release route generator advisory lock")

        logger.info("========== ROUTE GENERATOR END (planDate=%s) ==========", plan_date)