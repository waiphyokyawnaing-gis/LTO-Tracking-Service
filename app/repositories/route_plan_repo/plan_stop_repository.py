from sqlalchemy import Date, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.route_plan import LtoPlanStop


class PlanStopRepository:

    def __init__(self, db: AsyncSession):
        self.db = db

    async def bulk_create(
        self,
        stop_models: list[LtoPlanStop],
    ):

        self.db.add_all(stop_models)

        # Generate plan_stop_id values
        await self.db.flush()

        return stop_models



    async def today_plan(
        self: AsyncSession,
        planBy: int,
        caseId: int,
        planDate: Date
    ) -> LtoPlanStop | None:

        stmt = (
            select(LtoPlanStop)
            .where(
                LtoPlanStop.planBy == planBy,
                LtoPlanStop.caseId == caseId,
                LtoPlanStop.planDate == planDate
            )
            .order_by(LtoPlanStop.planStopId)
            .limit(1)
        )

        result = await self.execute(stmt)

        return result.scalar_one_or_none()
    

    async def get_route_plan_id(
            self,
            personTracked: int,
            planDate: Date
        ) -> int | None:
    
            stmt = (
                select(LtoPlanStop.routePlanId)
                .where(
                    LtoPlanStop.planBy == personTracked,
                    LtoPlanStop.planDate == planDate
                )
                .order_by(LtoPlanStop.planStopId.asc())
                .limit(1)
            )
    
            result = await self.db.execute(stmt)
    
            return result.scalar_one_or_none()
        

