from sqlalchemy.ext.asyncio import AsyncSession
from app.models.assign_contract import LtoAssignContract
from app.core.constants import HomeLocationStatus
from sqlalchemy import select


def calculate_visit_duration(home_location_status: HomeLocationStatus | str | None) -> int:
    """Returns visit duration in seconds based on home location status."""
    if not home_location_status:
        return 10 * 60

    if home_location_status in {
        HomeLocationStatus.VERIFIED,
        HomeLocationStatus.ACTUAL_HOME,
    }:
        return 5 * 60

    return 10 * 60

class ProposalRepository:

    def __init__(self, db: AsyncSession):
        self.db = db    


    async def get_contract_location(
            self,
            lto_id,
            contract_id,
        ) -> dict | None:
            """
            Get contract home location.
            """

            stmt = (
                select(
                    LtoAssignContract.home_longitude,
                    LtoAssignContract.home_latitude,
                    LtoAssignContract.home_location_status,
                )
                .where(
                    LtoAssignContract.lto_id == lto_id,
                    LtoAssignContract.contract_id == contract_id,
                )
            )

            result = await self.db.execute(stmt)

            row = result.first()

            if row is None:
                return None

            return {
                "contract_lat": (
                    float(row.home_latitude)
                    if row.home_latitude is not None
                    else None
                ),

                "contract_lon": (
                    float(row.home_longitude)
                    if row.home_longitude is not None
                    else None
                ),

                "home_status": row.home_location_status,
            }



   