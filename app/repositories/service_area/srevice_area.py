from datetime import date
from sqlalchemy import exists, select, Date
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.assign_contract import LtoAssignContract
from app.models.route_plan import LtoPlanStop
from app.schemas.service_area import ContractLocation


class ServiceAreaRepository:
    def __init__(self, db: AsyncSession):
        self.db = db    
    
    async def get_unplanned_contracts(
        self,
        assignTo: int,
        excludeCaseId: int,
        planDate: date,
    ) -> list[ContractLocation]:

        plan_exists = exists().where(
            LtoPlanStop.caseId == LtoAssignContract.caseId,
            LtoPlanStop.planDate == planDate,
        )

        stmt = (
            select(
                LtoAssignContract.caseId.label("caseId"),
                LtoAssignContract.homeLatitude.label("lat"),
                LtoAssignContract.homeLongitude.label("lon"),
            )
            .where(
                LtoAssignContract.assignedTo == assignTo,
                LtoAssignContract.caseId != excludeCaseId,
                ~plan_exists,
                LtoAssignContract.homeLatitude.is_not(None),
                LtoAssignContract.homeLongitude.is_not(None),
            )
            .order_by(LtoAssignContract.caseId)
        )

        result = await self.db.execute(stmt)

        rows = result.mappings().all()

        return [
            ContractLocation(**dict(row))
            for row in rows
        ]