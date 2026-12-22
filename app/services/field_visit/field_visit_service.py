from datetime import date, datetime, time, timedelta
from sqlalchemy import select, func, case
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.field_visit import FieldVisit
from app.schemas.field_visit import (
    visitLog,
    submitLocation,
    photoLocation,
    clientHomeLocation,
    VisitLogSummary
) 
from app.core.constants import CollectionType 
from app.utils.datetime import get_myanmar_day_range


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

    @staticmethod
    def _to_triangle_response(record: FieldVisit) -> visitLog:

        return visitLog(
            id=record.id,
            journalId=record.journalId,
            submitBy=record.submitBy,
            planStopId=record.planStopId,
            caseId=record.caseId,

            collectionType=record.collectionType,
            photoStatus=record.photoStatus,
            url=record.url,

            submissionStatus=record.submissionStatus,
            collectionStatus=record.collectionStatus,

            submit_location=submitLocation(
                submitLatitude=record.submitLatitude,
                submitLongitude=record.submitLongitude,
                submitTimestamp=record.submitTimestamp,
            ),

            photo_location=photoLocation(
                photoLatitude=record.photoLatitude,
                photoLongitude=record.photoLongitude,
                photoTimestamp=record.photoTimestamp,
            ),

            home_location=clientHomeLocation(
                homeLatitude=record.homeLatitude,
                homeLongitude=record.homeLongitude,
                homeLocationStatus=record.homeLocationStatus
            ),
        )

    async def get_triangle_analysis_data(
        self,
        id: int,
    ) -> list[visitLog]:

        stmt = (
            select(FieldVisit)
            .where(
                FieldVisit.id == id,
            )
            .limit(1)
        )

        result = await self.db.execute(stmt)

        records = result.scalars().all()

        return [
            self._to_triangle_response(record)
            for record in records
        ]

    async def get_visit_log_summary(
        self,
        date: date
    ) -> list[VisitLogSummary]:

        start_datetime, end_datetime = get_myanmar_day_range(date)

        stmt = (
            select(
                FieldVisit.submitBy.label("submitBy"),

                func.count(FieldVisit.id).label(
                    "total_submissions"
                ),

                func.count(
                    case(
                        (
                            FieldVisit.photoLatitude.is_not(None)
                            & FieldVisit.photoLongitude.is_not(None),
                            1,
                        )
                    )
                ).label("total_photos"),

                func.count(
                    case(
                        (
                            FieldVisit.collectionType == CollectionType.FIELD_VISIT.value,
                            1,
                        )
                    )
                ).label("field_visit_count"),

                func.count(
                    case(
                        (
                            FieldVisit.collectionType == CollectionType.CLIENT_PAID.value,
                            1,
                        )
                    )
                ).label("client_paid_count"),

                func.count(
                    case(
                        (
                            FieldVisit.collectionType == CollectionType.CASH_COLLECT.value,
                            1,
                        )
                    )
                ).label("cash_collect_count"),

                func.min(
                    FieldVisit.submitTimestamp
                ).label("first_submission"),

                func.max(
                    FieldVisit.submitTimestamp
                ).label("last_submission"),
            )
            .where(
                FieldVisit.submitTimestamp >= start_datetime,
                FieldVisit.submitTimestamp < end_datetime,
            )
            .group_by(FieldVisit.submitBy)
            .order_by(FieldVisit.submitBy)
        )

        result = await self.db.execute(stmt)

        return [
            VisitLogSummary.model_validate(row._mapping)
            for row in result
        ]