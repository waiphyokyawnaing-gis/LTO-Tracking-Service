from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.suspicious_clients import LTOSuspiciousClient 
from app.models.assign_contract import LtoAssignContract
from datetime import date, datetime
from zoneinfo import ZoneInfo
from app.config import settings


TIMEZONE = ZoneInfo(settings.TIMEZONE)  # Use configured timezone


class SuspiciousClientService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_persons_and_date(
        self,
        person_ids: list[int],
        visit_date: date,
        review_status: str | None = None,
        suspicion_level: str | None = None,
    ) -> list[LTOSuspiciousClient]:
        unique_person_ids = list(set(person_ids))
        if not unique_person_ids:
            return []

        stmt = select(LTOSuspiciousClient).where(
            LTOSuspiciousClient.personId.in_(unique_person_ids),
            LTOSuspiciousClient.visitDate == visit_date,
        )

        if review_status is not None:
            stmt = stmt.where(LTOSuspiciousClient.reviewStatus == review_status)

        if suspicion_level is not None:
            stmt = stmt.where(LTOSuspiciousClient.suspicion_level == suspicion_level)

        stmt = stmt.order_by(
            LTOSuspiciousClient.suspicion_score.desc(),
            LTOSuspiciousClient.personId.asc(),
            LTOSuspiciousClient.caseId.asc(),
        )

        result = await self.db.execute(stmt)
        return list(result.scalars().all())


    async def review_by_case_id(
        self,
        case_id: int,
        review_status: str,
        reviewed_by: int,
        person_id: int | None = None,
        visit_date: date | None = None,
    ) -> list[LTOSuspiciousClient]:
        stmt = select(LTOSuspiciousClient).where(
            LTOSuspiciousClient.caseId == case_id
        )

        if person_id is not None:
            stmt = stmt.where(LTOSuspiciousClient.personId == person_id)

        if visit_date is not None:
            stmt = stmt.where(LTOSuspiciousClient.visitDate == visit_date)

        result = await self.db.execute(stmt)
        records = list(result.scalars().all())

        if not records:
            return []

        now = datetime.now(TIMEZONE).replace(tzinfo=None)

        for record in records:
            record.reviewStatus = review_status
            record.reviewedBy = reviewed_by
            record.reviewedAt = now
            record.updated_at = now

        await self.db.commit()

        for record in records:
            await self.db.refresh(record)

        return records

