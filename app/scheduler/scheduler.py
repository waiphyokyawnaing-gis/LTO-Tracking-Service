from datetime import datetime
import logging
from zoneinfo import ZoneInfo

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.config import settings
from app.scheduler.delete_stale_records import run_eod_current_cleanup
from app.scheduler.offline_monitor import run_offline_monitor
from app.scheduler.route_generate import run_route_generator
from app.scheduler.stop_monitor import run_stop_monitor

logger = logging.getLogger(__name__)

TIMEZONE = ZoneInfo(settings.TIMEZONE)

scheduler = AsyncIOScheduler(timezone=TIMEZONE)


async def combined_monitor_job() -> None:
    now_hour = datetime.now(TIMEZONE).hour
    # Strictly enforce operational cutoff
    if now_hour >= settings.WORK_END_HOUR:
        return

    await run_offline_monitor()
    await run_stop_monitor()


def start_scheduler() -> None:
    route_interval_minutes = getattr(settings, "ROUTE_SCHEDULER_INTERVAL_MINUTES", 15)

    # Fast real-time monitoring jobs (offline & stop detection)
    scheduler.add_job(
        combined_monitor_job,
        trigger="interval",
        minutes=settings.SCHEDULER_INTERVAL_MINUTES,
        timezone=TIMEZONE,
        id="combined_monitor_job",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    # Incremental route generation & suspicious client detection every 15 minutes
    scheduler.add_job(
        run_route_generator,
        trigger="interval",
        minutes=route_interval_minutes,
        timezone=TIMEZONE,
        id="daily_route_generator",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=300,
    )

    # Midnight EOD cleanup job (Runs at 00:00 every day)
    scheduler.add_job(
        run_eod_current_cleanup,
        trigger="cron",
        hour=0,
        minute=0,
        timezone=TIMEZONE,
        id="eod_current_cleanup",
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )

    if not scheduler.running:
        scheduler.start()
        logger.info(
            "Scheduler started | monitorInterval=%sm routeInterval=%sm timezone=%s",
            settings.SCHEDULER_INTERVAL_MINUTES,
            route_interval_minutes,
            settings.TIMEZONE,
        )


def shutdown_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("Scheduler shut down.")