import logging
from app.core.runtime_setting import RuntimeSettings
from app.database import AsyncSessionLocal
from app.services.tracking_service.tracking_route import RouteService


logger = logging.getLogger(__name__)


services_runtime = RuntimeSettings()

async def run_route_generator():

    plan_date = services_runtime.get_today()  # Use the current date from RuntimeSettings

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