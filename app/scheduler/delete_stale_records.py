# from app.database import AsyncSessionLocal
# from app.repositories.tracking_current_repository import TrackingCurrentRepository

# async def run_eod_current_cleanup():
#     async with AsyncSessionLocal() as db:
#         repo = TrackingCurrentRepository(db)
#         deleted_count = await repo.delete_stale_records_before_today()
#         print(f"[EOD Cleanup] Removed {deleted_count} stale LTO current records.")