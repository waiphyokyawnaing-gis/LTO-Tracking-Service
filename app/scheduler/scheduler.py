from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from app.scheduler.offline_monitor import run_offline_monitor
from app.scheduler.stop_monitor import run_stop_monitor
from app.scheduler.route_generate import run_route_generator
# from app.scheduler.delete_stale_records import run_eod_current_cleanup
from app.config import settings

scheduler = AsyncIOScheduler()

MYANMAR_TZ = ZoneInfo("Asia/Yangon")

async def combined_monitor_job():
    now_hour = datetime.now(ZoneInfo("Asia/Yangon")).hour # Myanmar Time (MMT) hour
    # Strictly enforce 18:00 PM operational cutoff
    if now_hour >= settings.WORK_END_HOUR:
        return

    await run_offline_monitor()
    await run_stop_monitor()
    await run_route_generator()
    

def start_scheduler():
    # Regular 5-minute jobs
    scheduler.add_job(combined_monitor_job, "interval", minutes=settings.SCHEDULER_INTERVAL_MINUTES)

    # Midnight EOD cleanup job (Runs at 00:00 every day)
    # scheduler.add_job(run_eod_current_cleanup, "cron", hour=0, minute=0)
    
    # scheduler.add_job(
    #     run_route_generator,
    #     trigger="interval",
    #     minutes=1,
    #     timezone=MYANMAR_TZ,
    #     id="daily_route_generator",
    #     replace_existing=True,
    #     max_instances=1,
    #     coalesce=True
    # )

    scheduler.start()