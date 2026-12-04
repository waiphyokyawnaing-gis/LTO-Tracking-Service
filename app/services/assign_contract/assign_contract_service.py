from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.assign_contract import LtoAssignContract  
from app.schemas.assign_contract import LtoAssignContractCreate
from app.config import settings

TIMEZONE = ZoneInfo(settings.TIMEZONE)  # Use configured timezone

class AssignContractService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_bulk(
        self,
        items: list[LtoAssignContractCreate],
    ) -> list[LtoAssignContract]:
        now = datetime.now(TIMEZONE).replace(tzinfo=None)

        records = [
            LtoAssignContract(
                assignedTo=item.assignedTo,
                assignedDate=item.assignedDate,
                contractId=item.contractId,
                caseId=item.caseId,
                homeLatitude=item.homeLatitude,
                homeLongitude=item.homeLongitude,
                homeLocationStatus=item.homeLocationStatus,
                verified=item.verified,
                dueDate=item.dueDate,
                businessPriority=item.businessPriority,
                createdAt=now,
                updatedAt=now,
            )
            for item in items
        ]

        self.db.add_all(records)
        await self.db.commit()

        for record in records:
            await self.db.refresh(record)

        return records

    async def get_list(
        self,
        assignedTo: int | None = None,
        contractId: int | None = None,
        caseId: int | None = None,
        assignedDate: date | None = None,
        homeLocationStatus: str | None = None,
        verified: bool | None = None,
        skip: int = 0,
        limit: int = 100,
    ) -> list[LtoAssignContract]:
        stmt = select(LtoAssignContract)

        if assignedTo is not None:
            stmt = stmt.where(LtoAssignContract.assignedTo == assignedTo)

        if contractId is not None:
            stmt = stmt.where(LtoAssignContract.contractId == contractId)

        if caseId is not None:
            stmt = stmt.where(LtoAssignContract.caseId == caseId)

        if assignedDate is not None:
            start_dt = datetime.combine(assignedDate, time.min)
            end_dt = start_dt + timedelta(days=1)
            stmt = stmt.where(
                LtoAssignContract.assignedDate >= start_dt,
                LtoAssignContract.assignedDate < end_dt,
            )

        if homeLocationStatus is not None:
            stmt = stmt.where(LtoAssignContract.homeLocationStatus == homeLocationStatus)

        if verified is not None:
            stmt = stmt.where(LtoAssignContract.verified == verified)

        stmt = (
            stmt.order_by(LtoAssignContract.id.desc())
            .offset(skip)
            .limit(limit)
        )

        result = await self.db.execute(stmt)
        return list(result.scalars().all())

    async def delete_by_case_ids(
        self,
        case_ids: list[int],
    ) -> int:
        unique_ids = list(set(case_ids))
        if not unique_ids:
            return 0

        stmt = delete(LtoAssignContract).where(
            LtoAssignContract.caseId.in_(unique_ids)
        )
        result = await self.db.execute(stmt)
        await self.db.commit()
        return result.rowcount or 0