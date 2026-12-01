from sqlalchemy import Date, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.route_plan import LtoPlanStop
from app.core.constants import TravelMode

class SuspiciousRepository:

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_travelmode(
            self: AsyncSession,
            planBy: int,
            planDate: Date
        ) -> LtoPlanStop | None:

            stmt = (
                select(LtoPlanStop)
                .where(
                    LtoPlanStop.planBy == planBy,
                    LtoPlanStop.planDate == planDate
                )
                .order_by(LtoPlanStop.planStopId)
                .limit(1)
            )

            result = await self.execute(stmt)

            travel_mode = result.scalar_one_or_none()

            return TravelMode(travel_mode) if travel_mode else TravelMode.FOOT

    async def is_route_plan_stop(
            self: AsyncSession,
            planBy: int,
            planDate: Date,
            caseId: int
        ) -> bool:

            stmt = (
                select(LtoPlanStop)
                .where(
                    LtoPlanStop.planBy == planBy,
                    LtoPlanStop.planDate == planDate,
                    LtoPlanStop.caseId == caseId
                )
                .order_by(LtoPlanStop.planStopId)
                .limit(1)
            )

            result = await self.execute(stmt)

            route_plan_stop = result.scalar_one_or_none()

            return route_plan_stop is not None

    
    