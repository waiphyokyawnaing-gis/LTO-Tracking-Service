from datetime import date, datetime, time, timedelta
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.field_visit import FieldVisit  

class FieldVisitService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_geotag_photo_locations(
        self,
        submit_by: int,
        target_date: date,
    ) -> list[FieldVisit]:
        start_dt = datetime.combine(target_date, time.min)
        end_dt = start_dt + timedelta(days=1)

        stmt = (
            select(FieldVisit)
            .where(
                FieldVisit.submitBy == submit_by,
                FieldVisit.submitTimestamp >= start_dt,
                FieldVisit.submitTimestamp < end_dt,
                FieldVisit.photoLatitude.is_not(None),
                FieldVisit.photoLongitude.is_not(None),
            )
            .order_by(
                FieldVisit.photoTimestamp.asc().nulls_last(),
                FieldVisit.id.asc(),
            )
        )

        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def get_submission_locations(
        self,
        submit_by: int,
        target_date: date,
    ) -> list[FieldVisit]:
        start_dt = datetime.combine(target_date, time.min)
        end_dt = start_dt + timedelta(days=1)

        stmt = (
            select(FieldVisit)
            .where(
                FieldVisit.submitBy == submit_by,
                FieldVisit.submitTimestamp >= start_dt,
                FieldVisit.submitTimestamp < end_dt,
            )
            .order_by(
                FieldVisit.submitTimestamp.asc(),
                FieldVisit.id.asc(),
            )
        )

        result = await self.db.execute(stmt)
        return list(result.scalars().all())