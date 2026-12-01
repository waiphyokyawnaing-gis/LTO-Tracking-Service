from sqlalchemy.ext.asyncio import AsyncSession
from app.models.route_plan import LtoPlanRouteSegment

class PlanSegmentRepository:

    def __init__(self, db: AsyncSession):
        self.db = db

    async def bulk_create(
        self,
        segment_models: list[LtoPlanRouteSegment],
    ):

        self.db.add_all(segment_models)

        await self.db.flush()

        return segment_models